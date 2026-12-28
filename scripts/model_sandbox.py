#!/usr/bin/env python3 -I
"""Run the local model server (llama.cpp router) inside an UNPRIVILEGED bubblewrap sandbox. No sudo, no daemon, no host change.

What the model process can see and do:
  * its own empty home and /tmp (tmpfs); NOT your home, SSH/cloud keys, browser profiles, repositories, approval keys, application data or Docker socket
  * the system /usr read-only, the llama.cpp binaries read-only, the model files read-only
  * NO network: a private network namespace with a loopback device only (it cannot reach the API, other local services, the LAN or the internet)
  * the ONLY way in or out is one Unix socket in a private (0700) run directory, which the API connects to (unix:///.../model.sock)
  * no capabilities, no nested user namespaces, new session, killed when its parent dies, scrubbed environment
Limits (honest): this is Linux namespaces + a read-only view, not a hardware boundary; there is no seccomp filter here and CPU/RAM are not capped (the API's memory
admission and `models-max 1` bound memory). Hosts without bubblewrap or unprivileged user namespaces fall back to plain loopback ONLY when the operator allows it.

  python3 -I -B scripts/model_sandbox.py check
  python3 -I -B scripts/model_sandbox.py exec BIN_DIR MODELS_DIR RUN_DIR [--ctx N] [--threads N] [--detach]     # replaces this process by bwrap(llama-server)
  --detach: do not die with the launching process (a managed background service). Stopping the sandbox (SIGTERM to its pid) ends every process inside it, because
  the sandbox is its own PID namespace; without --detach the model is killed as soon as its parent exits."""
import os, shutil, stat, subprocess, sys
from pathlib import Path

SOCK_NAME = "model.sock"


def bwrap_path() -> str | None:
    p = shutil.which("bwrap", path="/usr/bin:/bin")
    return p if p and os.path.realpath(p).startswith("/usr/") else None


def available() -> tuple[bool, str]:
    """(usable, reason). Actually starts a throwaway sandbox: a binary that exists but cannot create namespaces (disabled userns, containers) is NOT available."""
    b = bwrap_path()
    if not b: return False, "bubblewrap (bwrap) is not installed in /usr"
    try:
        r = subprocess.run([b, "--unshare-user", "--unshare-all", "--die-with-parent", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
                            "--symlink", "usr/bin", "/bin", "--proc", "/proc", "/usr/bin/true"], capture_output=True, timeout=20, env={"PATH": "/usr/bin"})
    except (OSError, subprocess.TimeoutExpired) as e: return False, f"sandbox probe failed ({type(e).__name__})"
    return (r.returncode == 0, "ok" if r.returncode == 0 else "unprivileged user namespaces are unavailable here: " + r.stderr.decode(errors="replace").strip()[:120])


def check_run_dir(run_dir: Path):
    st = os.lstat(run_dir)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077: raise ValueError("run directory must be a real directory owned by you with mode 0700")


def command(bin_dir: Path, models_dir: Path, run_dir: Path, *, ctx: int = 4096, threads: int = 4, die_with_parent: bool = True) -> list[str]:
    b = bwrap_path() or sys.exit("bubblewrap is unavailable")
    for p in (bin_dir, models_dir):
        if not p.is_dir() or p.is_symlink(): raise ValueError(f"{p} must be a real directory")
    check_run_dir(run_dir)
    if not (1 <= int(ctx) <= 131072 and 1 <= int(threads) <= 256): raise ValueError("ctx/threads out of range")
    return [b, "--unshare-user", "--unshare-all", *(["--die-with-parent"] if die_with_parent else []), "--new-session", "--cap-drop", "ALL", "--disable-userns", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64", "--symlink", "usr/bin", "/bin",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home",
            "--ro-bind", str(bin_dir.resolve()), "/opt/llama", "--ro-bind", str(models_dir.resolve()), "/opt/models", "--bind", str(run_dir.resolve()), "/run/model",
            "--setenv", "PATH", "/usr/bin", "--setenv", "LD_LIBRARY_PATH", "/opt/llama", "--setenv", "HOME", "/tmp", "--setenv", "LLAMA_CACHE", "/tmp/cache",
            "/opt/llama/llama-server", "--models-dir", "/opt/models", "--models-max", "1", "--host", f"/run/model/{SOCK_NAME}", "-c", str(int(ctx)), "-np", "1", "-t", str(int(threads)), "--no-webui"]


def endpoint(run_dir: Path) -> str:
    return "unix://" + str(Path(run_dir).resolve() / SOCK_NAME)


def main(a):
    if a[:1] == ["check"]:
        ok, why = available(); print(("available: " if ok else "UNAVAILABLE: ") + why); return 0 if ok else 1
    if a[:1] == ["exec"] and len(a) >= 4:
        opt = lambda n, d: int(a[a.index(n) + 1]) if n in a else d
        ok, why = available()
        if not ok: sys.exit("refusing to start the model unsandboxed from here: " + why)
        run = Path(a[3]); (run / SOCK_NAME).unlink(missing_ok=True)
        os.execv(bwrap_path(), command(Path(a[1]), Path(a[2]), run, ctx=opt("--ctx", 4096), threads=opt("--threads", 4), die_with_parent="--detach" not in a))
    sys.exit(__doc__)


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
