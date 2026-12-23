# DataPulse — Night Shift Morning Report

Generated: `2026-12-22T23:37:52+00:00`

## Shift Summary
- Total recorded runs: **27**
- Failed runs (honest count): **0**
- Runs resumed from disk checkpoint: **1**

## Latest Cycle Outcomes
- Records processed: **10200**
- Quality score: **92.22/100**
- Safely repaired / clean: **9425**
- Quarantined for human review: **775**
- Record conservation verified: **True**
- Outliers tracked: **230 Z-score / 332 IQR**
- PSI drift (`transaction_amount`): **0.0391 (STABLE)**
- Validation gate: **PASSED** (8 passed, 0 failed)

## SonarQube Cloud Status
- Status: **NOT_CONFIGURED**
- Detail: Set SONAR_PROJECT_KEY (and SONAR_TOKEN if private) in .env to poll SonarQube Cloud.

## What Went Wrong / Needs Your Attention
- 775 records were quarantined and require human review (reasons: {'missing_transaction_id': 0, 'duplicate_transaction_id': 200, 'missing_customer_id': 513, 'invalid_amount': 27, 'invalid_quantity': 26, 'invalid_date': 28, 'missing_category': 0}).
- SonarQube Cloud status is NOT_CONFIGURED — confirm quality gate on `main`.

## Evidence Files
- Run log: `runs/night-shift.log` and `runs/night-shift.jsonl`
- Validation report: `reports/validation_report.json`
- Repair audit: `reports/repair_audit.json`
- Root-cause report: `reports/root_cause_report.json`
