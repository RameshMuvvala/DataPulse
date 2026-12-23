"""Crash-safety and pull-the-plug checkpoint recovery tests."""

from __future__ import annotations

from pathlib import Path

from data.sample_generator import generate_baseline, generate_dirty_batch
from orchestration.checkpoint import init_checkpoint, load_checkpoint, mark_stage_completed
from orchestration.run_pipeline import STAGE_ORDER, run_pipeline_cycle


def test_pipeline_resumes_from_mid_cycle_checkpoint_without_redoing_work(tmp_path: Path) -> None:
    generate_baseline()
    raw_csv = generate_dirty_batch(
        output_path=tmp_path / "resume_batch.csv",
        n_rows=300,
        seed=77,
        duplicate_count=10,
        invalid_row_count=9,
    )
    cp_path = tmp_path / "checkpoint.json"
    log_path = tmp_path / "night-shift.log"
    jsonl_path = tmp_path / "night-shift.jsonl"
    history_path = tmp_path / "execution_history.json"

    # First run ETL and Quality stage to produce real intermediate artifacts on disk.
    first_result = run_pipeline_cycle(
        cycle_id="crash-test-001",
        source_csv=raw_csv,
        resume=False,
        checkpoint_path=cp_path,
        update_morning_report=False,
        log_path=log_path,
        jsonl_path=jsonl_path,
        history_path=history_path,
    )
    assert first_result["status"] == "SUCCESS"

    # Simulate an abrupt mid-cycle crash after stage 3 completed.
    simulated = init_checkpoint("crash-test-002", STAGE_ORDER, source_file=str(raw_csv), path=cp_path)
    for stage in STAGE_ORDER[:3]:
        mark_stage_completed(simulated, stage, {"simulated_prior_completion": True}, path=cp_path)

    loaded = load_checkpoint(cp_path)
    assert loaded is not None
    assert loaded["status"] == "IN_PROGRESS"
    assert loaded["completed_stages"] == STAGE_ORDER[:3]

    # Restarting with resume=True must skip stages 1..3 and finish stages 4..7.
    resumed = run_pipeline_cycle(
        cycle_id="ignored-because-resumed",
        source_csv=raw_csv,
        resume=True,
        checkpoint_path=cp_path,
        update_morning_report=False,
        log_path=log_path,
        jsonl_path=jsonl_path,
        history_path=history_path,
    )
    assert resumed["cycle_id"] == "crash-test-002"
    assert resumed["resumed_from_checkpoint"] is True
    assert resumed["skipped_stages"] == STAGE_ORDER[:3]
    assert resumed["completed_stages"] == STAGE_ORDER
    assert resumed["status"] == "SUCCESS"

    log_text = log_path.read_text(encoding="utf-8")
    assert "resuming cycle from checkpoint at step 4 of 7" in log_text
    assert "skipping already-completed stage 1/7" in log_text
