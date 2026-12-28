"""Publisher service: Unix socket, SO_PEERCRED allowlist (the API UID), token-based mutual authentication, one request type."""
from __future__ import annotations

import os
import socket
import stat
import threading
import time

from runner import protocol as P

from .core import PublishError, Publisher


class PublisherServer:
    def __init__(self, pub: Publisher, token: bytes, sock_path: str, api_uid: int, log=lambda *a: None):
        self.pub, self.token, self.path, self.api_uid, self.log = pub, token, sock_path, api_uid, log
        self.stop = threading.Event(); self.lock = threading.Lock()

    def bind(self) -> socket.socket:
        if self.api_uid <= 0: raise PermissionError("api_uid must be explicit and non-root")
        d = os.path.dirname(self.path); st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o007: raise PermissionError("socket directory must be private to the publisher")
        try:
            old = os.lstat(self.path)
            if stat.S_ISSOCK(old.st_mode) and old.st_uid == os.geteuid(): os.unlink(self.path)
            else: raise FileExistsError("refusing to replace a non-socket at the publisher path")
        except FileNotFoundError: pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); m = os.umask(0o117)
        try: s.bind(self.path)
        finally: os.umask(m)
        os.chmod(self.path, 0o660); s.listen(2); return s

    def serve(self, srv):
        srv.settimeout(0.5)
        while not self.stop.is_set():
            try: c, _ = srv.accept()
            except socket.timeout: continue
            threading.Thread(target=self.handle, args=(c,), daemon=True).start()

    def handle(self, c):
        try:
            _, uid, _ = P.peer_cred(c)
            if uid != self.api_uid: return
            P.server_handshake(c, self.token, time.monotonic() + 10)
            req = P.recv(c, time.monotonic() + 30)
            if req.get("t") == "undo_proposal" and isinstance(req.get("source_id"), str) and isinstance(req.get("task_id"), str):
                with self.lock:
                    try: return P.send(c, {"t": "result", "ok": True, "proposal": self.pub.undo_proposal(req["source_id"], req["task_id"])})
                    except PublishError as e: return P.send(c, {"t": "result", "ok": False, "error": str(e)[:300]})
                    except Exception as e: self.log("undo failure", type(e).__name__); return P.send(c, {"t": "result", "ok": False, "error": "undo proposal failed"})
            if req.get("t") != "apply" or not isinstance(req.get("bundle"), dict):
                return P.send(c, {"t": "result", "ok": False, "error": "unknown request"})
            with self.lock:
                try: P.send(c, {"t": "result", "ok": True, **self.pub.apply(req["bundle"])})
                except PublishError as e: P.send(c, {"t": "result", "ok": False, "error": str(e)[:300]})
                except Exception as e: self.log("publisher failure", type(e).__name__); P.send(c, {"t": "result", "ok": False, "error": "publication failed and was rolled back"})
        except (P.ProtocolError, OSError, ValueError): pass
        finally:
            try: c.close()
            except OSError: pass
