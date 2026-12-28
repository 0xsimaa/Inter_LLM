"""Length-prefixed JSON framing and mutual challenge-response authentication."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import stat
import struct
import time

from .contract import MAX_FRAME, PROTO


class ProtocolError(Exception): ...


def send(sock: socket.socket, obj: dict):
    b = json.dumps(obj, separators=(",", ":")).encode()
    if len(b) > MAX_FRAME: raise ProtocolError("frame too large")
    sock.sendall(struct.pack(">I", len(b)) + b)


def _arm(sock, deadline):
    """Absolute deadline (time.monotonic()): each blocking call gets only the time that remains."""
    if deadline is None: return
    left = deadline - time.monotonic()
    if left <= 0: raise ProtocolError("deadline exceeded")
    sock.settimeout(left)


def _read(sock, n, deadline=None):
    buf = bytearray()
    while len(buf) < n:
        _arm(sock, deadline)
        try: c = sock.recv(min(65536, n - len(buf)))
        except socket.timeout as e: raise ProtocolError("deadline exceeded") from e
        if not c: raise ProtocolError("connection closed")
        buf.extend(c)
    return bytes(buf)


def recv(sock: socket.socket, deadline: float | None = None) -> dict:
    (n,) = struct.unpack(">I", _read(sock, 4, deadline))
    if n > MAX_FRAME: raise ProtocolError("frame too large")
    try: d = json.loads(_read(sock, n, deadline))
    except ValueError as e: raise ProtocolError("bad json") from e
    if not isinstance(d, dict): raise ProtocolError("frame must be an object")
    return d


TOKEN_MAX = 256


def load_token(path: str, *, trusted_uids: tuple[int, ...] = (0, os.geteuid())) -> bytes:
    """Token file: regular, owned by root or the reading identity, no group/world WRITE and no world READ, 32..256 bytes.
    Opened with O_NOFOLLOW and checked on the open descriptor (no check/use gap). Errors never include the content."""
    try: fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e: raise ProtocolError(f"token file not openable: {type(e).__name__}") from e
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode): raise ProtocolError("token file is not a regular file")
        if st.st_uid not in trusted_uids: raise ProtocolError("token file has an untrusted owner")
        if st.st_mode & 0o027: raise ProtocolError("token file mode too permissive")
        if st.st_size > TOKEN_MAX: raise ProtocolError("token file too large")
        t = os.read(fd, TOKEN_MAX + 1).strip()
    finally: os.close(fd)
    if len(t) < 32: raise ProtocolError("token too short")
    return t


def _mac(token: bytes, role: bytes, *parts: bytes) -> str:
    return hmac.new(token, role + b"|" + b"|".join(parts), hashlib.sha256).hexdigest()


def server_handshake(sock, token: bytes, deadline: float | None = None):
    """Server proves knowledge of the token too, so the API never talks to an impostor on the path."""
    sn = secrets.token_bytes(32)
    send(sock, {"t": "hello", "proto": PROTO, "nonce": sn.hex()})
    r = recv(sock, deadline)
    if r.get("t") != "auth" or not isinstance(r.get("cnonce"), str) or not isinstance(r.get("mac"), str): raise ProtocolError("bad auth")
    try: cn = bytes.fromhex(r["cnonce"])
    except ValueError as e: raise ProtocolError("bad auth") from e
    if len(cn) != 32 or not hmac.compare_digest(r["mac"], _mac(token, b"client", sn, cn)): raise ProtocolError("authentication failed")
    send(sock, {"t": "ok", "mac": _mac(token, b"server", sn, cn)})


def client_handshake(sock, token: bytes, deadline: float | None = None):
    h = recv(sock, deadline)
    if h.get("t") != "hello" or h.get("proto") != PROTO or not isinstance(h.get("nonce"), str): raise ProtocolError("bad hello")
    try: sn = bytes.fromhex(h["nonce"])
    except ValueError as e: raise ProtocolError("bad hello") from e
    if len(sn) != 32: raise ProtocolError("bad hello")
    cn = secrets.token_bytes(32)
    send(sock, {"t": "auth", "cnonce": cn.hex(), "mac": _mac(token, b"client", sn, cn)})
    r = recv(sock, deadline)
    if r.get("t") != "ok" or not hmac.compare_digest(str(r.get("mac")), _mac(token, b"server", sn, cn)):
        raise ProtocolError("server failed to authenticate")


def peer_cred(sock) -> tuple[int, int, int]:
    pid, uid, gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return pid, uid, gid
