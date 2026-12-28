"""Operator-run qualification. Produces an attestation DOCUMENT; it does not install it. The operator reviews the JSON and installs it
root-owned at RunnerConfig.attestation_path. Without a passing attestation every job is BLOCKED.

Evidence model: for every gate the qualifier records FACTS observed from two independent sides -- the workload (what code inside the
sandbox sees) and the host (docker inspect + the workload's real cgroup files). A resource limit counts as ENFORCED only if
  (a) the configured value is visible in the workload's actual cgroup (membership proven from /proc/<pid>/cgroup, under the worker's
      delegated subtree), AND
  (b) the enforcing mechanism fired: OOMKilled + exit 137 with a passing positive control (memory), pids.events `max` > 0 (pids),
      nr_throttled > 0 (cpu).
A missing, unreadable, zero or ambiguous measurement is FAILED, never replaced by a guessed value.
Per-job memory/PID/CPU enforcement is a HARD requirement: there is no service-level-only fallback.
All fixtures are bounded; they are run by the operator only after separate authorization."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from dataclasses import dataclass, field

from .attestation import GATES, SCHEMA
from .executor import TEMPLATES, Executor, helper_manifest, sha256_file

MIB = 1024 * 1024
C_GVISOR = "#CANARY:gvisor\nprint('KERNEL',open('/proc/version').read().strip())"
C_IDENT = ("#CANARY:ident\nimport os,json,re\ns=open('/proc/self/status').read()\n"
           "g=lambda k:re.search(k+r':\\s*(\\S+)',s).group(1)\n"
           "print('IDENT',json.dumps({'uid':os.getuid(),'gid':os.getgid(),'capeff':g('CapEff'),'nnp':int(g('NoNewPrivs'))}))")
C_NET = ("#CANARY:net\nimport socket,os,sys\nr=[]\n"
         "for h,p in (('127.0.0.1',8100),('127.0.0.1',8089),('127.0.0.1',@P1@),('127.0.0.1',@P2@)):\n"
         "  s=socket.socket();s.settimeout(2)\n"
         "  try: s.connect((h,p));r.append('CONNECTED %s'%h)\n"
         "  except OSError: r.append('BLOCKED')\n"
         "ifs=[i for i in os.listdir('/sys/class/net') if i!='lo'] if os.path.isdir('/sys/class/net') else []\n"
         "print('NET',r,'IFACES',ifs)")
C_FS = ("#CANARY:fs\nimport os,json\nres={}\n"
        "for p in ('/var/run/docker.sock','/run/docker.sock','/home','/run/user','/proc/1/root/home'): res[p]=os.path.exists(p) and bool(os.listdir(p)) if os.path.isdir(p) else os.path.exists(p)\n"
        "try: open('/etc/agent-write-test','w');res['rootfs_writable']=True\nexcept OSError: res['rootfs_writable']=False\n"
        "try: open('/work/ok','w').write('x');res['work_writable']=True\nexcept OSError: res['work_writable']=False\n"
        "print('FS',json.dumps(res))")
C_CTL = "#CANARY:ctl\nimport time\nprint('READY',flush=True);time.sleep(60)"
C_MEMCTL = "#CANARY:memctl\nb=bytearray(32*1024*1024)\nfor i in range(0,len(b),4096): b[i]=1\nprint('ALLOCATED_SMALL')"
C_MEMHOG = "#CANARY:memhog\nb=bytearray(600*1024*1024)\nfor i in range(0,len(b),4096): b[i]=1\nprint('ALLOCATED')"
C_PIDS = ("#CANARY:pids\nimport os,time\nn=0\n"
          "for i in range(200):\n"
          "  try:\n    p=os.fork()\n  except OSError:\n    break\n"
          "  if p==0:\n    time.sleep(60);os._exit(0)\n"
          "  n+=1\n"
          "print('FORKED',n,flush=True);print('READY',flush=True);time.sleep(60)")
C_CPU = ("#CANARY:cpu\nimport time\nt=time.monotonic()\nwhile time.monotonic()-t<2.5: pass\nprint('READY',flush=True);time.sleep(60)")
C_LOOP = "#CANARY:loop\nwhile True: pass"
C_PEAK = "#CANARY:peak\nimport time\nb=bytearray(512*1024*1024)\nfor i in range(0,len(b),4096): b[i]=1\nprint('READY',flush=True);time.sleep(60)"
C_QUIET = "#CANARY:quiet\nprint('x')"
PEAK_ALLOC_MIB = 512


def _code(src: str) -> list[str]: return ["python", "-I", "-c", src]


def guest_release(out: str) -> str | None:
    """Release string from the guest's /proc/version ('Linux version X.Y.Z ...'). No release number is hard-coded: gVisor versions advertise different
    emulated kernels; what matters is that it parses and differs from the host's (the host kernel is never exposed to the workload)."""
    m = re.search(r"KERNEL Linux version (\d+\.\d+(?:\.\d+)?\S*)", out or "")
    return m.group(1) if m else None


