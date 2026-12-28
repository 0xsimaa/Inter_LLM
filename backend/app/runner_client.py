"""API-side client for the sandbox runner. The API never sees the Docker socket, never starts containers and has no
Docker code. It talks typed RPC over a Unix socket whose server it authenticates (peer UID + shared-token handshake)."""
from __future__ import annotations

import base64
import hashlib
import os
import re
import socket
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path

from runner import protocol as P
from pydantic import ValidationError

from runner.contract import MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES, TEMPLATE_NAMES, CancelResp, ResultResp, StatusResp
from .config import Settings
from . import protected
from .safefs import SECRET_NAMES, SKIP_DIRS


def runner_task_id(task_id: str) -> str:
    """Stable 16-hex id the runner uses for cancellation of this agent task."""
    import hashlib
    return hashlib.sha256(("interllm-task:" + task_id).encode()).hexdigest()[:16]


@dataclass
class RunResult:
    status: str                 # OK | FAILED | TIMED_OUT | BLOCKED | ERROR | DEFERRED | BUSY | ABORTED | CANCELLED
    exit_code: int | None = None
    output: str = ""
    truncated: bool = False
    detail: str = ""
    duration_s: float = 0.0
    shortfall_mib: int = 0
    cleanup: str = "n/a"
    task_id: str = ""


@dataclass
class RuntimeStatus:
    ok: bool
    checks: list[dict] = field(default_factory=list)
    checked_at: float = 0.0
    templates: list[str] = field(default_factory=list)
    measured: dict = field(default_factory=dict)
    reconciled: bool = True

    def block_reason(self) -> str:
        return "; ".join(c["name"] + ": " + c["detail"] for c in self.checks if not c["ok"]) or "unverified"


def scan_files(workspace: Path, exclude=frozenset()) -> list[tuple[str, str, int, int]]:
    """(rel, abs, size, mode) for regular, single-link, non-secret files only. Sizes are exact (they become total_bytes). `exclude` = proposed deletions:
    the runner must see EXACTLY the tree a human would approve, i.e. without them."""
    out, total = [], 0
    for dp, dirs, fs in os.walk(workspace, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(dp, d)))
        for n in sorted(fs):
            p = os.path.join(dp, n); rel = os.path.relpath(p, workspace).replace(os.sep, "/")
            if rel in exclude: continue
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1 or SECRET_NAMES.search(rel) or st.st_size > MAX_FILE_BYTES: continue
            try:
                with open(p, "rb") as fh: head = fh.read(2_000_000)
            except OSError: continue
            if protected.data_reason(head): continue
            total += st.st_size
            if len(out) >= MAX_FILES or total > MAX_TOTAL_BYTES: raise ValueError("workspace exceeds runner limits")
            out.append((rel, p, st.st_size, st.st_mode & 0o777))
    return out


