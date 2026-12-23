# Omega Crew Setup & Integration Guide

This folder contains the TypeScript crew coordinator (`omega_crew/src/crew.ts`) that orchestrates DataPulse's overnight workflow with atomic disk checkpointing, SonarQube Cloud polling, and optional headless **Tirion** handoff (`tirion --prompt`).

## 1. Install Official Packages (Do NOT use `@omega`)
Requires **Node.js 22.18+**:

```powershell
npm i -g @future-agi/omega
npm install
npm run build
```

> Packages configured in `package.json`: `@future-agi/omega-core`, `@future-agi/omega-sdk`, `@future-agi/omega-memory`.

## 2. Run Omega Setup & Verify
```powershell
omega --version
omega setup
```

## 3. Native `@future-agi/omega-core@1.9.0` Runtime
`omega_crew/src/crew.ts` uses the real native Omega runtime directly:
- `ToolRegistry` + `defineTool` (5 typed tools: `generate_batch`, `run_datapulse_pipeline`, `check_sonarqube_gate`, `tirion_handoff_if_needed`, `refresh_morning_report`)
- `OmegaRuntime` + `AgentWorkflowRunner` (`durability: "sync"`)
- `FileWorkflowRunStore` persisting every superstep checkpoint to `.omega/workflow-runs.json`
- Native `runner.resume(...)` continuing from the last saved checkpoint after a crash

> **Encryption setting on Windows:** Set `OMEGA_STORE_KEY` (32 random bytes base64) to keep Omega's AES-256-GCM store encryption enabled, or set `$env:OMEGA_STORE_ENCRYPTION = "off"` when running locally without a key file (no secrets are stored in workflow state).

## 4. Run Crash-Safe Pull-the-Plug Test
```powershell
npm run test:recovery
# Interrupt mid-cycle with Ctrl+C (or close the terminal window), then run again:
npm run test:recovery
```
Watch `runs/night-shift.log` — completed steps are skipped cleanly without redoing finished work.

## 5. Run the 6-Hour Unattended Shift
```powershell
npm run shift
```
Leave it untouched for **at least 6 consecutive hours** (Rule 06). All timestamped entries are appended to `runs/night-shift.log` and `runs/night-shift.jsonl`.
