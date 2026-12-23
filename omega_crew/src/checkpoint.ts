import fs from "node:fs";
import path from "node:path";

export interface CrewCheckpoint {
  shiftId: string;
  status: "IN_PROGRESS" | "COMPLETED" | "FAILED";
  startedAt: string;
  startedEpochMs: number;
  updatedAt: string;
  finishedAt?: string;
  cyclesCompleted: number;
  cyclesFailed: number;
  nextCycleNumber: number;
  activeOmegaRunId: string | null;
  resumedCount: number;
  lastError: string | null;
}

export function loadCheckpoint(filePath: string): CrewCheckpoint | null {
  if (!fs.existsSync(filePath)) {
    return null;
  }
  const raw = fs.readFileSync(filePath, { encoding: "utf8" });
  return JSON.parse(raw) as CrewCheckpoint;
}

export function saveCheckpoint(filePath: string, state: CrewCheckpoint): void {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  state.updatedAt = new Date().toISOString();
  const tmpPath = `${filePath}.tmp`;
  fs.writeFileSync(tmpPath, JSON.stringify(state, null, 2), { encoding: "utf8" });
  fs.renameSync(tmpPath, filePath);
}

export function initCheckpoint(filePath: string): CrewCheckpoint {
  const now = new Date();
  const shiftId = `omega-shift-${now.toISOString().replaceAll(/[:.]/g, "-")}`;
  const state: CrewCheckpoint = {
    shiftId,
    status: "IN_PROGRESS",
    startedAt: now.toISOString(),
    startedEpochMs: now.getTime(),
    updatedAt: now.toISOString(),
    cyclesCompleted: 0,
    cyclesFailed: 0,
    nextCycleNumber: 1,
    activeOmegaRunId: null,
    resumedCount: 0,
    lastError: null,
  };
  saveCheckpoint(filePath, state);
  return state;
}