class CgroupReader:
    """Host-side view of cgroup v2 (the runner runs as the worker and may read its delegated subtree)."""
    def __init__(self, root="/sys/fs/cgroup", service_cgroup=""): self.root, self.service_cgroup = root, service_cgroup
    def locate(self, pid: int) -> str | None:
        try:
            for l in open(f"/proc/{int(pid)}/cgroup"):
                if l.startswith("0::"): return valid_cgroup_rel(l[3:].strip())
        except (OSError, ValueError): pass
        return None
    def read(self, path: str, name: str) -> str:
        rel = valid_cgroup_rel(path)
        if rel is None or not re.fullmatch(r"[a-z]+\.[a-z.]+", name or ""): raise OSError("malformed cgroup path or file name")
        p = Path(os.path.realpath(os.path.join(self.root, rel.lstrip("/"), name)))
        if not p.is_relative_to(Path(os.path.realpath(self.root))): raise OSError("path escapes cgroup root")          # component-wise containment, not a string prefix
        return p.read_text()
    def service_memory_mib(self) -> int:
        sc = valid_service_cgroup(self.service_cgroup, self.root)
        if sc is None: raise OSError("RUNNER_SERVICE_CGROUP is absent or malformed")
        return int((Path(sc) / "memory.current").read_text()) // MIB


CG_COMPONENT = re.compile(r"^[A-Za-z0-9@_:.\\x2d-]+$")


def valid_cgroup_rel(p: str) -> str | None:
    """A cgroup path as found in /proc/<pid>/cgroup ('/a/b/c'): absolute, no empty/dot/dotdot components, sane characters."""
    if not isinstance(p, str) or not p.startswith("/") or p == "/" or "\x00" in p: return None
    parts = p.split("/")[1:]
    if any(x in ("", ".", "..") or not CG_COMPONENT.match(x) for x in parts): return None
    return p


def valid_service_cgroup(sc: str, root: str = "/sys/fs/cgroup") -> str | None:
    """Absolute path strictly BELOW the cgroup root (never the root itself, never a sibling such as /sys/fs/cgroup2)."""
    if not isinstance(sc, str) or not os.path.isabs(sc): return None
    try: rel = Path(sc).relative_to(root)
    except ValueError: return None
    return sc if valid_cgroup_rel("/" + rel.as_posix()) and ".." not in Path(sc).parts else None


@dataclass
class Gate:
    passed: bool = False
    facts: dict = field(default_factory=dict)


