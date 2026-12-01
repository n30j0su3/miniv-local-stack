#!/usr/bin/env python3
"""
G2 candidate — miniv_flash_custody_lifecycle (drop-in executable).

Adjudica PLAN-GPT-SOL §5.G2:
  - Item 1,4: resource_inventory() + flash_base_recipe()
  - Item 5:    restore_with_budget() respeta TimeoutStopSec=120
  - Item 6:    own PID/cgroup scoped residual check via exact /proc/<pid>/cgroup
               descendant match (NO pgrep by name)
  - Sentinel/state fail-closed semantics (acquire/release/release-without-state)

Lifecycle-correctness fixes vs prior G2 attempt:
  (2) restore_with_budget completion_probe is genuinely timeout-capable.
      Caller must supply a probe runner that owns the timeout; tests inject
      one that sleeps > budget and assert deadline-bounded behavior.
  (3) is_pid_alive_in_own_cgroup() does EXACT descendant match from a real
      systemd cgroup root path. The Flash unit's cgroup is read from
      /proc/self/cgroup (v2: "0::/…") or /proc/<pid>/cgroup (v1: …:devices:…).
      No string-prefix false positives — prefix must end at a "/" boundary
      OR equal the descendant cgroup.
  (4) acquire() does NOT accept own_pid — ExecStartPre cannot know the future
      ExecStart PID. own_pid is captured during release by enumerating PIDs
      inside the Flash unit's cgroup (or recorded by a sibling ExecStartPost
      via set_state_after_exec_start). acquire() and the state file carry
      own_cgroup only; release() resolves own_pid via pid discovery.

OFFLINE ONLY. Pure functions + injectable callables for TDD. The companion
executable miniv_flash_custody_lifecycle_cli.py wires these to real
subprocess / file IO at the CLI boundary.
"""
from __future__ import annotations
import os
import time
from typing import Callable, Dict, Any, Optional, List, Tuple

# ----------------- Constantes congeladas -----------------
FLASH_BASE_CTX = 65536
FLASH_BASE_FIT_TARGET = 6144
FLASH_BASE_MTP_N_MAX = 3
PROTECTED_ALIAS = "architect-35b-q6"

# Presupuesto por defecto — cabe en TimeoutStopSec=120 con holgura.
DEFAULT_HEALTH_POLL_BUDGET_SEC = 30
DEFAULT_COMPLETION_TIMEOUT_SEC = 60
DEFAULT_RESTORE_OVERHEAD_SEC = 10


# =============================================================================
# Item 1,4: Resource inventory
# =============================================================================

def resource_inventory(
    meminfo_text: str,
    psi_text: str,
    flash_cgroup_memory_high: str,
    flash_cgroup_memory_max: str,
    router_cgroup_memory_max: str,
) -> Dict[str, Any]:
    """Parsea /proc/meminfo, /proc/pressure/memory, límites cgroup Flash+Router.
    Retorna dict con campos canónicos para reportes G2."""
    inv: Dict[str, Any] = {}
    # /proc/meminfo
    for line in meminfo_text.splitlines():
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        v = v.strip()
        if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
            try:
                num = int(v.split()[0])
                inv[f"{_snake(k)}_kib"] = num
            except (ValueError, IndexError):
                pass
    # PSI — primer avg10 de some y full
    for line in psi_text.splitlines():
        if line.startswith("some "):
            try:
                inv["psi_some_avg10"] = float(line.split("avg10=")[1].split()[0])
            except (ValueError, IndexError):
                pass
        elif line.startswith("full "):
            try:
                inv["psi_full_avg10"] = float(line.split("avg10=")[1].split()[0])
            except (ValueError, IndexError):
                pass
    inv["flash_slice_memory_high"] = flash_cgroup_memory_high
    inv["flash_slice_memory_max"] = flash_cgroup_memory_max
    inv["router_slice_memory_max"] = router_cgroup_memory_max
    return inv


def _snake(s: str) -> str:
    """MemTotal -> mem_total; SwapTotal -> swap_total."""
    out = []
    for i, ch in enumerate(s):
        if ch.isupper() and i > 0:
            out.append("_")
        out.append(ch.lower())
    return "".join(out)


