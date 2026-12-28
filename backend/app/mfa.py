"""Remote profile ("Profile B") building blocks: TOTP (RFC 6238, SHA-1, 6 digits, 30 s) from the standard library, one-time recovery codes, and start-up validation.

Disabled by default (AGENT_REMOTE_PROFILE unset). Nothing here opens a port: reaching the service from another machine still needs TLS in front of it, which the
operator provides (see docs/security/REMOTE_PROFILE.md). WebAuthn / passkeys are NOT implemented. The TOTP secret is stored in the 0600 state database, so a copy of
that file is a copy of the second factor: protect backups accordingly."""
from __future__ import annotations

import base64, hashlib, hmac, secrets, struct, time

STEP, DIGITS, WINDOW = 30, 6, 1


def new_secret() -> str: return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    d = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = d[-1] & 15
    return str((struct.unpack(">I", d[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def code_at(secret: str, t: float) -> str: return _hotp(secret, int(t // STEP))


def verify(secret: str, code: str, last_counter: int, now: float | None = None) -> int | None:
    """The matching time-step counter if `code` is valid and newer than the last accepted one (a code can be used once), else None."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit(): return None
    c0 = int((time.time() if now is None else now) // STEP)
    hit = None
    for c in range(c0 - WINDOW, c0 + WINDOW + 1):                  # always check every slot: constant work
        if hmac.compare_digest(_hotp(secret, c), code) and c > last_counter: hit = c
    return hit


def uri(secret: str, account: str, issuer: str = "InterLLM") -> str:
    from urllib.parse import quote
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"


def new_recovery(n: int = 8) -> list[str]: return [secrets.token_hex(5) for _ in range(n)]
def recovery_hash(c: str) -> str: return hashlib.sha256(("recovery:" + c.strip().lower()).encode()).hexdigest()


def validate_remote(s) -> list[str]:
    """Problems that make a remote-profile start-up unsafe (empty list = acceptable). The service refuses to start while this list is non-empty."""
    bad = []
    loop = {"127.0.0.1", "localhost", "[::1]"}
    if not s.cookie_secure: bad.append("AGENT_COOKIE_SECURE must be 1 (cookies only over TLS)")
    if not [h for h in s.allowed_hosts if h not in loop]: bad.append("AGENT_ALLOWED_HOSTS must name the public host name (loopback names alone do not describe a remote deployment)")
    if any(h in ("*", "") or h.startswith("*") for h in s.allowed_hosts): bad.append("AGENT_ALLOWED_HOSTS must not contain wildcards")
    if s.session_ttl_s > 3600: bad.append("AGENT_SESSION_TTL_S must be at most 3600 in the remote profile")
    return bad
