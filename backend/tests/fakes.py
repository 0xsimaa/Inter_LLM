"""TEST-ONLY doubles for the Docker CLI. Nothing here starts a process or opens a socket.
FakeDocker keeps REAL container state (nonexistent / created / running / exited / removed): inspecting or removing a container that
does not exist fails like Docker does, so lifecycle bugs cannot hide behind a permissive double."""
from __future__ import annotations

import io
import json
import subprocess
import tarfile
import threading
import time

from runner.spawn import Done

GOOD_INFO = {"ID": "WORKER-DAEMON-ID", "SecurityOptions": ["name=seccomp,profile=builtin", "name=rootless", "name=cgroupns"],
             "CgroupVersion": "2", "CgroupDriver": "systemd", "DockerRootDir": "/var/lib/interllm-worker/docker",
             "DefaultRuntime": "runsc",
             "Runtimes": {"runc": {"path": "runc"}, "runsc": {"path": "@RUNSC@", "runtimeArgs": ["--platform=systrap", "--network=none", "--systemd-cgroup"]}}}
IMAGE = "sha256:" + "a" * 64
MIB = 1024 * 1024


class Sink:
    def __init__(self): self.buf = bytearray(); self.closed = threading.Event()
    def write(self, b): self.buf.extend(b); return len(b)
    def close(self): self.closed.set()


class Stdout:
    """Yields scripted data, then blocks until the process is done (like a pipe), then EOF."""
    def __init__(self, data: bytes, done: threading.Event): self.data, self.done, self.pos = data, done, 0
    def read(self, n):
        if self.pos < len(self.data):
            c = self.data[self.pos:self.pos + n]; self.pos += len(c); return c
        self.done.wait(30); return b""


class FakeProc:
    def __init__(self, rc, out: bytes, *, hold=False, hang=False, duration=0.0, rc_fn=None, on_exit=None):
        self.stdin, self.rc, self.hold, self.hang, self.duration, self.rc_fn, self.on_exit = Sink(), rc, hold, hang, duration, rc_fn, on_exit
        self.done = threading.Event(); self.returncode = None; self.killed = False
        self.stdout = Stdout(out, self.done)
        threading.Thread(target=self._life, daemon=True).start()
    def _life(self):
        if self.hold or self.hang: return                      # runs until killed
        self.stdin.closed.wait(30); time.sleep(self.duration)
        self.finish(self.rc_fn(bytes(self.stdin.buf)) if self.rc_fn else self.rc)
    def finish(self, rc):
        if self.done.is_set(): return
        self.returncode = rc; self.done.set()
        if self.on_exit: self.on_exit(rc)
    def wait(self, timeout=None):
        if not self.done.wait(timeout): raise subprocess.TimeoutExpired("fake", timeout)
        return self.returncode
    def kill(self):
        """Client-side kill (the `docker run` CLI process). Like real Docker this does NOT stop or remove the container."""
        self.killed = True
        if not self.done.is_set(): self.returncode = 137; self.done.set()


