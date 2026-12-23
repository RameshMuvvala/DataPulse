"""Stage 6: Repair Agent applying safe, auditable repairs and quarantining uncertain rows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from agents.common import (
    PROCESSED_DIR,
    QUARANTINED_DIR,
    REPAIRED_DIR,
    REPORTS_DIR,
    atomic_write_json,
    ensure_directories,
    read_json,
    utc_now_iso,
)


def _classify_quarantine_reasons(df: pd.DataFrame) -> tuple[pd.Series, dict[str, int]]:
    """Assign explicit, traceable quarantine reasons without silently dropping records."""
    reasons: list[list[str]] = [[] for _ in range(len(df))]
    reason_counts = {
        "missing_transaction_id": 0,
        "duplicate_transaction_id": 0,
        "missing_customer_id": 0,
        "invalid_amount": 0,
        "invalid_quantity": 0,
        "invalid_date": 0,
        "missing_category": 0,
    }

    missing_txn = df["transaction_id"].isna() | (df["transaction_id"].astype("string").str.strip() == "")
    dup_txn = (~missing_txn) & df.duplicated(subset=["transaction_id"], keep="first")
    missing_cust = df["customer_id"].isna() | (df["customer_id"].astype("string").str.strip() == "")

    amounts = pd.to_numeric(df["transaction_amount"], errors="coerce")
    bad_amount = amounts.isna() | (amounts <= 0)

    quantities = pd.to_numeric(df["quantity"], errors="coerce")
    bad_qty = quantities.isna() | (quantities <= 0)

    parsed_dates = pd.to_datetime(df["transaction_date"], errors="coerce", format="%Y-%m-%d")
    bad_date = parsed_dates.isna()

    missing_cat = df["product_category"].isna() | (df["product_category"].astype("string").str.strip() == "")

    checks = [
        (missing_txn, "missing_transaction_id"),
        (dup_txn, "duplicate_transaction_id"),
        (missing_cust, "missing_customer_id"),
        (bad_amount, "invalid_amount"),
        (bad_qty, "invalid_quantity"),
        (bad_date, "invalid_date"),
        (missing_cat, "missing_category"),
    ]
    for mask, label in checks:
        indices = mask.to_numpy().nonzero()[0]
        reason_counts[label] = int(len(indices))
        for pos in indices:
            reasons[pos].append(label)

    joined = pd.Series([";".join(items) for items in reasons], index=df.index, dtype="string")
    return joined, reason_counts


def run_repair_agent(
    processed_csv: Path | None = None,
    anomaly_report_path: Path | None = None,
    repaired_csv: Path | None = None,
    quarantined_csv: Path | None = None,
    audit_report_path: Path | None = None,
) -> dict[str, Any]:
    """Repair safe formatting issues, flag outliers, and quarantine unsafe rows."""
    ensure_directories()
    source_csv = processed_csv or (PROCESSED_DIR / "processed_transactions.csv")
    df = pd.read_csv(source_csv, dtype={"transaction_id": str, "customer_id": str}).copy()

    # Safe deterministic normalization (reversible via _source_row_index and original source CSV).
    text_columns = ("transaction_id", "customer_id", "product_category", "payment_method", "transaction_date")
    normalized_cells = 0
    for col in text_columns:
        if col in df.columns:
            before = df[col].astype("string")
            after = before.str.strip()
            normalized_cells += int((before.fillna("") != after.fillna("")).sum())
            df[col] = after

    if "payment_method" in df.columns:
        df["payment_method"] = df["payment_method"].fillna("UNKNOWN").replace("", "UNKNOWN")

    anomaly = read_json(anomaly_report_path or (REPORTS_DIR / "anomaly_report.json"), default={})
    outlier_indices = set(int(i) for i in anomaly.get("outlier_source_row_indices", []))

    if "_source_row_index" in df.columns:
        df["needs_outlier_review"] = df["_source_row_index"].astype(int).isin(outlier_indices)
    else:
        df["needs_outlier_review"] = df.index.isin(outlier_indices)

    reasons, reason_counts = _classify_quarantine_reasons(df)
    quarantine_mask = reasons != ""

    quarantined_df = df.loc[quarantine_mask].copy()
    quarantined_df["quarantine_reason"] = reasons.loc[quarantine_mask]

    repaired_df = df.loc[~quarantine_mask].copy()
    repaired_df["repair_status"] = "CLEAN_OR_NORMALIZED"
    repaired_df.loc[repaired_df["needs_outlier_review"], "repair_status"] = "RETAINED_OUTLIER_REVIEW"

    repaired_target = repaired_csv or (REPAIRED_DIR / "repaired_transactions.csv")
    quarantined_target = quarantined_csv or (QUARANTINED_DIR / "quarantined_transactions.csv")
    repaired_target.parent.mkdir(parents=True, exist_ok=True)
    quarantined_target.parent.mkdir(parents=True, exist_ok=True)

    repaired_df.to_csv(repaired_target, index=False)
    quarantined_df.to_csv(quarantined_target, index=False)

    total_in = int(len(df))
    repaired_count = int(len(repaired_df))
    quarantined_count = int(len(quarantined_df))
    outliers_tracked = int(repaired_df["needs_outlier_review"].sum())

    audit = {
        "stage": "repair_agent",
        "agent": "DataRepairAgent",
        "generated_at": utc_now_iso(),
        "input_records": total_in,
        "repaired_records": repaired_count,
        "quarantined_records": quarantined_count,
        "record_conservation_match": (repaired_count + quarantined_count) == total_in,
        "normalized_cells": normalized_cells,
        "outliers_tracked_in_repaired": outliers_tracked,
        "quarantine_reason_counts": reason_counts,
        "repaired_file": str(repaired_target),
        "quarantined_file": str(quarantined_target),
    }
    target = audit_report_path or (REPORTS_DIR / "repair_audit.json")
    atomic_write_json(target, audit)
    return audit


def main() -> None:
    """CLI entry point for Stage 6 Repair Agent."""
    result = run_repair_agent()
    print(
        f"[REPAIR_AGENT] in={result['input_records']} "
        f"repaired={result['repaired_records']} "
        f"quarantined={result['quarantined_records']} "
        f"conserved={result['record_conservation_match']}"
    )


if __name__ == "__main__":
    main()
