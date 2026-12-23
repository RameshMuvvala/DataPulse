"""Stage 3: Statistical anomaly detection (Z-score, IQR) and PSI distribution drift."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from agents.common import (
    BASELINE_DIR,
    PROCESSED_DIR,
    REPORTS_DIR,
    atomic_write_json,
    ensure_directories,
    utc_now_iso,
)

EPSILON = 1e-6


def _classify_psi(psi_value: float) -> str:
    if psi_value < 0.1:
        return "STABLE"
    if psi_value < 0.25:
        return "MODERATE_DRIFT"
    return "SIGNIFICANT_DRIFT"


def compute_numeric_psi(baseline: pd.Series, current: pd.Series, bins: int = 10) -> float:
    """Compute Population Stability Index between baseline and current numeric series."""
    base_clean = pd.to_numeric(baseline, errors="coerce").dropna()
    curr_clean = pd.to_numeric(current, errors="coerce").dropna()
    if base_clean.empty or curr_clean.empty:
        return 0.0

    quantiles = np.linspace(0.0, 1.0, bins + 1)
    edges = np.unique(np.quantile(base_clean, quantiles))
    if len(edges) < 3:
        return 0.0
    edges[0] = -np.inf
    edges[-1] = np.inf

    base_counts, _ = np.histogram(base_clean, bins=edges)
    curr_counts, _ = np.histogram(curr_clean, bins=edges)

    base_pct = np.clip(base_counts / max(base_counts.sum(), 1), EPSILON, None)
    curr_pct = np.clip(curr_counts / max(curr_counts.sum(), 1), EPSILON, None)
    return float(np.sum((curr_pct - base_pct) * np.log(curr_pct / base_pct)))


def compute_categorical_psi(baseline: pd.Series, current: pd.Series) -> float:
    """Compute Population Stability Index for a categorical column."""
    base_clean = baseline.dropna().astype(str)
    curr_clean = current.dropna().astype(str)
    if base_clean.empty or curr_clean.empty:
        return 0.0

    categories = sorted(set(base_clean.unique()) | set(curr_clean.unique()))
    base_dist = base_clean.value_counts(normalize=True)
    curr_dist = curr_clean.value_counts(normalize=True)

    psi = 0.0
    for cat in categories:
        b_val = max(float(base_dist.get(cat, 0.0)), EPSILON)
        c_val = max(float(curr_dist.get(cat, 0.0)), EPSILON)
        psi += (c_val - b_val) * float(np.log(c_val / b_val))
    return float(psi)


def run_anomaly_detection(
    processed_csv: Path | None = None,
    baseline_csv: Path | None = None,
    output_report_path: Path | None = None,
    z_threshold: float = 3.0,
) -> dict[str, Any]:
    """Run Z-score, IQR outlier detection, and PSI drift metrics."""
    ensure_directories()
    source_csv = processed_csv or (PROCESSED_DIR / "processed_transactions.csv")
    ref_csv = baseline_csv or (BASELINE_DIR / "baseline_transactions.csv")

    df = pd.read_csv(source_csv, dtype={"transaction_id": str, "customer_id": str})
    amounts = pd.to_numeric(df["transaction_amount"], errors="coerce")
    valid_amounts = amounts[amounts > 0].dropna()

    mean_val = float(valid_amounts.mean()) if not valid_amounts.empty else 0.0
    std_val = float(valid_amounts.std(ddof=0)) if len(valid_amounts) > 1 else 0.0

    if std_val > 0:
        z_scores = (amounts - mean_val).abs() / std_val
        z_outlier_mask = (amounts > 0) & (z_scores > z_threshold)
    else:
        z_outlier_mask = pd.Series(False, index=df.index)

    q1 = float(valid_amounts.quantile(0.25)) if not valid_amounts.empty else 0.0
    q3 = float(valid_amounts.quantile(0.75)) if not valid_amounts.empty else 0.0
    iqr = q3 - q1
    lower_bound = q1 - 1.5 * iqr
    upper_bound = q3 + 1.5 * iqr
    iqr_outlier_mask = (amounts > 0) & ((amounts < lower_bound) | (amounts > upper_bound))

    psi_amount = 0.0
    psi_category = 0.0
    baseline_used = False
    if ref_csv.exists():
        base_df = pd.read_csv(ref_csv)
        if "transaction_amount" in base_df.columns:
            psi_amount = compute_numeric_psi(base_df["transaction_amount"], amounts[amounts > 0])
        if "product_category" in base_df.columns:
            psi_category = compute_categorical_psi(base_df["product_category"], df["product_category"])
        baseline_used = True

    outlier_row_indices = sorted(
        int(idx) for idx in df.loc[z_outlier_mask | iqr_outlier_mask, "_source_row_index"].tolist()
    ) if "_source_row_index" in df.columns else sorted(int(i) for i in df.index[z_outlier_mask | iqr_outlier_mask].tolist())

    report: dict[str, Any] = {
        "stage": "anomaly_detection",
        "generated_at": utc_now_iso(),
        "source_file": str(source_csv),
        "baseline_file": str(ref_csv) if baseline_used else None,
        "baseline_used": baseline_used,
        "amount_stats": {
            "mean": round(mean_val, 2),
            "std": round(std_val, 2),
            "q1": round(q1, 2),
            "q3": round(q3, 2),
            "iqr": round(iqr, 2),
            "lower_bound": round(lower_bound, 2),
            "upper_bound": round(upper_bound, 2),
        },
        "z_threshold": z_threshold,
        "z_score_outliers": int(z_outlier_mask.sum()),
        "iqr_outliers": int(iqr_outlier_mask.sum()),
        "combined_outlier_count": len(outlier_row_indices),
        "outlier_source_row_indices": outlier_row_indices,
        "psi": {
            "transaction_amount": round(psi_amount, 4),
            "transaction_amount_status": _classify_psi(psi_amount),
            "product_category": round(psi_category, 4),
            "product_category_status": _classify_psi(psi_category),
        },
    }

    target = output_report_path or (REPORTS_DIR / "anomaly_report.json")
    atomic_write_json(target, report)
    return report


def main() -> None:
    """CLI entry point for Stage 3 Anomaly Detection."""
    result = run_anomaly_detection()
    print(
        f"[ANOMALY] z_outliers={result['z_score_outliers']} "
        f"iqr_outliers={result['iqr_outliers']} "
        f"psi_amount={result['psi']['transaction_amount']} ({result['psi']['transaction_amount_status']})"
    )


if __name__ == "__main__":
    main()
