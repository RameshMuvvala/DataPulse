"""Safe optional headless bridge to invoke Sonar's Tirion CLI (`tirion --prompt`)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from agents.common import PROJECT_ROOT, utc_now_iso


def request_tirion_review(
    prompt: str,
    *,
    working_dir: Path | None = None,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    """Invoke `tirion --prompt` safely when TIRION_ENABLED=true and CLI is installed."""
    enabled = os.getenv("TIRION_ENABLED", "false").strip().lower() == "true"
    tirion_bin = os.getenv("TIRION_BIN", "tirion").strip() or "tirion"

    if not enabled:
        return {
            "invoked": False,
            "timestamp": utc_now_iso(),
            "status": "SKIPPED_DISABLED",
            "message": "Set TIRION_ENABLED=true in .env to enable automated Tirion handoff.",
        }

    resolved = shutil.which(tirion_bin)
    if not resolved:
        return {
            "invoked": False,
            "timestamp": utc_now_iso(),
            "status": "SKIPPED_NOT_INSTALLED",
            "message": f"Tirion executable '{tirion_bin}' not found on PATH.",
        }

    try:
        completed = subprocess.run(
            [resolved, "--prompt", prompt],
            cwd=str(working_dir or PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_seconds,
            shell=False,
            check=False,
        )
        return {
            "invoked": True,
            "timestamp": utc_now_iso(),
            "status": "OK" if completed.returncode == 0 else "FAILED",
            "returncode": completed.returncode,
            "stdout_tail": completed.stdout[-1500:],
            "stderr_tail": completed.stderr[-1000:],
        }
    except subprocess.TimeoutExpired:
        return {
            "invoked": True,
            "timestamp": utc_now_iso(),
            "status": "TIMEOUT",
            "message": f"Tirion timed out after {timeout_seconds}s.",
        }
