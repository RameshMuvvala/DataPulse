"""Read-only SonarQube Cloud API bridge for Omega agent awareness."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests

from agents.common import REPORTS_DIR, atomic_write_json, utc_now_iso


def fetch_sonarqube_status(
    *,
    host_url: str | None = None,
    project_key: str | None = None,
    branch: str | None = None,
    token: str | None = None,
    timeout_seconds: int = 15,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Query SonarQube Cloud quality gate and open issue count without modifying the gate."""
    resolved_host = (host_url or os.getenv("SONAR_HOST_URL", "https://sonarcloud.io")).rstrip("/")
    resolved_key = project_key or os.getenv("SONAR_PROJECT_KEY", "")
    resolved_branch = branch or os.getenv("SONAR_BRANCH", "main")
    resolved_token = token or os.getenv("SONAR_TOKEN", "")

    if not resolved_key or resolved_key.startswith("REPLACE_WITH_") or resolved_key == "your-org_datapulse":
        result: dict[str, Any] = {
            "checked_at": utc_now_iso(),
            "status": "NOT_CONFIGURED",
            "project_key": resolved_key or None,
            "branch": resolved_branch,
            "open_issues": None,
            "message": "Set SONAR_PROJECT_KEY (and SONAR_TOKEN if private) in .env to poll SonarQube Cloud.",
        }
        atomic_write_json(output_path or (REPORTS_DIR / "sonarqube_status.json"), result)
        return result

    auth = (resolved_token, "") if resolved_token else None
    try:
        gate_resp = requests.get(
            f"{resolved_host}/api/qualitygates/project_status",
            params={"projectKey": resolved_key, "branch": resolved_branch},
            auth=auth,
            timeout=timeout_seconds,
        )
        gate_resp.raise_for_status()
        gate_data = gate_resp.json().get("projectStatus", {})
        gate_status = str(gate_data.get("status", "UNKNOWN"))

        issues_resp = requests.get(
            f"{resolved_host}/api/issues/search",
            params={"componentKeys": resolved_key, "branch": resolved_branch, "resolved": "false", "ps": 5},
            auth=auth,
            timeout=timeout_seconds,
        )
        issues_resp.raise_for_status()
        issues_data = issues_resp.json()
        open_issues = int(issues_data.get("total", 0))
        top_issues = [
            {
                "key": issue.get("key"),
                "severity": issue.get("severity"),
                "rule": issue.get("rule"),
                "component": issue.get("component"),
                "message": issue.get("message"),
            }
            for issue in issues_data.get("issues", [])
        ]

        result = {
            "checked_at": utc_now_iso(),
            "status": gate_status,
            "project_key": resolved_key,
            "branch": resolved_branch,
            "open_issues": open_issues,
            "top_issues": top_issues,
            "message": f"Quality gate status: {gate_status}; open issues: {open_issues}.",
        }
    except requests.RequestException as exc:
        result = {
            "checked_at": utc_now_iso(),
            "status": "ERROR",
            "project_key": resolved_key,
            "branch": resolved_branch,
            "open_issues": None,
            "message": f"Failed to poll SonarQube Cloud API: {exc}",
        }

    atomic_write_json(output_path or (REPORTS_DIR / "sonarqube_status.json"), result)
    return result


def main() -> None:
    """CLI entry point for polling SonarQube Cloud status."""
    status = fetch_sonarqube_status()
    print(f"[SONARQUBE] status={status['status']} message={status['message']}")


if __name__ == "__main__":
    main()
