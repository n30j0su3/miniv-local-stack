import { createHash } from "node:crypto";
import { appendFile, mkdir, rename, stat } from "node:fs/promises";
import path from "node:path";

const MAX_BYTES = 5 * 1024 * 1024;

export function createSessionLedger(
  pi: any,
  options: { logDir?: string; now?: () => number } = {},
) {
  const profileDir = process.env.PI_CODING_AGENT_DIR;
  const logDir = options.logDir
    ?? process.env.PI_SESSION_LEDGER_DIR
    ?? (profileDir ? path.join(profileDir, "logs") : path.join(process.env.HOME ?? ".", ".pi-ledger"));
  const now = options.now ?? Date.now;
  const logFile = path.join(logDir, "session-ledger.jsonl");
  let startedAt = now();
  let model = "unknown";
  let turns = 0;
  let toolCounts = {};
  let sessionId = "ephemeral";

  async function rotate() {
    try {
      if ((await stat(logFile)).size >= MAX_BYTES) await rename(logFile, `${logFile}.1`);
    } catch (error) {
      if (error?.code !== "ENOENT") throw error;
    }
  }

  pi.on("session_start", async (_event, ctx = {}) => {
    startedAt = now();
    turns = 0;
    toolCounts = {};
    model = ctx.model?.id ?? "unknown";
    const sessionFile = ctx.sessionManager?.getSessionFile?.();
    sessionId = sessionFile ? createHash("sha256").update(sessionFile).digest("hex").slice(0, 16) : "ephemeral";
  });
  pi.on("turn_start", async () => { turns += 1; });
  pi.on("tool_call", async (event) => {
    const name = event.toolName ?? event.tool?.name ?? "unknown";
    toolCounts[name] = (toolCounts[name] ?? 0) + 1;
  });
  pi.on("agent_settled", async (_event, ctx = {}) => {
    model = ctx.model?.id ?? model;
    await mkdir(logDir, { recursive: true, mode: 0o700 });
    await rotate();
    const row = {
      schema: "miniv-session-ledger/v1",
      session_id: sessionId,
      model,
      started_at_ms: startedAt,
      duration_ms: Math.max(0, now() - startedAt),
      turns,
      tool_counts: toolCounts,
      status: "settled",
    };
    await appendFile(logFile, `${JSON.stringify(row)}\n`, { encoding: "utf8", mode: 0o600 });
  });
}

export default function (pi) { createSessionLedger(pi); }
