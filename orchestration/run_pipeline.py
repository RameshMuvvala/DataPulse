"""Crash-safe 7-stage master orchestrator with disk checkpoints and pull-the-plug resume."""

from __future__ import annotations

import argparse
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agents.common import (
    REPORTS_DIR,
    STATE_DIR,
    append_run_log,
    atomic_write_json,
    ensure_directories,
    utc_now_iso,
)
from agents.data_quality_agent import run_data_quality_agent
from agents.execution_history import record_run
from agents.morning_report import generate_morning_report
from agents.repair_agent import run_repair_agent
from agents.validation_agent import run_validation_agent
from detection.anomaly_detection import run_anomaly_detection
from detection.quality_checks import run_quality_checks
from detection.root_cause import run_root_cause_analysis
from orchestration.checkpoint import (
    init_checkpoint,
    load_checkpoint,
    mark_cycle_status,
    mark_stage_attempt,
    mark_stage_completed,
    save_checkpoint,
)
from orchestration.sonarqube_bridge import fetch_sonarqube_status
from pipeline.etl_pipeline import run_etl

STAGE_ORDER = [
    "etl_pipeline",
    "quality_checks",
    "anomaly_detection",
    "root_cause_analysis",
    "data_quality_agent",
    "repair_agent",
    "validation_agent",
]


def _build_stage_registry(source_csv: Path | None) -> dict[str, tuple[str, Callable[[], dict[str, Any]]]]:
    """Map each stage name to its agent role and callable implementation."""
    return {
        "etl_pipeline": ("ETLAgent", lambda: run_etl(raw_csv=source_csv)),
        "quality_checks": ("QualityEngine", run_quality_checks),
        "anomaly_detection": ("AnomalyAgent", run_anomaly_detection),
        "root_cause_analysis": ("InvestigationAgent", run_root_cause_analysis),
        "data_quality_agent": ("DataQualityAgent", run_data_quality_agent),
        "repair_agent": ("DataRepairAgent", run_repair_agent),
        "validation_agent": ("DataValidationAgent", run_validation_agent),
    }


