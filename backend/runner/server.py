"""Unix-socket RPC server. Authenticates three ways: filesystem permissions (dedicated group containing only the API identity),
SO_PEERCRED UID allowlist, and token-based mutual challenge-response. Bounded connections, absolute deadlines, streaming upload."""
from __future__ import annotations

import os
import select
import socket
import stat
import threading
import time

from pydantic import ValidationError

from . import protocol as P
from .config import RunnerConfig
from .contract import CancelReq, CancelResp, ExecReq, FileMsg, ResultResp, RunMsg, StatusReq, StatusResp, decoded_len
from .executor import Executor
from .workspace import Spool
from app.safefs import PathError


def _err(c, detail, status="ERROR"):
    try: P.send(c, ResultResp(status=status, detail=detail).model_dump())
    except (OSError, P.ProtocolError): pass


class Cancelled(Exception): ...


def recv_or_cancel(c, deadline, cancel: threading.Event, clock=time.monotonic) -> dict:
    """Wait for the next frame, polling the cancel flag; a stalled peer is bounded by the absolute request deadline."""
    while True:
        if cancel.is_set(): raise Cancelled()
        if clock() >= deadline: raise P.ProtocolError("deadline exceeded")
        r, _, _ = select.select([c], [], [], 0.2)
        if r: return P.recv(c, deadline)


