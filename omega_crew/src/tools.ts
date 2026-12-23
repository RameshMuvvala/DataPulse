import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { PROJECT_ROOT, REPORTS_DIR } from "./config.js";

export interface CommandResult {
  code: number;
  stdout: string;
  stderr: string;
}

export function runSafeCommand(
  binary: string,
  args: string[],
  timeoutMs = 180_000
): Promise<CommandResult> {
  return new Promise((resolve, reject) => {
    const child = spawn(binary, args, {
      cwd: PROJECT_ROOT,
      shell: false,
      stdio: ["ignore", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill("SIGTERM");
      reject(new Error(`Command timed out after ${timeoutMs}ms: ${binary} ${args.join(" ")}`));
    }, timeoutMs);

    child.stdout.on("data", (chunk: Buffer) => {
      stdout += chunk.toString("utf8");
    });
    child.stderr.on("data", (chunk: Buffer) => {
      stderr += chunk.toString("utf8");
    });
    child.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      resolve({ code: code ?? 1, stdout: stdout.trim(), stderr: stderr.trim() });
    });
  });
}

export function readSonarStatus(): { status: string; openIssues: number | null; message: string } {
  const statusFile = path.join(REPORTS_DIR, "sonarqube_status.json");
  if (!fs.existsSync(statusFile)) {
    return { status: "NOT_CONFIGURED", openIssues: null, message: "No SonarQube status report yet." };
  }
  const parsed = JSON.parse(fs.readFileSync(statusFile, { encoding: "utf8" })) as {
    status?: string;
    open_issues?: number | null;
    message?: string;
  };
  return {
    status: parsed.status ?? "UNKNOWN",
    openIssues: parsed.open_issues ?? null,
    message: parsed.message ?? "",
  };
}

export async function runTirionRemediation(
  tirionBin: string,
  prompt: string,
  enabled: boolean
): Promise<{ invoked: boolean; status: string; detail: string }> {
  if (!enabled) {
    return {
      invoked: false,
      status: "SKIPPED_DISABLED",
      detail: "Set TIRION_ENABLED=true once Tirion CLI is installed to enable automatic code handoff.",
    };
  }
  try {
    const res = await runSafeCommand(tirionBin, ["--prompt", prompt], 240_000);
    return {
      invoked: true,
      status: res.code === 0 ? "OK" : "FAILED",
      detail: (res.stdout || res.stderr).slice(-800),
    };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { invoked: true, status: "ERROR", detail: message };
  }
}

export function buildBatchPath(cycleNum: number): string {
  return path.join(PROJECT_ROOT, "data", "raw", `batch_${String(cycleNum).padStart(3, "0")}.csv`);
}
