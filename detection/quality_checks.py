"""Stage 2: Deterministic data-quality checks on processed transaction records."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from agents.common import (
    EXPECTED_SCHEMA,
    PROCESSED_DIR,
    REPORTS_DIR,
    atomic_write_json,
    ensure_directories,
    read_json,
    utc_now_iso,
)


def _count_invalid_dates(series: pd.Series) -> int:
    parsed = pd.to_datetime(series, errors="coerce", format="%Y-%m-%d")
    return int(parsed.isna().sum())


def run_quality_checks(
    processed_csv: Path | None = None,
    etl_report_path: Path | None = None,
    output_report_path: Path | None = None,
) -> dict[str, Any]:
    """Inspect processed transactions for nulls, duplicates, invalid values, and schema drift."""
    ensure_directories()
    source_csv = processed_csv or (PROCESSED_DIR / "processed_transactions.csv")
    df = pd.read_csv(source_csv, dtype={"transaction_id": str, "customer_id": str})

    etl_report = read_json(etl_report_path or (REPORTS_DIR / "etl_report.json"), default={})
    schema_info = etl_report.get("schema", {})

    total_records = int(len(df))
    txn_id_missing = int((df["transaction_id"].isna() | (df["transaction_id"].astype("string").str.strip() == "")).sum())
    cust_id_missing = int((df["customer_id"].isna() | (df["customer_id"].astype("string").str.strip() == "")).sum())
    duplicate_txn_ids = int(df.duplicated(subset=["transaction_id"], keep="first").sum())

    amounts = pd.to_numeric(df["transaction_amount"], errors="coerce")
    invalid_amounts = int((amounts.isna() | (amounts <= 0)).sum())

    quantities = pd.to_numeric(df["quantity"], errors="coerce")
    invalid_quantities = int((quantities.isna() | (quantities <= 0)).sum())

    invalid_dates = _count_invalid_dates(df["transaction_date"])
    missing_categories = int((df["product_category"].isna() | (df["product_category"].astype("string").str.strip() == "")).sum())

    missing_columns = [col for col in EXPECTED_SCHEMA if col not in df.columns]
    detected_renames = schema_info.get("detected_renames", {})

    total_issue_hits = (
        txn_id_missing
        + cust_id_missing
        + duplicate_txn_ids
        + invalid_amounts
        + invalid_quantities
        + invalid_dates
        + missing_categories
    )

    report: dict[str, Any] = {
        "stage": "quality_checks",
        "generated_at": utc_now_iso(),
        "source_file": str(source_csv),
        "total_records": total_records,
        "missing_transaction_ids": txn_id_missing,
        "missing_customer_ids": cust_id_missing,
        "duplicate_transaction_ids": duplicate_txn_ids,
        "invalid_amounts": invalid_amounts,
        "invalid_quantities": invalid_quantities,
        "invalid_dates": invalid_dates,
        "missing_categories": missing_categories,
        "schema_drift_detected": bool(schema_info.get("has_schema_drift", False) or missing_columns),
        "schema_renames": detected_renames,
        "missing_schema_columns": missing_columns,
        "total_issue_hits": int(total_issue_hits),
        "quality_score": round(max(0.0, 100.0 * (1.0 - min(total_issue_hits, total_records) / max(total_records, 1))), 2),
    }

    target = output_report_path or (REPORTS_DIR / "quality_report.json")
    atomic_write_json(target, report)
    return report


def main() -> None:
    """CLI entry point for Stage 2 Quality Checks."""
    result = run_quality_checks()
    print(
        f"[QUALITY] records={result['total_records']} "
        f"missing_cust={result['missing_customer_ids']} "
        f"dupes={result['duplicate_transaction_ids']} "
        f"score={result['quality_score']}"
    )


if __name__ == "__main__":
    main()
