#!/usr/bin/env python3
"""Standard-mode service manager (runs from the installed read-only runtime; starts and stops ONLY processes it recorded by PID).

  up | down | status | health | logs [NAME]        services: publisher, model (sandboxed when bubblewrap works), api (http://127.0.0.1:8100)
No Docker, no sudo, no network exposure: the API binds 127.0.0.1 only and the model has no TCP listener at all when sandboxed."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from layout import Layout  # noqa: E402

PORT = int(os.environ.get("INTERLLM_PORT", "8100"))
NAMES = ("publisher", "model", "api", "desktop")


def pidfile(L, n): return L.run / f"{n}.pid"


def identity(pid):
    if type(pid) is not int or pid <= 1: raise ValueError("invalid pid")
    proc = Path("/proc") / str(pid)
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    if proc.stat().st_uid != os.getuid() or fields[0] == "Z":
        raise ValueError("inactive or unrelated process")
    return [pid, fields[19], int(fields[3]), Path("/proc/sys/kernel/random/boot_id").read_text().strip()]


def pid_of(L, n):
    try:
        record = json.loads(pidfile(L, n).read_text())
        pid = record[0]
        if record == identity(pid) and record[2] == pid: return pid
    except (OSError, ValueError, IndexError, KeyError, TypeError):
        return None


def port_open(p):
    s = socket.socket(); s.settimeout(0.5)
    try: return s.connect_ex(("127.0.0.1", p)) == 0
    finally: s.close()


def runtime_python(L): return str(L.venv / "bin" / "python")


def prepare(L: Layout):
    L.ensure(); L.run.chmod(0o700); key = L.config / "channel.key"
    if not key.exists():
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(os.urandom(48))
    (L.data / "model-run").mkdir(exist_ok=True, mode=0o700)


def sandbox_ok(rt: Path) -> bool:
    mod = rt / "scripts" / "model_sandbox.py"
    if os.environ.get("INTERLLM_MODEL_SANDBOX") == "off" or not mod.exists(): return False
    r = subprocess.run(["/usr/bin/python3", "-I", "-B", str(mod), "check"], capture_output=True, env={"PATH": "/usr/bin:/bin"}); return r.returncode == 0


def spawn(L, name, args, env, cwd):
    L.logs.mkdir(parents=True, exist_ok=True, mode=0o700); f = open(L.logs / f"{name}.log", "ab"); os.chmod(L.logs / f"{name}.log", 0o600)
    p = subprocess.Popen(args, cwd=cwd, env=env, stdout=f, stderr=f, stdin=subprocess.DEVNULL, start_new_session=True)
    pidfile(L, name).write_text(json.dumps(identity(p.pid))); return p


def up(L: Layout) -> int:
    if not L.installed(): sys.exit("InterLLM is not installed yet: run ./install.sh")
    if not L.approvers.exists(): sys.exit("first-run setup is not finished: run ./interllm init")
    rt = L.runtime_dir(); prepare(L); py = runtime_python(L); sb = sandbox_ok(rt); env = {**L.service_env(sandbox=sb), "PYTHONPATH": str(rt / "backend")}
    import shutil
    if not pid_of(L, "api") and port_open(PORT):
        sys.exit(f"Port {PORT} is in use. Stop the other service or set INTERLLM_PORT.")
    if os.environ.get("INTERLLM_MODEL_SANDBOX") != "off":
        # Even on hosts where namespaces fail, never send data to another local TCP service.
        env["AGENT_MODEL_ENDPOINT"] = "unix://" + str(L.data / "model-run" / "model.sock")
    desktop = rt / "scripts/local/desktop.py"
    if desktop.is_file() and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and any(shutil.which(n, path="/usr/bin") for n in ("zenity", "kdialog")):
        if not pid_of(L, "desktop"):
            gui = {**env, "INTERLLM_USER_HOME": os.environ["HOME"]}
            for k in ("DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"):
                if k in os.environ: gui[k] = os.environ[k]
            (L.run / "choose").unlink(missing_ok=True)
            spawn(L, "desktop", [py, "-B", str(desktop)], gui, rt / "backend")
        env["INTERLLM_PICKER"] = "1"
    if not pid_of(L, "publisher"): spawn(L, "publisher", [py, "-B", "-m", "publisher", "serve"], env, rt / "backend")
    llama = L.llama / "src" / "build" / "bin"
    if not (pid_of(L, "model") or model_up(L, sb)):
        if not (llama / "llama-server").exists() or not any(L.models.glob("*.gguf")): print("NOTE: no model installed yet (run ./install.sh without --no-model); the UI will show the model as unavailable")
        elif sb: spawn(L, "model", ["/usr/bin/python3", "-I", "-B", str(rt / "scripts" / "model_sandbox.py"), "exec", str(llama), str(L.models), str(L.data / "model-run"), "--detach"], {"PATH": "/usr/bin:/bin"}, rt)
        else: print("NOTE: bubblewrap is unavailable, so the model is NOT started (it is never run unsandboxed unless INTERLLM_MODEL_SANDBOX=off is set explicitly)") if os.environ.get("INTERLLM_MODEL_SANDBOX") != "off" else spawn(L, "model", [str(llama / "llama-server"), "--models-dir", str(L.models), "--models-max", "1", "--host", "127.0.0.1", "--port", "8089", "-c", "4096", "-np", "1", "--no-webui"], {"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": str(llama)}, rt)
    if not pid_of(L, "api"):
        if port_open(PORT): sys.exit(f"127.0.0.1:{PORT} is already in use by something else (not started by InterLLM); stop it or set INTERLLM_PORT")
        spawn(L, "api", [py, "-B", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "127.0.0.1", "--port", str(PORT), "--no-server-header"], env, rt / "backend")
    for _ in range(80):
        if port_open(PORT) and pid_of(L, "api") and pid_of(L, "publisher") and (L.run / "publisher.sock").is_socket(): break
        if not pid_of(L, "publisher") or not pid_of(L, "api"): break
        time.sleep(0.25)
    if not (port_open(PORT) and pid_of(L, "api") and pid_of(L, "publisher") and (L.run / "publisher.sock").is_socket()):
        down(L)
        sys.exit(f"API or publisher did not start. See {L.logs}")
    print(f"InterLLM is running: http://127.0.0.1:{PORT}/   (model: {'private socket requested' if sb else 'unavailable or unsandboxed'}; logs: {L.logs})"); return 0


def model_up(L, sb):
    try:
        if sb:
            s = socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect(str(L.data / "model-run" / "model.sock")); s.close(); return True
        return os.environ.get("INTERLLM_MODEL_SANDBOX") == "off" and port_open(8089)
    except OSError: return False


def descendants(pid: int) -> list[int]:
    """Every process below `pid` (the sandbox runs its payload in a child session, so killing only our process group would leave it behind)."""
    kids: dict[int, list[int]] = {}
    for d in os.listdir("/proc"):
        if not d.isdigit(): continue
        try: ppid = int(open(f"/proc/{d}/stat").read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError): continue
        kids.setdefault(ppid, []).append(int(d))
    out, todo = [], [pid]
    while todo:
        for k in kids.get(todo.pop(), []): out.append(k); todo.append(k)
    return out


def orphan_sandboxes(L: Layout) -> list[int]:
    """Our own model sandbox processes that no pid file points at any more (the supervising process was killed; the detached sandbox keeps running).
    Positive identification only: same user, executable is bwrap, and its command line names THIS installation's private model-run directory."""
    mark = str(L.data / "model-run").encode(); me = os.getuid(); found = []
    for d in os.listdir("/proc"):
        if not d.isdigit(): continue
        try:
            proc = Path("/proc") / d
            if proc.stat().st_uid != me or os.path.basename(os.readlink(proc / "exe")) != "bwrap": continue
            if mark in (proc / "cmdline").read_bytes(): found.append(int(d))
        except (OSError, ValueError): continue
    return found


