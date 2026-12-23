"""Unattended Night Shift runner executing real DataPulse cycles for 6+ hours."""

from __future__ import annotations

import argparse
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents.common import (
    RAW_DIR,
    STATE_DIR,
    append_run_log,
    ensure_directories,
    utc_now_iso,
)
from agents.morning_report import generate_morning_report
from data.sample_generator import generate_baseline, generate_dirty_batch
from orchestration.checkpoint import load_checkpoint, save_checkpoint
from orchestration.run_pipeline import run_pipeline_cycle
from orchestration.sonarqube_bridge import fetch_sonarqube_status

SHIFT_CHECKPOINT_PATH = STATE_DIR / "shift_checkpoint.json"


def _load_or_init_shift_state(target_hours: float, interval_seconds: int, resume: bool) -> dict[str, Any]:
    existing = load_checkpoint(SHIFT_CHECKPOINT_PATH) if resume else None
    if existing and existing.get("status") == "IN_PROGRESS":
        existing["resumed_count"] = int(existing.get("resumed_count", 0)) + 1
        save_checkpoint(existing, path=SHIFT_CHECKPOINT_PATH)
        return existing

    state: dict[str, Any] = {
        "shift_id": f"shift-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        "status": "IN_PROGRESS",
        "started_at": utc_now_iso(),
        "started_epoch": time.time(),
        "target_hours": target_hours,
        "interval_seconds": interval_seconds,
        "cycles_completed": 0,
        "cycles_failed": 0,
        "next_cycle_number": 1,
        "resumed_count": 0,
    }
    save_checkpoint(state, path=SHIFT_CHECKPOINT_PATH)
    return state


def run_night_shift(
    *,
    duration_hours: float,
    interval_seconds: int,
    max_cycles: int | None = None,
    resume: bool = True,
    step_delay_seconds: float = 0.0,
) -> dict[str, Any]:
    """Run consecutive unattended DataPulse monitoring cycles with durable checkpoints."""
    ensure_directories()
    generate_baseline()

    shift = _load_or_init_shift_state(duration_hours, interval_seconds, resume=resume)
    shift_id = str(shift["shift_id"])
    append_run_log(
        "NightShift",
        f"shift active (target_hours={duration_hours}, interval={interval_seconds}s, "
        f"resumed_count={shift.get('resumed_count', 0)}, next_cycle={shift['next_cycle_number']})",
        cycle_id=shift_id,
    )

    deadline_epoch = float(shift["started_epoch"]) + duration_hours * 3600.0
    cycles_this_session = 0

    while True:
        now = time.time()
        if max_cycles is not None and cycles_this_session >= max_cycles:
            break
        if now >= deadline_epoch and shift["cycles_completed"] > 0:
            break

        cycle_num = int(shift["next_cycle_number"])
        cycle_id = f"{shift_id}-c{cycle_num:03d}"
        batch_csv = RAW_DIR / f"batch_{cycle_num:03d}.csv"

        # Generate a fresh batch once per cycle so restarts reuse the exact same batch file.
        if not batch_csv.exists():
            drift_shift = (cycle_num % 4) * 12.0
            generate_dirty_batch(
                output_path=batch_csv,
                n_rows=10000,
                seed=1000 + cycle_num,
                inject_schema_drift=(cycle_num % 2 == 1),
                missing_customer_rate=0.04 + (cycle_num % 3) * 0.01,
                duplicate_count=150 + (cycle_num % 5) * 25,
                drift_amount_shift=drift_shift,
            )
            append_run_log(
                "BatchIngest",
                f"prepared synthetic transaction batch {batch_csv.name} (drift_shift={drift_shift})",
                cycle_id=cycle_id,
            )

        try:
            run_pipeline_cycle(
                cycle_id=cycle_id,
                source_csv=batch_csv,
                resume=True,
                step_delay_seconds=step_delay_seconds,
                poll_sonar=False,
                update_morning_report=False,
            )
            shift["cycles_completed"] = int(shift["cycles_completed"]) + 1
        except Exception as exc:  # noqa: BLE001 — keep overnight shift running honestly after recording error
            shift["cycles_failed"] = int(shift["cycles_failed"]) + 1
            append_run_log(
                "NightShift",
                f"cycle {cycle_id} encountered failure and was recorded: {exc}",
                level="ERROR",
                cycle_id=cycle_id,
            )

        shift["next_cycle_number"] = cycle_num + 1
        cycles_this_session += 1
        elapsed_hours = round((time.time() - float(shift["started_epoch"])) / 3600.0, 3)

        sonar_info = fetch_sonarqube_status()
        generate_morning_report(
            sonar_status=sonar_info,
            shift_stats={
                "shift_id": shift_id,
                "total_recorded_runs": shift["cycles_completed"] + shift["cycles_failed"],
                "cycles_completed": shift["cycles_completed"],
                "cycles_failed": shift["cycles_failed"],
                "resumed_count": shift.get("resumed_count", 0),
                "elapsed_hours": elapsed_hours,
            },
        )
        save_checkpoint(shift, path=SHIFT_CHECKPOINT_PATH)

        if max_cycles is not None and cycles_this_session >= max_cycles:
            break
        remaining = deadline_epoch - time.time()
        if remaining <= 0:
            break

        sleep_for = min(interval_seconds, max(1, int(remaining)))
        append_run_log(
            "NightShift",
            f"sleeping {sleep_for}s until next monitoring cycle (elapsed={elapsed_hours}h/{duration_hours}h)",
            cycle_id=shift_id,
        )
        time.sleep(sleep_for)

    elapsed_hours = round((time.time() - float(shift["started_epoch"])) / 3600.0, 3)
    shift["status"] = "COMPLETED"
    shift["finished_at"] = utc_now_iso()
    shift["elapsed_hours"] = elapsed_hours
    save_checkpoint(shift, path=SHIFT_CHECKPOINT_PATH)

    append_run_log(
        "NightShift",
        f"shift COMPLETED elapsed={elapsed_hours}h completed={shift['cycles_completed']} failed={shift['cycles_failed']}",
        cycle_id=shift_id,
    )
    return shift


def main() -> None:
    """CLI entry point for the unattended Night Shift runner."""
    parser = argparse.ArgumentParser(description="Run DataPulse unattended overnight cycles.")
    parser.add_argument(
        "--hours",
        type=float,
        default=float(os.getenv("DATAPULSE_SHIFT_HOURS", "6.0")),
        help="Target consecutive duration in hours (default 6.0).",
    )
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=int(os.getenv("DATAPULSE_CYCLE_INTERVAL_SECONDS", "900")),
        help="Seconds between cycles (default 900 = 15 minutes).",
    )
    parser.add_argument("--max-cycles", type=int, default=None, help="Optional cap for testing.")
    parser.add_argument("--step-delay", type=float, default=0.0, help="Pause between stages in seconds.")
    parser.add_argument("--no-resume", action="store_true", help="Ignore existing IN_PROGRESS shift checkpoint.")
    args = parser.parse_args()

    result = run_night_shift(
        duration_hours=args.hours,
        interval_seconds=args.interval_seconds,
        max_cycles=args.max_cycles,
        resume=not args.no_resume,
        step_delay_seconds=args.step_delay,
    )
    print(f"[NIGHT_SHIFT] {result}")


if __name__ == "__main__":
    main()