class Container:
    def __init__(self, name, argv):
        self.name, self.argv = name, argv
        self.id = (name.encode().hex() * 8)[:64]
        self.state = "created"; self.exit = None; self.oom = False; self.proc: FakeProc | None = None
        self.pid = 4000 + sum(name.encode()) % 900
        self.cfg = self._parse(argv)
    @staticmethod
    def _parse(argv):
        i = argv.index("run") + 1; c = {"rm": False, "labels": [], "secopt": [], "capdrop": []}
        while i < len(argv):
            a = argv[i]
            if a == "--rm": c["rm"] = True; i += 1
            elif a == "-i": i += 1
            elif a in ("--name", "--runtime", "--network", "--ipc", "--pids-limit", "--memory", "--memory-swap", "--cpus", "--ulimit", "--shm-size", "--tmpfs",
                       "--user", "--workdir", "-e", "--label", "--security-opt", "--cap-drop"):
                v = argv[i + 1]; i += 2
                if a == "--label": c["labels"].append(v)
                elif a == "--security-opt": c["secopt"].append(v)
                elif a == "--cap-drop": c["capdrop"].append(v)
                else: c[a] = v
            elif a == "--read-only": c["ro"] = True; i += 1
            elif a.startswith("-"): c.setdefault("unknown", []).append(a); i += 1
            else: c["image"] = a; c["cmd"] = argv[i + 1:]; break
        return c
    def hostconfig(self):
        c = self.cfg; mem = int(c["--memory"].rstrip("m")) * MIB if "--memory" in c else 0
        swap = int(c["--memory-swap"].rstrip("m")) * MIB if "--memory-swap" in c else 0
        return {"Runtime": c.get("--runtime", "runc"), "NetworkMode": c.get("--network", "default"), "Privileged": False, "ReadonlyRootfs": bool(c.get("ro")),
                "CapDrop": c["capdrop"] or None, "Binds": None, "PidMode": "", "IpcMode": c.get("--ipc", "private"),
                "PidsLimit": int(c["--pids-limit"]) if "--pids-limit" in c else None, "Memory": mem, "MemorySwap": swap,
                "NanoCpus": int(float(c["--cpus"]) * 1e9) if "--cpus" in c else 0, "SecurityOpt": c["secopt"] or None, "Devices": []}


