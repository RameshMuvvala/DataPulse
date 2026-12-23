import fs from "node:fs";
import path from "node:path";
import {
  AgentWorkflowRunner,
  FileWorkflowRunStore,
  OmegaRuntime,
  ToolRegistry,
  defineTool,
  type AgentWorkflow,
  type AgentWorkflowCheckpoint,
  type AgentWorkflowRunOutput,
  type AgentWorkflowStepResult,
  type JsonObject,
} from "@future-agi/omega-core";
import {
  CREW_CHECKPOINT_FILE,
  OMEGA_DIR,
  OMEGA_WORKFLOW_STORE_FILE,
  parseCliOptions,
  type CrewOptions,
} from "./config.js";
import { initCheckpoint, loadCheckpoint, saveCheckpoint } from "./checkpoint.js";
import { logStep } from "./logger.js";
import {
  buildBatchPath,
  readSonarStatus,
  runSafeCommand,
  runTirionRemediation,
} from "./tools.js";

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function buildDataPulseWorkflow(cycleId: string, cycleNum: number): AgentWorkflow {
  const batchFile = buildBatchPath(cycleNum);
  return {
    id: "datapulse-night-shift",
    name: "DataPulse Autonomous Data Quality & SonarGuard Crew",
    version: "1.0.0",
    description: "Crash-safe Omega workflow running DataPulse stages, SonarQube polling, Tirion handoff, and morning report.",
    entryNodeIds: ["start"],
    outputNodeId: "refresh_morning_report",
    nodes: [
      { id: "start", kind: "input", label: "Shift Cycle Trigger" },
      {
        id: "generate_batch",
        kind: "tool",
        label: "BatchIngestAgent",
        config: {
          tool: "generate_batch",
          arguments: { cycleNum, batchFile },
          retry: 2,
          timeout: 60_000,
        },
      },
      {
        id: "run_datapulse_pipeline",
        kind: "tool",
        label: "DataPulseCrew (7 stages)",
        config: {
          tool: "run_datapulse_pipeline",
          arguments: { cycleId, batchFile },
          retry: 2,
          timeout: 300_000,
        },
      },
      {
        id: "check_sonarqube_gate",
        kind: "tool",
        label: "SonarGuardAgent",
        config: {
          tool: "check_sonarqube_gate",
          arguments: { cycleId },
          retry: 2,
          timeout: 60_000,
        },
      },
      {
        id: "tirion_handoff_if_needed",
        kind: "tool",
        label: "TirionHandoffAgent",
        config: {
          tool: "tirion_handoff_if_needed",
          arguments: { cycleId },
          retry: 1,
          timeout: 240_000,
        },
      },
      {
        id: "refresh_morning_report",
        kind: "tool",
        label: "MorningReportAgent",
        config: {
          tool: "refresh_morning_report",
          arguments: { cycleId },
          retry: 2,
          timeout: 60_000,
        },
      },
    ],
    edges: [
      { id: "e-start-batch", source: "start", target: "generate_batch", kind: "next" },
      { id: "e-batch-pipeline", source: "generate_batch", target: "run_datapulse_pipeline", kind: "next" },
      { id: "e-pipeline-sonar", source: "run_datapulse_pipeline", target: "check_sonarqube_gate", kind: "next" },
      { id: "e-sonar-tirion", source: "check_sonarqube_gate", target: "tirion_handoff_if_needed", kind: "next" },
      { id: "e-tirion-report", source: "tirion_handoff_if_needed", target: "refresh_morning_report", kind: "next" },
    ],
  };
}

