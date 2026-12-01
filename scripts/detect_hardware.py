#!/usr/bin/env python3
"""detect_hardware.py — read-only hardware probe + engine build recommendation (stdlib only, no side effects).

Usage:
  python3 scripts/detect_hardware.py            # human-readable summary + recommendation
  python3 scripts/detect_hardware.py --json     # full probe + recommendation (machine readable)
  python3 scripts/detect_hardware.py --backend  # prints only the recommended backend

Recommendation policy (MiniV, 2026-12):
  Vulkan  = official / measured reference on MiniV (AMD Radeon 8050S + RADV). Default for AMD GPUs with a Vulkan ICD.
  CUDA    = fastest path on NVIDIA when the CUDA toolkit (nvcc) is present. Supported, not measured by us.
  Vulkan  = also valid on NVIDIA / Intel GPUs when the driver exposes a Vulkan ICD. Not measured by us.
  Metal   = macOS Apple GPUs. Experimental, not measured by us.
  CPU     = fallback everywhere; verified end-to-end from a clean clone (x86_64 Linux).
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

VENDORS = {"0x1002": "amd", "0x10de": "nvidia", "0x8086": "intel", "0x106b": "apple"}
ICD_HINTS = ("radeon", "nvidia", "intel", "lvp", "lavapipe", "moltenvk", "amd", "radv", "anv", "hasvk", "swiftshader")
MEASURED = "measured on MiniV (AMD Radeon 8050S + RADV Vulkan)"


def _cmd(args: list[str], timeout: int = 6) -> tuple[int, str]:
    try:
        cp = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return cp.returncode, (cp.stdout or "").strip()
    except Exception:
        return 255, ""


def _read(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except Exception:
        return ""


def _meminfo_gb() -> float | None:
    txt = _read("/proc/meminfo")
    if txt:
        for line in txt.splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / 1024 / 1024, 1)
    if sys.platform == "darwin":
        code, out = _cmd(["sysctl", "-n", "hw.memsize"])
        if code == 0 and out.isdigit():
            return round(int(out) / 2**30, 1)
    return None


def _cpu() -> dict[str, object]:
    model = ""
    if Path("/proc/cpuinfo").exists():
        m = re.search(r"model name\s*:\s*(.+)", _read("/proc/cpuinfo"))
        model = m.group(1).strip() if m else ""
    if not model:
        model = platform.processor() or ""
        if not model or model.strip().lower() in ("unknown", "x86_64", "amd64", "arm64", "aarch64"):
            code, out = _cmd(["sysctl", "-n", "machdep.cpu.brand_string"])
            model = out if code == 0 and out else (platform.processor() or platform.machine())
    low = model.lower()
    vendor = "intel" if "intel" in low or "xeon" in low else "amd" if "amd" in low or "ryzen" in low or "epyc" in low else "apple" if "apple" in low or "m1" in low or "m2" in low or "m3" in low or "m4" in low else None
    return {"model": model or platform.machine(), "cores": os.cpu_count(), "vendor": vendor}


def _vendor_from_text(low: str) -> str | None:
    if "nvidia" in low:
        return "nvidia"
    if "amd" in low or "radeon" in low or "ati " in low:
        return "amd"
    if "intel" in low:
        return "intel"
    if "apple" in low:
        return "apple"
    return None


def _gpus_linux() -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    sysfs: dict[str, dict[str, object]] = {}
    try:
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]/device")):
            ven = VENDORS.get(_read(card / "vendor"))
            if not ven:
                continue
            g: dict[str, object] = {"vendor": ven, "name": _read(card / "product_name") or f"{ven} GPU ({card.parent.name})", "source": "sysfs"}
            total = _read(card / "mem_info_vram_total")
            if total.isdigit():
                g["vram_mb"] = round(int(total) / 2**20)
            sysfs.setdefault(ven, g)
    except Exception:
        pass
    code, txt = _cmd(["lspci", "-nn"])
    if code == 0:
        for line in txt.splitlines():
            if not re.search(r"\b(VGA compatible controller|3D controller|Display controller)\b", line):
                continue
            low = line.lower()
            g = {"vendor": _vendor_from_text(low), "name": "", "source": "lspci"}
            m = re.search(r"\[[0-9a-f]{4}\]\s*:\s*(.+)$", line)
            name = m.group(1) if m else re.sub(r"^[^ ]+ ", "", line)
            name = re.sub(r"\s*\[[0-9a-f]{4}:[0-9a-f]{4}\].*$", "", name)
            name = re.sub(r"\s*\((VGA compatible controller|3D controller|Display controller)\)?", "", name).strip(" :")
            g["name"] = name.strip()
            if g["vendor"] in sysfs:
                g["vram_mb"] = sysfs[str(g["vendor"])].get("vram_mb")
                if not name.strip():
                    g["name"] = str(sysfs[str(g["vendor"])]["name"])
            out.append(g)
    if not out:
        out = list(sysfs.values())
    return out


def _gpus_darwin() -> list[dict[str, object]]:
    code, txt = _cmd(["system_profiler", "SPDisplaysDataType", "-json"], 20)
    out: list[dict[str, object]] = []
    if code != 0:
        return [{"vendor": "apple", "name": "Apple GPU", "source": "sysctl"}]
    try:
        data = json.loads(txt)
        for gpu in data.get("SPDisplaysDataType", [{}])[0].get("sppci_models", []):
            ven = gpu.get("spdisplays_vendor", "")
            out.append({"vendor": "apple" if "apple" in ven.lower() or "sppci_vendor_apple" in ven.lower() else ("amd" if "amd" in ven.lower() else "nvidia" if "nvidia" in ven.lower() else "intel" if "intel" in ven.lower() else None), "name": gpu.get("sppci_model", "GPU"), "source": "system_profiler"})
    except Exception:
        out.append({"vendor": "apple", "name": "Apple GPU", "source": "sysctl"})
    return out


def _gpus_windows() -> list[dict[str, object]]:
    code, txt = _cmd(["wmic", "path", "win32_VideoController", "get", "name", "/value"], 15)
    out: list[dict[str, object]] = []
    if code == 0:
        for line in txt.splitlines():
            if line.startswith("Name="):
                name = line[5:].strip()
                low = name.lower()
                vendor = "nvidia" if "nvidia" in low else "amd" if ("amd" in low or "radeon" in low) else "intel" if "intel" in low else None
                out.append({"vendor": vendor, "name": name, "source": "wmic"})
    if not out and shutil.which("nvidia-smi"):
        c2, t2 = _cmd(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], 6)
        if c2 == 0 and t2:
            out.append({"vendor": "nvidia", "name": t2.splitlines()[0].strip(), "source": "nvidia-smi"})
    return out


def _vulkan() -> dict[str, object]:
    icds: list[str] = []
    for d in ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d", "/usr/local/share/vulkan/icd.d", os.path.expanduser("~/.local/share/vulkan/icd.d")):
        p = Path(d)
        if p.is_dir():
            icds += [f.name for f in sorted(p.glob("*.json"))]
    info_devices: list[str] = []
    info_ok = False
    if shutil.which("vulkaninfo"):
        code, txt = _cmd(["vulkaninfo", "--summary"], 15)
        info_ok = code == 0 and "deviceName" in txt
        info_devices = [m.group(1).strip() for m in re.finditer(r"deviceName\s*=\s*(.+)", txt)]
    icd_vendors = sorted({v for name in icds for v, hints in (("amd", ("radeon", "amd", "radv")), ("nvidia", ("nvidia",)), ("intel", ("intel", "anv", "hasvk")), ("apple", ("moltenvk",)), ("software", ("lvp", "lavapipe", "swiftshader"))) if any(h in name.lower() for h in hints)})
    return {"icds": icds, "icd_vendors": icd_vendors, "vulkaninfo_ok": info_ok, "devices": info_devices}


def _cuda() -> dict[str, object]:
    nvcc = shutil.which("nvcc") is not None or Path("/usr/local/cuda/bin/nvcc").exists()
    return {"nvcc": nvcc, "nvidia_smi": shutil.which("nvidia-smi") is not None}


def detect() -> dict[str, object]:
    sysname = platform.system().lower()
    if sysname.startswith("linux"):
        gpus = _gpus_linux()
    elif sysname == "darwin":
        gpus = _gpus_darwin()
    elif sysname.startswith("win"):
        gpus = _gpus_windows()
    else:
        gpus = []
    v = _vulkan()
    if any(g.get("vendor") == "nvidia" for g in gpus) and shutil.which("nvidia-smi"):  # lspci often lacks the marketing name for newer NVIDIA cards
        c, t = _cmd(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], 6)
        if c == 0 and t:
            parts = [p.strip() for p in t.splitlines()[0].split(",")]
            for g in gpus:
                if g.get("vendor") == "nvidia":
                    g["name"] = parts[0]
                    if parts[1].isdigit():
                        g["vram_mb"] = int(parts[1])
    d: dict[str, object] = {
        "os": platform.system(), "kernel": platform.release(), "arch": platform.machine(), "cpu": _cpu(), "ram_gb": _meminfo_gb(),
        "gpus": gpus, "vulkan": v, "cuda": _cuda(),
    }
    d["recommend"] = recommend(d)
    return d


def recommend(d: dict[str, object]) -> dict[str, object]:
    gpus = [g for g in d.get("gpus", []) if isinstance(g, dict) and g.get("vendor")]
    vendors = [g["vendor"] for g in gpus]
    icds = d.get("vulkan", {}).get("icd_vendors", [])
    has_vk = bool(d.get("vulkan", {}).get("vulkaninfo_ok")) or bool({"amd", "nvidia", "intel", "apple"} & set(d.get("vulkan", {}).get("icd_vendors", [])))  # hardware Vulkan only (lavapipe alone does not count)
    cuda = d.get("cuda", {})
    reasons: list[str] = []
    alts: list[dict[str, str]] = []
    backend, confidence, measured = "cpu", "high", "verified e2e from a clean clone (x86_64 Linux)"
    warnings: list[str] = []

    def pick(b: str, c: str, m: str, why: str) -> None:
        nonlocal backend, confidence, measured
        backend, confidence, measured = b, c, m
        reasons.append(why)

    if "nvidia" in vendors:
        if cuda.get("nvcc"):
            pick("cuda", "high", "supported, not measured by us", "NVIDIA GPU + CUDA toolkit (nvcc) detected: CUDA build is the fastest path on NVIDIA")
            alts.append({"backend": "vulkan", "note": "works through the NVIDIA Vulkan ICD; unmeasured" if "nvidia" in icds or has_vk else "needs the NVIDIA Vulkan ICD (libnvidia-vulkan / driver)"})
        elif "nvidia" in icds or has_vk:
            pick("vulkan", "medium", "supported, not measured by us", "NVIDIA GPU with Vulkan ICD detected: Vulkan build runs through the driver's Vulkan implementation")
            alts.append({"backend": "cuda", "note": "install the CUDA toolkit (nvcc) and use --backend cuda for the fastest NVIDIA path"})
        elif cuda.get("nvidia_smi"):
            pick("cpu", "low", "verified e2e", "NVIDIA driver present but no Vulkan ICD or CUDA toolkit found: CPU build is the safe default")
            alts.append({"backend": "vulkan", "note": "install the NVIDIA Vulkan ICD (libnvidia-vulkan) then re-run"})
            alts.append({"backend": "cuda", "note": "install the CUDA toolkit then re-run"})
            warnings.append("NVIDIA GPU detected but no Vulkan ICD / nvcc: the GPU will be unused with the CPU build")
        else:
            pick("vulkan", "low", "supported, not measured by us", "NVIDIA GPU detected; Vulkan build selected, verify the driver exposes a Vulkan ICD")
            warnings.append("could not confirm a Vulkan ICD for the NVIDIA GPU")
    elif "amd" in vendors:
        if "amd" in icds or "radeon" in " ".join(str(i).lower() for i in d.get("vulkan", {}).get("icds", [])) or any("radv" in x.lower() or "radeon" in x.lower() for x in d.get("vulkan", {}).get("devices", [])):
            pick("vulkan", "high", MEASURED, "AMD GPU with RADV Vulkan ICD detected: this is the official MiniV reference configuration")
        elif has_vk:
            pick("vulkan", "medium", MEASURED + " (ICD vendor unconfirmed)", "AMD GPU with a Vulkan installation detected: Vulkan build selected")
        else:
            pick("cpu", "medium", "verified e2e", "AMD GPU detected but no Vulkan ICD found: CPU build is the safe default")
            alts.append({"backend": "vulkan", "note": "install mesa-vulkan-drivers (Debian/Ubuntu) or vulkan-radeon (Arch/Fedora) and re-run — this is the measured reference"})
            warnings.append("AMD GPU detected without Vulkan ICD: install mesa-vulkan-drivers to use the GPU")
    elif "intel" in vendors:
        if "intel" in icds or has_vk:
            pick("vulkan", "medium", "supported, not measured by us", "Intel GPU with Vulkan ICD detected: Vulkan build selected (ANV/HasVk), unmeasured")
        else:
            pick("cpu", "medium", "verified e2e", "Intel GPU detected but no Vulkan ICD found: CPU build is the safe default")
            alts.append({"backend": "vulkan", "note": "install mesa-vulkan-drivers (intel ANV) and re-run; unmeasured"})
    elif "apple" in vendors or (d.get("os") == "Darwin" and not gpus):
        pick("metal", "medium", "experimental, not measured by us", "Apple GPU detected: Metal backend (experimental in this repo, unmeasured)")
        alts.append({"backend": "cpu", "note": "verified fallback"} if not has_vk else {"backend": "vulkan", "note": "MoltenVK ICD present; unmeasured"})
    else:
        pick("cpu", "high", "verified e2e from a clean clone (x86_64 Linux)", "no supported GPU detected: CPU build")
        alts.append({"backend": "vulkan", "note": "if you add a GPU + Vulkan drivers later, re-run with --backend vulkan or auto"})
    if "software" in icds and not ({"amd", "nvidia", "intel", "apple"} & set(icds)):
        warnings.append("only a software Vulkan ICD (lavapipe/swiftshader) was found: no GPU acceleration is available" + ("; use --backend cpu for real work" if backend == "vulkan" else ""))

    ram = d.get("ram_gb")
    if ram and backend == "cpu" and ram < 16:
        warnings.append(f"only {ram} GB RAM: CPU inference with 7B+ models will be slow / may swap")
    elif ram and backend in ("vulkan", "cuda", "metal") and ram < 16:
        warnings.append(f"{ram} GB RAM: iGPU/UMA builds share system memory; small models only")
    return {
        "backend": backend, "confidence": confidence, "measured": measured, "reasons": reasons, "alternatives": alts, "warnings": warnings,
        "build": {"cuda": "-DGGML_CUDA=ON", "vulkan": "-DGGML_VULKAN=ON", "cpu": "-DGGML_NATIVE=ON", "metal": "-DGGML_METAL=ON"}.get(backend, ""),
    }


def _plain(d: dict[str, object]) -> str:
    r = d["recommend"]
    lines = [
        f"os={d['os']} {d['kernel']} arch={d['arch']}",
        f"cpu={d['cpu']['model']} cores={d['cpu']['cores']}",
        f"ram={d.get('ram_gb') or '?'} GB",
    ]
    for g in d["gpus"]:
        lines.append(f"gpu={g.get('vendor', '?')} {g.get('name', '?')} vram_mb={g.get('vram_mb', 'shared/n.a.')} ({g.get('source')})")
    if not d["gpus"]:
        lines.append("gpu=none detected")
    vk = d["vulkan"]
    lines.append(f"vulkan_icds={','.join(vk['icds']) or 'none'}" + (f" vulkaninfo_devices={';'.join(vk['devices'][:3])}" if vk["devices"] else ""))
    lines.append(f"cuda_nvcc={'yes' if d['cuda']['nvcc'] else 'no'} nvidia_smi={'yes' if d['cuda']['nvidia_smi'] else 'no'}")
    lines.append(f"recommended_backend={r['backend']} confidence={r['confidence']} measured={r['measured']}")
    for w in r["reasons"]:
        lines.append(f"  why: {w}")
    for a in r["alternatives"]:
        lines.append(f"  alt: --backend {a['backend']} ({a['note']})")
    for w in r["warnings"]:
        lines.append(f"  warn: {w}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    d = detect()
    if "--backend" in argv:
        print(d["recommend"]["backend"])  # type: ignore[index]
        return 0
    if "--json" in argv:
        print(json.dumps(d, indent=2, default=str))
        return 0
    print(_plain(d))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