class FakeDocker:
    """Implements the Spawner interface with a stateful container table."""
    def __init__(self, info=None, image_id=IMAGE, runsc="/opt/interllm/bin/runsc"):
        base = json.loads(json.dumps(GOOD_INFO).replace("@RUNSC@", runsc))
        self.info = dict(base if info is None else info); self.image_id = image_id
        self.calls: list[list[str]] = []; self.popens: list[list[str]] = []; self.stdins: list[Sink] = []
        self.containers: dict[str, Container] = {}; self.history: list[tuple[str, str]] = []       # (event, name)
        self.job = (0, b"OK\n"); self.job_hang = False; self.job_duration = 0.0; self.flood = False; self.by_content = False
        self.enforce = {"memory": True, "pids": True, "cpu": True}
        self.fail_info = False; self.daemon_down = False; self.fail_rm = False; self.fail_ps = False; self.ps_rc_after_run = None
        self.inspect_mut = None; self.rm: list[str] = []; self.cgroup_prefix = "/user.slice/user-985.slice/user@985.service/interllm-engine.service"
        self.service_mem = 400; self.extra_mem = 0
        self.ident = b'IDENT {"uid":65532,"gid":65532,"capeff":"0000000000000000","nnp":1}\n'
        self.kernel_string = b"KERNEL Linux version 4.4.0 #1 SMP\n"
        self.net = b"NET ['BLOCKED', 'BLOCKED', 'BLOCKED', 'BLOCKED'] IFACES []\n"
        self.fs = b'FS {"/var/run/docker.sock": false, "/run/docker.sock": false, "/home": false, "/run/user": false, "rootfs_writable": false, "work_writable": true}\n'
        self.leftover_orphans: list[str] = []

    # ---- helpers
    def get(self, name): return self.containers.get(name)
    def add_orphan(self, name, task="deadbeefdeadbeef"):
        c = Container(name, ["docker", "run", "--name", name, "--label", "agent.sandbox=1", "--label", f"agent.task={task}", IMAGE_PLACEHOLDER])
        c.state = "exited"; self.containers[name] = c; return c

    # ---- docker CLI (non-streaming)
    def run(self, argv, *, timeout, input=None):
        self.calls.append(list(argv)); sub = argv[3:]
        if self.daemon_down: return Done(1, b"", b"Cannot connect to the Docker daemon")
        if sub[0] == "info": return Done(1, b"", b"boom") if self.fail_info else Done(0, json.dumps(self.info).encode())
        if sub[:2] == ["image", "inspect"]: return Done(0, (self.image_id + "\n").encode())
        if sub[0] == "rm":
            if self.fail_rm: return Done(1, b"", b"permission denied")
            name = sub[-1]; c = self._find(name)
            if c is None: return Done(1, b"", b"Error: No such container: " + name.encode())
            self._remove(c); self.rm.append(name); return Done(0, name.encode())
        if sub[0] == "ps":
            if self.fail_ps: return Done(1, b"", b"ps failed")
            return self._ps(sub)
        if sub[0] == "inspect" and "--format" in sub:
            c = self._find(sub[-1])
            if c is None: return Done(1, b"", b"No such object")
            return Done(0, f"{c.id}|{c.cfg.get('image', '')}|{'1' if 'agent.sandbox=1' in c.cfg['labels'] else ''}".encode())
        if sub[0] == "inspect":
            c = self._find(sub[-1])
            if c is None: return Done(1, b"[]", b"Error: No such object: " + sub[-1].encode())
            d = {"Id": c.id, "Name": "/" + c.name, "State": {"Status": c.state, "Running": c.state == "running", "OOMKilled": c.oom,
                                                           "ExitCode": c.exit if c.exit is not None else 0, "Pid": c.pid if c.state == "running" else 0},
                 "HostConfig": c.hostconfig(), "Mounts": []}
            if self.inspect_mut: self.inspect_mut(d)
            return Done(0, json.dumps([d]).encode())
        return Done(1, b"", b"unsupported in fake")

    def _find(self, key):
        c = self.containers.get(key)
        if c: return c
        return next((x for x in self.containers.values() if x.id.startswith(key)), None)

    def _remove(self, c):
        c.state = "removed"; self.containers.pop(c.name, None); self.history.append(("removed", c.name))
        if c.proc and not c.proc.done.is_set(): c.proc.finish(137)              # the container process dies with the container

    def _ps(self, sub):
        rows = list(self.containers.values()); fmt = None; quiet = "-q" in sub
        for i, a in enumerate(sub):
            if a == "--filter":
                f = sub[i + 1]
                if f.startswith("label="): rows = [c for c in rows if f[6:] in c.cfg["labels"]]
                if f.startswith("name="): n = f[5:].strip("^$").lstrip("/"); rows = [c for c in rows if c.name == n]
            if a == "--format": fmt = sub[i + 1]
            if a == "--filter" and sub[i + 1].startswith("id="): rows = [c for c in rows if c.id == sub[i + 1][3:]]
        if "-a" not in sub: rows = [c for c in rows if c.state == "running"]
        if fmt:
            out = [f"{c.id}|{c.name}|{next((l.split('=',1)[1] for l in c.cfg['labels'] if l.startswith('agent.task=')), '')}" for c in rows]
        else: out = [c.id for c in rows] if quiet else [c.name for c in rows]
        return Done(0, ("\n".join(out) + ("\n" if out else "")).encode())

    # ---- docker run (streaming)
    def popen(self, argv):
        self.popens.append(list(argv))
        c = Container(argv[argv.index("--name") + 1], argv)
        if self.daemon_down or c.name in self.containers:
            p = FakeProc(125, b"docker: conflict or daemon down\n"); self.stdins.append(p.stdin); return p
        self.containers[c.name] = c; c.state = "running"; self.history.append(("created", c.name))
        cmd = " ".join(c.cfg.get("cmd", []))
        mem_mib = int(c.cfg.get("--memory", "0m").rstrip("m") or 0); pids = int(c.cfg.get("--pids-limit", "0") or 0)
        rc, out, hold, hang, oom = self.job[0], self.job[1], False, self.job_hang, False
        mark = next((k for k in ("gvisor", "ident", "net", "fs", "ctl", "memctl", "memhog", "pids", "cpu", "loop", "peak", "quiet") if f"#CANARY:{k}" in cmd), None)
        if mark == "gvisor": rc, out = 0, self.kernel_string
        elif mark == "ident": rc, out = 0, self.ident
        elif mark == "net": rc, out = 0, self.net
        elif mark == "fs": rc, out = 0, self.fs
        elif mark == "ctl": rc, out, hold = 0, b"READY\n", True
        elif mark == "memctl": rc, out = 0, b"ALLOCATED_SMALL\n"
        elif mark == "memhog":
            if self.enforce["memory"] and mem_mib < 600: rc, out, oom = 137, b"", True
            else: rc, out = 0, b"ALLOCATED\n"
        elif mark == "pids": rc, out, hold = 0, f"FORKED {pids - 1 if self.enforce['pids'] else 200}\nREADY\n".encode(), True
        elif mark == "cpu": rc, out, hold = 0, b"READY\n", True
        elif mark == "loop": rc, out, hang = None, b"", True
        elif mark == "peak": rc, out, hold = 0, b"READY\n", True; self.extra_mem = 512 + 190
        elif mark == "quiet": rc, out = 0, b"x\n"
        elif self.flood: out = b"x" * (3 * 1024 * 1024)
        fn = (lambda b: 1 if (b"assertEqual(1,2)" in b or b"x = (" in b or b"definitely_missing_module_xyz" in b) else 0) if (self.by_content and mark is None) else None

        def on_exit(code):
            c.exit = code; c.oom = oom or c.oom
            if c.state != "removed":
                c.state = "exited"
                if c.cfg["rm"]: self._remove(c)
        p = FakeProc(rc, out, hold=hold, hang=hang, duration=self.job_duration if mark is None else 0.0, rc_fn=fn, on_exit=on_exit)
        c.proc = p; self.stdins.append(p.stdin); return p


