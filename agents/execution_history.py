"""Execution history persistence for DataPulse runs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.common import REPORTS_DIR, atomic_write_json, ensure_directories, read_json, utc_now_iso

DEFAULT_HISTORY_PATH = REPORTS_DIR / "execution_history.json"


def record_run(run_summary: dict[str, Any], history_path: Path | None = None) -> list[dict[str, Any]]:
    """Append a pipeline run entry to execution_history.json atomically."""
    ensure_directories()
    target = history_path or DEFAULT_HISTORY_PATH
    history = read_json(target, default=[])
    if not isinstance(history, list):
        history = []

    entry = {
        "recorded_at": utc_now_iso(),
        **run_summary,
    }
    history.append(entry)
    atomic_write_json(target, history)
    return history


def get_history_summary(history_path: Path | None = None) -> dict[str, Any]:
    """Return aggregate statistics over all recorded pipeline executions."""
    target = history_path or DEFAULT_HISTORY_PATH
    history = read_json(target, default=[])
    if not isinstance(history, list) or not history:
        return {"total_runs": 0, "success_runs": 0, "failed_runs": 0, "avg_duration_seconds": 0.0}

    success_runs = sum(1 for item in history if item.get("status") == "SUCCESS")
    failed_runs = sum(1 for item in history if item.get("status") != "SUCCESS")
    durations = [float(item.get("duration_seconds", 0.0)) for item in history]
    avg_duration = round(sum(durations) / len(durations), 3) if durations else 0.0

    return {
        "total_runs": len(history),
        "success_runs": success_runs,
        "failed_runs": failed_runs,
        "avg_duration_seconds": avg_duration,
    }


def main() -> None:
    """CLI entry point to inspect execution history summary."""
    summary = get_history_summary()
    print(f"[HISTORY] {summary}")


if __name__ == "__main__":
    main()
