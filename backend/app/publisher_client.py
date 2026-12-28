"""API-side client of the restricted publisher. The API holds NO publishing authority: it relays a proposal plus a human-made Ed25519 approval.
The channel secret authenticates the transport only. Unconfigured/unreachable publisher => refusal (fail closed, no local write path)."""
from __future__ import annotations

import os
import socket
import stat
import time

from publisher.bundle import assemble, make_proposal
from runner import protocol as P

from .config import Settings


class PublisherUnavailable(Exception): ...
class PublisherRefused(Exception): ...


class PublisherClient:
    def __init__(self, settings: Settings, *, connect=None):
        self.s, self._connect = settings, connect

    def _open(self):
        s = self.s
        if not s.publisher_socket or s.publisher_uid < 0 or not s.publisher_key_file:
            raise PublisherUnavailable("publisher not configured (AGENT_PUBLISHER_SOCKET / AGENT_PUBLISHER_UID / AGENT_PUBLISHER_KEY_FILE)")
        if self._connect: return self._connect()
        st = os.lstat(s.publisher_socket)
        if not stat.S_ISSOCK(st.st_mode) or st.st_uid != s.publisher_uid or st.st_mode & 0o007: raise PublisherUnavailable("publisher socket has wrong type/owner/mode")
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); c.settimeout(10); c.connect(s.publisher_socket)
        _, uid, _ = P.peer_cred(c)
        if uid != s.publisher_uid: c.close(); raise PublisherUnavailable("publisher peer UID is not the expected identity")
        return c

    def token(self) -> bytes:
        try: return P.load_token(self.s.publisher_key_file)
        except P.ProtocolError as e: raise PublisherUnavailable(f"publisher key unusable: {e}") from e

    def available(self) -> bool:
        try: self.token(); return bool(self.s.publisher_socket)
        except PublisherUnavailable: return False

    @staticmethod
    def proposal(*, source_id, task_id, snapshot_fingerprint, changeset, approved_digest) -> dict:
        return make_proposal(source_id=source_id, task_id=task_id, snapshot_fingerprint=snapshot_fingerprint, changeset=changeset, approved_digest=approved_digest)

    def _rpc(self, req: dict) -> dict:
        tok = self.token()
        try:
            c = self._open()
            try:
                P.client_handshake(c, tok, time.monotonic() + 10); P.send(c, req); return P.recv(c, time.monotonic() + 60)
            finally: c.close()
        except (OSError, P.ProtocolError, ValueError) as e:
            if isinstance(e, PublisherUnavailable): raise
            raise PublisherUnavailable(f"publisher unreachable: {type(e).__name__}") from e

    def undo_proposal(self, source_id: str, task_id: str) -> dict:
        r = self._rpc({"t": "undo_proposal", "source_id": source_id, "task_id": task_id})
        if r.get("t") != "result" or r.get("ok") is not True or not isinstance(r.get("proposal"), dict): raise PublisherRefused(str(r.get("error", "refused"))[:300])
        return r["proposal"]

    def publish(self, proposal: dict, approval: dict, requested_by: str = "") -> list[str]:
        tok = self.token(); bundle = assemble(proposal, approval, requested_by)
        try:
            c = self._open()
            try:
                P.client_handshake(c, tok, time.monotonic() + 10); P.send(c, {"t": "apply", "bundle": bundle}); r = P.recv(c, time.monotonic() + 60)
            finally: c.close()
        except (OSError, P.ProtocolError, ValueError) as e:
            if isinstance(e, PublisherUnavailable): raise
            raise PublisherUnavailable(f"publisher unreachable: {type(e).__name__}") from e
        if r.get("t") != "result" or r.get("ok") is not True or not isinstance(r.get("applied"), list): raise PublisherRefused(str(r.get("error", "refused"))[:300])
        return [str(x) for x in r["applied"]]
