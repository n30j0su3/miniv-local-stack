#!/usr/bin/env python3
"""Continuous G2 resource guard for one owned canary process."""
from __future__ import annotations
import argparse, json, os, signal, time, urllib.request
from pathlib import Path

from miniv_flash_custody_lifecycle import ResourceGate


def read_meminfo() -> dict[str, int]:
    out = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        if key in {'MemAvailable', 'SwapFree'}:
            out[key] = int(value.strip().split()[0])
    return out


def read_psi() -> float:
    for line in Path('/proc/pressure/memory').read_text().splitlines():
        if line.startswith('full '):
            return float(line.split('avg10=', 1)[1].split()[0])
    raise RuntimeError('missing memory PSI full line')


def read_oom_kill(path: Path) -> int:
    for line in path.read_text().splitlines():
        key, _, value = line.partition(' ')
        if key == 'oom_kill':
            return int(value)
    raise RuntimeError(f'missing oom_kill in {path}')


def control_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--watch-pid', type=int, required=True)
    ap.add_argument('--output', required=True)
    ap.add_argument('--memory-events', required=True)
    ap.add_argument('--control-url', default='http://127.0.0.1:9238/health')
    ap.add_argument('--interval', type=float, default=5.0)
    ap.add_argument('--warmup-samples', type=int, default=3)
    ap.add_argument('--samples-jsonl', help='offline deterministic samples; no /proc reads')
    args = ap.parse_args()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    sample_source = None
    if args.samples_jsonl:
        sample_source = iter(json.loads(x) for x in Path(args.samples_jsonl).read_text().splitlines() if x.strip())
    initial_oom = 0 if sample_source is not None else read_oom_kill(Path(args.memory_events))
    latest_control = {'ok': True}
    gate = ResourceGate(control_plane_probe=lambda: latest_control['ok'], initial_oom_kill_count=initial_oom)
    rows = []
    verdict = 'PASS'
    reason_codes: list[str] = []
    with out.open('w') as stream:
        while alive(args.watch_pid):
            try:
                if sample_source is not None:
                    raw = next(sample_source)
                    latest_control['ok'] = bool(raw.get('control_ok'))
                    mem_available = raw.get('mem_available_kib')
                    psi = raw.get('psi_full_avg10')
                    swap_free = raw.get('swap_free_kib')
                    oom = raw.get('oom_kill_count')
                else:
                    mem = read_meminfo()
                    latest_control['ok'] = control_ok(args.control_url)
                    mem_available = mem.get('MemAvailable')
                    swap_free = mem.get('SwapFree')
                    psi = read_psi()
                    oom = read_oom_kill(Path(args.memory_events))
                if len(rows) == args.warmup_samples - 1 and swap_free is not None:
                    gate.freeze_warmup_swap_baseline(int(swap_free))
                row = gate.observe(mem_available_kib=mem_available, psi_full_avg10=psi,
                                   swap_free_kib=swap_free, oom_kill_count=oom)
            except StopIteration:
                break
            except Exception as exc:
                row = {'sample_status': 'UNKNOWN', 'abort': False,
                       'reason_codes': [], 'collector_error': f'{type(exc).__name__}:{exc}'}
            row['monotonic'] = time.monotonic()
            rows.append(row)
            stream.write(json.dumps(row, separators=(',', ':')) + '\n')
            stream.flush()
            if row.get('abort'):
                verdict = 'ABORT'
                reason_codes = list(row.get('reason_codes') or [])
                try:
                    os.kill(args.watch_pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                break
            time.sleep(args.interval)
    summary = {
        'schema': 'fjson/miniv-g2-resource-monitor/v1',
        'watch_pid': args.watch_pid,
        'sample_count': len(rows),
        'interval_sec': args.interval,
        'warmup_samples': args.warmup_samples,
        'verdict': verdict,
        'reason_codes': reason_codes,
        'thresholds': {
            'mem_available_kib': ResourceGate.MEM_AVAILABLE_FLOOR_KIB,
            'psi_full_avg10': ResourceGate.PSI_FULL_LIMIT,
            'consecutive_samples': 3,
            'swap_growth_kib': ResourceGate.SWAP_GROWTH_LIMIT_KIB,
            'oom_delta_immediate': True,
        },
    }
    out.with_suffix(out.suffix + '.summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    return 2 if verdict == 'ABORT' else 0


if __name__ == '__main__':
    raise SystemExit(main())