function buildToolRegistry(options: CrewOptions, cycleId: string): ToolRegistry {
  const registry = new ToolRegistry({ validateInput: false });

  registry.register(
    defineTool<{ cycleNum: number; batchFile: string }, JsonObject>({
      name: "generate_batch",
      description: "Generate a fresh synthetic transaction CSV batch if not already created for this cycle.",
      inputSchema: { type: "object", properties: { cycleNum: { type: "number" }, batchFile: { type: "string" } } },
      annotations: { idempotent: true, readOnly: false },
      async execute({ cycleNum, batchFile }) {
        if (!fs.existsSync(batchFile)) {
          const res = await runSafeCommand(options.pythonBin, [
            "-m",
            "data.sample_generator",
            "--seed",
            String(2000 + cycleNum),
            "--output",
            batchFile,
          ]);
          if (res.code !== 0) {
            throw new Error(`Batch generation failed: ${res.stderr}`);
          }
          logStep("BatchIngestAgent", res.stdout, { cycleId, stage: "generate_batch" });
        } else {
          logStep("BatchIngestAgent", `reusing existing batch ${path.basename(batchFile)}`, {
            cycleId,
            stage: "generate_batch",
          });
        }
        if (options.stepDelaySeconds > 0) {
          await sleep(options.stepDelaySeconds * 1000);
        }
        return { batchFile, cycleNum, status: "READY" };
      },
    })
  );

  registry.register(
    defineTool<{ cycleId: string; batchFile: string }, JsonObject>({
      name: "run_datapulse_pipeline",
      description: "Run DataPulse 7-stage crash-safe ETL, quality, anomaly, root-cause, repair, and validation pipeline.",
      inputSchema: { type: "object", properties: { cycleId: { type: "string" }, batchFile: { type: "string" } } },
      annotations: { idempotent: true, readOnly: false },
      async execute({ cycleId: activeCycleId, batchFile }) {
        const args = ["-m", "orchestration.run_pipeline", "--cycle-id", activeCycleId, "--input", batchFile];
        if (options.stepDelaySeconds > 0) {
          args.push("--step-delay", String(options.stepDelaySeconds));
        }
        const res = await runSafeCommand(options.pythonBin, args, 300_000);
        if (res.code !== 0) {
          throw new Error(`DataPulse pipeline failed: ${res.stderr || res.stdout}`);
        }
        logStep("DataPulseCrew", res.stdout, { cycleId: activeCycleId, stage: "run_datapulse_pipeline" });
        return { status: "SUCCESS", summary: res.stdout };
      },
    })
  );

  registry.register(
    defineTool<{ cycleId: string }, JsonObject>({
      name: "check_sonarqube_gate",
      description: "Poll SonarQube Cloud quality gate and open issue count on main branch (read-only).",
      inputSchema: { type: "object", properties: { cycleId: { type: "string" } } },
      annotations: { idempotent: true, readOnly: true },
      async execute({ cycleId: activeCycleId }) {
        const res = await runSafeCommand(options.pythonBin, ["-m", "orchestration.sonarqube_bridge"]);
        logStep("SonarGuardAgent", res.stdout || res.stderr, {
          level: res.code === 0 ? "INFO" : "WARN",
          cycleId: activeCycleId,
          stage: "check_sonarqube_gate",
        });
        const sonar = readSonarStatus();
        if (options.stepDelaySeconds > 0) {
          await sleep(options.stepDelaySeconds * 1000);
        }
        return { status: sonar.status, openIssues: sonar.openIssues, message: sonar.message };
      },
    })
  );

  registry.register(
    defineTool<{ cycleId: string }, JsonObject>({
      name: "tirion_handoff_if_needed",
      description: "Invoke Sonar Tirion CLI (`tirion --prompt`) when SonarQube reports open issues or errors.",
      inputSchema: { type: "object", properties: { cycleId: { type: "string" } } },
      annotations: { idempotent: true, readOnly: false },
      async execute({ cycleId: activeCycleId }): Promise<JsonObject> {
        const sonar = readSonarStatus();
        if (sonar.status === "ERROR" || (sonar.openIssues !== null && sonar.openIssues > 0)) {
          const prompt =
            `Inspect SonarQube Cloud status (${sonar.status}, openIssues=${sonar.openIssues}) for DataPulse ` +
            `and propose minimal fixes to pass the unmodified main branch quality gate.`;
          const handoff = await runTirionRemediation(options.tirionBin, prompt, options.tirionEnabled);
          logStep("TirionHandoffAgent", `status=${handoff.status} detail=${handoff.detail}`, {
            level: handoff.status === "OK" || handoff.status.startsWith("SKIPPED") ? "INFO" : "WARN",
            cycleId: activeCycleId,
            stage: "tirion_handoff_if_needed",
          });
          return { invoked: handoff.invoked, status: handoff.status, detail: handoff.detail };
        }
        logStep("TirionHandoffAgent", `no remediation needed (sonar_status=${sonar.status})`, {
          cycleId: activeCycleId,
          stage: "tirion_handoff_if_needed",
        });
        return { invoked: false, status: "NOT_NEEDED", sonarStatus: sonar.status };
      },
    })
  );

  registry.register(
    defineTool<{ cycleId: string }, JsonObject>({
      name: "refresh_morning_report",
      description: "Regenerate honest reports/morning_report.md and reports/morning_report.json.",
      inputSchema: { type: "object", properties: { cycleId: { type: "string" } } },
      annotations: { idempotent: true, readOnly: false },
      async execute({ cycleId: activeCycleId }) {
        const res = await runSafeCommand(options.pythonBin, ["-m", "agents.morning_report"]);
        if (res.code !== 0) {
          throw new Error(`Morning report refresh failed: ${res.stderr}`);
        }
        logStep("MorningReportAgent", res.stdout, { cycleId: activeCycleId, stage: "refresh_morning_report" });
        return { status: "UPDATED", summary: res.stdout };
      },
    })
  );

  return registry;
}

