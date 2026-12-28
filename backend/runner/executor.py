"""Docker/gVisor execution. Verification, admission, copied-workspace job, watchdog. Fails closed at every step."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import threading
import time
import uuid
from dataclasses import dataclass, field

from app.safefs import PathError, clean_rel

from . import admission
from .attestation import Attestation, GATES
from .config import IMAGE_ID_RE, SYSTEM_SOCKETS, RunnerConfig
from .contract import TARGETABLE, TEMPLATE_NAMES, ResultResp
from .workspace import Spool
from .spawn import Done

# A GENUINE (stdlib-only, offline) build: byte-compile everything, import-smoke every top-level package/module in a fresh interpreter, then package the
# project into a deterministic zip and report its size/hash. A declared third-party build backend (pyproject [build-system]) cannot run in the offline image and is
# reported as UNAVAILABLE rather than pretended. Prints ONE json line prefixed BUILD-RESULT (also first, so output truncation cannot hide it).
BUILD_DRIVER = r"""
import compileall, hashlib, json, os, subprocess, sys, zipfile
R = {"compile": None, "imports": [], "package": None, "backend": "none declared"}
R["compile"] = bool(compileall.compile_dir('.', quiet=1, maxlevels=20, force=True))
skip = {'tests', 'test', 'build', 'dist', 'venv', '.venv', 'node_modules'}
mods = []
for n in sorted(os.listdir('.')):
    if n.startswith('.') or n in skip: continue
    if os.path.isdir(n) and os.path.exists(os.path.join(n, '__init__.py')) and n.isidentifier(): mods.append(n)
    elif n.endswith('.py') and n[:-3].isidentifier() and not n.startswith('test_') and n not in ('setup.py', 'conftest.py'): mods.append(n[:-3])
for m in mods[:40]:
    try:
        r = subprocess.run([sys.executable, '-B', '-c', 'import ' + m], capture_output=True, text=True, timeout=20); R["imports"].append([m, r.returncode == 0, r.stderr.strip()[-300:]])
    except subprocess.TimeoutExpired: R["imports"].append([m, False, 'import timed out'])
if os.path.exists('pyproject.toml'):
    t = open('pyproject.toml', encoding='utf8', errors='replace').read()
    if '[build-system]' in t: R["backend"] = 'UNAVAILABLE: pyproject declares a build backend that is not present in the offline sandbox image'
files = []
for d, ds, fs in os.walk('.'):
    ds[:] = sorted(x for x in ds if not x.startswith('.') and x not in skip and x != '__pycache__')
    for f in sorted(fs):
        if f.endswith('.py') or f in ('pyproject.toml', 'README.md', 'README.rst', 'requirements.txt'): files.append(os.path.join(d, f)[2:])