class Server:
    def __init__(self, cfg: RunnerConfig, ex: Executor, token: bytes, log=lambda *a: None, clock=time.monotonic):
        self.cfg, self.ex, self.token, self.log, self.clock = cfg, ex, token, log, clock
        self.stop = threading.Event()
        self.slots = threading.BoundedSemaphore(cfg.max_connections)
        self._last_status = 0.0
        self._status_lock = threading.Lock()

    # -------------------------------------------------------------- socket setup
    def bind(self) -> socket.socket:
        problems = self.cfg.validate()
        if problems: raise PermissionError("invalid runner configuration: " + "; ".join(problems))
        d = os.path.dirname(self.cfg.ipc_path)
        st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o007:
            raise PermissionError("IPC directory must be a real directory owned by the runner and closed to others")
        if st.st_gid != self.cfg.ipc_gid: raise PermissionError("IPC directory group is not the dedicated IPC group")
        parent = os.lstat(os.path.dirname(d))
        if parent.st_mode & 0o002 and not parent.st_mode & 0o1000: raise PermissionError("IPC parent directory is world-writable")
        try:
            old = os.lstat(self.cfg.ipc_path)
            if stat.S_ISSOCK(old.st_mode) and old.st_uid == os.geteuid(): os.unlink(self.cfg.ipc_path)
            else: raise FileExistsError("refusing to replace a non-socket or foreign file at the IPC path")
        except FileNotFoundError: pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_mask = os.umask(0o117)
        try: s.bind(self.cfg.ipc_path)
        except BaseException: s.close(); raise
        finally: os.umask(old_mask)
        try:
            os.chmod(self.cfg.ipc_path, 0o660)
            sst = os.lstat(self.cfg.ipc_path)
            if sst.st_gid != self.cfg.ipc_gid or sst.st_mode & 0o007 or sst.st_uid != os.geteuid(): raise PermissionError("socket ownership/mode not as required")
            s.listen(self.cfg.max_connections)
        except BaseException:
            s.close()
            try: os.unlink(self.cfg.ipc_path)
            except OSError: pass
            raise
        return s

    def serve(self, srv: socket.socket):
        from .lock import LockHeld, ProcessLock
        try: self.lock = ProcessLock(self.cfg.effective_lock_path()).acquire()      # held for the whole serving life; qualification cannot run (or reconcile) meanwhile
        except LockHeld as e:
            srv.close(); self.log("lock", str(e)); raise SystemExit(f"runner refuses to serve: {e}")
        rep = self.ex.reconcile()                                    # startup reconciliation BEFORE accepting work
        self.log("reconcile", {k: (len(v) if isinstance(v, list) else v) for k, v in rep.items()})
        srv.settimeout(0.5)
        while not self.stop.is_set():
            try: c, _ = srv.accept()
            except socket.timeout: continue
            if not self.slots.acquire(blocking=False):
                c.close(); continue                                  # connection cap: drop, do not queue
            threading.Thread(target=self._wrap, args=(c,), daemon=True).start()
        try: srv.close(); os.unlink(self.cfg.ipc_path)
        except OSError: pass

    def _wrap(self, c):
        try: self.handle(c)
        finally: self.slots.release()

    # -------------------------------------------------------------- one connection
    def handle(self, c: socket.socket):
        try:
            hs = self.clock() + self.cfg.handshake_deadline_s
            c.settimeout(self.cfg.handshake_deadline_s)
            pid, uid, gid = P.peer_cred(c)
            if uid != self.cfg.api_uid:
                self.log("rejected peer uid", uid); return
            P.server_handshake(c, self.token, hs)
            deadline = self.clock() + self.cfg.request_deadline_s
            req = P.recv(c, deadline)
            t = req.get("t")
            if t == "status": self._status(c, req)
            elif t == "cancel": self._cancel(c, req)
            elif t == "exec": self._exec(c, req, deadline)
            else: _err(c, "unknown request")
        except P.ProtocolError as e:
            self.log("protocol error", str(e)[:80])
        except (OSError, ValueError) as e:
            self.log("connection error", type(e).__name__)
        finally:
            try: c.close()
            except OSError: pass

    def _status(self, c, req):
        try: r = StatusReq.model_validate(req)
        except ValidationError: return _err(c, "bad request")
        with self._status_lock:
            now = self.clock()
            fresh = r.force and now - self._last_status >= self.cfg.status_min_interval_s
            if fresh: self._last_status = now
        v = self.ex.verify() if fresh else self.ex.status_view()
        P.send(c, StatusResp(ok=v["ok"], qualified=v["qualified"], checks=v["checks"], templates=v["templates"], measured=v["measured"],
                             reconciled=v.get("reconciled", True)).model_dump())

    def _cancel(self, c, req):
        try: r = CancelReq.model_validate(req)
        except ValidationError: return _err(c, "bad request")
        P.send(c, CancelResp(found=self.ex.cancel(r.task_id)).model_dump())

    def _exec(self, c, req, deadline):
        try: r = ExecReq.model_validate(req)
        except ValidationError: return _err(c, "bad request")
        if not os.path.isdir(self.cfg.spool_dir): return _err(c, "spool directory unavailable", "BLOCKED")
        ticket = self.ex.begin(r.task_id, r.template)               # early admission: refuse BEFORE reading any workspace byte
        if isinstance(ticket, ResultResp): return P.send(c, ticket.model_dump())
        sp = None
        try:
            sp = Spool(self.cfg.spool_dir, self.cfg.limits.uid)
            got = 0
            for _ in range(r.nfiles):
                try: f = FileMsg.model_validate(recv_or_cancel(c, deadline, ticket.cancel, self.clock))
                except ValidationError: ticket.abandon(); return _err(c, "bad file frame")
                try: n = decoded_len(f.data)
                except ValueError: ticket.abandon(); return _err(c, "invalid base64")
                got += n
                if got > r.total_bytes: ticket.abandon(); return _err(c, "declared size exceeded")
                try: sp.add(f.path, f.mode, f.data)
                except PathError as e: ticket.abandon(); return _err(c, f"rejected input: {e}")
            try: RunMsg.model_validate(recv_or_cancel(c, deadline, ticket.cancel, self.clock))
            except ValidationError: ticket.abandon(); return _err(c, "expected run")
            fh = sp.finish()
            threading.Thread(target=self._watch_peer, args=(c, ticket), daemon=True).start()
            res = ticket.run(fh, r.target, r.timeout)
            P.send(c, res.model_dump())
        except Cancelled:
            ticket.abandon(); P.send(c, ResultResp(status="CANCELLED", detail="cancelled during transfer").model_dump())
        except P.ProtocolError:
            ticket.cancel.set(); ticket.abandon()                    # interrupted/slow transfer: nothing runs, slot released
            raise
        finally:
            ticket.abandon()
            if sp: sp.close()

    def _watch_peer(self, c, ticket):
        """If the API disconnects while the job runs, cancel the job. (Normal cancel arrives as a separate typed `cancel` request.)"""
        while not self.stop.is_set() and ticket.ex.tickets.get(ticket.task_id) is ticket:
            try:
                r, _, _ = select.select([c], [], [], 0.25)
                if r and c.recv(1, socket.MSG_PEEK) == b"":
                    ticket.cancel.set(); return
            except (OSError, ValueError): ticket.cancel.set(); return
