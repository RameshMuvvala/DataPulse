"""DataPulse Streamlit dashboard — reads generated reports, history, and Night Shift logs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = PROJECT_ROOT / "reports"
RUNS_DIR = PROJECT_ROOT / "runs"


def _load_json(filename: str) -> Any:
    path = REPORTS_DIR / filename
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _load_text(path: Path, max_lines: int = 120) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[-max_lines:])


def _render_overview() -> None:
    st.subheader("Overview")
    quality = _load_json("quality_report.json") or {}
    anomaly = _load_json("anomaly_report.json") or {}
    repair = _load_json("repair_audit.json") or {}
    validation = _load_json("validation_report.json") or {}
    execution = _load_json("pipeline_execution.json") or {}

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Records Processed", quality.get("total_records", 0))
    col2.metric("Repaired / Clean", repair.get("repaired_records", 0))
    col3.metric("Quarantined", repair.get("quarantined_records", 0))
    col4.metric("Validation Gate", validation.get("status", "NOT_RUN"))

    col5, col6, col7, col8 = st.columns(4)
    col5.metric("Quality Score", f"{quality.get('quality_score', 0.0)}/100")
    col6.metric("Z-Score Outliers", anomaly.get("z_score_outliers", 0))
    col7.metric("IQR Outliers", anomaly.get("iqr_outliers", 0))
    col8.metric("Last Duration (s)", execution.get("duration_seconds", 0.0))

    st.info(
        "Core hackathon proof lives in `runs/night-shift.log`, `state/`, "
        "`reports/morning_report.md`, and SonarQube Cloud — this dashboard provides observability."
    )


def _render_execution_history() -> None:
    st.subheader("Execution History")
    history = _load_json("execution_history.json") or []
    if not history:
        st.warning("No runs recorded yet. Run `python -m orchestration.run_pipeline`.")
        return
    frame = pd.DataFrame(history)
    success_count = int((frame["status"] == "SUCCESS").sum()) if "status" in frame else 0
    failed_count = len(frame) - success_count
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Runs", len(frame))
    c2.metric("Success", success_count)
    c3.metric("Failed", failed_count)
    st.dataframe(frame.sort_index(ascending=False), use_container_width=True)


def _render_morning_report() -> None:
    st.subheader("Morning Report")
    md_path = REPORTS_DIR / "morning_report.md"
    content = _load_text(md_path, max_lines=300)
    if content:
        st.markdown(content)
    else:
        st.warning("Morning report not generated yet.")


def _render_night_shift_log() -> None:
    st.subheader("Night Shift Run Log (`runs/night-shift.log`)")
    log_text = _load_text(RUNS_DIR / "night-shift.log", max_lines=150)
    if log_text:
        st.code(log_text, language="text")
    else:
        st.info("No log lines found in `runs/night-shift.log` yet.")


def _render_json_section(title: str, filename: str) -> None:
    st.subheader(title)
    payload = _load_json(filename)
    if payload is None:
        st.warning(f"Report `{filename}` not found yet.")
        return
    st.json(payload)


def main() -> None:
    """Render the DataPulse observability dashboard."""
    st.set_page_config(page_title="DataPulse — Night Shift Monitor", layout="wide")
    st.title("DataPulse — Intelligent Data Quality & Anomaly Monitoring")
    st.caption("WeMakeDevs Night Shift Hackathon • Autonomous Data-Quality Agent Crew")

    page = st.sidebar.radio(
        "View",
        [
            "Overview",
            "Morning Report",
            "Night Shift Log",
            "Execution History",
            "Data Quality",
            "Anomaly Detection",
            "Root Cause Analysis",
            "Data Repair",
            "Validation",
            "SonarQube Status",
        ],
    )

    if page == "Overview":
        _render_overview()
    elif page == "Morning Report":
        _render_morning_report()
    elif page == "Night Shift Log":
        _render_night_shift_log()
    elif page == "Execution History":
        _render_execution_history()
    elif page == "Data Quality":
        _render_json_section("Data Quality Report", "quality_report.json")
    elif page == "Anomaly Detection":
        _render_json_section("Anomaly & PSI Drift Report", "anomaly_report.json")
    elif page == "Root Cause Analysis":
        _render_json_section("Root Cause Report", "root_cause_report.json")
    elif page == "Data Repair":
        _render_json_section("Repair & Quarantine Audit", "repair_audit.json")
    elif page == "Validation":
        _render_json_section("Validation Gate Report (8 Checks)", "validation_report.json")
    elif page == "SonarQube Status":
        _render_json_section("SonarQube Cloud Status", "sonarqube_status.json")


if __name__ == "__main__":
    main()