def _summarize_stage_output(stage_name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Extract compact auditable metrics for checkpointing and logs."""
    if stage_name == "etl_pipeline":
        return {"record_count": result.get("record_count"), "schema_drift": result.get("schema", {}).get("has_schema_drift")}
    if stage_name == "quality_checks":
        return {"quality_score": result.get("quality_score"), "missing_customer_ids": result.get("missing_customer_ids"), "duplicates": result.get("duplicate_transaction_ids")}
    if stage_name == "anomaly_detection":
        return {"z_score_outliers": result.get("z_score_outliers"), "iqr_outliers": result.get("iqr_outliers"), "psi_amount": result.get("psi", {}).get("transaction_amount")}
    if stage_name == "root_cause_analysis":
        return {"total_findings": result.get("total_findings"), "high_severity_count": result.get("high_severity_count")}
    if stage_name == "data_quality_agent":
        return {"risk_level": result.get("risk_level"), "actions": len(result.get("recommended_actions", []))}
    if stage_name == "repair_agent":
        return {"repaired": result.get("repaired_records"), "quarantined": result.get("quarantined_records"), "conserved": result.get("record_conservation_match")}
    if stage_name == "validation_agent":
        return {"status": result.get("status"), "passed": result.get("checks_passed"), "failed": result.get("checks_failed")}
    return {}


def _execute_stage_with_retry(
    stage_name: str,
    role: str,
    func: Callable[[], dict[str, Any]],
    state: dict[str, Any],
    *,
    cycle_id: str,
    checkpoint_path: Path,
    max_retries: int,
    log_path: Path | None,
    jsonl_path: Path | None,
) -> dict[str, Any]:
    """Execute one stage with bounded retries and strict post-validation checks."""
    last_exc: Exception | None = None
    for _ in range(max_retries):
        attempt = mark_stage_attempt(state, stage_name, path=checkpoint_path)
        stage_start = time.monotonic()
        append_run_log(
            role,
            f"starting stage (attempt {attempt}/{max_retries})",
            cycle_id=cycle_id,
            stage=stage_name,
            log_path=log_path,
            jsonl_path=jsonl_path,
        )
        try:
            result = func()
            elapsed = round(time.monotonic() - stage_start, 3)
            if stage_name == "validation_agent" and result.get("status") != "PASSED":
                raise RuntimeError(f"Validation gate FAILED: {result.get('checks_failed')} check(s) failed")

            meta = _summarize_stage_output(stage_name, result)
            meta["duration_seconds"] = elapsed
            mark_stage_completed(state, stage_name, meta, path=checkpoint_path)
            append_run_log(
                role,
                f"completed stage in {elapsed}s metrics={meta}",
                cycle_id=cycle_id,
                stage=stage_name,
                extra=meta,
                log_path=log_path,
                jsonl_path=jsonl_path,
            )
            return result
        except Exception as exc:  # noqa: BLE001 — logged and re-raised after retry limit
            last_exc = exc
            mark_stage_attempt(state, stage_name, error=str(exc), path=checkpoint_path)
            append_run_log(
                role,
                f"stage failed on attempt {attempt}/{max_retries}: {exc}",
                level="ERROR",
                cycle_id=cycle_id,
                stage=stage_name,
                log_path=log_path,
                jsonl_path=jsonl_path,
            )
    raise RuntimeError(f"Stage '{stage_name}' exhausted {max_retries} attempt(s): {last_exc}")


def run_pipeline_cycle(
    *,
    cycle_id: str | None = None,
    source_csv: Path | None = None,
    resume: bool = True,
    checkpoint_path: Path | None = None,
    max_retries: int | None = None,
    step_delay_seconds: float = 0.0,
    poll_sonar: bool = False,
    update_morning_report: bool = True,
    log_path: Path | None = None,
    jsonl_path: Path | None = None,
    history_path: Path | None = None,
) -> dict[str, Any]:
    """Run all 7 DataPulse stages with durable checkpointing and resume support."""
    ensure_directories()
    cp_path = checkpoint_path or (STATE_DIR / "pipeline_checkpoint.json")
    retries = max_retries or int(os.getenv("DATAPULSE_MAX_RETRIES", "3"))

    existing = load_checkpoint(cp_path) if resume else None
    resumed = False
    if existing and existing.get("status") == "IN_PROGRESS":
        state = existing
        active_cycle = str(state["cycle_id"])
        state["resumed_count"] = int(state.get("resumed_count", 0)) + 1
        save_checkpoint(state, path=cp_path)
        resumed = True
        completed_so_far = len(state.get("completed_stages", []))
        append_run_log(
            "Coordinator",
            f"resuming cycle from checkpoint at step {completed_so_far + 1} of {len(STAGE_ORDER)} "
            f"(skipping {state.get('completed_stages', [])})",
            level="WARN",
            cycle_id=active_cycle,
            log_path=log_path,
            jsonl_path=jsonl_path,
        )
    else:
        active_cycle = cycle_id or f"cycle-{int(time.time())}"
        state = init_checkpoint(
            active_cycle,
            STAGE_ORDER,
            source_file=str(source_csv) if source_csv else None,
            path=cp_path,
        )
        append_run_log(
            "Coordinator",
            f"started fresh cycle with {len(STAGE_ORDER)} stages",
            cycle_id=active_cycle,
            log_path=log_path,
            jsonl_path=jsonl_path,
        )

    effective_source = Path(state["source_file"]) if state.get("source_file") else source_csv
    registry = _build_stage_registry(effective_source)
    cycle_start = time.monotonic()
    skipped_stages: list[str] = []

    try:
        for index, stage_name in enumerate(STAGE_ORDER, start=1):
            if stage_name in state.get("completed_stages", []):
                skipped_stages.append(stage_name)
                append_run_log(
                    "Coordinator",
                    f"skipping already-completed stage {index}/{len(STAGE_ORDER)}",
                    cycle_id=active_cycle,
                    stage=stage_name,
                    log_path=log_path,
                    jsonl_path=jsonl_path,
                )
                continue

            role, func = registry[stage_name]
            _execute_stage_with_retry(
                stage_name,
                role,
                func,
                state,
                cycle_id=active_cycle,
                checkpoint_path=cp_path,
                max_retries=retries,
                log_path=log_path,
                jsonl_path=jsonl_path,
            )

            if step_delay_seconds > 0 and index < len(STAGE_ORDER):
                append_run_log(
                    "Coordinator",
                    f"checkpoint saved after step {index}/{len(STAGE_ORDER)}; pausing {step_delay_seconds}s",
                    cycle_id=active_cycle,
                    stage=stage_name,
                    log_path=log_path,
                    jsonl_path=jsonl_path,
                )
                time.sleep(step_delay_seconds)

        mark_cycle_status(state, "COMPLETED", path=cp_path)
        total_duration = round(time.monotonic() - cycle_start, 3)

        sonar_info = fetch_sonarqube_status() if poll_sonar else None
        execution_report = {
            "cycle_id": active_cycle,
            "generated_at": utc_now_iso(),
            "status": "SUCCESS",
            "resumed_from_checkpoint": resumed,
            "skipped_stages": skipped_stages,
            "completed_stages": list(state["completed_stages"]),
            "total_stages": len(STAGE_ORDER),
            "duration_seconds": total_duration,
            "stage_results": state["stage_results"],
        }
        atomic_write_json(REPORTS_DIR / "pipeline_execution.json", execution_report)
        record_run(
            {
                "cycle_id": active_cycle,
                "status": "SUCCESS",
                "resumed_from_checkpoint": resumed,
                "skipped_stages": skipped_stages,
                "duration_seconds": total_duration,
                "completed_stages": len(state["completed_stages"]),
            },
            history_path=history_path,
        )
        if update_morning_report:
            generate_morning_report(sonar_status=sonar_info)

        append_run_log(
            "Coordinator",
            f"cycle completed SUCCESS in {total_duration}s (resumed={resumed}, skipped={len(skipped_stages)})",
            cycle_id=active_cycle,
            log_path=log_path,
            jsonl_path=jsonl_path,
        )
        return execution_report

    except Exception as exc:  # noqa: BLE001 — persisted cleanly to checkpoint and history
        mark_cycle_status(state, "FAILED", error=str(exc), path=cp_path)
        total_duration = round(time.monotonic() - cycle_start, 3)
        record_run(
            {
                "cycle_id": active_cycle,
                "status": "FAILED",
                "resumed_from_checkpoint": resumed,
                "error": str(exc),
                "duration_seconds": total_duration,
                "completed_stages": len(state.get("completed_stages", [])),
            },
            history_path=history_path,
        )
        if update_morning_report:
            generate_morning_report()
        append_run_log(
            "Coordinator",
            f"cycle FAILED: {exc}",
            level="ERROR",
            cycle_id=active_cycle,
            log_path=log_path,
            jsonl_path=jsonl_path,
        )
        raise


def main() -> None:
    """CLI entry point for running a single DataPulse cycle."""
    parser = argparse.ArgumentParser(description="Run DataPulse 7-stage crash-safe pipeline.")
    parser.add_argument("--cycle-id", type=str, default=None, help="Explicit cycle identifier.")
    parser.add_argument("--input", type=str, default=None, help="Path to raw transaction CSV.")
    parser.add_argument("--no-resume", action="store_true", help="Start fresh instead of resuming IN_PROGRESS checkpoint.")
    parser.add_argument("--step-delay", type=float, default=0.0, help="Seconds to pause between stages (useful for pull-the-plug test).")
    parser.add_argument("--poll-sonar", action="store_true", help="Poll SonarQube Cloud API after validation.")
    args = parser.parse_args()

    result = run_pipeline_cycle(
        cycle_id=args.cycle_id,
        source_csv=Path(args.input) if args.input else None,
        resume=not args.no_resume,
        step_delay_seconds=args.step_delay,
        poll_sonar=args.poll_sonar,
    )
    print(
        f"[PIPELINE] cycle={result['cycle_id']} status={result['status']} "
        f"resumed={result['resumed_from_checkpoint']} duration={result['duration_seconds']}s"
    )


if __name__ == "__main__":
    main()