def flash_base_recipe(
    ctx_override: Optional[int] = None,
    fit_override: Optional[int] = None,
    mtp_override: Optional[int] = None,
    evidence_ok: bool = False,
) -> Dict[str, Any]:
    """Receta Flash base congelada para G2. Rechaza elevaciones de ctx sin
    evidencia porque G2 §5.4 prohíbe cambiar contexto en la misma prueba que
    cgroups. Si evidence_ok=True, permite override (caso G4 tras G2 verde)."""
    base = {
        "ctx": FLASH_BASE_CTX,
        "fit_target": FLASH_BASE_FIT_TARGET,
        "mtp_n_max": FLASH_BASE_MTP_N_MAX,
    }
    if ctx_override is not None and ctx_override != FLASH_BASE_CTX:
        if not evidence_ok:
            raise ValueError(
                f"ctx override to {ctx_override} requires evidence_ok=True "
                f"(PLAN-GPT-SOL §5.4 forbids raising ctx during cgroup test)"
            )
        base["ctx"] = ctx_override
    if fit_override is not None:
        if not evidence_ok:
            raise ValueError("fit_target override requires evidence_ok=True")
        base["fit_target"] = fit_override
    if mtp_override is not None:
        if not evidence_ok:
            raise ValueError("mtp_n_max override requires evidence_ok=True")
        base["mtp_n_max"] = mtp_override
    return base


# =============================================================================
# Item 2,3: physical memory budget and continuous resource gate
# =============================================================================

def memory_budget(
    mem_total_kib: int,
    non_reclaimable_consumers_kib: int,
    inference_peak_increment_kib: int,
    control_plane_reserve_kib: int,
    observed_shared_rss_kib: int = 0,
) -> Dict[str, Any]:
    """Adjudicate whether the measured workload fits OS-visible RAM.

    ``inference_peak_increment_kib`` is the observed physical-pressure delta
    from the pre-load baseline, not summed process RSS. Shared RSS remains a
    diagnostic field so mmap/shared pages are never double-counted.
    """
    values = {
        "mem_total_kib": mem_total_kib,
        "non_reclaimable_consumers_kib": non_reclaimable_consumers_kib,
        "inference_peak_increment_kib": inference_peak_increment_kib,
        "control_plane_reserve_kib": control_plane_reserve_kib,
        "observed_shared_rss_kib": observed_shared_rss_kib,
    }
    if mem_total_kib <= 0 or any(v < 0 for k, v in values.items() if k != "mem_total_kib"):
        raise ValueError("memory budget requires positive total and non-negative measurements")
    required = non_reclaimable_consumers_kib + inference_peak_increment_kib + control_plane_reserve_kib
    headroom = mem_total_kib - required
    fits = headroom >= 0
    return {
        **values,
        "required_kib": required,
        "headroom_kib": max(0, headroom),
        "deficit_kib": max(0, -headroom),
        "fits": fits,
        "shared_rss_counted": False,
        "decision": "NO_CGROUP_NEEDED" if fits else "LIMIT_REQUIRED",
    }


def adjudicate_cgroup(
    budget: Dict[str, Any],
    *,
    ancestors: List[Dict[str, Any]],
    target_unit: str,
) -> Dict[str, Any]:
    """Choose no limit or a measured MemoryHigh on an existing service.

    This function only returns a proposal. It never writes cgroup state, never
    creates a slice, and never proposes MemoryMax/MemorySwapMax.
    """
    if not target_unit or target_unit.endswith(".slice"):
        raise ValueError("target_unit must be an existing service unit")
    evidence = {
        "budget_required_kib": budget["required_kib"],
        "headroom_kib": budget["headroom_kib"],
        "deficit_kib": budget["deficit_kib"],
        "ancestors": ancestors,
    }
    if budget["fits"]:
        return {"decision": "NO_CGROUP_NEEDED", "reason": "measured budget fits; no protection required", "apply": None, "evidence": evidence}
    protected = sum(int(a.get("memory_min_kib", 0)) + int(a.get("memory_low_kib", 0)) for a in ancestors)
    if any(int(a.get("memory_min_kib", 0)) > 0 for a in ancestors):
        return {"decision": "LIMIT_REQUIRED_BUT_ANCESTOR_PROTECTED", "reason": "ancestor MemoryMin is non-zero; fail closed", "apply": None, "evidence": {**evidence, "ancestor_protected_kib": protected}}
    value = budget["mem_total_kib"] - budget["non_reclaimable_consumers_kib"] - budget["control_plane_reserve_kib"] - protected
    if value <= 0:
        return {"decision": "LIMIT_REQUIRED_BUT_UNSAFE", "reason": "no safe MemoryHigh remains after reserve", "apply": None, "evidence": {**evidence, "ancestor_protected_kib": protected}}
    return {
        "decision": "LIMIT_REQUIRED",
        "reason": "measured budget exceeds RAM; throttle existing inference unit while preserving control-plane reserve",
        "apply": {"unit": target_unit, "property": "MemoryHigh", "value_kib": value},
        "evidence": {**evidence, "ancestor_protected_kib": protected},
    }


