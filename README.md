# DataPulse — Autonomous Data Quality & Anomaly Monitoring Agent Crew

Built for the **[WeMakeDevs Night Shift Hackathon](https://www.wemakedevs.org/hackathons/nightshift)** (Dec 17–23, 2026).

DataPulse turns a repetitive overnight data-engineering chore into a coordinated, crash-safe agent workflow: ingest transaction batches, detect schema drift and quality issues, identify statistical anomalies and PSI drift, investigate root causes, apply safe rule-governed repairs, quarantine uncertain records with zero silent data loss, validate outputs with an 8-check gate, and leave an honest **Morning Report** waiting for you.

---

## Agent Roles

| Role | Module | Responsibility |
|---|---|---|
| **OmegaCrew / Coordinator** | `omega_crew/src/crew.ts` & `orchestration/run_pipeline.py` | Schedules cycles, tracks durable checkpoints (`state/`), handles retries/timeouts, skips completed stages on restart, and writes timestamped logs to `runs/` |
| **ETL Agent** | `pipeline/etl_pipeline.py` | Extracts raw transaction CSVs, detects schema drift (e.g. `txn_amount` → `transaction_amount`), normalizes types, and tags `_source_row_index` for audit conservation |
| **Quality Engine** | `detection/quality_checks.py` | Counts missing IDs, duplicates, invalid amounts/quantities/dates, missing categories, and computes quality score |
| **Anomaly Agent** | `detection/anomaly_detection.py` | Computes Z-score outliers, IQR outliers, and numeric/categorical PSI distribution drift against a baseline |
| **Investigation Agent** | `detection/root_cause.py` | Links quality + anomaly signals into prioritized root-cause hypotheses |
| **Data Quality Agent** | `agents/data_quality_agent.py` | Triages findings and produces a prioritized safe action plan |
| **Data Repair Agent** | `agents/repair_agent.py` | Applies reversible formatting repairs, retains valid outliers tagged `needs_outlier_review=True`, and quarantines unsafe rows with explicit reasons (100% record conservation) |
| **Data Validation Agent** | `agents/validation_agent.py` | Enforces 8 independent checks (schema, nulls, uniqueness, valid amounts/quantities/dates, record conservation, outlier review tracking) |
| **SonarGuard & Tirion Handoff** | `orchestration/sonarqube_bridge.py` & `orchestration/tirion_bridge.py` | Polls SonarQube Cloud quality gate/open issues on `main` (read-only) and can invoke `tirion --prompt` when remediation is needed |
| **Morning Report Agent** | `agents/morning_report.py` | Generates an honest `reports/morning_report.md` summarizing outcomes, drift, failures, retries, and items needing human review |

---

## Hackathon Toolchain Setup (Windows PowerShell)

### 1. Python Environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 2. Tirion (Sonar's Coding Agent)
```powershell
$installer = (iwr -UseBasicParsing -ErrorAction Stop 'https://raw.githubusercontent.com/tirioncode/tirion/main/install.ps1').Content; & ([scriptblock]::Create([string] $installer))
```
Close and reopen PowerShell, then inside this repo run `tirion` and configure `/config vortex` to link your SonarQube Cloud project.

### 3. Omega (Future AGI) — Node.js 22.18+
> **Never** install anything from the `@omega` scope. Use `@future-agi/omega*`.

```powershell
npm i -g @future-agi/omega
npm install
npm run build
omega setup
```

### 4. Secrets Configuration
Copy `.env.example` to `.env` locally and fill in values as needed. **Never commit `.env`.**

```powershell
Copy-Item .env.example .env
```

---

## Running DataPulse

### Run a Single 7-Stage Pipeline Cycle
```powershell
python -m orchestration.run_pipeline
```

### Run Unit & Crash-Recovery Tests
```powershell
pytest
```

### Pull-the-Plug Recovery Test
Start a paced run, kill it mid-cycle (`Ctrl+C` or close the terminal), then restart without `--no-resume`:
```powershell
python -m orchestration.run_pipeline --cycle-id demo-recovery --step-delay 3
# Interrupt after stage 3 completes, then re-run:
python -m orchestration.run_pipeline --cycle-id demo-recovery --step-delay 1
```
Inspect `runs/night-shift.log` to verify completed stages are skipped cleanly and execution resumes at the next step.

### Start the 6-Hour Unattended Overnight Run (Rule 06)
Do **not** touch the running process for at least **6 consecutive hours**.
```powershell
# Python runner directly (works even without an LLM key):
python -m orchestration.night_shift_runner --hours 6 --interval-seconds 900

# Or via the TypeScript Omega crew wrapper (after npm install && npm run build):
npm run shift
```
All timestamped step logs are appended to:
- `runs/night-shift.log` (human-readable)
- `runs/night-shift.jsonl` (structured JSON lines)

### Launch the Streamlit Dashboard (Observability)
```powershell
streamlit run dashboard/app.py
```

---

## SonarQube Cloud
Update `sonar.projectKey` and `sonar.organization` in `sonar-project.properties` to match your SonarQube Cloud project created during the hackathon. **Do not modify or weaken the event's quality gate.**

---

## AI Coding Tools Disclosure (Rule 03 Transparency)
- **Google Antigravity** — used to scaffold the initial DataPulse repository structure, Python pipeline modules, unit tests, and TypeScript crew wrapper.
- **Tirion (Sonar)** — intended as the primary build/review tool inside the project folder once installed and linked to SonarQube Cloud (`/config vortex`).

---

## Current Verification Status (Honest Snapshot)
- [x] Synthetic baseline & dirty transaction generator
- [x] 7-stage Python pipeline with 100% record conservation & 8-check validation gate
- [x] Atomic disk checkpointing & crash-recovery orchestration
- [x] Morning Report generator & Streamlit dashboard
- [x] MIT `LICENSE`, `.gitignore`, `.env.example`, `sonar-project.properties`
- [x] Tirion `v0.6.0.998` (`ollama/qwen3.5:4b`) and Omega `1.9.0` installed locally
- [x] Native `@future-agi/omega-core@1.9.0` workflow (`AgentWorkflowRunner` + `FileWorkflowRunStore` + `runner.resume()`) wired, built (`npm run build`), and pull-the-plug verified
- [x] Live **6-hour consecutive unattended run** completed (`omega-shift-2026-12-22T17-51-40-907Z`: `2026-12-22T17:51:40.913Z` → `2026-12-22T23:51:40.924Z`, **24/24 cycles succeeded, 0 failed**, 792 log lines in `runs/night-shift.log`)
- [x] Public GitHub repo pushed ([RameshMuvvala/DataPulse](https://github.com/RameshMuvvala/DataPulse)) & **SonarQube Cloud unmodified `Sonar way` quality gate `PASSED`** ([A / A / A, 0 open issues, 0.0% duplications](https://sonarcloud.io/summary/overall?id=RameshMuvvala_DataPulse&branch=main))
- [ ] Tirion connected via `/config vortex` & used on a visible repo task for the demo video
- [ ] Recorded pull-the-plug demo video (≤ 3 min) & feedback form submitted

## License
Released under the [MIT License](LICENSE).
