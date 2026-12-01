import { createActionGuard } from "./lib/miniv-action-guard-core.ts";

// Policy raised 2026-12-01 after two audited sessions: the loop guard blocked
// legitimate edit->run iterations 10x (identical command text, different file contents).
// Loop protection stays (5 identical per turn), per-turn ceilings 25/8 -> 60/24.
export default function (pi: any) {
  createActionGuard(pi, { maxIdenticalSession: 5, maxToolCallsPerTurn: 60, maxBashCallsPerTurn: 24, advisoryAt: 45 });
}