def down(L: Layout) -> int:
    if not pid_of(L, "model"):
        for orphan in orphan_sandboxes(L):
            below = []
            for child in descendants(orphan):
                try: below.append(identity(child))
                except (ValueError, OSError): pass
            for sig in (signal.SIGTERM, signal.SIGKILL):
                for pid in [orphan] + [r[0] for r in below]:
                    try: os.kill(pid, sig)
                    except OSError: pass
                time.sleep(1.0 if sig == signal.SIGTERM else 0.3)
            print("stopped orphaned model sandbox", orphan)
    for n in ("api", "desktop", "model", "publisher"):
        pid = pid_of(L, n)
        if pid:
            below = []
            for child in descendants(pid):
                try: below.append(identity(child))
                except (ValueError, OSError): pass
            def stop_child(record, sig):
                try:
                    if identity(record[0]) == record: os.kill(record[0], sig)
                except (ValueError, OSError): pass
            for sig, wait in ((signal.SIGTERM, 50), (signal.SIGKILL, 30)):         # a sandbox's init may ignore SIGTERM: escalate, then verify it is really gone
                if pid_of(L, n) != pid: break
                try: os.killpg(pid, sig)
                except OSError: pass
                for k in below:
                    stop_child(k, sig)
                for _ in range(wait):
                    if not pid_of(L, n): break
                    time.sleep(0.1)
                if not pid_of(L, n): break
            for k in below:
                stop_child(k, signal.SIGKILL)
            if pid_of(L, n): print(f"WARNING: {n} (pid {pid}) did not stop"); return 1
            print("stopped", n)
        pidfile(L, n).unlink(missing_ok=True)
    return 0


def status(L: Layout) -> int:
    sb = sandbox_ok(L.runtime_dir()) if L.installed() else False
    print(f"installed   {'yes ' + L.runtime_dir().name if L.installed() else 'no'}")
    for n in NAMES: print(f"{n:10}  {'running (pid %d)' % pid_of(L, n) if pid_of(L, n) else 'stopped'}")
    print(f"api port    {PORT}: {'open' if port_open(PORT) else 'closed'}"); print(f"model       {'up' if model_up(L, sb) else 'down'} ({'sandboxed' if sb else 'no sandbox available'})"); return 0


def health(L: Layout) -> int:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{PORT}/api/auth/status", timeout=3) as r: print(r.read().decode()[:600]); return 0
    except Exception as e: print("unhealthy:", type(e).__name__); return 1


def logs(L: Layout, name: str | None) -> int:
    for n in ([name] if name in NAMES else NAMES):
        p = L.logs / f"{n}.log"
        if p.exists():
            print(f"== {n} =="); print("".join(p.read_text(errors="replace").splitlines(True)[-40:]))
    return 0


def main(a):
    L = Layout.resolve(); cmd = a[0] if a else ""
    f = {"up": up, "down": down, "status": status, "health": health}.get(cmd)
    if cmd == "logs": return logs(L, a[1] if len(a) > 1 else None)
    if not f: sys.exit(__doc__)
    return f(L)


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
