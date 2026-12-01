import { createHash } from "node:crypto";
import {
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { basename, dirname, extname, join, resolve } from "node:path";

function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === "object") {
    const record = value as Record<string, unknown>;
    return Object.fromEntries(Object.keys(record).sort().map((key) => [key, canonical(record[key])]));
  }
  return value;
}

const protectedPatterns = [
  /(^|[\\/\s"'=])(?:~[\\/])?\.ssh(?:[\\/]|$)/i,
  /\.hermes[\\/]config\.ya?ml/i,
  /miniv-stack-home-v4\.html/i,
  /\.pi-(?:dev|production)[\\/](?:auth|sessions?)(?:[\\/]|$)/i,
  /(^|[\\/\s"'=])\.env(?:[\\/\s"']|$)/i,
];

function protectedInput(input: unknown): boolean {
  const serialized = JSON.stringify(canonical(input ?? {}));
  return protectedPatterns.some((pattern) => pattern.test(serialized));
}

interface GuardPolicy {
  maxIdenticalSession: number;
  maxToolCallsPerTurn: number;
  maxBashCallsPerTurn: number;
  advisoryAt: number;
  checkpointRoot: string;
}

type Checkpoint = {
  target: string;
  partial: string;
  bytes: number;
  sha256: string;
  reason: string;
  capturedAt: string;
};

const HTML_EXTENSIONS = new Set([".html", ".htm"]);
const MIN_CHECKPOINT_BYTES = 256;
const CHUNK_GUIDANCE_BYTES = 8000;

function expandPath(value: string, cwd = process.cwd()): string {
  if (value === "~") return process.env.HOME ?? cwd;
  if (value.startsWith("~/")) return join(process.env.HOME ?? cwd, value.slice(2));
  return resolve(cwd, value);
}

function isHtml(path: string): boolean {
  return HTML_EXTENSIONS.has(extname(path).toLowerCase());
}

function checkpointFiles(target: string, root: string) {
  const key = createHash("sha256").update(target).digest("hex").slice(0, 16);
  const stem = basename(target).replace(/[^a-zA-Z0-9._-]+/g, "_");
  return {
    partial: join(root, `${key}-${stem}.partial`),
    meta: join(root, `${key}-${stem}.json`),
  };
}

function atomicWrite(path: string, content: string): void {
  mkdirSync(dirname(path), { recursive: true });
  const temp = `${path}.tmp-${process.pid}`;
  writeFileSync(temp, content, "utf8");
  renameSync(temp, path);
}

function saveCheckpoint(targetValue: string, content: string, reason: string, root: string, cwd: string): Checkpoint | null {
  const target = expandPath(targetValue, cwd);
  if (!isHtml(target) || content.length < MIN_CHECKPOINT_BYTES) return null;
  const files = checkpointFiles(target, root);
  if (existsSync(files.partial) && statSync(files.partial).size >= Buffer.byteLength(content)) {
    try { return JSON.parse(readFileSync(files.meta, "utf8")) as Checkpoint; } catch { return null; }
  }
  atomicWrite(files.partial, content);
  const checkpoint: Checkpoint = {
    target,
    partial: files.partial,
    bytes: Buffer.byteLength(content),
    sha256: createHash("sha256").update(content).digest("hex"),
    reason,
    capturedAt: new Date().toISOString(),
  };
  atomicWrite(files.meta, JSON.stringify(checkpoint, null, 2) + "\n");
  return checkpoint;
}

function loadCheckpoints(root: string): Checkpoint[] {
  if (!existsSync(root)) return [];
  const rows: Checkpoint[] = [];
  for (const name of readdirSync(root).filter((x) => x.endsWith(".json"))) {
    try {
      const row = JSON.parse(readFileSync(join(root, name), "utf8")) as Checkpoint;
      if (row.target && row.partial && existsSync(row.partial)) rows.push(row);
    } catch { /* fail closed by ignoring corrupt metadata */ }
  }
  return rows.sort((a, b) => b.capturedAt.localeCompare(a.capturedAt)).slice(0, 5);
}

function writeInput(event: any): { target?: string; content?: string } {
  const input = event.input ?? event.tool?.input ?? {};
  return {
    target: input.path ?? input.file_path,
    content: input.content,
  };
}

function destructiveHtmlRedirect(command: string, cwd: string): string | null {
  const match = /(?:^|[^>])>(?!>)[ \t]*(["']?)([^\s"';|&]+\.html?)\1/i.exec(command);
  if (!match) return null;
  return expandPath(match[2], cwd);
}

export function createActionGuard(pi: any, policy: Partial<GuardPolicy> = {}) {
  const maxIdenticalSession = policy.maxIdenticalSession ?? 2;
  const maxToolCallsPerTurn = policy.maxToolCallsPerTurn ?? 25;
  const maxBashCallsPerTurn = policy.maxBashCallsPerTurn ?? 8;
  const advisoryAt = policy.advisoryAt ?? 20;
  const checkpointRoot = policy.checkpointRoot ?? join(process.env.PI_CODING_AGENT_DIR ?? join(process.env.HOME ?? process.cwd(), ".pi-dev"), "artifact-checkpoints");
  const identical = new Map<string, number>();
  let turnCalls = 0;
  let turnBashCalls = 0;
  let turnLatched = false;
  let advisorySent = false;

  pi.on("before_agent_start", async (event: any) => {
    const checkpoints = loadCheckpoints(checkpointRoot);
    const checkpointText = checkpoints.length
      ? `\n\nActive recovered HTML checkpoints (reuse them; do not regenerate their prefix):\n${checkpoints.map((x) => `- target=${x.target} partial=${x.partial} bytes=${x.bytes} sha256=${x.sha256}`).join("\n")}`
      : "";
    return {
      systemPrompt: `${event.systemPrompt}\n\n## Artifact progress preservation (mandatory)\n- Never restart an HTML artifact from zero when useful code exists in the target, a partial file, a prior tool call, or a checkpoint. Read it and continue incrementally.\n- Use write only for a new file. Modify existing HTML with edit/patch; never replace the whole file to repair a section.\n- For an HTML expected to exceed 12 KB, generate bounded chunks of at most ${CHUNK_GUIDANCE_BYTES} bytes. Establish the scaffold once, then append or patch around stable sentinels.\n- If a write is cut by output length, continue from the recovered checkpoint listed below. Validate closing tags and runtime behavior before promotion.${checkpointText}`,
    };
  });

  pi.on("message_end", async (event: any, ctx: any = {}) => {
    const message = event.message ?? {};
    if (message.role !== "assistant" || !["length", "aborted"].includes(message.stopReason)) return;
    const cwd = ctx.cwd ?? process.cwd();
    for (const part of Array.isArray(message.content) ? message.content : []) {
      if (part?.type !== "toolCall" || part.name !== "write") continue;
      const target = part.arguments?.path ?? part.arguments?.file_path;
      const content = part.arguments?.content;
      if (typeof target !== "string" || typeof content !== "string") continue;
      const saved = saveCheckpoint(target, content, message.stopReason, checkpointRoot, cwd);
      if (saved) ctx.ui?.notify?.(`Recovered ${saved.bytes} bytes to ${saved.partial}; continue incrementally.`, "warning");
    }
  });

  pi.on("turn_start", async () => {
    turnCalls = 0;
    turnBashCalls = 0;
    turnLatched = false;
    advisorySent = false;
    identical.clear();
  });

  pi.on("tool_call", async (event: any, ctx: any = {}) => {
    const toolName = event.toolName ?? event.tool?.name ?? "unknown";
    const cwd = ctx.cwd ?? process.cwd();
    if (turnLatched) return { block: true, reason: "LOOP_GUARD_TRIPPED: current turn locked; synthesize findings and wait for the next user turn." };
    if (protectedInput(event.input)) {
      turnLatched = true;
      return { block: true, reason: "PROTECTED_PATH: access to credentials, secrets, or private session state is blocked by MiniV policy." };
    }

    if (toolName === "write") {
      const { target, content } = writeInput(event);
      if (typeof target === "string") {
        const resolved = expandPath(target, cwd);
        if (isHtml(resolved) && existsSync(resolved)) {
          return { block: true, reason: `ARTIFACT_PROGRESS_GUARD: ${resolved} already exists (${statSync(resolved).size} bytes). Preserve it: read the relevant region and use edit/patch or append bounded chunks; do not rewrite the HTML from zero.` };
        }
        const files = checkpointFiles(resolved, checkpointRoot);
        if (isHtml(resolved) && existsSync(files.partial) && typeof content === "string") {
          const recovered = readFileSync(files.partial, "utf8");
          if (content.length < recovered.length || !content.startsWith(recovered)) {
            return { block: true, reason: `ARTIFACT_PROGRESS_GUARD: recovered progress exists at ${files.partial} (${Buffer.byteLength(recovered)} bytes). Continue from that checkpoint instead of starting ${resolved} again.` };
          }
        }
      }
    }

    if (toolName === "edit") {
      const input = event.input ?? {};
      const targetValue = input.path ?? input.file_path;
      if (typeof targetValue === "string") {
        const target = expandPath(targetValue, cwd);
        if (isHtml(target) && existsSync(target)) {
          const existing = readFileSync(target, "utf8");
          const edits = Array.isArray(input.edits)
            ? input.edits
            : [{ oldText: input.oldText ?? input.old_string, newText: input.newText ?? input.new_string }];
          const replacedBytes = edits.reduce(
            (total: number, edit: any) => total + (typeof edit?.oldText === "string" ? Buffer.byteLength(edit.oldText) : 0),
            0,
          );
          if (existing.length > 0 && replacedBytes >= Buffer.byteLength(existing) * 0.5) {
            return { block: true, reason: `ARTIFACT_PROGRESS_GUARD: whole-file edit of ${target} would replace ${replacedBytes}/${Buffer.byteLength(existing)} bytes. Preserve the baseline and make bounded sectional edits instead.` };
          }
        }
      }
    }

    if (toolName === "bash") {
      const command = String((event.input ?? {}).command ?? "");
      const redirected = destructiveHtmlRedirect(command, cwd);
      if (redirected && existsSync(redirected)) {
        return { block: true, reason: `ARTIFACT_PROGRESS_GUARD: destructive > redirection to existing HTML ${redirected} is blocked. Use >> only for a verified continuation, or edit/patch the existing file.` };
      }
    }

    turnCalls += 1;
    if (toolName === "bash") turnBashCalls += 1;
    if (!advisorySent && turnCalls >= advisoryAt) {
      advisorySent = true;
      ctx.ui?.notify?.(`Checkpoint advisory: ${turnCalls}/${maxToolCallsPerTurn} tool calls. Preserve decisions and prepare a handoff.`, "warning");
    }
    if (turnCalls >= maxToolCallsPerTurn) {
      turnLatched = true;
      return { block: true, reason: `HANDOFF_REQUIRED: tool call ${turnCalls} reached the ${maxToolCallsPerTurn}-call turn ceiling. Preserve artifact progress, synthesize evidence, and continue only after a new user turn.` };
    }
    if (turnBashCalls > maxBashCallsPerTurn) {
      turnLatched = true;
      return { block: true, reason: `BASH_BUDGET_TRIPPED: max ${maxBashCallsPerTurn} bash calls in the current turn. Continue after the next user turn.` };
    }
    const key = `${toolName}:${JSON.stringify(canonical(event.input ?? {}))}`;
    const count = (identical.get(key) ?? 0) + 1;
    identical.set(key, count);
    if (count > maxIdenticalSession) {
      turnLatched = true;
      return { block: true, reason: `LOOP_GUARD_TRIPPED: identical ${toolName} call blocked after ${maxIdenticalSession} executions in the current turn. Synthesize; a new user turn will reset the guard.` };
    }
    return {};
  });
}
