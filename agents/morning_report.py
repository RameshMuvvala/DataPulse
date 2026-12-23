"""Honest Morning Report generator summarizing overnight DataPulse agent activity."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.common import REPORTS_DIR, atomic_write_json, atomic_write_text, ensure_directories, read_json, utc_now_iso


def generate_morning_report(
    *,
    reports_dir: Path | None = None,
    sonar_status: dict[str, Any] | None = None,
    shift_stats: dict[str, Any] | None = None,
    output_md: Path | None = None,
    output_json: Path | None = None,
) -> dict[str, Any]:
    """Create a transparent morning handover report including wins, issues, and open items."""
    ensure_directories()
    rdir = reports_dir or REPORTS_DIR

    quality = read_json(rdir / "quality_report.json", default={})
    anomaly = read_json(rdir / "anomaly_report.json", default={})
    root_cause = read_json(rdir / "root_cause_report.json", default={})
    repair = read_json(rdir / "repair_audit.json", default={})
    validation = read_json(rdir / "validation_report.json", default={})
    history = read_json(rdir / "execution_history.json", default=[])

    if not isinstance(history, list):
        history = []

    failed_runs = [item for item in history if item.get("status") != "SUCCESS"]
    resumed_runs = [item for item in history if item.get("resumed_from_checkpoint")]
    sonar_info = sonar_status or read_json(rdir / "sonarqube_status.json", default={"status": "NOT_CONFIGURED"})
    psi = anomaly.get("psi", {})

    needs_attention: list[str] = []
    if validation.get("status") != "PASSED":
        needs_attention.append(f"Validation gate status is {validation.get('status', 'UNKNOWN')}.")
    if int(repair.get("quarantined_records", 0)) > 0:
        needs_attention.append(
            f"{repair['quarantined_records']} records were quarantined and require human review "
            f"(reasons: {repair.get('quarantine_reason_counts', {})})."
        )
    if psi.get("transaction_amount_status") not in (None, "STABLE"):
        needs_attention.append(
            f"Transaction amount PSI drift detected: {psi.get('transaction_amount')} ({psi.get('transaction_amount_status')})."
        )
    if failed_runs:
        needs_attention.append(f"{len(failed_runs)} historical cycle(s) recorded non-SUCCESS status.")
    if sonar_info.get("status") not in ("OK", "PASSED"):
        needs_attention.append(
            f"SonarQube Cloud status is {sonar_info.get('status', 'NOT_CONFIGURED')} — confirm quality gate on `main`."
        )

    payload = {
        "generated_at": utc_now_iso(),
        "shift_stats": shift_stats or {
            "total_recorded_runs": len(history),
            "failed_runs": len(failed_runs),
            "resumed_runs": len(resumed_runs),
        },
        "latest_cycle": {
            "total_records": quality.get("total_records", 0),
            "quality_score": quality.get("quality_score", 0.0),
            "repaired_records": repair.get("repaired_records", 0),
            "quarantined_records": repair.get("quarantined_records", 0),
            "record_conservation_match": repair.get("record_conservation_match", False),
            "z_score_outliers": anomaly.get("z_score_outliers", 0),
            "iqr_outliers": anomaly.get("iqr_outliers", 0),
            "psi_amount": psi.get("transaction_amount", 0.0),
            "psi_amount_status": psi.get("transaction_amount_status", "UNKNOWN"),
            "validation_status": validation.get("status", "UNKNOWN"),
            "validation_passed": validation.get("checks_passed", 0),
            "validation_failed": validation.get("checks_failed", 0),
            "high_severity_findings": root_cause.get("high_severity_count", 0),
        },
        "sonarqube": sonar_info,
        "needs_attention": needs_attention,
    }

    lines = [
        "# DataPulse — Night Shift Morning Report",
        "",
        f"Generated: `{payload['generated_at']}`",
        "",
        "## Shift Summary",
        f"- Total recorded runs: **{payload['shift_stats'].get('total_recorded_runs', len(history))}**",
        f"- Failed runs (honest count): **{len(failed_runs)}**",
        f"- Runs resumed from disk checkpoint: **{len(resumed_runs)}**",
    ]
    if shift_stats:
        lines.append(f"- Elapsed shift duration: **{shift_stats.get('elapsed_hours', 0.0)} hours**")
        lines.append(f"- Cycles completed this shift: **{shift_stats.get('cycles_completed', 0)}**")

    lines.extend(
        [
            "",
            "## Latest Cycle Outcomes",
            f"- Records processed: **{payload['latest_cycle']['total_records']}**",
            f"- Quality score: **{payload['latest_cycle']['quality_score']}/100**",
            f"- Safely repaired / clean: **{payload['latest_cycle']['repaired_records']}**",
            f"- Quarantined for human review: **{payload['latest_cycle']['quarantined_records']}**",
            f"- Record conservation verified: **{payload['latest_cycle']['record_conservation_match']}**",
            f"- Outliers tracked: **{payload['latest_cycle']['z_score_outliers']} Z-score / {payload['latest_cycle']['iqr_outliers']} IQR**",
            f"- PSI drift (`transaction_amount`): **{payload['latest_cycle']['psi_amount']} ({payload['latest_cycle']['psi_amount_status']})**",
            f"- Validation gate: **{payload['latest_cycle']['validation_status']}** ({payload['latest_cycle']['validation_passed']} passed, {payload['latest_cycle']['validation_failed']} failed)",
            "",
            "## SonarQube Cloud Status",
            f"- Status: **{sonar_info.get('status', 'NOT_CONFIGURED')}**",
            f"- Detail: {sonar_info.get('message', 'Set SONAR_TOKEN and SONAR_PROJECT_KEY in .env to enable live polling.')}",
            "",
            "## What Went Wrong / Needs Your Attention",
        ]
    )
    if needs_attention:
        for item in needs_attention:
            lines.append(f"- {item}")
    else:
        lines.append("- No open blockers detected in the latest cycle.")

    lines.extend(
        [
            "",
            "## Evidence Files",
            "- Run log: `runs/night-shift.log` and `runs/night-shift.jsonl`",
            "- Validation report: `reports/validation_report.json`",
            "- Repair audit: `reports/repair_audit.json`",
            "- Root-cause report: `reports/root_cause_report.json`",
            "",
        ]
    )

    md_target = output_md or (rdir / "morning_report.md")
    json_target = output_json or (rdir / "morning_report.json")
    atomic_write_text(md_target, "\n".join(lines))
    atomic_write_json(json_target, payload)
    return payload


def main() -> None:
    """CLI entry point to regenerate the morning report."""
    report = generate_morning_report()
    print(f"[MORNING_REPORT] attention_items={len(report['needs_attention'])}")


if __name__ == "__main__":
    main()
