import path from "node:path";
import { fileURLToPath } from "node:url";

const currentDir = path.dirname(fileURLToPath(import.meta.url));
export const PROJECT_ROOT = path.resolve(currentDir, "..", "..");
export const RUNS_DIR = path.join(PROJECT_ROOT, "runs");
export const STATE_DIR = path.join(PROJECT_ROOT, "state");
export const REPORTS_DIR = path.join(PROJECT_ROOT, "reports");
export const OMEGA_DIR = path.join(PROJECT_ROOT, ".omega");

export const NIGHT_SHIFT_LOG = path.join(RUNS_DIR, "night-shift.log");
export const NIGHT_SHIFT_JSONL = path.join(RUNS_DIR, "night-shift.jsonl");
export const CREW_CHECKPOINT_FILE = path.join(STATE_DIR, "omega_crew_checkpoint.json");
export const OMEGA_WORKFLOW_STORE_FILE = path.join(OMEGA_DIR, "workflow-runs.json");

export interface CrewOptions {
  durationHours: number;
  intervalSeconds: number;
  maxCycles: number | null;
  stepDelaySeconds: number;
  resume: boolean;
  pythonBin: string;
  tirionEnabled: boolean;
  tirionBin: string;
}

export function parseCliOptions(argv: string[]): CrewOptions {
  const getFlag = (name: string): string | undefined => {
    const idx = argv.indexOf(name);
    if (idx !== -1 && idx + 1 < argv.length) {
      return argv[idx + 1];
    }
    return undefined;
  };

  const durationHours = Number.parseFloat(
    getFlag("--hours") ?? process.env.DATAPULSE_SHIFT_HOURS ?? "6"
  );
  const intervalSeconds = Number.parseInt(
    getFlag("--interval-seconds") ?? process.env.DATAPULSE_CYCLE_INTERVAL_SECONDS ?? "900",
    10
  );
  const maxCyclesRaw = getFlag("--max-cycles");
  const stepDelaySeconds = Number.parseFloat(getFlag("--step-delay") ?? "0");

  return {
    durationHours: Number.isFinite(durationHours) && durationHours > 0 ? durationHours : 6,
    intervalSeconds: Number.isFinite(intervalSeconds) && intervalSeconds > 0 ? intervalSeconds : 900,
    maxCycles: maxCyclesRaw ? Number.parseInt(maxCyclesRaw, 10) : null,
    stepDelaySeconds: Number.isFinite(stepDelaySeconds) && stepDelaySeconds >= 0 ? stepDelaySeconds : 0,
    resume: !argv.includes("--no-resume"),
    pythonBin: process.env.PYTHON_BIN ?? "python",
    tirionEnabled: (process.env.TIRION_ENABLED ?? "false").toLowerCase() === "true",
    tirionBin: process.env.TIRION_BIN ?? "tirion",
  };
}