class ResourceGate:
    """Stateful 5-second sampler implementing PLAN-GPT-SOL section 6.

    The caller owns cadence, persistence, abort/restore, and system probes. A
    missing sample is UNKNOWN and cannot reset or increment pressure streaks.
    """

    MEM_AVAILABLE_FLOOR_KIB = 1_048_576
    PSI_FULL_LIMIT = 5.0
    SWAP_GROWTH_LIMIT_KIB = 1_048_576

    def __init__(self, control_plane_probe: Callable[[], bool], initial_oom_kill_count: int = 0):
        self.control_plane_probe = control_plane_probe
        self.initial_oom_kill_count = initial_oom_kill_count
        self.swap_free_warmup_kib: Optional[int] = None
        self.low_mem_streak = 0
        self.high_psi_streak = 0
        self.control_fail_streak = 0
        self.sample_count = 0

    def freeze_warmup_swap_baseline(self, swap_free_kib: int) -> None:
        if swap_free_kib < 0:
            raise ValueError("swap baseline must be non-negative")
        self.swap_free_warmup_kib = swap_free_kib

    def observe(
        self,
        *,
        mem_available_kib: Optional[int],
        psi_full_avg10: Optional[float],
        swap_free_kib: Optional[int],
        oom_kill_count: Optional[int],
    ) -> Dict[str, Any]:
        self.sample_count += 1
        unknown = any(v is None for v in (mem_available_kib, psi_full_avg10, swap_free_kib, oom_kill_count))
        reasons: List[str] = []
        if not unknown:
            assert mem_available_kib is not None and psi_full_avg10 is not None
            assert swap_free_kib is not None and oom_kill_count is not None
            self.low_mem_streak = self.low_mem_streak + 1 if mem_available_kib < self.MEM_AVAILABLE_FLOOR_KIB else 0
            self.high_psi_streak = self.high_psi_streak + 1 if psi_full_avg10 > self.PSI_FULL_LIMIT else 0
            if self.low_mem_streak >= 3:
                reasons.append("mem_available_3x")
            if self.high_psi_streak >= 3:
                reasons.append("psi_full_3x")
            if oom_kill_count > self.initial_oom_kill_count:
                reasons.append("oom_kill_delta")
            if (self.swap_free_warmup_kib is not None and
                    self.swap_free_warmup_kib - swap_free_kib > self.SWAP_GROWTH_LIMIT_KIB):
                reasons.append("swap_growth_gt_1gib")
        try:
            control_ok = bool(self.control_plane_probe())
        except Exception:
            control_ok = False
        self.control_fail_streak = 0 if control_ok else self.control_fail_streak + 1
        if self.control_fail_streak >= 3:
            reasons.append("control_plane_unreachable_3x")
        return {
            "sample": self.sample_count,
            "sample_status": "UNKNOWN" if unknown else "OK",
            "mem_available_kib": mem_available_kib,
            "psi_full_avg10": psi_full_avg10,
            "swap_free_kib": swap_free_kib,
            "oom_kill_count": oom_kill_count,
            "low_mem_streak": self.low_mem_streak,
            "high_psi_streak": self.high_psi_streak,
            "control_fail_streak": self.control_fail_streak,
            "reason_codes": reasons,
            "abort": bool(reasons),
        }


# =============================================================================
# Item 6: Own PID/cgroup residual check — EXACT descendant match (defect 3)
# =============================================================================

def _read_pid_cgroup(pid: int, cgroup_reader: Callable[[int], str]) -> str:
    """Read cgroup path for pid. Injectable for tests."""
    return cgroup_reader(pid)


def _normalize_cgroup(cg: str) -> str:
    """Normalize: strip trailing slashes; return '/' if empty."""
    s = cg.strip().rstrip("/")
    return s or "/"


