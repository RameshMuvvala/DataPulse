import fs from "node:fs";
import { NIGHT_SHIFT_JSONL, NIGHT_SHIFT_LOG, RUNS_DIR } from "./config.js";

export type LogLevel = "INFO" | "WARN" | "ERROR";

export function logStep(
  role: string,
  message: string,
  options: { level?: LogLevel; cycleId?: string; stage?: string; extra?: Record<string, unknown> } = {}
): void {
  fs.mkdirSync(RUNS_DIR, { recursive: true });
  const timestamp = new Date().toISOString();
  const level = options.level ?? "INFO";
  let line = `${timestamp} [${level}] [${role}]`;
  if (options.cycleId) {
    line += ` [cycle=${options.cycleId}]`;
  }
  if (options.stage) {
    line += ` [stage=${options.stage}]`;
  }
  line += ` ${message}`;

  fs.appendFileSync(NIGHT_SHIFT_LOG, `${line}\n`, { encoding: "utf8" });
  const record = {
    timestamp,
    level,
    role,
    cycle_id: options.cycleId ?? null,
    stage: options.stage ?? null,
    message,
    ...(options.extra ? { extra: options.extra } : {}),
  };
  fs.appendFileSync(NIGHT_SHIFT_JSONL, `${JSON.stringify(record)}\n`, { encoding: "utf8" });
  console.log(line);
}
