"""Stage 1: ETL pipeline that extracts raw transactions and prepares them safely."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd

from agents.common import (
    EXPECTED_SCHEMA,
    PROCESSED_DIR,
    REPORTS_DIR,
    REQUIRED_ALIASES,
    atomic_write_json,
    ensure_directories,
    resolve_raw_csv,
    utc_now_iso,
    validate_data_path,
)
from data.sample_generator import generate_baseline, generate_dirty_batch


def detect_schema_drift(observed_columns: list[str]) -> dict[str, Any]:
    """Compare observed raw columns against the expected schema."""
    renames: dict[str, str] = {}
    for col in observed_columns:
        normalized = col.strip().lower()
        if normalized in REQUIRED_ALIASES and REQUIRED_ALIASES[normalized] not in observed_columns:
            renames[col] = REQUIRED_ALIASES[normalized]

    missing_expected = [
        col for col in EXPECTED_SCHEMA if col not in observed_columns and col not in renames.values()
    ]
    unexpected = [col for col in observed_columns if col not in EXPECTED_SCHEMA and col not in renames]

    return {
        "expected_columns": EXPECTED_SCHEMA,
        "observed_columns": observed_columns,
        "detected_renames": renames,
        "missing_columns": missing_expected,
        "unexpected_columns": unexpected,
        "has_schema_drift": bool(renames or missing_expected or unexpected),
    }


def run_etl(
    raw_csv: Path | None = None,
    processed_csv: Path | None = None,
    etl_report_path: Path | None = None,
) -> dict[str, Any]:
    """Extract raw CSV, record schema drift, standardize types, and write processed CSV."""
    ensure_directories()
    source_path = raw_csv or resolve_raw_csv()

    # Bootstrap synthetic baseline + sample batch if missing so fresh clones run immediately.
    if not source_path.exists():
        generate_baseline()
        generate_dirty_batch(output_path=source_path)

    raw_df = pd.read_csv(source_path, dtype={"transaction_id": str, "customer_id": str})
    observed_columns = list(raw_df.columns)
    schema_info = detect_schema_drift(observed_columns)

    df = raw_df.copy()
    df.columns = [col.strip() for col in df.columns]
    if schema_info["detected_renames"]:
        df = df.rename(columns=schema_info["detected_renames"])

    # Ensure every expected column exists so downstream checks fail gracefully with clear counts.
    for col in EXPECTED_SCHEMA:
        if col not in df.columns:
            df[col] = pd.NA

    # Add deterministic provenance column for end-to-end record conservation auditing.
    df["_source_row_index"] = range(len(df))
    df["transaction_amount"] = pd.to_numeric(df["transaction_amount"], errors="coerce")
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["product_category"] = df["product_category"].astype("string").str.strip()
    df["payment_method"] = df["payment_method"].astype("string").str.strip()
    df["transaction_id"] = df["transaction_id"].astype("string").str.strip()
    df["customer_id"] = df["customer_id"].astype("string").str.strip()
    df["transaction_date"] = df["transaction_date"].astype("string").str.strip()

    target_csv = processed_csv or (PROCESSED_DIR / "processed_transactions.csv")
    target_csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(target_csv, index=False)

    report = {
        "stage": "etl_pipeline",
        "generated_at": utc_now_iso(),
        "source_file": str(source_path),
        "processed_file": str(target_csv),
        "record_count": int(len(df)),
        "schema": schema_info,
    }
    report_path = etl_report_path or (REPORTS_DIR / "etl_report.json")
    atomic_write_json(report_path, report)
    return report


def main() -> None:
    """CLI entry point for Stage 1 ETL."""
    parser = argparse.ArgumentParser(description="Run DataPulse ETL stage.")
    parser.add_argument("--input", type=str, default=None, help="Raw CSV path.")
    parser.add_argument("--output", type=str, default=None, help="Processed CSV path.")
    args = parser.parse_args()

    result = run_etl(
        raw_csv=validate_data_path(args.input) if args.input else None,
        processed_csv=validate_data_path(args.output) if args.output else None,
    )
    print(
        f"[ETL] Prepared {result['record_count']} records "
        f"(schema_drift={result['schema']['has_schema_drift']})"
    )


if __name__ == "__main__":
    main()