def is_descendant_cgroup(candidate: str, ancestor: str) -> bool:
    """True iff `candidate` is `ancestor` itself or a strict descendant
    (boundary at '/').

    Rejects partial-prefix false positives that prior G2 attempt suffered
    from. Example:
        ancestor  = '/user.slice/user-1000.slice/session-c1.scope'
        candidate = '/user.slice/user-1000.slice/session-c1.scope.evil'  → False
        candidate = '/user.slice/user-1000.slice/session-c1.scope/child' → True
    """
    a = _normalize_cgroup(ancestor)
    c = _normalize_cgroup(candidate)
    if a == c:
        return True
    # Strict descendant: prefix + '/'
    return c.startswith(a + "/")


def is_pid_alive_in_own_cgroup(
    pid: int,
    cgroup_self: str,
    pid_alive_fn: Callable[[int], bool],
    pid_cgroup_fn: Callable[[int], str],
) -> bool:
    """True si el PID está vivo Y pertenece al cgroup propio (o un descendant
    exacto del cgroup propio). False si muerto o pertenece a otro cgroup
    (e.g. Architect en architect.slice).

    Esto reemplaza `pgrep -x llama-server` que matchea por nombre a través de
    fronteras de cgroup/usuario. NO se usa prefix matching; se usa
    is_descendant_cgroup() que respeta boundaries '/'.

    cgroup_self debe ser la ruta del cgroup del SERVICIO Flash (la unit slice),
    NO del PID candidate. Si un PID está en un descendant del unit slice, se
    considera propio del Flash."""
    if not pid_alive_fn(pid):
        return False
    pid_cgroup = pid_cgroup_fn(pid)
    return is_descendant_cgroup(pid_cgroup, cgroup_self)


# =============================================================================
# Defect 4: acquire() does NOT take own_pid — it is unknown at ExecStartPre
# =============================================================================
#
# Lifecycle-correct flow:
#   - ExecStartPre runs acquire(). PID of the future ExecStart is NOT known.
#     state carries own_cgroup only; own_pid is filled in by a sibling
#     ExecStartPost via record_main_pid(state, main_pid) — but for G2 we keep
#     it minimal: own_pid is discovered at release time by enumerating PIDs
#     inside own_cgroup (unit cgroup PIDs are visible from ExecStopPost).
#
#   The acquire() signature intentionally omits own_pid. Tests verify that
#   state does NOT carry own_pid; that release() resolves own_pid via
#   cgroup pid enumeration.

def acquire(
    sentinel_exists: bool,
    state_exists: bool,
    router_health: Callable[[], bool],
    router_loaded_aliases: Callable[[], List[str]],
    router_slots: Callable[[], List[Dict[str, Any]]],
    timeout_stop_sec_budget: int,
    lock_fn: Callable[..., Any],
    state_write_fn: Callable[..., Any],
    sentinel_write_fn: Callable[..., Any],
    timer_stop_fn: Callable[..., Any],
    router_mask_fn: Callable[..., Any],
    router_stop_fn: Callable[..., Any],
    own_cgroup: str,
) -> Dict[str, Any]:
    """Acquire ownership. Falla cerrado si sentinel o state pre-existen.
    NO acepta own_pid: ese PID no se conoce en ExecStartPre. own_pid se
    descubre al release enumerando PIDs del cgroup propio (ver
    discover_own_pid_in_cgroup).

    El caller inyecta lock/state/timer/router functions para testabilidad."""
    if sentinel_exists or state_exists:
        raise RuntimeError("existing maintenance owner; release first or escalate")
    with lock_fn() as _lock:
        if not router_health():
            raise RuntimeError("router unhealthy; cannot acquire")
        loaded = router_loaded_aliases()
        if len(loaded) != 1:
            raise RuntimeError(f"expected exactly one protected alias; got {loaded}")
        slots = router_slots()
        if not slots or any(s.get("is_processing") is not False for s in slots):
            raise RuntimeError("protected router busy; cannot acquire")
        state = {
            "alias": loaded[0],
            "timers": {},  # caller-populated externally
            # NO own_pid here, by design (defect 4). Discovered later.
            "own_cgroup": own_cgroup,
        }
        state_write_fn(state)
        sentinel_write_fn(state)
        try:
            timer_stop_fn()
            router_mask_fn()
            router_stop_fn()
        except BaseException:
            # Restore on failure (caller responsibility via rollback path).
            raise
    return state


