"""Synthetic transaction dataset generator for DataPulse (no external/employer data)."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from agents.common import BASELINE_DIR, RAW_DIR, ensure_directories, validate_data_path

CATEGORIES = ("Electronics", "Groceries", "Apparel", "Home", "Books")
PAYMENT_METHODS = ("Card", "UPI", "NetBanking", "Wallet")


def _build_clean_frame(
    n_rows: int,
    seed: int,
    category_weights: tuple[float, ...],
    amount_mean: float = 120.0,
    amount_std: float = 35.0,
) -> pd.DataFrame:
    """Create a baseline-clean synthetic transaction DataFrame."""
    rng = np.random.default_rng(seed)
    base_time = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    offsets = rng.integers(0, 6 * 24 * 60, size=n_rows)
    dates = [(base_time + timedelta(minutes=int(m))).strftime("%Y-%m-%d") for m in offsets]
    amounts = np.round(np.clip(rng.normal(loc=amount_mean, scale=amount_std, size=n_rows), 5.0, 400.0), 2)
    quantities = rng.integers(1, 6, size=n_rows)

    return pd.DataFrame(
        {
            "transaction_id": [f"TXN-{seed}-{idx:06d}" for idx in range(1, n_rows + 1)],
            "customer_id": [f"CUST-{int(c):05d}" for c in rng.integers(1, 4000, size=n_rows)],
            "transaction_amount": amounts,
            "quantity": quantities,
            "product_category": rng.choice(CATEGORIES, size=n_rows, p=category_weights),
            "transaction_date": dates,
            "payment_method": rng.choice(PAYMENT_METHODS, size=n_rows),
        }
    )


def generate_baseline(output_path: Path | None = None, n_rows: int = 5000, seed: int = 42) -> Path:
    """Generate a clean baseline dataset used as the PSI drift reference."""
    ensure_directories()
    target = output_path or (BASELINE_DIR / "baseline_transactions.csv")
    frame = _build_clean_frame(
        n_rows=n_rows,
        seed=seed,
        category_weights=(0.24, 0.28, 0.20, 0.16, 0.12),
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(target, index=False)
    return target


def generate_dirty_batch(
    output_path: Path | None = None,
    *,
    n_rows: int = 10000,
    seed: int = 100,
    inject_schema_drift: bool = True,
    missing_customer_rate: float = 0.05,
    duplicate_count: int = 200,
    outlier_rate: float = 0.028,
    invalid_row_count: int = 80,
    drift_amount_shift: float = 0.0,
) -> Path:
    """Generate a realistic synthetic batch containing quality issues and anomalies."""
    ensure_directories()
    rng = np.random.default_rng(seed)
    category_weights = (0.30, 0.22, 0.20, 0.16, 0.12)
    frame = _build_clean_frame(
        n_rows=n_rows,
        seed=seed,
        category_weights=category_weights,
        amount_mean=120.0 + drift_amount_shift,
        amount_std=40.0,
    )

    # Missing customer IDs
    missing_count = max(1, int(n_rows * missing_customer_rate))
    missing_idx = rng.choice(n_rows, size=missing_count, replace=False)
    frame.loc[missing_idx, "customer_id"] = np.nan

    # High-value statistical outliers (Z-score & IQR triggers)
    outlier_count = max(1, int(n_rows * outlier_rate))
    outlier_idx = rng.choice(n_rows, size=outlier_count, replace=False)
    frame.loc[outlier_idx, "transaction_amount"] = np.round(
        rng.uniform(450.0, 2200.0, size=outlier_count), 2
    )

    # Invalid values (negative amounts, zero/negative quantities, bad dates)
    bad_idx = rng.choice(n_rows, size=min(invalid_row_count, n_rows // 10), replace=False)
    third = max(1, len(bad_idx) // 3)
    frame.loc[bad_idx[:third], "transaction_amount"] = -np.round(
        rng.uniform(10.0, 250.0, size=third), 2
    )
    qty_slice = bad_idx[third : 2 * third]
    frame.loc[qty_slice, "quantity"] = 0
    date_slice = bad_idx[2 * third :]
    frame.loc[date_slice, "transaction_date"] = "INVALID_DATE"

    # Inject exact duplicate transaction rows
    dup_source = frame.iloc[: min(duplicate_count, len(frame))].copy()
    combined = pd.concat([frame, dup_source], ignore_index=True)

    # Inject schema naming drift (e.g., transaction_amount -> txn_amount)
    if inject_schema_drift:
        combined = combined.rename(columns={"transaction_amount": "txn_amount"})

    target = output_path or (RAW_DIR / "transactions.csv")
    target.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(target, index=False)
    return target


def main() -> None:
    """CLI entry point for generating baseline and sample dirty datasets."""
    parser = argparse.ArgumentParser(description="Generate synthetic DataPulse CSV data.")
    parser.add_argument("--seed", type=int, default=100, help="Random seed for dirty batch.")
    parser.add_argument("--rows", type=int, default=10000, help="Base row count before duplicates.")
    parser.add_argument("--output", type=str, default=None, help="Output CSV path.")
    parser.add_argument("--no-drift", action="store_true", help="Disable column rename drift.")
    args = parser.parse_args()

    baseline_path = generate_baseline()
    batch_path = generate_dirty_batch(
        output_path=validate_data_path(args.output) if args.output else None,
        n_rows=args.rows,
        seed=args.seed,
        inject_schema_drift=not args.no_drift,
    )
    print(f"Baseline written to: {baseline_path}")
    print(f"Dirty batch written to: {batch_path}")


if __name__ == "__main__":
    main()
