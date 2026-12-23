"""Stage 5: Data Quality Agent that triages issues and emits a safe action plan."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from agents.common import REPORTS_DIR, atomic_write_json, ensure_directories, read_json, utc_now_iso


def _prioritize_actions(
    quality: dict[str, Any],
    anomaly: dict[str, Any],
    root_cause: dict[str, Any],
) -> list[dict[str, str]]:
    """Build deterministic repair and quarantine instructions from upstream evidence."""
    actions: list[dict[str, str]] = []

    if quality.get("schema_drift_detected"):
        actions.append(
            {
                "action": "ACCEPT_SCHEMA_ALIASES",
                "target": "schema",
                "priority": "P1",
                "reason": f"Normalized column aliases: {quality.get('schema_renames', {})}",
            }
        )
    if int(quality.get("duplicate_transaction_ids", 0)) > 0:
        actions.append(
            {
                "action": "QUARANTINE_DUPLICATES",
                "target": "transaction_id",
                "priority": "P1",
                "reason": f"{quality['duplicate_transaction_ids']} duplicate IDs detected.",
            }
        )
    if int(quality.get("missing_customer_ids", 0)) > 0:
        actions.append(
            {
                "action": "QUARANTINE_MISSING_CUSTOMER_ID",
                "target": "customer_id",
                "priority": "P2",
                "reason": f"{quality['missing_customer_ids']} records missing customer_id.",
            }
        )
    if (
        int(quality.get("invalid_amounts", 0))
        + int(quality.get("invalid_quantities", 0))
        + int(quality.get("invalid_dates", 0))
    ) > 0:
        actions.append(
            {
                "action": "QUARANTINE_INVALID_VALUES",
                "target": "amount_quantity_date",
                "priority": "P1",
                "reason": "Records contain negative/zero amounts or quantities, or invalid dates.",
            }
        )
    if int(anomaly.get("combined_outlier_count", 0)) > 0:
        actions.append(
            {
                "action": "TAG_OUTLIERS_FOR_REVIEW",
                "target": "transaction_amount",
                "priority": "P2",
                "reason": f"{anomaly['combined_outlier_count']} outlier rows require review tagging.",
            }
        )
    if int(root_cause.get("high_severity_count", 0)) > 0:
        actions.append(
            {
                "action": "FLAG_OPERATOR_ATTENTION",
                "target": "morning_report",
                "priority": "P1",
                "reason": f"{root_cause['high_severity_count']} high-severity root-cause findings.",
            }
        )
    return actions


def _build_narrative(
    quality: dict[str, Any],
    anomaly: dict[str, Any],
    actions: list[dict[str, str]],
) -> str:
    """Create a concise human-readable triage summary."""
    return (
        f"Inspected {quality.get('total_records', 0)} records "
        f"(quality score {quality.get('quality_score', 0.0)}/100). "
        f"Detected {quality.get('missing_customer_ids', 0)} missing customer IDs, "
        f"{quality.get('duplicate_transaction_ids', 0)} duplicates, "
        f"{anomaly.get('z_score_outliers', 0)} Z-score outliers, and "
        f"{anomaly.get('iqr_outliers', 0)} IQR outliers. "
        f"Prepared {len(actions)} safe rule-governed action(s)."
    )


def run_data_quality_agent(
    quality_report_path: Path | None = None,
    anomaly_report_path: Path | None = None,
    root_cause_report_path: Path | None = None,
    output_report_path: Path | None = None,
) -> dict[str, Any]:
    """Run the Data Quality Agent triage stage."""
    ensure_directories()
    quality = read_json(quality_report_path or (REPORTS_DIR / "quality_report.json"), default={})
    anomaly = read_json(anomaly_report_path or (REPORTS_DIR / "anomaly_report.json"), default={})
    root_cause = read_json(root_cause_report_path or (REPORTS_DIR / "root_cause_report.json"), default={})

    provider = os.getenv("LLM_PROVIDER", "none").strip().lower() or "none"
    actions = _prioritize_actions(quality, anomaly, root_cause)
    summary = _build_narrative(quality, anomaly, actions)

    # Risk status helps downstream orchestration decide if operator escalation is required.
    high_issues = int(root_cause.get("high_severity_count", 0))
    risk_level = "HIGH" if high_issues > 0 else ("MEDIUM" if actions else "LOW")

    report = {
        "stage": "data_quality_agent",
        "agent": "DataQualityAgent",
        "generated_at": utc_now_iso(),
        "analysis_mode": "deterministic_rules" if provider == "none" else f"rules_with_{provider}_configured",
        "risk_level": risk_level,
        "summary": summary,
        "recommended_actions": actions,
        "total_records": int(quality.get("total_records", 0)),
        "quality_score": float(quality.get("quality_score", 0.0)),
    }
    target = output_report_path or (REPORTS_DIR / "ai_quality_analysis.json")
    atomic_write_json(target, report)
    return report


def main() -> None:
    """CLI entry point for Stage 5 Data Quality Agent."""
    result = run_data_quality_agent()
    print(f"[DQ_AGENT] risk={result['risk_level']} actions={len(result['recommended_actions'])}")


if __name__ == "__main__":
    main()
