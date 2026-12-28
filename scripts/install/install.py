#!/usr/bin/env python3 -I
"""InterLLM user-local installer (no sudo, no system packages, no Docker, no service manager).

  ./install.sh [--dry-run] [--no-model] [--no-llama] [--skip-frontend] [--yes]

Steps (each idempotent and resumable; a finished step is recorded and skipped, a changed input redoes it):
  1 detect   OS, CPU, RAM, disk, GPU hints, toolchain, unprivileged user namespaces            (reports what is missing; installs nothing)
  2 layout   private XDG directories (INTERLLM_HOME=<dir> relocates all of them)
  3 venv     application-owned virtualenv from the HASH-LOCKED requirements (--require-hashes)
  4 ui       frontend build from the lockfile with install scripts disabled
  5 runtime  a READ-ONLY, versioned copy of backend + UI + scripts under <data>/app/<version>-<digest>/ and an atomically switched `current` link,
             so a project that edits your checkout can never change the code that is running
  6 llama    pinned llama.cpp build into the data directory (skipped when absent toolchain or --no-llama)
  7 model    checksum-pinned model download (skipped with --no-model; resumable via a .part file)
Nothing is piped from the network into a shell; every download is verified against a pinned SHA-256 before it is made visible."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "local"))
from layout import Layout  # noqa: E402

MIN_PY = (3, 12)
MIN_NODE = (20, 19)        # Vite 7 needs Node 20.19+ or 22.12+; any newer major also works
COPY = ("scripts/local", "backend/app", "backend/publisher", "backend/runner", "backend/requirements.lock", "scripts/model", "scripts/model_sandbox.py", "VERSION", "LICENSE")
SKIP_PARTS = {"__pycache__", ".pytest_cache", "node_modules", ".git", ".venv", "tests"}
MODEL_BYTES = 1_117_320_768


def say(msg=""): print(msg, flush=True)


def tree_digest(files: list[Path], base: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(str(f.relative_to(base)).encode() + b"\0"); h.update(f.read_bytes() if f.is_file() else b"")
    return h.hexdigest()


def collect(base: Path) -> list[Path]:
    out: list[Path] = []
    for item in COPY:
        p = base / item
        if p.is_file(): out.append(p)
        elif p.is_dir():
            for dp, dn, fn in os.walk(p, followlinks=False):
                dn[:] = [d for d in dn if d not in SKIP_PARTS and not os.path.islink(os.path.join(dp, d))]
                out += [Path(dp) / f for f in fn if not os.path.islink(os.path.join(dp, f)) and not f.endswith((".pyc", ".pyo"))]
    out += [p for p in (base / "frontend" / "dist").rglob("*") if p.is_file() and not p.is_symlink()] if (base / "frontend" / "dist").is_dir() else []
    return out


def detect(env=os.environ) -> dict:
    """Facts only. Nothing is changed."""
    def has(n): return shutil.which(n, path="/usr/bin:/bin:/usr/local/bin:" + env.get("PATH", "")) is not None
    mem_kib = 0
    try: mem_kib = int([l for l in open("/proc/meminfo") if l.startswith("MemTotal")][0].split()[1])
    except (OSError, IndexError, ValueError): pass
    gpu = [n for n in ("nvidia-smi", "rocminfo", "vulkaninfo") if has(n)]
    ns = False
    try: ns = open("/proc/sys/kernel/unprivileged_userns_clone").read().strip() != "0" if os.path.exists("/proc/sys/kernel/unprivileged_userns_clone") else os.path.exists("/proc/self/ns/user")
    except OSError: pass
    L = Layout.resolve(env); anchor = L.data
    while not anchor.exists() and anchor != anchor.parent: anchor = anchor.parent
    free = shutil.disk_usage(anchor).free
    return {"os": platform.system(), "distro": _distro(), "arch": platform.machine(), "cpus": os.cpu_count() or 1, "ram_mib": mem_kib // 1024, "free_disk_mib": free // (1 << 20), "gpu_tools": gpu,
            "python": ".".join(map(str, sys.version_info[:3])), "python_ok": sys.version_info >= MIN_PY, "git": has("git"), "node": has("node") and node_ok(), "node_version": node_version(), "npm": has("npm"), "cmake": has("cmake"),
            "cxx": has("g++") or has("c++") or has("clang++"), "uv": has("uv"), "bwrap": has("bwrap"), "bwrap_works": bwrap_works() if has("bwrap") else False, "user_namespaces": ns,
            "folder_dialog": [n for n in ("zenity", "kdialog") if has(n)], "port_8100_free": port_free(int(env.get("INTERLLM_PORT", "8100") or 8100)), "docker_used_by_installer": False}


def node_version() -> str:
    try: return subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=10).stdout.strip().lstrip("v")
    except (OSError, subprocess.SubprocessError): return ""


def node_ok() -> bool:
    v = node_version()
    try: parts = tuple(int(x) for x in v.split(".")[:2])
    except ValueError: return False
    return parts >= MIN_NODE


def bwrap_works() -> bool:
    """True only if an unprivileged sandbox can really be created here (the model is never started without one)."""
    try: return subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "/usr/bin/true"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError): return False


def port_free(port: int) -> bool:
    import socket
    with socket.socket() as s: s.settimeout(0.5); return s.connect_ex(("127.0.0.1", port)) != 0


ADVICE = {
    "arch": "sudo pacman -S --needed {pkgs}",
    "manjaro": "sudo pacman -S --needed {pkgs}",
    "endeavouros": "sudo pacman -S --needed {pkgs}",
    "debian": "sudo apt install {pkgs}", "ubuntu": "sudo apt install {pkgs}", "linuxmint": "sudo apt install {pkgs}", "pop": "sudo apt install {pkgs}",
    "fedora": "sudo dnf install {pkgs}", "rhel": "sudo dnf install {pkgs}", "centos": "sudo dnf install {pkgs}", "rocky": "sudo dnf install {pkgs}", "almalinux": "sudo dnf install {pkgs}",
    "opensuse-tumbleweed": "sudo zypper install {pkgs}", "opensuse-leap": "sudo zypper install {pkgs}"}
PKGS = {   # tool -> package name per package manager family
    "python": {"pacman": "python", "apt": "python3 python3-venv", "dnf": "python3", "zypper": "python3"},
    "node": {"pacman": "nodejs npm", "apt": "nodejs npm", "dnf": "nodejs npm", "zypper": "nodejs npm"},
    "git": {"pacman": "git", "apt": "git", "dnf": "git", "zypper": "git"},
    "cmake": {"pacman": "cmake", "apt": "cmake", "dnf": "cmake", "zypper": "cmake"},
    "cxx": {"pacman": "base-devel", "apt": "build-essential", "dnf": "gcc-c++ make", "zypper": "gcc-c++ make"},
    "bwrap": {"pacman": "bubblewrap", "apt": "bubblewrap", "dnf": "bubblewrap", "zypper": "bubblewrap"}}


def advice(facts: dict, args) -> list[str]:
    """What is missing and the exact command for this distribution. The installer never runs it (no sudo, no silent system changes)."""
    need = []
    if not facts["python_ok"]: need.append("python")
    if not args.skip_frontend and not (facts["node"] and facts["npm"]): need.append("node")
    if not args.no_llama:
        for k in ("git", "cmake", "cxx"):
            if not facts[k]: need.append(k)
    if not facts["bwrap"]: need.append("bwrap")
    if not need: return []
    cmd = ADVICE.get(facts["distro"]); fam = ("pacman" if "pacman" in (cmd or "") else "apt" if "apt" in (cmd or "") else "dnf" if "dnf" in (cmd or "") else "zypper") if cmd else None
    out = []
    labels = {"python": f"Python {MIN_PY[0]}.{MIN_PY[1]}+ (found {facts['python']})", "node": f"Node.js {MIN_NODE[0]}.{MIN_NODE[1]}+ with npm (found {facts['node_version'] or 'none'})", "git": "git", "cmake": "cmake", "cxx": "a C++ compiler", "bwrap": "bubblewrap"}
    out += [f"  missing: {labels[k]}" for k in need]
    if cmd: out.append("  install with your package manager (run it yourself):  " + cmd.format(pkgs=" ".join(PKGS[k][fam] for k in need)))
    else: out.append("  install them with your distribution's package manager (names: python3, nodejs, npm, git, cmake, a C++ compiler, bubblewrap)")
    return out


def _distro() -> str:
    try:
        d = dict(l.rstrip().split("=", 1) for l in open("/etc/os-release") if "=" in l); return d.get("ID", "linux").strip('"')
    except OSError: return "linux"


def plan(facts: dict, args) -> list[tuple[str, str, bool]]:
    """(step, description, runnable) for the chosen options."""
    steps = [("detect", "inspect this machine", True), ("layout", "create private application directories", True)]
    steps.append(("venv", "create the virtualenv from backend/requirements.lock with hash checking", facts["python_ok"]))
    if not args.skip_frontend: steps.append(("ui", "build the web interface from the lockfile (scripts disabled)", facts["node"] and facts["npm"]))   # node already includes the version check
    steps.append(("runtime", "install the read-only versioned runtime and switch `current`", True))
    if not args.no_llama: steps.append(("llama", "build the pinned llama.cpp server (several minutes)", facts["git"] and facts["cmake"] and facts["cxx"]))
    if not args.no_model: steps.append(("model", f"download the pinned model (~{MODEL_BYTES // 10**6} MB) and verify its SHA-256", True))
    return steps


def require_space(facts: dict, args):
    need = 600 + (0 if args.no_model else MODEL_BYTES // (1 << 20)) + (0 if args.no_llama else 1500)
    if facts["free_disk_mib"] < need: sys.exit(f"not enough free disk space: need about {need} MiB, have {facts['free_disk_mib']} MiB")


def run(cmd, **kw):
    r = subprocess.run(cmd, **kw)
    if r.returncode != 0: sys.exit(f"step failed: {' '.join(map(str, cmd[:3]))} (exit {r.returncode})")


def clean_env(L: Layout, extra=None) -> dict:
    e = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": os.environ.get("HOME", str(L.data)), "LANG": "C.UTF-8", "AGENT_DATA_DIR": str(L.data), "TMPDIR": str(L.cache)}
    if extra: e.update(extra)
    return e


def step_venv(L: Layout, stamp: dict):
    lock = ROOT / "backend" / "requirements.lock"; digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    if stamp.get("venv") == digest and (L.venv / "bin" / "python").exists(): return say("  venv: up to date")
    tool = shutil.which("uv", path=os.environ.get("PATH", ""))
    if not (L.venv / "bin" / "python").exists():
        run([tool, "venv", "--python", sys.executable, str(L.venv)] if tool else [sys.executable, "-m", "venv", str(L.venv)])
    py = str(L.venv / "bin" / "python")
    run([tool, "pip", "install", "--python", py, "--only-binary", ":all:", "--require-hashes", "--no-deps", "-r", str(lock)] if tool else [py, "-m", "pip", "install", "--only-binary", ":all:", "--require-hashes", "--no-deps", "--disable-pip-version-check", "-r", str(lock)])
    stamp["venv"] = digest


def step_ui(L: Layout, stamp: dict):
    fe = ROOT / "frontend"
    sources = [x for x in (fe / "src").rglob("*") if x.is_file()] + [x for x in fe.iterdir() if x.is_file()]
    key = tree_digest(sources, fe)
    if stamp.get("ui") == key and (fe / "dist" / "index.html").exists(): return say("  ui: up to date")
    paths = [str(Path(shutil.which(tool)).parent) for tool in ("node", "npm")]
    buildenv = clean_env(L, {"PATH": ":".join(dict.fromkeys(paths)) + ":/usr/bin:/bin:/usr/local/bin"})
    run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=fe, env=buildenv); run(["npm", "run", "build"], cwd=fe, env=buildenv); stamp["ui"] = key


def step_runtime(L: Layout, stamp: dict) -> Path:
    if not (ROOT / "frontend" / "dist" / "index.html").exists(): say("  note: no built web interface found; the API will run without a UI")
    files = collect(ROOT); ver = (ROOT / "VERSION").read_text().strip(); target = L.apps / f"{ver}-{tree_digest(files, ROOT)[:12]}"
    if not target.exists():
        tmp = L.apps / f".{target.name}.partial"; shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(mode=0o700)
        for f in files:
            dst = tmp / f.relative_to(ROOT); dst.parent.mkdir(parents=True, exist_ok=True, mode=0o755); shutil.copyfile(f, dst, follow_symlinks=False)
            os.chmod(dst, 0o555 if os.access(f, os.X_OK) else 0o444)
        for dp, dn, _ in os.walk(tmp, topdown=False):
            for d in dn: os.chmod(os.path.join(dp, d), 0o555)
        os.chmod(tmp, 0o555); os.rename(tmp, target)
    link = L.apps / ".current.new"
    try: link.unlink()
    except FileNotFoundError: pass
    link.symlink_to(target.name); os.replace(link, L.current)                       # atomic switch; the previous version stays for rollback
    stamp["runtime"] = target.name; return target


def step_llama(L: Layout, stamp: dict):
    if (L.llama / "src" / "build" / "bin" / "llama-server").exists(): return say("  llama: already built")
    run(["sh", str(ROOT / "scripts" / "model" / "build_llama.sh")], env=clean_env(L))


def step_model(L: Layout, stamp: dict):
    run([sys.executable, "-I", str(ROOT / "scripts" / "model" / "install_model.py")], env=clean_env(L))


def prune_old(L: Layout, keep=2):
    cur = L.runtime_dir().name; old = sorted([p for p in L.apps.iterdir() if p.is_dir() and not p.is_symlink() and p.name != cur and not p.name.startswith(".")], key=lambda p: p.stat().st_mtime, reverse=True)
    for p in old[max(keep - 1, 0):]:
        for dp, dn, fn in os.walk(p): os.chmod(dp, 0o700)
        shutil.rmtree(p)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="install.sh", description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--no-model", action="store_true"); ap.add_argument("--no-llama", action="store_true")
    ap.add_argument("--skip-frontend", action="store_true"); ap.add_argument("--yes", action="store_true"); ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if os.geteuid() == 0: sys.exit("do not run the installer as root: InterLLM installs for your own user and never needs sudo")
    L = Layout.resolve(); facts = detect(); steps = plan(facts, args)
    if args.json: print(json.dumps({"facts": facts, "steps": [{"step": s, "what": d, "can_run": r} for s, d, r in steps], "layout": {k: str(getattr(L, k)) for k in ("config", "data", "state", "cache")}}, indent=1)); return 0
    say(f"InterLLM installer - version {(ROOT / 'VERSION').read_text().strip()}"); say(f"  system   {facts['distro']} {facts['arch']}, {facts['cpus']} CPUs, {facts['ram_mib']} MiB RAM, {facts['free_disk_mib']} MiB free")
    say(f"  tools    python {facts['python']}{'' if facts['python_ok'] else ' (need >= 3.12)'}, node {facts['node_version'] or 'missing'}{'' if facts['node'] or not facts['node_version'] else ' (too old)'}, npm={facts['npm']}, git={facts['git']}, cmake={facts['cmake']}, c++={facts['cxx']}")
    say(f"  safety   bubblewrap={facts['bwrap']}, sandbox can be created here={facts['bwrap_works']}, folder dialog={', '.join(facts['folder_dialog']) or 'none (use ./interllm add-project DIR)'}, port free={facts['port_8100_free']}, gpu hints={facts['gpu_tools'] or 'none'}")
    say(f"  install  config {L.config}\n           data   {L.data}\n           state  {L.state}"); say("Plan:")
    for s, d, ok in steps: say(f"  [{'run ' if ok else 'SKIP'}] {s:8} {d}" + ("" if ok else "   <- a required tool is missing"))
    todo = advice(facts, args)
    if todo: say("\nMissing prerequisites (the installer never installs system packages for you):"); [say(x) for x in todo]
    missing = [s for s, _, ok in steps if not ok and s in ("venv", "ui")]
    if missing: say(f"\nCannot continue: required tool(s) missing for {', '.join(missing)}. Nothing was installed."); return 2
    if not facts["bwrap"] or not facts["bwrap_works"]:
        say("\nWARNING: bubblewrap is missing or cannot create an unprivileged sandbox here. The local model will NOT start without it (there is no unsafe fallback)."
            + ("" if facts["user_namespaces"] else " Unprivileged user namespaces appear to be disabled on this kernel."))
    if not facts["port_8100_free"]: say("WARNING: the API port is already in use; set INTERLLM_PORT to another port before ./interllm start.")
    if args.dry_run: say("\n--dry-run: nothing was changed."); return 0
    if not args.no_llama and not dict((s, ok) for s, _, ok in steps)["llama"]: sys.exit("Missing build tools. Install cmake, git and a C++ compiler first.")
    require_space(facts, args)
    if not args.yes and sys.stdin.isatty() and input("Proceed? [y/N] ").strip().lower() not in ("y", "yes"): say("cancelled; nothing was changed."); return 1
    L.ensure(); stamp = json.loads(L.install_stamp.read_text()) if L.install_stamp.exists() else {}
    for name, fn in (("venv", step_venv), ("ui", step_ui)):
        if any(s == name and ok for s, _, ok in steps): say(f"[{name}]"); fn(L, stamp); _save(L, stamp)
    say("[runtime]"); step_runtime(L, stamp); _save(L, stamp); prune_old(L)
    for name, fn in (("llama", step_llama), ("model", step_model)):
        entry = [(s, ok) for s, _, ok in steps if s == name]
        if entry and entry[0][1]: say(f"[{name}]"); fn(L, stamp); _save(L, stamp)
        elif entry: say(f"[{name}] skipped: a required tool is missing (install a C++ toolchain, cmake and git, then re-run ./install.sh)")
    cfg = L.read_config(); cfg.update({"version": (ROOT / "VERSION").read_text().strip(), "mode": cfg.get("mode", "standard"), "installed_at": cfg.get("installed_at", int(time.time()))}); L.write_config(cfg)
    if L.approvers.exists(): say("\nUpdated. Your accounts, approval key, projects and models were kept. If InterLLM is running, apply the update with:\n  ./interllm restart")
    else: say("\nInstalled. Next:\n  ./interllm init            create your first account (hidden password prompt)\n  ./interllm add-project DIR add a project (or ./interllm pick-project for a folder dialog)\n  ./interllm start           then open http://127.0.0.1:8100")
    return 0


def _save(L: Layout, stamp: dict):
    tmp = L.state / "install.json.tmp"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f: json.dump(stamp, f, indent=1)
    os.replace(tmp, L.install_stamp)


if __name__ == "__main__": sys.exit(main())
