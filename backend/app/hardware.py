"""Measured host facts and conservative resource defaults. Nothing here is hardcoded to a
particular machine; every value is read from the running system at call time."""
from __future__ import annotations

import os
import platform
import shutil
import socket
from pathlib import Path


def _meminfo() -> dict:
    out = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            out[k] = int(v.split()[0]) // 1024        # MiB
    except (OSError, ValueError, IndexError):
        pass
    return out


def _cpu_info() -> dict:
    model, flags, cores = "", set(), set()
    try:
        phys = core = None
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            k, _, v = line.partition(":"); k, v = k.strip(), v.strip()
            if k == "model name" and not model: model = v
            elif k == "flags" and not flags: flags = set(v.split())
            elif k == "physical id": phys = v
            elif k == "core id": core = v
            elif not k and phys is not None and core is not None: cores.add((phys, core))
    except OSError:
        pass
    logical = os.cpu_count() or 1
    return {"model": model, "logical": logical, "physical": len(cores) or logical,
            "avx2": "avx2" in flags, "avx512": any(f.startswith("avx512") for f in flags), "fma": "fma" in flags}


def _gpus() -> list[dict]:
    found = []
    drm = Path("/sys/class/drm")
    try:
        for card in sorted(drm.glob("card[0-9]")):
            vendor = (card / "device/vendor").read_text().strip() if (card / "device/vendor").exists() else ""
            vram = card / "device/mem_info_vram_total"
            found.append({"vendor_id": vendor, "dedicated_vram_mib": int(vram.read_text()) // 2**20 if vram.exists() else None})
    except OSError:
        pass
    return found


def _os_release() -> dict:
    out = {}
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            k, _, v = line.partition("=")
            if k in ("ID", "VERSION_ID", "PRETTY_NAME"): out[k.lower()] = v.strip('"')
    except OSError:
        pass
    return out


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as s:
        try: s.bind((host, port)); return True
        except OSError: return False


def detect(data_dir: str | os.PathLike = ".") -> dict:
    mi = _meminfo()
    try: du = shutil.disk_usage(str(data_dir)); disk = {"total_gib": round(du.total / 2**30, 1), "free_gib": round(du.free / 2**30, 1)}
    except OSError: disk = {"total_gib": None, "free_gib": None}
    cg2 = Path("/sys/fs/cgroup/cgroup.controllers").exists()
    userns = None
    try: userns = int(Path("/proc/sys/user/max_user_namespaces").read_text()) > 0
    except (OSError, ValueError): pass
    return {
        "arch": platform.machine(), "kernel": platform.release(), "os": _os_release(),
        "cpu": _cpu_info(),
        "ram_total_mib": mi.get("MemTotal"), "ram_available_mib": mi.get("MemAvailable"),
        "swap_total_mib": mi.get("SwapTotal"), "gpus": _gpus(), "disk": disk,
        "cgroup_v2": cg2, "user_namespaces": userns,
        "tools": {t: bool(shutil.which(t)) for t in ("bwrap", "docker", "git", "node", "zenity", "kdialog", "chromium")},
        "port_8100_free": port_free(8100),
    }


def recommend(hw: dict) -> dict:
    """Conservative profile from measured values. The model needs roughly its file size plus context cache;
    we only admit a profile when it fits inside *available* memory with a fixed reserve for the desktop."""
    avail = hw.get("ram_available_mib") or 0
    total = hw.get("ram_total_mib") or 0
    reserve = max(2048, int(total * 0.25))
    budget = max(0, avail - reserve)
    cpu = hw["cpu"]
    threads = max(1, min(cpu["physical"], cpu["logical"] - 1 if cpu["logical"] > 2 else cpu["logical"]))
    if budget >= 6500: ctx, tier = 8192, "large"
    elif budget >= 3000: ctx, tier = 4096, "standard"
    elif budget >= 1800: ctx, tier = 2048, "small"
    else: ctx, tier = 0, "insufficient"
    return {"tier": tier, "threads": threads, "batch": 256 if budget < 6500 else 512, "context": ctx,
            "max_concurrent_tasks": 1 if budget < 12000 else 2, "memory_budget_mib": budget, "reserve_mib": reserve,
            "min_free_mem_mib": reserve, "note": "estimate derived from current MemAvailable; not a benchmark"}


def admission(hw: dict | None = None, need_mib: int = 0) -> dict:
    """Decide whether a job may start right now."""
    hw = hw or detect()
    rec = recommend(hw)
    avail = hw.get("ram_available_mib") or 0
    ok = rec["tier"] != "insufficient" and avail - need_mib >= rec["reserve_mib"]
    return {"admit": bool(ok), "available_mib": avail, "reserve_mib": rec["reserve_mib"],
            "reason": "" if ok else f"only {avail} MiB available; {rec['reserve_mib']} MiB is kept free for the desktop"}