def tree_digest(workspace: Path, exclude=frozenset()) -> str:
    """Digest of the exact file set the runner receives (paths, modes, contents), deletions removed. Verification evidence is bound to this value."""
    h = hashlib.sha256()
    for rel, p, size, mode in scan_files(workspace, exclude):
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        try: data = os.read(fd, size + 1)
        finally: os.close(fd)
        h.update(f"{rel}\0{mode:o}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return h.hexdigest()


def read_file_frame(rel: str, p: str, size: int, mode: int) -> dict:
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if st.st_size != size or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1: raise ValueError("file changed while sending")
        data = os.read(fd, size + 1)
    finally: os.close(fd)
    if len(data) != size: raise ValueError("file changed while sending")
    return {"t": "file", "path": rel, "mode": mode, "data": base64.b64encode(data).decode()}


def collect_files(workspace: Path) -> list[dict]:
    """All frames at once (tests / tiny inputs). The client itself streams one file at a time."""
    return [read_file_frame(*x) for x in scan_files(workspace)]


class RunnerClient:
    def __init__(self, settings: Settings, *, connect=None):
        self.s = settings
        self._connect = connect          # test seam: returns a connected socket
        self._cache: tuple[float, RuntimeStatus] | None = None

    def _open(self) -> socket.socket:
        s = self.s
        if not s.runner_socket or s.runner_uid < 0 or not s.runner_token_file:
            raise ConnectionError("runner not configured (AGENT_RUNNER_SOCKET / AGENT_RUNNER_UID / AGENT_RUNNER_TOKEN_FILE)")
        if os.path.realpath(s.runner_socket) in ("/var/run/docker.sock", "/run/docker.sock") or "docker" in os.path.basename(s.runner_socket).lower():
            raise ConnectionError("the runner endpoint must not be a Docker socket")
        if self._connect: c = self._connect()
        else:
            st = os.lstat(s.runner_socket)
            if not stat.S_ISSOCK(st.st_mode) or st.st_uid != s.runner_uid or st.st_mode & 0o007:
                raise ConnectionError("runner socket has wrong type/owner/mode")
            c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); c.settimeout(10); c.connect(s.runner_socket)
        _, uid, _ = P.peer_cred(c)
        if uid != s.runner_uid: c.close(); raise ConnectionError("runner peer UID is not the expected worker identity")
        P.client_handshake(c, P.load_token(s.runner_token_file), time.monotonic() + 10)
        return c

    def verify(self, force: bool = False) -> RuntimeStatus:
        """UI status only (cached ~20 s). Execution authorization is decided by the runner, freshly, for every job."""
        if self._cache and not force and time.time() - self._cache[0] < 20: return self._cache[1]
        try:
            c = self._open()
            try:
                P.send(c, {"t": "status", "force": bool(force)}); r = StatusResp.model_validate(P.recv(c, time.monotonic() + 30))
            finally: c.close()
            st = RuntimeStatus(r.qualified, r.checks, time.time(), r.templates, r.measured, r.reconciled)
        except (OSError, P.ProtocolError, ValueError, ValidationError) as e:
            st = RuntimeStatus(False, [{"name": "runner_reachable", "ok": False, "detail": f"{type(e).__name__}: {str(e)[:150]}"}], time.time())
        self._cache = (time.time(), st)
        return st

    def cancel(self, task_id: str) -> bool:
        """Typed cancel RPC on a fresh authenticated connection (the running exec connection is busy)."""
        try:
            c = self._open()
            try:
                P.send(c, {"t": "cancel", "task_id": task_id}); return CancelResp.model_validate(P.recv(c, time.monotonic() + 10)).found
            finally: c.close()
        except (OSError, P.ProtocolError, ValueError, ValidationError): return False

    def run(self, template: str, workspace: Path, target: str | None = None, timeout: int | None = None, task_id: str | None = None, exclude=frozenset()) -> RunResult:
        if template not in TEMPLATE_NAMES: return RunResult("BLOCKED", detail="template not offered by the runner contract")
        task_id = task_id if task_id and re.fullmatch(r"[0-9a-f]{16}", task_id) else os.urandom(8).hex()
        try:
            files = scan_files(workspace, exclude)
            c = self._open()
        except (OSError, P.ProtocolError, ValueError) as e:
            return RunResult("BLOCKED", detail=f"runner unavailable: {type(e).__name__}: {str(e)[:150]}", task_id=task_id)
        deadline = time.monotonic() + 200
        try:
            c.settimeout(60)
            P.send(c, {"t": "exec", "task_id": task_id, "template": template, "target": target, "timeout": int(min(timeout or 90, 90)),
                       "nfiles": len(files), "total_bytes": sum(f[2] for f in files)})
            # early admission: the runner may answer BLOCKED/DEFERRED/BUSY before we upload anything
            import select
            r0, _, _ = select.select([c], [], [], 0.3)
            if r0: return self._result(P.recv(c, deadline), task_id)
            for f in files: P.send(c, read_file_frame(*f))      # one file in memory at a time
            P.send(c, {"t": "run"})
            return self._result(P.recv(c, deadline), task_id)
        except (OSError, P.ProtocolError, ValueError) as e:
            return RunResult("ERROR", detail=f"runner connection failed: {type(e).__name__}", task_id=task_id)
        finally:
            try: c.close()
            except OSError: pass

    @staticmethod
    def _result(raw: dict, task_id: str) -> RunResult:
        try: r = ResultResp.model_validate(raw)
        except ValidationError: return RunResult("ERROR", detail="runner returned a malformed response", task_id=task_id)
        return RunResult(r.status, r.exit_code, r.output, r.truncated, r.detail, r.duration_s, r.shortfall_mib, r.cleanup, task_id)