async function runOmegaCycle(
  options: CrewOptions,
  state: ReturnType<typeof initCheckpoint>,
  cycleNum: number,
  cycleId: string
): Promise<AgentWorkflowRunOutput> {
  fs.mkdirSync(OMEGA_DIR, { recursive: true });
  if (!process.env.OMEGA_HOME && !process.env.OMEGA_STORE_KEY) {
    process.env.OMEGA_HOME = OMEGA_DIR;
  }
  const runStore = new FileWorkflowRunStore(OMEGA_WORKFLOW_STORE_FILE);
  const workflow = buildDataPulseWorkflow(cycleId, cycleNum);
  const tools = buildToolRegistry(options, cycleId);
  const runtime = new OmegaRuntime({ tools });

  const workflowInput = {
    input: { cycleId, cycleNum },
    metadata: { shiftId: state.shiftId, cycleNum },
  };

  const checkpointSnapshots: AgentWorkflowCheckpoint[] = [];
  const stepSnapshots: AgentWorkflowStepResult[] = [];
  let persistedRunId = state.activeOmegaRunId ?? cycleId;

  const runner = new AgentWorkflowRunner({
    runtime,
    durability: "sync",
    journal: false,
    onCheckpoint: async (checkpoint, ctx) => {
      persistedRunId = ctx.workflowRunId;
      checkpointSnapshots.push(checkpoint);
      await runStore.save({
        workflow,
        input: workflowInput,
        run: {
          id: ctx.workflowRunId,
          workflowId: ctx.workflowId,
          traceId: ctx.traceId,
          status: checkpoint.phase === "finished" ? "succeeded" : checkpoint.phase === "failed" ? "failed" : "waiting",
          startedAt: state.updatedAt,
          endedAt: new Date().toISOString(),
          supersteps: checkpoint.superstep + 1,
          output: { completedNodeIds: [...checkpoint.completedNodeIds], nextNodeIds: [...checkpoint.nextNodeIds] },
          steps: [...stepSnapshots],
          checkpoints: [...checkpointSnapshots],
        },
        metadata: { shiftId: state.shiftId, cycleId, cycleNum },
      });
      state.activeOmegaRunId = ctx.workflowRunId;
      saveCheckpoint(CREW_CHECKPOINT_FILE, state);
      logStep(
        "OmegaRuntime",
        `checkpoint superstep=${checkpoint.superstep} phase=${checkpoint.phase} completed=[${checkpoint.completedNodeIds.join(",")}] next=[${checkpoint.nextNodeIds.join(",")}]`,
        { cycleId }
      );
    },
    onEvent: async (event) => {
      if (event.kind === "workflow.step.finished" && event.step) {
        stepSnapshots.push(event.step);
      }
    },
  });

  if (options.resume && state.activeOmegaRunId) {
    const saved = await runStore.get(state.activeOmegaRunId);
    const lastCheckpoint = saved?.run.checkpoints.at(-1);
    if (saved && saved.status !== "succeeded" && lastCheckpoint && lastCheckpoint.phase !== "finished") {
      logStep(
        "OmegaRuntime",
        `resuming Omega workflow run=${saved.id} from checkpoint=${lastCheckpoint.id} (completed=[${lastCheckpoint.completedNodeIds.join(",")}], next=[${lastCheckpoint.nextNodeIds.join(",")}])`,
        { level: "WARN", cycleId }
      );
      const resumedOutput = await runner.resume(workflow, workflowInput, {
        checkpoint: lastCheckpoint,
        previousSteps: saved.run.steps,
        previousCheckpoints: saved.run.checkpoints,
        runId: saved.id,
      });
      await runStore.save({ workflow, input: workflowInput, run: resumedOutput, metadata: { resumedFromRunId: saved.id, cycleId } });
      return resumedOutput;
    }
  }

  logStep("OmegaRuntime", `starting native Omega AgentWorkflowRunner (workflow=${workflow.id})`, { cycleId });
  const output = await runner.run(workflow, workflowInput);
  await runStore.save({ workflow, input: workflowInput, run: output, metadata: { shiftId: state.shiftId, cycleId, cycleNum } });
  logStep("OmegaRuntime", `workflow run=${output.id || persistedRunId} status=${output.status} supersteps=${output.supersteps}`, {
    cycleId,
  });
  return output;
}

