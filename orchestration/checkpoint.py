"""Atomic disk checkpoint store supporting pull-the-plug crash recovery."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.common import STATE_DIR, atomic_write_json, ensure_directories, read_json, utc_now_iso

DEFAULT_CHECKPOINT_PATH = STATE_DIR / "pipeline_checkpoint.json"


def load_checkpoint(path: Path | None = None) -> dict[str, Any] | None:
    """Load an existing checkpoint file, or return None if absent."""
    target = path or DEFAULT_CHECKPOINT_PATH
    data = read_json(target, default=None)
    return data if isinstance(data, dict) else None


def init_checkpoint(
    cycle_id: str,
    stage_names: list[str],
    *,
    source_file: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Create and persist a fresh checkpoint for a pipeline cycle."""
    ensure_directories()
    state: dict[str, Any] = {
        "cycle_id": cycle_id,
        "status": "IN_PROGRESS",
        "started_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
        "source_file": source_file,
        "planned_stages": list(stage_names),
        "completed_stages": [],
        "stage_results": {},
        "stage_attempts": {},
        "last_error": None,
        "resumed_count": 0,
    }
    atomic_write_json(path or DEFAULT_CHECKPOINT_PATH, state)
    return state


def save_checkpoint(state: dict[str, Any], path: Path | None = None) -> None:
    """Persist updated checkpoint state atomically."""
    ensure_directories()
    state["updated_at"] = utc_now_iso()
    atomic_write_json(path or DEFAULT_CHECKPOINT_PATH, state)


def mark_stage_completed(
    state: dict[str, Any],
    stage_name: str,
    result_meta: dict[str, Any],
    *,
    path: Path | None = None,
) -> None:
    """Record a stage as durably completed on disk."""
    if stage_name not in state["completed_stages"]:
        state["completed_stages"].append(stage_name)
    state["stage_results"][stage_name] = {
        "completed_at": utc_now_iso(),
        **result_meta,
    }
    state["last_error"] = None
    save_checkpoint(state, path=path)


def mark_stage_attempt(
    state: dict[str, Any],
    stage_name: str,
    error: str | None = None,
    *,
    path: Path | None = None,
) -> int:
    """Increment the retry counter for a stage and persist state."""
    attempts = int(state["stage_attempts"].get(stage_name, 0)) + 1
    state["stage_attempts"][stage_name] = attempts
    if error is not None:
        state["last_error"] = f"{stage_name}: {error}"
    save_checkpoint(state, path=path)
    return attempts


def mark_cycle_status(
    state: dict[str, Any],
    status: str,
    *,
    error: str | None = None,
    path: Path | None = None,
) -> None:
    """Update top-level cycle status (IN_PROGRESS, COMPLETED, FAILED)."""
    state["status"] = status
    if status in ("COMPLETED", "FAILED"):
        state["finished_at"] = utc_now_iso()
    if error is not None:
        state["last_error"] = error
    save_checkpoint(state, path=path)