def discover_own_pid_in_cgroup(
    own_cgroup: str,
    list_cgroup_pids_fn: Callable[[str], List[int]],
    pid_alive_fn: Callable[[int], bool],
    pid_cgroup_fn: Callable[[int], str],
) -> List[int]:
    """Enumera los PIDs que están vivos dentro del cgroup propio (incluyendo
    descendants). Llamado por release() durante ExecStopPost para resolver
    own_pid que acquire() no pudo conocer.

    Retorna lista vacía si no hay PIDs propios vivos. Si hay > 1 PID vivo
    en el cgroup, se retornan todos (release() falla cerrado si alguno vive).
    """
    if _normalize_cgroup(own_cgroup) == "/":
        raise RuntimeError("own cgroup unavailable; residual check cannot be scoped")
    pids = list_cgroup_pids_fn(own_cgroup) or []
    alive = [p for p in pids if pid_alive_fn(p) and is_descendant_cgroup(pid_cgroup_fn(p), own_cgroup)]
    return alive


def release(
    have_state: bool,
    sentinel_exists: bool,
    own_cgroup: str,
    timeout_stop_sec_budget: int,
    restore_fn: Callable[..., Any],
    list_cgroup_pids_fn: Optional[Callable[[str], List[int]]] = None,
    pid_alive_fn: Optional[Callable[[int], bool]] = None,
    pid_cgroup_fn: Optional[Callable[[int], str]] = None,
    state_read_fn: Optional[Callable[[], Dict[str, Any]]] = None,
    state_unlink_fn: Optional[Callable[[], Any]] = None,
    sentinel_unlink_fn: Optional[Callable[[], Any]] = None,
) -> Dict[str, Any]:
    """Release ownership. Fail-closed si residual propio vivo.

    Lifecycle correctness (defect 4): own_pid is discovered by enumerating
    PIDs in own_cgroup (the Flash unit slice). No more `pgrep -x llama-server`
    crossing cgroup boundaries. Uses exact descendant match via
    is_descendant_cgroup().

    Sin state y sin sentinel → no-op (ExecStopPost post-acquire-failure)."""
    if not have_state:
        if sentinel_exists:
            raise RuntimeError("custody state missing; maintenance retained")
        return {"ok": True, "noop": True, "reason": "no state, no sentinel"}
    # Defect 3+4: residual check uses cgroup-descendant match, NOT name pgrep.
    # We do NOT need to know the prior own_pid — any PID living in own_cgroup
    # counts as a residual of this Flash maintenance window.
    if list_cgroup_pids_fn is not None:
        alive_pids = discover_own_pid_in_cgroup(
            own_cgroup=own_cgroup,
            list_cgroup_pids_fn=list_cgroup_pids_fn,
            pid_alive_fn=pid_alive_fn or (lambda p: False),
            pid_cgroup_fn=pid_cgroup_fn or (lambda p: "/"),
        )
        if alive_pids:
            raise RuntimeError(
                f"residual inference process in own cgroup {own_cgroup}: "
                f"pids={alive_pids[:8]}; maintenance retained"
            )
    state = state_read_fn() if state_read_fn else {}
    res = restore_fn(
        state=state,
        timeout_stop_sec_budget=timeout_stop_sec_budget,
    )
    if res.get("ok"):
        if state_unlink_fn:
            state_unlink_fn()
        if sentinel_unlink_fn:
            sentinel_unlink_fn()
    return res


# =============================================================================
# Defect 2: Restore with budget — completion_probe MUST be timeout-capable
# =============================================================================
#
# `probe_runner` is a callable taking a 1-arg `probe_fn` and a `timeout_sec`,
# and returning the probe result OR raising a TimeoutError. Implementations
# must use isolated subprocess / threading.Timer / signal.alarm so the
# deadline loop above the call actually bounds a single blocking call.
#
# For unit tests: supply a runner that calls probe_fn() directly and aborts
# if it exceeds timeout_sec.
#
# For real CLI: subprocess isolation via a tiny wrapper.