async function main(): Promise<void> {
  const options = parseCliOptions(process.argv.slice(2));
  const existing = options.resume ? loadCheckpoint(CREW_CHECKPOINT_FILE) : null;
  const state =
    existing && existing.status === "IN_PROGRESS"
      ? (() => {
          existing.resumedCount += 1;
          saveCheckpoint(CREW_CHECKPOINT_FILE, existing);
          logStep(
            "OmegaCrew",
            `resuming shift=${existing.shiftId} (cycle=${existing.nextCycleNumber}, omegaRunId=${existing.activeOmegaRunId ?? "none"})`,
            { level: "WARN", cycleId: existing.shiftId }
          );
          return existing;
        })()
      : initCheckpoint(CREW_CHECKPOINT_FILE);

  const deadlineMs = state.startedEpochMs + options.durationHours * 3_600_000;
  let cyclesThisSession = 0;

  while (true) {
    if (options.maxCycles !== null && cyclesThisSession >= options.maxCycles) {
      break;
    }
    if (Date.now() >= deadlineMs && state.cyclesCompleted > 0) {
      break;
    }

    const cycleNum = state.nextCycleNumber;
    const cycleId = `${state.shiftId}-c${String(cycleNum).padStart(3, "0")}`;

    try {
      const result = await runOmegaCycle(options, state, cycleNum, cycleId);
      if (result.status !== "succeeded") {
        throw new Error(`Omega workflow ended with status=${result.status}`);
      }
      state.cyclesCompleted += 1;
      state.activeOmegaRunId = null;
      state.nextCycleNumber = cycleNum + 1;
      state.lastError = null;
      saveCheckpoint(CREW_CHECKPOINT_FILE, state);
      logStep("OmegaCrew", `completed cycle ${cycleNum} via @future-agi/omega-core`, { cycleId });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      state.cyclesFailed += 1;
      state.lastError = msg;
      saveCheckpoint(CREW_CHECKPOINT_FILE, state);
      logStep("OmegaCrew", `cycle ${cycleNum} failed: ${msg}`, { level: "ERROR", cycleId });
      break;
    }

    cyclesThisSession += 1;
    if (options.maxCycles !== null && cyclesThisSession >= options.maxCycles) {
      break;
    }
    const remainingMs = deadlineMs - Date.now();
    if (remainingMs <= 0) {
      break;
    }
    const waitMs = Math.min(options.intervalSeconds * 1000, remainingMs);
    logStep("OmegaCrew", `sleeping ${Math.round(waitMs / 1000)}s until next cycle`, {
      cycleId: state.shiftId,
    });
    await sleep(waitMs);
  }

  if (state.lastError === null) {
    state.status = "COMPLETED";
    state.finishedAt = new Date().toISOString();
    saveCheckpoint(CREW_CHECKPOINT_FILE, state);
  }
  logStep(
    "OmegaCrew",
    `finished status=${state.status} completed=${state.cyclesCompleted} failed=${state.cyclesFailed} resumed=${state.resumedCount}`,
    { cycleId: state.shiftId }
  );
  if (state.lastError !== null) {
    process.exitCode = 1;
  }
}

main().catch((err) => {
  const msg = err instanceof Error ? err.message : String(err);
  logStep("OmegaCrew", `fatal error: ${msg}`, { level: "ERROR" });
  process.exitCode = 1;
});