os.makedirs('/work/.out', exist_ok=True)
with zipfile.ZipFile('/work/.out/project.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for f in files[:2000]:
        zi = zipfile.ZipInfo(f, (1980, 1, 1, 0, 0, 0)); zi.external_attr = 0o644 << 16; z.writestr(zi, open(f, 'rb').read())
b = open('/work/.out/project.zip', 'rb').read(); R["package"] = {"files": len(files[:2000]), "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()[:16]}
line = "BUILD-RESULT " + json.dumps(R, separators=(',', ':'))[:3500]
print(line); ok = R["compile"] and all(i[1] for i in R["imports"]); sys.exit(0 if ok else 1)
"""
TEMPLATES: dict[str, list[str]] = {
    "python_build": ["python", "-B", "-c", BUILD_DRIVER],
    "python_unittest": ["python", "-B", "-m", "unittest", "discover", "-v"],
    "python_compile": ["python", "-B", "-c", "import compileall,sys;sys.exit(0 if compileall.compile_dir('.',quiet=1,maxlevels=20,force=True) else 1)"],
}
# Runs INSIDE the sandbox: unpack the tar from stdin into the private tmpfs, then exec the fixed template.
BOOT = ("import sys,os,json,tarfile\n"
        "a=json.loads(sys.argv[1]);os.chdir('/work')\n"
        "with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as t: t.extractall('/work',filter='data')\n"
        "os.execvp(a[0],a)")


# ------------------------------------------------------------------ system readers (injectable)
def read_meminfo() -> tuple[int, int]:
    d = {l.split(":")[0]: int(l.split()[1]) // 1024 for l in open("/proc/meminfo")}
    return d["MemAvailable"], d["MemTotal"]


def read_psi() -> tuple[float, float]:
    out = {}
    for l in open("/proc/pressure/memory"):
        k, *rest = l.split(); out[k] = float(dict(x.split("=") for x in rest)["avg10"])
    return out.get("some", 0.0), out.get("full", 0.0)


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""): h.update(c)
    return h.hexdigest()


# ------------------------------------------------------------------ helpers
_HASH_CACHE: dict = {}


def helper_manifest(runsc_path: str) -> dict[str, str]:
    """sha256 of the runtime binary and every helper beside it (gvisor-bin/*). Cached by (dev, ino, size, mtime_ns)."""
    real = os.path.realpath(runsc_path); base = os.path.dirname(real); out = {}
    paths = [real] + sorted(os.path.join(base, "gvisor-bin", n) for n in (os.listdir(os.path.join(base, "gvisor-bin")) if os.path.isdir(os.path.join(base, "gvisor-bin")) else []))
    for p in paths:
        st = os.stat(p); key = (p, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        if key not in _HASH_CACHE: _HASH_CACHE[key] = sha256_file(p)
        out[os.path.relpath(p, base)] = _HASH_CACHE[key]
    return out


def build_tar(files: list[dict], uid: int) -> bytes:
    """Convenience for tests and tiny inputs: same validation as the streaming spool, result held in memory."""
    sp = Spool(tempfile_dir(), uid)
    try:
        for f in files: sp.add(f["path"], f["mode"], f["data"])
        return sp.finish().read()
    finally: sp.close()


def tempfile_dir() -> str:
    import tempfile
    return tempfile.gettempdir()


@dataclass
class Cleanup:
    ok: bool
    attempts: int = 0
    detail: str = ""


@dataclass
class Ticket:
    ex: "Executor"
    task_id: str
    template: str
    cancel: threading.Event = field(default_factory=threading.Event)
    used: bool = False

    def run(self, spool_file, target: str | None, timeout: int) -> ResultResp:
        if self.used: return ResultResp(status="ERROR", detail="ticket already used")
        self.used = True
        try: return self.ex._run_ticket(self, spool_file, target, timeout)
        finally: self.ex._release(self)

    def abandon(self):
        if not self.used:
            self.used = True; self.ex._release(self)


class Executor:
    def __init__(self, cfg: RunnerConfig, spawner, *, meminfo=read_meminfo, psi=read_psi, now=time.time,
                 watchdog_interval: float = 1.0, euid=os.geteuid, kernel=platform.release):
        self.cfg, self.sp, self.meminfo, self.psi, self.now, self.kernel = cfg, spawner, meminfo, psi, now, kernel
        self.watchdog_interval, self.euid = watchdog_interval, euid
        self.lock = threading.Lock()
        self._view: tuple[float, dict] | None = None
        self._att: dict | None = None
        self.reconciled = False
        self.jobs: dict[str, dict] = {}           # container name -> {"task_id","started"}   (ownership tracking)
        self.tickets: dict[str, Ticket] = {}      # task_id -> active ticket (cancellation)
        self.cleanup_failures: dict[str, str] = {}

    # ---------------------------------------------------------------- docker helpers
    def dk(self, *args: str) -> list[str]:
        return [self.cfg.docker_bin, "--host", "unix://" + self.cfg.docker_socket, *args]

    def docker(self, *args: str, timeout: float = 20, input: bytes | None = None) -> Done:
        return self.sp.run(self.dk(*args), timeout=timeout, input=input)

    # ---------------------------------------------------------------- verification (ALWAYS fresh)
    def verify(self, force: bool = True) -> dict:
        """Security-sensitive verification. Never cached: every call re-reads the endpoint, the daemon, the runtime files and the
        attestation. (`force` is accepted for compatibility and ignored.) UI status uses status_view()."""
        c: list[dict] = []
        add = lambda n, ok, d="": c.append({"name": n, "ok": bool(ok), "detail": str(d)[:300]})
        cfg = self.cfg
        for prob in cfg.validate(): add("runner_config", False, prob)
        add("runner_not_root", self.euid() != 0, f"euid={self.euid()}")
        sock = cfg.docker_socket
        add("socket_configured", bool(sock), sock or "RUNNER_DOCKER_SOCKET unset")
        sock_ok = False
        if sock:
            real = os.path.realpath(sock)
            sys_ids = set()
            for s in SYSTEM_SOCKETS:
                try: st = os.stat(s); sys_ids.add((st.st_dev, st.st_ino))
                except OSError: pass
            not_sys = real not in SYSTEM_SOCKETS and sock not in SYSTEM_SOCKETS
            try:
                st = os.stat(real); is_sock = stat.S_ISSOCK(st.st_mode)
                add("socket_is_socket", is_sock, real)
                add("socket_not_system_socket", not_sys and (st.st_dev, st.st_ino) not in sys_ids, real)
                add("socket_owned_by_runner", st.st_uid == self.euid() and st.st_uid != 0, f"uid={st.st_uid}")
                add("socket_not_world_accessible", not (st.st_mode & 0o007), oct(st.st_mode & 0o777))
                sock_ok = (is_sock and not_sys and st.st_uid == self.euid() and st.st_uid != 0 and not (st.st_mode & 0o007)
                           and (st.st_dev, st.st_ino) not in sys_ids and self.euid() != 0)
            except OSError as e:
                add("socket_is_socket", False, e)
        add("image_pinned_by_id", bool(re.match(IMAGE_ID_RE, cfg.image_id)), cfg.image_id or "RUNNER_IMAGE_ID unset")
        info = None
        if sock_ok:
            try:
                r = self.docker("info", "--format", "{{json .}}", timeout=20)
                info = json.loads(r.out) if r.rc == 0 else None
            except Exception as e: add("daemon_reachable", False, type(e).__name__)
            if info is None and not any(x["name"] == "daemon_reachable" for x in c): add("daemon_reachable", False, "docker info failed")
        if info:
            add("daemon_reachable", True)
            add("daemon_rootless", "rootless" in " ".join(info.get("SecurityOptions") or []), info.get("SecurityOptions"))
            add("daemon_seccomp", "seccomp" in " ".join(info.get("SecurityOptions") or []))
            add("cgroup_v2", str(info.get("CgroupVersion")) == "2", info.get("CgroupVersion"))
            add("cgroup_driver_as_configured", info.get("CgroupDriver") == cfg.cgroup_driver, info.get("CgroupDriver"))
            add("daemon_data_root", info.get("DockerRootDir") == cfg.expected_data_root, info.get("DockerRootDir"))
            add("daemon_not_forbidden_id", info.get("ID") not in cfg.forbidden_daemon_ids, "")
            rts = info.get("Runtimes") or {}
            add("runtime_present", cfg.required_runtime in rts, sorted(rts))
            add("default_runtime_is_required", info.get("DefaultRuntime") == cfg.required_runtime, info.get("DefaultRuntime"))
            rt = rts.get(cfg.required_runtime) or {}
            add("runtime_path_approved", rt.get("path") == cfg.runsc_path, rt.get("path"))
            add("runtime_args_approved", list(rt.get("runtimeArgs") or []) == list(cfg.approved_runtime_args), rt.get("runtimeArgs"))
            if re.match(IMAGE_ID_RE, cfg.image_id):
                r = self.docker("image", "inspect", "--format", "{{.Id}}", cfg.image_id)
                add("image_present_and_matches", r.rc == 0 and r.out.decode().strip() == cfg.image_id, r.err.decode()[:100])
        att = self._attestation(info, add)
        add("reconciled_no_orphans", self.reconciled, "" if self.reconciled else "startup reconciliation has not verified an empty container set")
        ok = all(x["ok"] for x in c)
        res = {"ok": ok, "qualified": ok and att is not None, "checks": c,
               "templates": [t for t in TEMPLATE_NAMES if att and t in att.get("templates", [])] if att else [],
               "measured": (att or {}).get("measured", {}), "reconciled": self.reconciled}
        self._att = att if res["qualified"] else None
        self._view = (self.now(), res)
        return res

    def status_view(self, max_age: float | None = None) -> dict:
        """Cached status for the UI only. Execution NEVER uses this."""
        age = self.cfg.status_cache_s if max_age is None else max_age
        if self._view and self.now() - self._view[0] < age: return self._view[1]
        return self.verify()

    def _attestation(self, info, add):
        p = self.cfg.attestation_path
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            add("attestation_present", False, "no operator-installed attestation: sandbox is UNQUALIFIED"); return None
        try:
            st = os.fstat(fd)
            ok_own = st.st_uid == self.cfg.attestation_owner_uid and not (st.st_mode & 0o022) and stat.S_ISREG(st.st_mode) and st.st_size < 1 << 20
            parent = os.stat(os.path.dirname(p))
            ok_par = parent.st_uid == self.cfg.attestation_owner_uid and not (parent.st_mode & 0o022)
            add("attestation_root_owned", ok_own and ok_par, f"uid={st.st_uid} mode={oct(st.st_mode & 0o777)} parent_ok={ok_par}")
            if not (ok_own and ok_par): return None
            raw = os.read(fd, 1 << 20)
        finally: os.close(fd)
        try: a = json.loads(raw)
        except ValueError: add("attestation_valid_json", False); return None
        try: model = Attestation.model_validate(a)
        except Exception as e:
            add("attestation_schema", False, str(e)[:200]); return None
        a = model.model_dump()
        bad = []
        if info is None: bad.append("daemon not verified")
        elif a["daemon_id"] != info.get("ID"): bad.append("daemon_id")
        if a["daemon_endpoint"] != self.cfg.docker_socket: bad.append("daemon_endpoint")
        try:
            if a["runtime_manifest"] != helper_manifest(self.cfg.runsc_path): bad.append("runtime_manifest")
        except OSError: bad.append("runtime files unreadable")
        if a["runtime_path"] != self.cfg.runsc_path: bad.append("runtime_path")
        if a["runtime_args"] != list(self.cfg.approved_runtime_args): bad.append("runtime_args")
        try:
            if a["daemon_config_sha256"] != sha256_file(self.cfg.daemon_config_path): bad.append("daemon_config")
        except OSError: bad.append("daemon_config unreadable")
        if a["image_id"] != self.cfg.image_id: bad.append("image_id")
        if a["kernel"] != self.kernel(): bad.append("kernel")
        if a["policy_hash"] != self.cfg.policy_hash(): bad.append("policy_hash")
        age = self.now() - a["created"]
        if not 0 <= age <= self.cfg.attestation_max_age_days * 86400: bad.append("age")
        for g in GATES:
            ev = a["evidence"].get(g)
            if ev is None or ev["passed"] is not True or not ev["facts"]: bad.append(f"evidence:{g}")
        if admission.Measured.parse(a.get("measured")) is None: bad.append("measurements missing")
        if not a["templates"]: bad.append("no qualified templates")
        add("attestation_matches_runtime", not bad, ",".join(bad))
        return a if not bad else None

    # ---------------------------------------------------------------- job argv
    def job_argv(self, name: str, template: str, target: str | None, *, memory_mib=None, pids=None, remove=True,
                 code: list[str] | None = None, cpus: float | None = None, task_id: str = "") -> list[str]:
        L = self.cfg.limits
        if code is None:
            if template not in TEMPLATES: raise PathError("unknown command template")
            cmd = list(TEMPLATES[template])
            if target:
                if template not in TARGETABLE: raise PathError("template does not accept a target")
                cmd += ["-s", clean_rel(target)]
            tail = ["python", "-I", "-c", BOOT, json.dumps(cmd)]
        else: tail = code
        mem = memory_mib or L.memory_mib
        return self.dk("run", *(["--rm"] if remove else []), "-i", "--name", name, "--runtime", self.cfg.required_runtime,
                       "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                       "--ipc", "private", "--pids-limit", str(pids or L.pids), "--memory", f"{mem}m", "--memory-swap", f"{mem}m",
                       "--cpus", str(cpus or L.cpus), "--ulimit", f"nofile={L.nofile}:{L.nofile}", "--shm-size", f"{L.shm_mib}m",
                       "--tmpfs", f"/work:rw,nosuid,nodev,size={L.work_tmpfs_mib}m,mode=0700,uid={L.uid},gid={L.uid}",
                       "--tmpfs", f"/tmp:rw,nosuid,nodev,noexec,size={L.tmp_tmpfs_mib}m,mode=1777",
                       "--user", f"{L.uid}:{L.uid}", "--workdir", "/work", "--label", "agent.sandbox=1", "--label", f"agent.task={task_id or 'qualification'}",
                       "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", self.cfg.image_id, *tail)

    # ---------------------------------------------------------------- admission and tickets
    def begin(self, task_id: str, template: str):
        """Early admission BEFORE any workspace byte is read: returns a Ticket (holding the single job slot) or a ResultResp."""
        if not self.lock.acquire(blocking=False): return ResultResp(status="BUSY", detail="another job is running or uploading")
        t = Ticket(self, task_id, template)
        try:
            if not self.reconciled: self.reconcile()
            r = self._admit(template)
            if r is not None: self.lock.release(); return r
            self.tickets[task_id] = t
            return t
        except BaseException:
            self.lock.release(); raise

    def _release(self, t: Ticket):
        self.tickets.pop(t.task_id, None)
        try: self.lock.release()
        except RuntimeError: pass

    def _admit(self, template: str) -> ResultResp | None:
        v = self.verify()
        if not v["qualified"]:
            return ResultResp(status="BLOCKED", detail="; ".join(f"{c['name']}: {c['detail']}" for c in v["checks"] if not c["ok"]) or "unqualified")
        if template not in v["templates"]: return ResultResp(status="BLOCKED", detail=f"template {template} not qualified")
        avail, total = self.meminfo(); some, _ = self.psi()
        dec = admission.decide(mem_available_mib=avail, mem_total_mib=total, psi_some_avg10=some,
                               measured=admission.Measured.parse(self._att.get("measured")), p=self.cfg.policy)
        if dec.action == "BLOCKED": return ResultResp(status="BLOCKED", detail=dec.reason)
        if dec.action == "DEFER": return ResultResp(status="DEFERRED", detail=dec.reason, shortfall_mib=dec.shortfall_mib)
        return None

    def cancel(self, task_id: str) -> bool:
        t = self.tickets.get(task_id)
        if t is None: return False
        t.cancel.set(); return True

    def run(self, template: str, target: str | None, files: list[dict], timeout: int, task_id: str | None = None) -> ResultResp:
        """Convenience used by tests: begin -> spool -> run."""
        task_id = task_id or os.urandom(8).hex()
        t = self.begin(task_id, template)
        if isinstance(t, ResultResp): return t
        sp = None
        try:
            sp = Spool(self.cfg.spool_dir if os.path.isdir(self.cfg.spool_dir) else tempfile_dir(), self.cfg.limits.uid)
            for f in files: sp.add(f["path"], f["mode"], f["data"])
            fh = sp.finish()
        except (PathError, ValueError) as e:
            t.abandon()
            if sp: sp.close()
            return ResultResp(status="ERROR", detail=f"rejected input: {e}")
        try: return t.run(fh, target, timeout)
        finally: sp.close()

    def _run_ticket(self, t: Ticket, spool_file, target, timeout) -> ResultResp:
        if t.cancel.is_set(): return ResultResp(status="CANCELLED", detail="cancelled before start")
        again = self._admit(t.template)                   # fresh verification + admission immediately before launch
        if again is not None: return again
        name = "agent-" + uuid.uuid4().hex[:12]
        try: argv = self.job_argv(name, t.template, target, task_id=t.task_id)
        except (PathError, ValueError) as e: return ResultResp(status="ERROR", detail=f"rejected input: {e}")
        return self._exec(argv, name, spool_file, min(timeout, self.cfg.limits.command_timeout_s), task_id=t.task_id, cancel=t.cancel)

    # ---------------------------------------------------------------- execution
    def _exec(self, argv, name, stdin_src, timeout, *, task_id: str = "", cancel: threading.Event | None = None, keep: bool = False) -> ResultResp:
        """Run one container. keep=False (normal path): the container is ALWAYS removed and removal verified in `finally`.
        keep=True: the caller owns the stopped container (qualification inspects it) and MUST call remove_verified()."""
        L = self.cfg.limits
        cancel = cancel or threading.Event()
        t0 = time.monotonic()
        self.jobs[name] = {"task_id": task_id, "started": self.now()}
        proc = None; cleanup = "n/a"
        try:
            try: proc = self.sp.popen(argv)
            except OSError as e: return ResultResp(status="ERROR", detail=str(e)[:200])
            buf = bytearray(); st = {"trunc": False, "abort": None, "timeout": False, "cancel": False, "limit": False}
            done = threading.Event()

            def feed():
                try:
                    if isinstance(stdin_src, (bytes, bytearray)): proc.stdin.write(bytes(stdin_src))
                    else:
                        while True:
                            ch = stdin_src.read(65536)
                            if not ch or cancel.is_set(): break
                            proc.stdin.write(ch)
                except OSError: pass
                finally:
                    try: proc.stdin.close()
                    except OSError: pass

            def read():
                while True:
                    ch = proc.stdout.read(4096)
                    if not ch: return
                    if len(buf) < L.output_kill_bytes: buf.extend(ch)
                    else: st["trunc"] = st["limit"] = True; self.remove_verified(name, quiet=True); return

            def watch():
                fails = 0; tick = 0
                while not done.wait(self.watchdog_interval):
                    tick += 1
                    try:
                        avail, total = self.meminfo(); _, full = self.psi()
                        if tick % 5 == 0:
                            pr = self.docker("ps", "-q", "--filter", f"name=^/{name}$", timeout=10)
                            if pr.rc != 0: raise OSError("daemon probe failed")
                        fails = 0
                    except Exception:
                        fails += 1
                        if fails >= self.cfg.monitor_fail_limit:
                            st["abort"] = f"memory/daemon monitoring failed {fails} consecutive times (fail-safe abort)"; self.remove_verified(name, quiet=True); return
                        continue
                    r = admission.abort_reason(mem_available_mib=avail, mem_total_mib=total, psi_full_avg10=full, p=self.cfg.policy)
                    if r: st["abort"] = r; self.remove_verified(name, quiet=True); return
            ths = [threading.Thread(target=f, daemon=True) for f in (feed, read, watch)]
            for th in ths: th.start()
            end = time.monotonic() + timeout
            while True:
                if cancel.is_set(): st["cancel"] = True; self.remove_verified(name, quiet=True)
                left = end - time.monotonic()
                if left <= 0: st["timeout"] = True; self.remove_verified(name, quiet=True); break
                try: proc.wait(timeout=min(0.2, left)); break
                except Exception: continue
            if st["timeout"] or st["cancel"]:
                try: proc.kill()
                except Exception: pass
            done.set()
            for th in ths[:2]: th.join(5)
        finally:
            if proc is not None and not keep:
                c = self.remove_verified(name)
                cleanup = "verified" if c.ok else "failed"
            self.jobs.pop(name, None) if not keep else None
        out = bytes(buf[: L.output_display_bytes]).decode("utf-8", "replace")
        trunc = st["trunc"] or len(buf) > L.output_display_bytes
        d = time.monotonic() - t0
        mk = lambda status, **kw: ResultResp(status=status, output=out, truncated=trunc, duration_s=d, cleanup=cleanup if not keep else "n/a", **kw)
        if cleanup == "failed": pass                      # reported through the `cleanup` field and by reconciled=False
        if st["cancel"]: return mk("CANCELLED", detail="cancelled by request")
        if st["abort"]: return mk("ABORTED", detail="host protection: " + st["abort"])
        if st["timeout"]: return mk("TIMED_OUT")
        if st["limit"]: return mk("FAILED", detail="output limit exceeded; the job was terminated (exit status is not trusted)")
        rc = proc.returncode
        if rc == 125: return mk("ERROR", exit_code=rc, detail="container runtime failed to start the job")
        return mk("OK" if rc == 0 else "FAILED", exit_code=rc)

    # ---------------------------------------------------------------- cleanup and reconciliation
    def remove_verified(self, name: str, *, quiet: bool = False) -> Cleanup:
        """Remove a container and PROVE it is gone (ps by exact name returns rc 0 and nothing). Bounded retries; a failure marks the
        executor unreconciled, which blocks job admission until reconcile() succeeds."""
        last = ""
        for attempt in range(1, self.cfg.cleanup_retries + 1):
            try: self.docker("rm", "-f", name, timeout=20)
            except Exception as e: last = f"rm: {type(e).__name__}"
            try:
                chk = self.docker("ps", "-a", "-q", "--no-trunc", "--filter", f"name=^/{name}$", timeout=20)
                if chk.rc == 0 and not chk.out.strip():
                    self.cleanup_failures.pop(name, None); return Cleanup(True, attempt)
                last = last or ("still present" if chk.rc == 0 else f"ps rc={chk.rc}")
            except Exception as e: last = f"ps: {type(e).__name__}"
        self.cleanup_failures[name] = last
        self.reconciled = False
        return Cleanup(False, self.cfg.cleanup_retries, last)

    JOB_NAME = re.compile(r"^agent-(q-)?[0-9a-f]{10,32}$")

    def daemon_problems(self) -> list[str]:
        """Everything that must hold BEFORE any container is listed for cleanup or removed: the exact configured private socket and its identity, the daemon
        (rootless, our data root, not the system daemon), the approved runtime and the pinned image. Independent of whether an attestation exists."""
        v = self.verify(); skip = ("reconciled_no_orphans",)
        bad = [f"{c['name']}: {c['detail']}" for c in v["checks"] if not c["ok"] and c["name"] not in skip and not c["name"].startswith("attestation")]
        if not any(c["name"] == "daemon_reachable" and c["ok"] for c in v["checks"]): bad.append("daemon_reachable: daemon not validated")
        return bad

    def remove_id_verified(self, cid: str) -> Cleanup:
        """Remove ONE container by its full, stable ID and prove it is gone (exact ID filter)."""
        last = ""
        for attempt in range(1, self.cfg.cleanup_retries + 1):
            try: self.docker("rm", "-f", cid, timeout=20)
            except Exception as e: last = f"rm: {type(e).__name__}"
            try:
                chk = self.docker("ps", "-a", "-q", "--no-trunc", "--filter", f"id={cid}", timeout=20)
                if chk.rc == 0 and not chk.out.strip(): return Cleanup(True, attempt)
                last = last or ("still present" if chk.rc == 0 else f"ps rc={chk.rc}")
            except Exception as e: last = f"ps: {type(e).__name__}"
        self.cleanup_failures[cid[:12]] = last; self.reconciled = False
        return Cleanup(False, self.cfg.cleanup_retries, last)

    def reconcile(self) -> dict:
        """Fail-closed cleanup of orphaned sandbox containers.
        1. The daemon/socket/identity gate runs FIRST; if anything is uncertain NOTHING is listed or removed and reconciled stays False.
        2. A candidate is removed only if it is independently established as ours: label agent.sandbox=1, a name produced by this project, created from the
           pinned image ID, and not a live job of this runner. Removal is by full container ID. Anything else is reported as `refused`, never touched.
        3. `reconciled` becomes True only if every candidate was removed AND a final listing proves none remain."""
        report = {"found": [], "removed": [], "failed": [], "refused": []}
        self.reconciled = False
        bad = self.daemon_problems()
        if bad: return report | {"error": "daemon not validated; no cleanup attempted", "problems": bad[:6]}
        try:
            r = self.docker("ps", "-a", "--no-trunc", "--filter", "label=agent.sandbox=1", "--format", "{{.ID}}|{{.Names}}|{{.Label \"agent.task\"}}")
        except Exception: return report | {"error": "daemon unreachable"}
        if r.rc != 0: return report | {"error": "ps failed"}
        live = set()
        for line in r.out.decode().splitlines():
            if not line.strip(): continue
            cid, nm, task = (line.split("|") + ["", ""])[:3]
            owned = nm in self.jobs
            report["found"].append({"id": cid[:12], "name": nm, "task": task, "owned_by_live_job": owned})
            if owned: live.add(cid[:12]); continue                         # a running job of THIS runner is not an orphan
            if not (re.fullmatch(r"[0-9a-f]{64}", cid) and self.JOB_NAME.fullmatch(nm)):
                report["refused"].append(nm or cid[:12]); continue
            ins = self.docker("inspect", "--format", "{{.Id}}|{{.Image}}|{{index .Config.Labels \"agent.sandbox\"}}", cid)
            parts = ins.out.decode().strip().split("|") if ins.rc == 0 else []
            if not (len(parts) == 3 and parts[0] == cid and parts[1] == self.cfg.image_id and parts[2] == "1"):
                report["refused"].append(nm); continue                      # not provably ours: leave it alone
            c = self.remove_id_verified(cid)
            (report["removed"] if c.ok else report["failed"]).append(nm)
        chk = self.docker("ps", "-a", "-q", "--no-trunc", "--filter", "label=agent.sandbox=1")
        left = {x[:12] for x in chk.out.decode().split() if x}
        self.reconciled = chk.rc == 0 and not report["failed"] and not report["refused"] and left <= live
        return report