def restore_with_budget(
    state: Dict[str, Any],
    timeout_stop_sec_budget: int,
    health_poll: Callable[[], bool],
    completion_probe: Callable[[], str],
    loaded_alias_check: Callable[[str], bool],
    unmask_fn: Callable[[], Any],
    start_fn: Callable[[], Any],
    timer_start_fn: Callable[[str], Any],
    state_unlink_fn: Callable[[], Any],
    sentinel_unlink_fn: Callable[[], Any],
    health_poll_budget_sec: int = DEFAULT_HEALTH_POLL_BUDGET_SEC,
    completion_timeout_sec: int = DEFAULT_COMPLETION_TIMEOUT_SEC,
    sleep_fn: Callable[[float], Any] = time.sleep,
    probe_runner: Optional[Callable[[Callable[[], str], float], str]] = None,
) -> Dict[str, Any]:
    """Restore dentro del presupuesto. Verifica:
      - sub-budgets explícitos; falla cerrado si no caben en TimeoutStopSec
      - unmask + start del router
      - timers previamente activos se rearman antes de los gates de modelo;
        el sentinel sigue retenido hasta completar el restore
      - health poll con sub-budget
      - completion probe REALMENTE acotado por sub-budget (probe_runner
        debe usar timeout-capable isolation; in-line call es unsafe)
      - alias cargado coincide con state
      - timers restaurados a su estado activo previo
      - state/sentinel eliminados SOLO si todo OK

    Falla cerrado sin eliminar sentinel/state si cualquier paso falla."""
    if health_poll_budget_sec + completion_timeout_sec + DEFAULT_RESTORE_OVERHEAD_SEC > timeout_stop_sec_budget:
        raise ValueError(
            f"sub-budgets ({health_poll_budget_sec}+{completion_timeout_sec}+"
            f"{DEFAULT_RESTORE_OVERHEAD_SEC}) exceed TimeoutStopSec={timeout_stop_sec_budget}"
        )
    if probe_runner is None:
        raise ValueError(
            "probe_runner is required (defect 2): inline synchronous probe "
            "cannot be bounded by deadline loop"
        )
    unmask_fn()
    start_fn()
    # Restore the supervision envelope before model-specific gates.  The
    # maintenance sentinel remains present, so the watchdog is maintenance-
    # aware while a slow or failed model restore is investigated.
    for timer, was in state.get("timers", {}).items():
        if was == "active":
            timer_start_fn(timer)
    # Health loop bounded
    deadline = time.monotonic() + health_poll_budget_sec
    while time.monotonic() < deadline:
        try:
            if health_poll():
                break
        except Exception:
            pass
        sleep_fn(0.5)
    else:
        raise RuntimeError(
            f"router health did not become OK within {health_poll_budget_sec}s budget"
        )
    # Completion bounded — delegated to probe_runner which MUST enforce timeout
    try:
        completion_answer = probe_runner(completion_probe, float(completion_timeout_sec))
    except TimeoutError as e:
        raise RuntimeError(
            f"completion probe did not return within {completion_timeout_sec}s "
            f"(timeout-capable runner raised TimeoutError: {e})"
        )
    if completion_answer != "RESTORE_OK":
        raise RuntimeError(
            f"completion probe returned {completion_answer!r}; expected 'RESTORE_OK'"
        )
    if not loaded_alias_check(state["alias"]):
        raise RuntimeError(f"expected alias {state['alias']} not loaded")
    # Cleanup belongs to release(), after this complete restore returns OK.
    # Keeping one owner avoids double-unlink races. An acquire rollback that
    # calls this function directly must perform cleanup explicitly after OK.
    return {"ok": True, "alias": state["alias"]}


# =============================================================================
# Parent-facing: deploy/rollback diff
# =============================================================================

def deploy_rollback_diff(
    live_files: Dict[str, str],
    candidate_files: Dict[str, str],
) -> Dict[str, Any]:
    """Compara SHA live vs candidato, identifica deltas, emite comandos para
    deploy (by the maintainer) y rollback (re-store del backup G0)."""
    delta_paths = []
    for path, sha in candidate_files.items():
        live_sha = live_files.get(path)
        if live_sha != sha:
            delta_paths.append(path)
    return {
        "live_sha": live_files,
        "candidate_sha": candidate_files,
        "delta_paths": delta_paths,
        "deploy_command": (
            "maintainer-authorized step on MiniV: copy candidate to "
            "__MINIV_STACK_HOME__/lanes/bin/miniv-flash-custody with sha verify"
        ),
        "rollback_command": (
            "Restore from __MINIV_STACK_HOME__/state/reports/flash-jev-recovery-20260925/"
            "implementation/g0-20260925T163412Z/backup/<file>; compare live sha first; "
            "fail closed if drifted"
        ),
        "no_inference": True,
        "scope": "G2 custody/resource lifecycle candidate; offline TDD only",
    }