"""End-to-end tests for DataPulse ETL, detection, repair, validation, and reporting."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from agents.common import DATA_DIR, validate_data_path

from agents.data_quality_agent import run_data_quality_agent
from agents.morning_report import generate_morning_report
from agents.repair_agent import run_repair_agent
from agents.validation_agent import run_validation_agent
from data.sample_generator import generate_baseline, generate_dirty_batch
from detection.anomaly_detection import compute_categorical_psi, compute_numeric_psi, run_anomaly_detection
from detection.quality_checks import run_quality_checks
from detection.root_cause import run_root_cause_analysis
from pipeline.etl_pipeline import detect_schema_drift, run_etl


def test_detect_schema_drift_recognizes_alias() -> None:
    drift = detect_schema_drift(
        ["transaction_id", "customer_id", "txn_amount", "quantity", "product_category", "transaction_date", "payment_method"]
    )
    assert drift["has_schema_drift"] is True
    assert drift["detected_renames"] == {"txn_amount": "transaction_amount"}
    assert drift["missing_columns"] == []


def test_psi_is_near_zero_for_identical_distributions() -> None:
    numeric = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0, 60.0] * 20)
    cats = pd.Series(["A", "B", "C"] * 30)
    assert compute_numeric_psi(numeric, numeric) < 0.01
    assert compute_categorical_psi(cats, cats) < 0.01


def test_full_seven_stage_pipeline_conserves_records_and_passes_validation(tmp_path: Path) -> None:
    baseline_csv = generate_baseline(output_path=tmp_path / "baseline.csv", n_rows=500, seed=11)
    raw_csv = generate_dirty_batch(
        output_path=tmp_path / "raw.csv",
        n_rows=600,
        seed=22,
        inject_schema_drift=True,
        duplicate_count=20,
        invalid_row_count=15,
    )
    processed_csv = tmp_path / "processed.csv"
    repaired_csv = tmp_path / "repaired.csv"
    quarantined_csv = tmp_path / "quarantined.csv"

    etl = run_etl(raw_csv=raw_csv, processed_csv=processed_csv, etl_report_path=tmp_path / "etl_report.json")
    assert etl["record_count"] == 620
    assert etl["schema"]["has_schema_drift"] is True

    quality = run_quality_checks(
        processed_csv=processed_csv,
        etl_report_path=tmp_path / "etl_report.json",
        output_report_path=tmp_path / "quality_report.json",
    )
    assert quality["total_records"] == 620
    assert quality["missing_customer_ids"] > 0
    assert quality["duplicate_transaction_ids"] == 20

    anomaly = run_anomaly_detection(
        processed_csv=processed_csv,
        baseline_csv=baseline_csv,
        output_report_path=tmp_path / "anomaly_report.json",
    )
    assert anomaly["baseline_used"] is True
    assert anomaly["combined_outlier_count"] > 0

    rc = run_root_cause_analysis(
        quality_report_path=tmp_path / "quality_report.json",
        anomaly_report_path=tmp_path / "anomaly_report.json",
        output_report_path=tmp_path / "root_cause_report.json",
    )
    assert rc["total_findings"] >= 3

    dq = run_data_quality_agent(
        quality_report_path=tmp_path / "quality_report.json",
        anomaly_report_path=tmp_path / "anomaly_report.json",
        root_cause_report_path=tmp_path / "root_cause_report.json",
        output_report_path=tmp_path / "ai_quality_analysis.json",
    )
    assert dq["risk_level"] == "HIGH"

    repair = run_repair_agent(
        processed_csv=processed_csv,
        anomaly_report_path=tmp_path / "anomaly_report.json",
        repaired_csv=repaired_csv,
        quarantined_csv=quarantined_csv,
        audit_report_path=tmp_path / "repair_audit.json",
    )
    assert repair["record_conservation_match"] is True
    assert repair["repaired_records"] + repair["quarantined_records"] == 620
    assert repair["quarantined_records"] > 0

    validation = run_validation_agent(
        processed_csv=processed_csv,
        repaired_csv=repaired_csv,
        quarantined_csv=quarantined_csv,
        output_report_path=tmp_path / "validation_report.json",
    )
    assert validation["status"] == "PASSED"
    assert validation["checks_passed"] == 8
    assert validation["checks_failed"] == 0

    morning = generate_morning_report(
        reports_dir=tmp_path,
        output_md=tmp_path / "morning_report.md",
        output_json=tmp_path / "morning_report.json",
    )
    assert (tmp_path / "morning_report.md").exists()
    assert morning["latest_cycle"]["validation_status"] == "PASSED"


def test_validate_data_path_blocks_traversal() -> None:
    safe_path = validate_data_path(str(DATA_DIR / "raw" / "batch_001.csv"))
    assert safe_path.name == "batch_001.csv"

    with pytest.raises(ValueError):
        validate_data_path("../outside.csv")

    with pytest.raises(ValueError):
        validate_data_path(str(DATA_DIR / "raw" / "not_a_csv.txt"))


def test_duplicate_transaction_ids_quarantined_with_reason(tmp_path: Path) -> None:
    """Verify duplicate transaction IDs are quarantined with reason 'duplicate_transaction_id'."""
    processed_csv = tmp_path / "processed_duplicates.csv"
    df = pd.DataFrame(
        {
            "transaction_id": ["T001", "T002", "T001", "T003"],
            "customer_id": ["C001", "C002", "C001", "C003"],
            "transaction_amount": [100.0, 200.0, 100.0, 300.0],
            "quantity": [1, 2, 1, 3],
            "product_category": ["Electronics", "Books", "Electronics", "Home"],
            "transaction_date": ["2026-12-22", "2026-12-22", "2026-12-22", "2026-12-22"],
            "payment_method": ["Card", "UPI", "Card", "Wallet"],
        }
    )
    df.to_csv(processed_csv, index=False)

    repaired_csv = tmp_path / "repaired_duplicates.csv"
    quarantined_csv = tmp_path / "quarantined_duplicates.csv"
    audit_path = tmp_path / "repair_audit.json"

    audit = run_repair_agent(
        processed_csv=processed_csv,
        repaired_csv=repaired_csv,
        quarantined_csv=quarantined_csv,
        audit_report_path=audit_path,
    )
    assert audit["record_conservation_match"] is True
    assert audit["repaired_records"] == 3
    assert audit["quarantined_records"] == 1
    assert audit["quarantine_reason_counts"]["duplicate_transaction_id"] == 1

    quar_df = pd.read_csv(quarantined_csv)
    assert list(quar_df["transaction_id"]) == ["T001"]
    assert "duplicate_transaction_id" in str(quar_df.loc[0, "quarantine_reason"])