class Held:
    """A canary container that stays alive (so its cgroup can be read) and is ALWAYS removed and verified afterwards."""
    def __init__(self, q: "Qualifier", src: str, **lim):
        self.q, self.src, self.lim = q, src, lim
        self.name = "agent-q-" + os.urandom(5).hex(); self.out = bytearray(); self.info = None; self.proc = None; self.removed = None
    def __enter__(self):
        ex = self.q.ex
        argv = ex.job_argv(self.name, "", None, remove=False, code=_code(self.src), **self.lim)
        ex.jobs[self.name] = {"task_id": "qualification", "started": ex.now()}
        try:
            self.proc = ex.sp.popen(argv)
            try: self.proc.stdin.close()
            except OSError: pass
            from .spawn import Pump
            self.pump = Pump(self.proc.stdout)
            self.pump.wait_for(b"READY", self.q.hold_timeout)       # bounded, incremental: returns the moment READY is printed even though the child keeps running
            r = ex.docker("inspect", self.name)
            try: self.info = json.loads(r.out)[0] if r.rc == 0 else None
            except (ValueError, IndexError): self.info = None
        except BaseException:
            self.__exit__(None, None, None); raise                   # entry failure: the container is still removed and verified
        return self
    def __exit__(self, *a):
        try:
            if self.proc: self.proc.kill()
        except Exception: pass
        self.removed = self.q.ex.remove_verified(self.name)
        self.q.ex.jobs.pop(self.name, None)
        if not self.removed.ok: self.q.cleanup_ok = False
        return False
    @property
    def out(self): return self.pump.text() if getattr(self, "pump", None) else b""
    @out.setter
    def out(self, v): pass
    @property
    def text(self): return self.out.decode("utf-8", "replace")
    @property
    def pid(self): return int((self.info or {}).get("State", {}).get("Pid", 0))
    @property
    def running(self): return bool(self.info and self.info["State"].get("Running"))


