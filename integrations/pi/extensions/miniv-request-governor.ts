import { appendFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import {
  buildCompactedPayload,
  countRenderedTokens,
  evaluateAdmission,
  loadCatalog,
  markCheckpointComplete,
  nextCacheState,
  projectCommittedArtifactBodies,
  retrieveRelevantChunks,
  spoolPayload,
} from './lib/miniv-request-governor-core.ts';

const HANDOFF = `Compaction continuity contract:
- Preserve constraint lineage: distinguish hard, soft, historical, and current-task constraints.
- Preserve exact identifiers, accepted decisions, artifact paths, checksums, completed gates, blockers, rollback anchors, and the next executable action.
- Preserve open tool-call/result pairings and the current user instruction verbatim.
- Do not convert preferences into obligations, invent completion, or summarize away failed attempts that affect the next action.`;

const SYSTEM_GUARD = `## MiniV request continuity
- Work in explicit phases: inspect/reproduce, mutate, verify, then seal evidence.
- Safe tool payload size alone is not a reason to block an action; contextual pressure is governed before provider admission.
- A tool result, active process, or repeated analysis is not semantic progress. Verify the requested artifact or behavior before claiming completion.
- Preserve exact constraints through compaction; ask for a new user turn only when a real decision or external blocker exists.`;

const INLINE_PROFILES = [
  { recoveryBytes: 24 * 1024, recoveryChunks: 6, tailBytes: 64 * 1024, messageBytes: 16 * 1024 },
  { recoveryBytes: 12 * 1024, recoveryChunks: 4, tailBytes: 32 * 1024, messageBytes: 12 * 1024 },
  { recoveryBytes: 4 * 1024, recoveryChunks: 2, tailBytes: 16 * 1024, messageBytes: 8 * 1024 },
  { recoveryBytes: 0, recoveryChunks: 0, tailBytes: 8 * 1024, messageBytes: 4 * 1024 },
] as const;

type Deps = {
  catalog?: Map<string, any>;
  countTokens?: (baseUrl: string, payload: any) => Promise<number>;
  appendLog?: (row: any) => void;
  spool?: (payload: any, options: any) => any;
  recover?: (manifest: any, query: string, options: any) => { text: string; chunks: any[]; bytes?: number };
  completeCheckpoint?: (root: string, checkpointId: string) => void;
  spoolRoot?: string;
};

function defaultLogger(path: string) {
  return (row: any) => {
    mkdirSync(dirname(path), { recursive: true });
    appendFileSync(path, JSON.stringify({ ts: new Date().toISOString(), ...row }) + '\n', 'utf8');
  };
}

export default function register(pi: any, injected: Deps = {}) {
  const agentDir = process.env.PI_CODING_AGENT_DIR ?? join(process.env.HOME ?? '.', '.pi-dev');
  const catalog = injected.catalog ?? loadCatalog(join(agentDir, 'models.json'));
  const countTokens = injected.countTokens ?? countRenderedTokens;
  const appendLog = injected.appendLog ?? defaultLogger(join(agentDir, 'telemetry', 'request-governor.jsonl'));
  const spool = injected.spool ?? spoolPayload;
  const recover = injected.recover ?? retrieveRelevantChunks;
  const completeCheckpoint = injected.completeCheckpoint ?? markCheckpointComplete;
  const spoolRoot = injected.spoolRoot ?? join(agentDir, 'context-spool');

  let pendingManualCompaction = false;
  let activeCheckpoint: any;
  let lastPrompt = '';
  let cacheState: any;
  let lastPressure = 0;

  pi.on('before_agent_start', async (event: any) => {
    if (typeof event.prompt === 'string' && event.prompt.trim()) lastPrompt = event.prompt;
    return { systemPrompt: `${event.systemPrompt}\n\n${SYSTEM_GUARD}` };
  });

  pi.on('context', async (event: any, ctx: any) => {
    const usage = ctx.getContextUsage?.();
    const rawPressure = Number(usage?.percent ?? lastPressure);
    const pressure = rawPressure > 1 && rawPressure <= 100 ? rawPressure / 100 : rawPressure;
    const projection = projectCommittedArtifactBodies(event.messages, { pressure });
    appendLog({
      event: 'context_projection',
      provider: ctx.model?.provider,
      model: ctx.model?.id,
      pressure,
      band: projection.band,
      decision: projection.decision,
      prunedCalls: projection.prunedCalls,
      prunedBytes: projection.prunedBytes,
      pairingInvalid: projection.pairingInvalid,
    });
    if (projection.messages === event.messages) return;
    return { messages: projection.messages };
  });

  pi.on('session_before_compact', async (event: any) => {
    pendingManualCompaction = true;
    appendLog({ event: 'compaction_prepare', reason: event.reason, willRetry: event.willRetry, decision: 'HANDOFF_REQUIRED' });
    return {};
  });

  pi.on('session_compact', async (event: any) => {
    appendLog({ event: 'compaction_complete_event', reason: event.reason, willRetry: event.willRetry });
  });

  pi.on('before_provider_request', async (event: any, ctx: any) => {
    const model = ctx.model;
    const config = catalog.get(`${model?.provider}/${model?.id}`);
    if (!config) {
      if (typeof model?.provider === 'string' && model.provider.startsWith('miniv')) {
        appendLog({ event: 'admission', provider: model.provider, model: model.id, decision: 'MODEL_ENVELOPE_UNKNOWN' });
        ctx.ui?.notify?.(`Request rejected locally: unknown MiniV context envelope for ${model.id}.`, 'error');
        ctx.abort();
      }
      return event.payload;
    }

    let payload = event.payload as any;
    if (pendingManualCompaction) {
      pendingManualCompaction = false;
      payload = { ...payload, messages: [...(payload.messages ?? []), { role: 'user', content: HANDOFF }] };
    }

    try {
      const inputTokens = await countTokens(config.baseUrl, payload);
      const originalDecision = evaluateAdmission({
        inputTokens,
        contextWindow: config.contextWindow,
        maxTokens: Number(payload.max_tokens ?? config.maxTokens),
      });
      if (originalDecision.allowed) {
        appendLog({ event: 'admission', provider: config.provider, model: config.id, decision: 'ACCEPT', ...originalDecision });
        return payload;
      }

      const session = ctx.sessionManager?.getSessionFile?.() ?? ctx.sessionFile ?? 'default';
      const checkpoint = spool(payload, {
        root: spoolRoot,
        session: String(session),
        maxChunkBytes: 64 * 1024,
        ttlMs: 7 * 24 * 60 * 60 * 1000,
        quotaBytes: 5 * 1024 * 1024 * 1024,
      });

      for (let index = 0; index < INLINE_PROFILES.length; index += 1) {
        const profile = INLINE_PROFILES[index];
        const restored = profile.recoveryBytes > 0
          ? recover(checkpoint, lastPrompt, { root: spoolRoot, maxBytes: profile.recoveryBytes, maxChunks: profile.recoveryChunks })
          : { text: '', chunks: [], bytes: 0 };
        const candidate = buildCompactedPayload(payload, {
          checkpointId: checkpoint.checkpointId,
          recoveryText: restored.text,
          maxTailBytes: profile.tailBytes,
          maxMessageBytes: profile.messageBytes,
        });
        const candidateTokens = await countTokens(config.baseUrl, candidate);
        const candidateDecision = evaluateAdmission({
          inputTokens: candidateTokens,
          contextWindow: config.contextWindow,
          maxTokens: Number(candidate.max_tokens ?? config.maxTokens),
        });
        appendLog({
          event: 'inline_compaction_attempt', provider: config.provider, model: config.id,
          decision: candidateDecision.allowed ? 'FIT' : 'OVERFLOW', checkpointId: checkpoint.checkpointId,
          attempt: index + 1, recoveredChunks: restored.chunks?.length ?? 0, recoveredBytes: restored.bytes ?? 0,
          tailBytes: profile.tailBytes, messageBytes: profile.messageBytes, ...candidateDecision,
        });
        if (candidateDecision.allowed) {
          activeCheckpoint = checkpoint;
          appendLog({
            event: 'admission', provider: config.provider, model: config.id,
            decision: 'ACCEPT_INLINE_COMPACTION', checkpointId: checkpoint.checkpointId,
            originalInputTokens: originalDecision.inputTokens, attempt: index + 1, ...candidateDecision,
          });
          ctx.ui?.notify?.(`Context overflow recovered locally through SSD checkpoint ${checkpoint.checkpointId.slice(0, 12)}; request compacted inline.`, 'warning');
          return candidate;
        }
      }

      appendLog({
        event: 'admission', provider: config.provider, model: config.id,
        decision: 'REJECT_AFTER_INLINE_COMPACTION', checkpointId: checkpoint.checkpointId,
        attempts: INLINE_PROFILES.length, ...originalDecision,
      });
      ctx.ui?.notify?.(`Request still exceeds ${originalDecision.inputLimit} tokens after ${INLINE_PROFILES.length} bounded SSD compaction attempts. Checkpoint ${checkpoint.checkpointId.slice(0, 12)} preserved.`, 'error');
      ctx.abort();
      return event.payload;
    } catch (error) {
      appendLog({ event: 'admission', provider: config.provider, model: config.id, decision: 'REJECT_GOVERNOR_UNAVAILABLE', checkpointId: activeCheckpoint?.checkpointId, error: String(error) });
      ctx.ui?.notify?.(`Request rejected locally: context governor unavailable for ${config.id}.`, 'error');
      ctx.abort();
      return event.payload;
    }
  });

  pi.on('message_end', async (event: any, ctx: any) => {
    const message = event.message ?? {};
    if (message.role !== 'assistant') return;
    const usage = message.usage ?? {};
    const input = Number(usage.input ?? 0);
    const cacheRead = Number(usage.cacheRead ?? 0);
    const output = Number(usage.output ?? 0);
    const contextUsage = ctx.getContextUsage?.();
    const rawPressure = Number(contextUsage?.percent);
    if (Number.isFinite(rawPressure)) {
      lastPressure = rawPressure > 1 && rawPressure <= 100 ? rawPressure / 100 : rawPressure;
    } else {
      const config = catalog.get(`${message.provider}/${message.model}`);
      if (Number(config?.contextWindow) > 0) lastPressure = (input + cacheRead + output) / Number(config.contextWindow);
    }
    cacheState = nextCacheState(cacheState, { input: input + cacheRead, cacheRead });
    appendLog({
      event: 'message_end', provider: message.provider, model: message.model, stopReason: message.stopReason,
      input, cacheRead, effectiveInput: input + cacheRead, output, pressure: lastPressure,
      zeroCacheStreak: cacheState.zeroStreak, cacheCliffCandidate: cacheState.alert,
    });
    if (activeCheckpoint && message.stopReason === 'stop') {
      completeCheckpoint(spoolRoot, activeCheckpoint.checkpointId);
      appendLog({ event: 'checkpoint_complete', checkpointId: activeCheckpoint.checkpointId, decision: 'INLINE_REQUEST_COMPLETED' });
      activeCheckpoint = undefined;
    }
    if (cacheState.alert) ctx.ui?.notify?.(`Cache diagnostic: ${cacheState.zeroStreak} consecutive large turns reported cacheRead=0. This is an investigation signal, not a causal verdict.`, 'warning');
  });
}
