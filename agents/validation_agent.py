"""Stage 7: Independent Validation Agent enforcing 8 post-repair quality checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from agents.common import (
    EXPECTED_SCHEMA,
    PROCESSED_DIR,
    QUARANTINED_DIR,
    REPAIRED_DIR,
    REPORTS_DIR,
    atomic_write_json,
    ensure_directories,
    utc_now_iso,
)


def _check(name: str, passed: bool, details: str) -> dict[str, Any]:
    return {"check": name, "status": "PASSED" if passed else "FAILED", "details": details}


def run_validation_agent(
    processed_csv: Path | None = None,
    repaired_csv: Path | None = None,
    quarantined_csv: Path | None = None,
    output_report_path: Path | None = None,
) -> dict[str, Any]:
    """Validate repaired and quarantined outputs against 8 independent checks."""
    ensure_directories()
    proc_path = processed_csv or (PROCESSED_DIR / "processed_transactions.csv")
    rep_path = repaired_csv or (REPAIRED_DIR / "repaired_transactions.csv")
    quar_path = quarantined_csv or (QUARANTINED_DIR / "quarantined_transactions.csv")

    proc_df = pd.read_csv(proc_path, dtype={"transaction_id": str, "customer_id": str})
    rep_df = pd.read_csv(rep_path, dtype={"transaction_id": str, "customer_id": str})
    quar_df = pd.read_csv(quar_path, dtype={"transaction_id": str, "customer_id": str})

    missing_cols = [col for col in EXPECTED_SCHEMA if col not in rep_df.columns]
    missing_cust = int((rep_df["customer_id"].isna() | (rep_df["customer_id"].astype("string").str.strip() == "")).sum())
    dup_ids = int(rep_df.duplicated(subset=["transaction_id"]).sum())

    amounts = pd.to_numeric(rep_df["transaction_amount"], errors="coerce")
    bad_amounts = int((amounts.isna() | (amounts <= 0)).sum())

    quantities = pd.to_numeric(rep_df["quantity"], errors="coerce")
    bad_quantities = int((quantities.isna() | (quantities <= 0)).sum())

    parsed_dates = pd.to_datetime(rep_df["transaction_date"], errors="coerce", format="%Y-%m-%d")
    bad_dates = int(parsed_dates.isna().sum())

    conserved = (len(rep_df) + len(quar_df)) == len(proc_df)
    outlier_col_ok = "needs_outlier_review" in rep_df.columns and int(rep_df["needs_outlier_review"].isna().sum()) == 0

    checks = [
        _check("schema_complete", len(missing_cols) == 0, f"missing_columns={missing_cols}"),
        _check("no_missing_customer_ids", missing_cust == 0, f"missing_customer_ids={missing_cust}"),
        _check("unique_transaction_ids", dup_ids == 0, f"duplicate_transaction_ids={dup_ids}"),
        _check("valid_amounts", bad_amounts == 0, f"invalid_amounts={bad_amounts}"),
        _check("valid_quantities", bad_quantities == 0, f"invalid_quantities={bad_quantities}"),
        _check("valid_dates", bad_dates == 0, f"invalid_dates={bad_dates}"),
        _check(
            "record_conservation",
            conserved,
            f"processed={len(proc_df)} repaired={len(rep_df)} quarantined={len(quar_df)}",
        ),
        _check(
            "outlier_review_tracking",
            outlier_col_ok,
            f"needs_outlier_review_present={'needs_outlier_review' in rep_df.columns}",
        ),
    ]

    passed_count = sum(1 for item in checks if item["status"] == "PASSED")
    failed_count = len(checks) - passed_count
    overall = "PASSED" if failed_count == 0 else "FAILED"

    report = {
        "stage": "validation_agent",
        "agent": "DataValidationAgent",
        "generated_at": utc_now_iso(),
        "status": overall,
        "checks_passed": passed_count,
        "checks_failed": failed_count,
        "checks": checks,
    }
    target = output_report_path or (REPORTS_DIR / "validation_report.json")
    atomic_write_json(target, report)
    return report


def main() -> None:
    """CLI entry point for Stage 7 Validation Agent."""
    result = run_validation_agent()
    print(
        f"[VALIDATION_AGENT] status={result['status']} "
        f"passed={result['checks_passed']} failed={result['checks_failed']}"
    )
    if result["status"] != "PASSED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