class Qualifier:
    def __init__(self, ex: Executor, *, cgroups=None, hold_timeout=60.0, sleep=time.sleep, loop_timeout=3):
        self.ex, self.sleep, self.hold_timeout, self.loop_timeout = ex, sleep, hold_timeout, loop_timeout
        self.cg = cgroups or CgroupReader(service_cgroup=ex.cfg.service_cgroup)
        self.cleanup_ok = True; self.created: list[str] = []

    # ------------------------------------------------------------------ one-shot container whose stopped state is inspected
    def _run_keep(self, src: str, *, timeout=60, **lim):
        """Lifecycle: create+run (container PRESERVED) -> caller inspects -> `finally` removes and verifies. Returns (result, inspect, name)."""
        ex = self.ex; name = "agent-q-" + os.urandom(5).hex(); self.created.append(name)
        argv = ex.job_argv(name, "", None, remove=False, code=_code(src), **lim)
        return ex._exec(argv, name, b"", timeout, task_id="qualification", keep=True), name

    def _inspect(self, name):
        r = self.ex.docker("inspect", name)
        if r.rc != 0: return None
        try: return json.loads(r.out)[0]
        except (ValueError, IndexError): return None

    def _finish(self, name) -> bool:
        c = self.ex.remove_verified(name); self.ex.jobs.pop(name, None)
        if not c.ok: self.cleanup_ok = False
        return c.ok

    def _oneshot(self, src, *, timeout=60, **lim):
        """Run, inspect the EXITED container, guaranteed removal. Returns (result, inspect_dict_or_None)."""
        name = None
        try:
            r, name = self._run_keep(src, timeout=timeout, **lim)
            return r, self._inspect(name)
        finally:
            if name: self._finish(name)

    # ------------------------------------------------------------------ gates
    def g_runtime_identity(self, info) -> Gate:
        cfg = self.ex.cfg; rt = (info.get("Runtimes") or {}).get(cfg.required_runtime) or {}
        r, ins = self._oneshot(C_GVISOR)
        guest = guest_release(r.output); host = self.ex.kernel()
        kern_ok = r.status == "OK" and guest is not None and guest != host and host not in r.output       # the workload sees a kernel that is NOT the host's
        f = {"info_runtime_path": str(rt.get("path")), "info_runtime_args": ",".join(rt.get("runtimeArgs") or []), "kernel_line": r.output.strip()[:100],
             "inspect_runtime": str(((ins or {}).get("HostConfig") or {}).get("Runtime"))}
        ok = (rt.get("path") == cfg.runsc_path and list(rt.get("runtimeArgs") or []) == list(cfg.approved_runtime_args)
              and f["inspect_runtime"] == cfg.required_runtime and kern_ok and info.get("DefaultRuntime") == cfg.required_runtime)
        f["workload_sees_gvisor_kernel"] = kern_ok; f["guest_release"] = guest or ""
        return Gate(ok, f)

    def g_workload_identity(self) -> Gate:
        r, _ = self._oneshot(C_IDENT); uid = self.ex.cfg.limits.uid
        try: d = json.loads(r.output.split("IDENT", 1)[1].strip().splitlines()[0])
        except (IndexError, ValueError): d = {}
        ok = r.status == "OK" and d.get("uid") == uid and d.get("gid") == uid and d.get("nnp") == 1 and set(str(d.get("capeff", "x"))) == {"0"}
        return Gate(ok, {"uid": int(d.get("uid", -1)), "gid": int(d.get("gid", -1)), "capeff": str(d.get("capeff", "?")), "no_new_privs": int(d.get("nnp", -1))} if d else {"error": "no identity output"})

    def _membership(self, h: Held) -> tuple[str | None, bool]:
        if not h.running: return None, False
        path = self.cg.locate(h.pid)
        if not path or path == "/": return path, False
        prefix = self._service_prefix()
        if not prefix: return path, False                                     # absent/malformed service cgroup: membership can never be proven
        pp = Path(path); return path, (pp == Path(prefix) or Path(prefix) in pp.parents)      # path-COMPONENT containment ('/a/b' does not contain '/a/bc')

    def _service_prefix(self) -> str:
        sc = valid_service_cgroup(self.ex.cfg.service_cgroup)
        return ("/" + Path(sc).relative_to("/sys/fs/cgroup").as_posix()) if sc else None

    def g_cgroup_membership(self) -> Gate:
        with Held(self, C_CTL, memory_mib=128, pids=16, cpus=0.5) as h:
            path, under = self._membership(h)
            return Gate(bool(h.running and path and under), {"cgroup_path": path or "", "under_worker_service": under, "pid": h.pid})

    def _limit_facts(self, h: Held, path):
        out = {}
        for n in ("memory.max", "pids.max", "cpu.max"):
            try: out[n] = self.cg.read(path, n).strip()
            except OSError: out[n] = "UNREADABLE"
        return out

    def g_memory(self) -> Gate:
        f = {}
        with Held(self, C_CTL, memory_mib=128, pids=16, cpus=0.5) as h:
            path, under = self._membership(h); lim = self._limit_facts(h, path) if (path and under) else {}
        f["cgroup_memory_max"] = lim.get("memory.max", "UNREADABLE")
        ctl, _ = self._oneshot(C_MEMCTL, memory_mib=128)
        hog, ins = self._oneshot(C_MEMHOG, memory_mib=128)
        st = (ins or {}).get("State", {})
        f.update(control_ok=ctl.status == "OK" and "ALLOCATED_SMALL" in ctl.output, hog_exit=int(hog.exit_code if hog.exit_code is not None else -1),
                 oom_killed=bool(st.get("OOMKilled")), hog_survived="ALLOCATED" in hog.output.replace("ALLOCATED_SMALL", ""))
        ok = (f["cgroup_memory_max"] == str(128 * MIB) and f["control_ok"] and f["hog_exit"] == 137 and f["oom_killed"] and not f["hog_survived"])
        return Gate(ok, f)

    def g_pids(self) -> Gate:
        with Held(self, C_PIDS, pids=16, memory_mib=128, cpus=0.5) as h:
            path, under = self._membership(h)
            m = re.search(r"FORKED (\d+)", h.text); n = int(m.group(1)) if m else -1
            lim = self._limit_facts(h, path) if (path and under) else {}
            try: ev = int(re.search(r"^max (\d+)", self.cg.read(path, "pids.events"), re.M).group(1))
            except (OSError, AttributeError, TypeError): ev = -1
            f = {"forked": n, "cgroup_pids_max": lim.get("pids.max", "UNREADABLE"), "pids_events_max": ev}
            return Gate(h.running and 0 <= n < 16 and f["cgroup_pids_max"] == "16" and ev > 0, f)

    def g_cpu(self) -> Gate:
        with Held(self, C_CPU, cpus=0.5, memory_mib=128, pids=16) as h:
            path, under = self._membership(h); lim = self._limit_facts(h, path) if (path and under) else {}
            try: thr = int(re.search(r"^nr_throttled (\d+)", self.cg.read(path, "cpu.stat"), re.M).group(1))
            except (OSError, AttributeError, TypeError): thr = -1
            f = {"cgroup_cpu_max": lim.get("cpu.max", "UNREADABLE"), "nr_throttled": thr}
            return Gate(h.running and f["cgroup_cpu_max"] == "50000 100000" and thr > 0, f)

    def g_network(self) -> Gate:
        """Only PRIVATE targets are ever probed: the real API (8100) and model (8089) ports on loopback, plus two controlled listeners this process opens on
        loopback ephemeral ports (host-side evidence: they must never see a connection). No public or metadata address is contacted."""
        import socket
        fx = []
        try:
            for _ in range(2):
                s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(4); s.setblocking(False); fx.append(s)
            src = C_NET.replace("@P1@", str(fx[0].getsockname()[1])).replace("@P2@", str(fx[1].getsockname()[1]))
            r, ins = self._oneshot(src)
            accepted = 0
            for s in fx:
                try: s.accept(); accepted += 1
                except (BlockingIOError, OSError): pass
        finally:
            for s in fx: s.close()
        ok = (r.status == "OK" and "CONNECTED" not in r.output and "IFACES []" in r.output and accepted == 0 and r.output.count("BLOCKED") == 4
              and ((ins or {}).get("HostConfig") or {}).get("NetworkMode") == "none")
        return Gate(ok, {"output": r.output.strip()[:160], "network_mode": str(((ins or {}).get("HostConfig") or {}).get("NetworkMode")), "fixture_connections_seen": accepted})

    def g_fs(self) -> Gate:
        r, _ = self._oneshot(C_FS); fs = {}
        try: fs = json.loads(r.output.split("FS", 1)[1].strip().splitlines()[0])
        except (IndexError, ValueError): pass
        if not isinstance(fs, dict): fs = {}
        ok = bool(fs) and not any(fs.get(k) for k in ("/var/run/docker.sock", "/run/docker.sock", "/home", "/run/user")) and fs.get("rootfs_writable") is False and fs.get("work_writable") is True
        return Gate(ok, {k: bool(v) for k, v in fs.items()} or {"error": "no fs output"})

    def g_security(self) -> Gate:
        r, h = self._oneshot(C_QUIET); L = self.ex.cfg.limits
        hc = (h or {}).get("HostConfig") or {}
        checks = {"runtime": hc.get("Runtime") == self.ex.cfg.required_runtime, "network_none": hc.get("NetworkMode") == "none", "not_privileged": hc.get("Privileged") is False,
                  "readonly_rootfs": hc.get("ReadonlyRootfs") is True, "cap_drop_all": "ALL" in (hc.get("CapDrop") or []), "no_binds": not hc.get("Binds"),
                  "no_mounts": not (h or {}).get("Mounts"), "no_pid_host": not hc.get("PidMode"), "ipc_private": hc.get("IpcMode") in ("private", ""),
                  "pids_limit": hc.get("PidsLimit") == L.pids, "memory": hc.get("Memory") == L.memory_mib * MIB, "memory_swap": hc.get("MemorySwap") == L.memory_mib * MIB,
                  "cpus": hc.get("NanoCpus") == int(L.cpus * 1e9), "no_new_privs": "no-new-privileges" in " ".join(hc.get("SecurityOpt") or []), "no_devices": not hc.get("Devices")}
        return Gate(bool(h) and r.status == "OK" and all(checks.values()), {k: bool(v) for k, v in checks.items()} if h else {"inspect": False})

    def g_timeout(self) -> Gate:
        r, name = self._run_keep(C_LOOP, timeout=self.loop_timeout)
        try: still = self._inspect(name)
        finally: self._finish(name)
        gone = still is None                           # the timeout path itself must already have removed it
        return Gate(r.status == "TIMED_OUT" and gone and not self._leftovers(), {"status": r.status, "removed_by_timeout_path": gone, "leftovers": self._leftovers()})

    def _leftovers(self) -> bool:
        r = self.ex.docker("ps", "-a", "-q", "--filter", "label=agent.sandbox=1")
        return r.rc != 0 or bool(r.out.strip())

    def g_cleanup(self) -> Gate:
        gone = all(self._inspect(n) is None for n in self.created)
        return Gate(self.cleanup_ok and gone and not self._leftovers(), {"containers_created": len(self.created), "all_removed": gone, "removal_verified": self.cleanup_ok})

    # ------------------------------------------------------------------ templates and measurements
    def _template_ok(self, t: str) -> bool:
        import base64
        good = {"python_unittest": [("test_ok.py", "import unittest\nclass T(unittest.TestCase):\n  def test(self): self.assertEqual(1,1)\n")], "python_compile": [("a.py", "x = 1\n")], "python_build": [("pkg/__init__.py", "x = 1\n")]}[t]
        bad = {"python_unittest": [("test_bad.py", "import unittest\nclass T(unittest.TestCase):\n  def test(self): self.assertEqual(1,2)\n")], "python_compile": [("a.py", "x = (\n")], "python_build": [("pkg/__init__.py", "import definitely_missing_module_xyz\n")]}[t]
        def go(fs):
            from .workspace import Spool
            import tempfile
            sp = Spool(self.ex.cfg.spool_dir if os.path.isdir(self.ex.cfg.spool_dir) else tempfile.gettempdir(), self.ex.cfg.limits.uid)
            try:
                for p, src in fs: sp.add(p, 0o644, base64.b64encode(src.encode()).decode())
                name = "agent-q-" + os.urandom(5).hex()
                return self.ex._exec(self.ex.job_argv(name, t, None, task_id="qualification"), name, sp.finish(), 60, task_id="qualification")
            finally: sp.close()
        a, b = go(good), go(bad)
        return a.status == "OK" and b.status == "FAILED" and a.cleanup in ("verified",) and b.cleanup in ("verified",)

    def measure(self) -> tuple[dict, str]:
        """Real measurements or nothing. Overhead must come out strictly positive after subtracting the known allocation."""
        try: idle = self.cg.service_memory_mib()
        except OSError as e: return {}, f"service memory unreadable: {e}"
        with Held(self, C_PEAK, memory_mib=self.ex.cfg.limits.memory_mib, pids=16, cpus=0.5) as h:
            if b"READY" not in h.out: return {}, "peak canary did not reach READY"
            peak = self.cg.service_memory_mib()
        delta = peak - idle; over = delta - PEAK_ALLOC_MIB
        try: rss = int(open("/proc/self/status").read().split("VmRSS:")[1].split()[0]) // 1024
        except (OSError, IndexError, ValueError): return {}, "runner RSS unreadable"
        if idle <= 0 or delta <= 0 or over <= 0 or rss <= 0: return {}, f"ambiguous measurement (idle={idle} delta={delta} overhead={over} rss={rss}): not recorded"
        return {"engine_idle_mib": idle, "job_peak_mib": delta, "job_overhead_mib": over, "runner_rss_mib": rss}, ""

    # ------------------------------------------------------------------ driver
    def run(self) -> dict:
        from .lock import LockHeld, ProcessLock
        try: lock = ProcessLock(self.ex.cfg.effective_lock_path()).acquire()
        except LockHeld as e: return {"qualified": False, "reason": f"coordination: {e}"}      # the serving runner (or another qualification) owns the containers
        try: return self._run()
        finally: lock.release()

    def _run(self) -> dict:
        ex = self.ex; notes: list[str] = []
        bad = ex.daemon_problems()                                  # prerequisite gate: validate BEFORE any listing/removal/fixture
        if bad: return {"qualified": False, "reason": "daemon/socket/identity validation failed; nothing was listed, removed or run", "failed": bad[:8], "reconciled": False}
        rep = ex.reconcile()
        if rep.get("error") or not ex.reconciled: return {"qualified": False, "reason": "startup reconciliation did not succeed", "reconcile": rep, "reconciled": False}
        v = ex.verify()
        pre = [c for c in v["checks"] if not c["ok"] and not c["name"].startswith("attestation")]
        if pre: return {"qualified": False, "reason": "verification failed before any fixture ran", "failed": pre, "reconciled": ex.reconciled}
        try: info = json.loads(ex.docker("info", "--format", "{{json .}}").out)
        except Exception: return {"qualified": False, "reason": "daemon info unreadable"}
        gates: dict[str, Gate] = {}
        plan = [("runtime_identity", lambda: self.g_runtime_identity(info)), ("workload_identity", self.g_workload_identity),
                ("cgroup_membership", self.g_cgroup_membership), ("memory_enforcement", self.g_memory), ("pids_enforcement", self.g_pids),
                ("cpu_enforcement", self.g_cpu), ("network_isolation", self.g_network), ("fs_isolation", self.g_fs),
                ("security_settings", self.g_security), ("timeout_kill", self.g_timeout)]
        for name, fn in plan:
            if gates and not all(g.passed for g in gates.values()):      # stop on the first failed prerequisite gate: no heavier fixtures run on a doubtful sandbox
                gates[name] = Gate(False, {"skipped": "an earlier gate failed"}); continue
            try: gates[name] = fn()
            except Exception as e: gates[name] = Gate(False, {"error": type(e).__name__}); notes.append(f"{name}: {type(e).__name__}")
        tpl: list[str] = []; measured: dict = {}
        if all(g.passed for g in gates.values()):
            for t in TEMPLATES:
                try:
                    if self._template_ok(t): tpl.append(t)
                except Exception as e: notes.append(f"template {t}: {type(e).__name__}")
            try: measured, why = self.measure()
            except Exception as e: measured, why = {}, f"measure: {type(e).__name__}"
            if why: notes.append(why)
        else:                                                         # a mandatory gate failed: NO further workload of any kind (templates, measurements); only cleanup, reconciliation and the report remain
            notes.append("a mandatory gate failed: template executions and memory measurements were not started")
        try: gates["cleanup"] = self.g_cleanup()
        except Exception as e: gates["cleanup"] = Gate(False, {"error": type(e).__name__})
        cfg = ex.cfg
        try: dsha = sha256_file(cfg.daemon_config_path)
        except OSError: dsha = "0" * 64; notes.append("daemon config unreadable")
        try: manifest = helper_manifest(cfg.runsc_path)
        except OSError: manifest = {}; notes.append("runtime manifest unreadable")
        final = ex.reconcile()                                      # a failed final cleanup can never yield OK
        if final.get("error") or not ex.reconciled or final.get("removed"): notes.append("final reconciliation found/removed leftovers or failed"); gates["cleanup"] = Gate(False, {"final_reconcile": "failed or found leftovers"})
        ok = all(gates[g].passed for g in GATES) and bool(measured) and ex.reconciled and len(tpl) == len(TEMPLATES) and bool(manifest) and dsha != "0" * 64
        att = {"schema_version": SCHEMA, "created": float(time.time()), "qualification_id": os.urandom(8).hex(), "daemon_id": str(info.get("ID", "")),
               "daemon_endpoint": cfg.docker_socket, "runtime_path": cfg.runsc_path, "runtime_args": list(cfg.approved_runtime_args), "runtime_manifest": manifest,
               "daemon_config_sha256": dsha, "image_id": cfg.image_id, "kernel": ex.kernel(), "policy_hash": cfg.policy_hash(),
               "evidence": {g: {"passed": gates[g].passed, "facts": gates[g].facts} for g in GATES}, "templates": tpl, "measured": measured, "notes": notes}
        return {"qualified": ok, "reconciled": bool(ex.reconciled), "attestation": att, "reconcile": rep, "final_reconcile": final}