IMAGE_PLACEHOLDER = IMAGE


class FakeCgroups:
    """Fake of the host-side cgroup reader used by the qualifier (membership + controller files + service memory)."""
    def __init__(self, fd: FakeDocker): self.fd = fd
    def _c(self, pid): return next((c for c in self.fd.containers.values() if c.pid == pid and c.state == "running"), None)
    def locate(self, pid):
        c = self._c(pid)
        return None if c is None else f"{self.fd.cgroup_prefix}/docker-{c.id[:12]}.scope"
    def read(self, path, name):
        c = next((x for x in self.fd.containers.values() if path.endswith(f"docker-{x.id[:12]}.scope")), None)
        if c is None: raise FileNotFoundError(path)
        hc = c.hostconfig(); e = self.fd.enforce
        if name == "memory.max": return str(hc["Memory"] if e["memory"] else "max")
        if name == "pids.max": return str(hc["PidsLimit"] if e["pids"] else "max")
        if name == "cpu.max": return f"{int(hc['NanoCpus'] / 1e9 * 100000)} 100000" if e["cpu"] else "max 100000"
        if name == "pids.events": return f"max {3 if e['pids'] else 0}\n"
        if name == "cpu.stat": return f"usage_usec 2000000\nnr_periods 40\nnr_throttled {25 if e['cpu'] else 0}\nthrottled_usec {900000 if e['cpu'] else 0}\n"
        if name == "memory.events": return "low 0\nhigh 0\nmax 1\noom 1\noom_kill 1\n"
        raise FileNotFoundError(name)
    def service_memory_mib(self): return self.fd.service_mem + self.fd.extra_mem if any(c.state == "running" and "#CANARY:peak" in " ".join(c.cfg.get("cmd", [])) for c in self.fd.containers.values()) else self.fd.service_mem


def tar_names(sink: Sink) -> dict[str, bytes]:
    out = {}
    with tarfile.open(fileobj=io.BytesIO(bytes(sink.buf)), mode="r:") as t:
        for m in t.getmembers(): out[m.name] = t.extractfile(m).read()
    return out
