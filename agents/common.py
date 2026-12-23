"""Shared utilities, paths, atomic persistence, and structured logging for DataPulse."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
BASELINE_DIR = DATA_DIR / "baseline"
PROCESSED_DIR = DATA_DIR / "processed"
REPAIRED_DIR = DATA_DIR / "repaired"
QUARANTINED_DIR = DATA_DIR / "quarantined"

REPORTS_DIR = PROJECT_ROOT / "reports"
RUNS_DIR = PROJECT_ROOT / "runs"
STATE_DIR = PROJECT_ROOT / "state"
LOGS_DIR = PROJECT_ROOT / "logs"

EXPECTED_SCHEMA = [
    "transaction_id",
    "customer_id",
    "transaction_amount",
    "quantity",
    "product_category",
    "transaction_date",
    "payment_method",
]

REQUIRED_ALIASES = {
    "txn_amount": "transaction_amount",
    "amount": "transaction_amount",
    "qty": "quantity",
    "cust_id": "customer_id",
    "txn_id": "transaction_id",
    "txn_date": "transaction_date",
    "category": "product_category",
}

NIGHT_SHIFT_LOG_FILE = RUNS_DIR / "night-shift.log"
NIGHT_SHIFT_JSONL_FILE = RUNS_DIR / "night-shift.jsonl"


def ensure_directories() -> None:
    """Create all runtime directories if they do not already exist."""
    for directory in (
        RAW_DIR,
        BASELINE_DIR,
        PROCESSED_DIR,
        REPAIRED_DIR,
        QUARANTINED_DIR,
        REPORTS_DIR,
        RUNS_DIR,
        STATE_DIR,
        LOGS_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text to disk using temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp_path, path)


def atomic_write_json(path: Path, payload: dict[str, Any] | list[Any]) -> None:
    """Atomically serialize JSON to disk."""
    atomic_write_text(path, json.dumps(payload, indent=2, default=str))


def read_json(path: Path, default: Any = None) -> Any:
    """Read a JSON file if it exists, otherwise return default."""
    if not path.exists():
        return default
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def append_run_log(
    role: str,
    message: str,
    *,
    level: str = "INFO",
    cycle_id: str | None = None,
    stage: str | None = None,
    extra: dict[str, Any] | None = None,
    log_path: Path | None = None,
    jsonl_path: Path | None = None,
) -> dict[str, Any]:
    """Append a timestamped line to both human-readable and JSONL run logs."""
    ensure_directories()
    timestamp = utc_now_iso()
    target_log = log_path or NIGHT_SHIFT_LOG_FILE
    target_jsonl = jsonl_path or NIGHT_SHIFT_JSONL_FILE

    prefix = f"{timestamp} [{level}] [{role}]"
    if cycle_id:
        prefix = f"{prefix} [cycle={cycle_id}]"
    if stage:
        prefix = f"{prefix} [stage={stage}]"
    line = f"{prefix} {message}\n"

    with open(target_log, "a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()

    record: dict[str, Any] = {
        "timestamp": timestamp,
        "level": level,
        "role": role,
        "cycle_id": cycle_id,
        "stage": stage,
        "message": message,
    }
    if extra:
        record["extra"] = extra

    with open(target_jsonl, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, default=str) + "\n")
        handle.flush()

    return record


def resolve_raw_csv(raw_path: str | None = None) -> Path:
    """Resolve the active raw transaction CSV path."""
    if raw_path:
        return validate_data_path(raw_path)
    return RAW_DIR / "transactions.csv"


def validate_data_path(raw_path: str, allowed_root: Path | None = None) -> Path:
    """Validate a CLI-supplied CSV path stays inside the allowed data directory."""
    root = (allowed_root or DATA_DIR).resolve()
    candidate = Path(raw_path)
    resolved = candidate.resolve(strict=False) if candidate.is_absolute() else (PROJECT_ROOT / candidate).resolve(strict=False)
    if resolved.suffix.lower() != ".csv":
        raise ValueError(f"Only .csv paths are allowed: {raw_path}")
    if not resolved.is_relative_to(root):
        raise ValueError(f"Path must reside within {root}: {raw_path}")
    return resolved
