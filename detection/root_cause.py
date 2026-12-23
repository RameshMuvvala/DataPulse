"""Stage 4: Root-cause investigation linking quality issues, outliers, and drift."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.common import REPORTS_DIR, atomic_write_json, ensure_directories, read_json, utc_now_iso


def _build_findings(quality: dict[str, Any], anomaly: dict[str, Any]) -> list[dict[str, Any]]:
    """Build operator-friendly root-cause hypotheses from quality and anomaly reports."""
    findings: list[dict[str, Any]] = []

    if quality.get("schema_drift_detected"):
        renames = quality.get("schema_renames", {})
        findings.append(
            {
                "id": "RC-SCHEMA-01",
                "severity": "HIGH",
                "category": "schema_drift",
                "summary": f"Schema mismatch normalized via alias rules: {renames or quality.get('missing_schema_columns')}",
                "likely_cause": "Upstream producer renamed or omitted expected transaction fields.",
                "recommended_action": "Verify upstream contract; keep alias mapping active and monitor missing columns.",
            }
        )

    missing_cust = int(quality.get("missing_customer_ids", 0))
    if missing_cust > 0:
        findings.append(
            {
                "id": "RC-NULL-01",
                "severity": "MEDIUM",
                "category": "missing_customer_id",
                "summary": f"{missing_cust} records missing customer_id.",
                "likely_cause": "Guest checkout path or partial payload ingestion dropped customer identifiers.",
                "recommended_action": "Quarantine records lacking customer_id rather than inventing fake IDs.",
            }
        )

    dupes = int(quality.get("duplicate_transaction_ids", 0))
    if dupes > 0:
        findings.append(
            {
                "id": "RC-DUP-01",
                "severity": "HIGH",
                "category": "duplicate_transaction_id",
                "summary": f"{dupes} duplicate transaction_id rows detected.",
                "likely_cause": "At-least-once webhook retry or overlapping batch export window.",
                "recommended_action": "Keep first occurrence and quarantine duplicate rows with audit trail.",
            }
        )

    invalid_total = (
        int(quality.get("invalid_amounts", 0))
        + int(quality.get("invalid_quantities", 0))
        + int(quality.get("invalid_dates", 0))
    )
    if invalid_total > 0:
        findings.append(
            {
                "id": "RC-VAL-01",
                "severity": "HIGH",
                "category": "invalid_field_values",
                "summary": (
                    f"Invalid values found: amounts={quality.get('invalid_amounts', 0)}, "
                    f"quantities={quality.get('invalid_quantities', 0)}, "
                    f"dates={quality.get('invalid_dates', 0)}."
                ),
                "likely_cause": "Malformed client input, refund sign errors, or unparseable timestamp formats.",
                "recommended_action": "Quarantine invalid rows for review; never overwrite financial amounts blindly.",
            }
        )

    z_out = int(anomaly.get("z_score_outliers", 0))
    iqr_out = int(anomaly.get("iqr_outliers", 0))
    if z_out > 0 or iqr_out > 0:
        findings.append(
            {
                "id": "RC-OUTLIER-01",
                "severity": "MEDIUM",
                "category": "statistical_outliers",
                "summary": f"{z_out} Z-score outliers and {iqr_out} IQR outliers flagged for review.",
                "likely_cause": "Bulk enterprise purchases, promotional spikes, or pricing-unit errors.",
                "recommended_action": "Retain valid outliers in repaired output tagged `needs_outlier_review=True`.",
            }
        )

    psi = anomaly.get("psi", {})
    for field in ("transaction_amount", "product_category"):
        status = psi.get(f"{field}_status", "STABLE")
        if status != "STABLE":
            findings.append(
                {
                    "id": f"RC-DRIFT-{field.upper()}",
                    "severity": "HIGH" if status == "SIGNIFICANT_DRIFT" else "MEDIUM",
                    "category": "distribution_drift",
                    "summary": f"PSI drift on {field}: {psi.get(field, 0.0)} ({status}).",
                    "likely_cause": "Seasonal shift, category mix change, or upstream ETL transformation change.",
                    "recommended_action": "Review batch against baseline and re-confirm alert thresholds.",
                }
            )

    return findings


def run_root_cause_analysis(
    quality_report_path: Path | None = None,
    anomaly_report_path: Path | None = None,
    output_report_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a structured root-cause investigation report."""
    ensure_directories()
    quality = read_json(quality_report_path or (REPORTS_DIR / "quality_report.json"), default={})
    anomaly = read_json(anomaly_report_path or (REPORTS_DIR / "anomaly_report.json"), default={})

    findings = _build_findings(quality, anomaly)
    high_count = sum(1 for item in findings if item["severity"] == "HIGH")

    report = {
        "stage": "root_cause_analysis",
        "generated_at": utc_now_iso(),
        "total_findings": len(findings),
        "high_severity_count": high_count,
        "findings": findings,
    }
    target = output_report_path or (REPORTS_DIR / "root_cause_report.json")
    atomic_write_json(target, report)
    return report


def main() -> None:
    """CLI entry point for Stage 4 Root-Cause Analysis."""
    result = run_root_cause_analysis()
    print(f"[ROOT_CAUSE] findings={result['total_findings']} high={result['high_severity_count']}")


if __name__ == "__main__":
    main()
