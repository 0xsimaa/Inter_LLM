"""Password hashing, server-side sessions, CSRF and throttling (stdlib only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

_N, _R, _P = 2 ** 15, 8, 1


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=64 * 1024 * 1024, dklen=32)
    return "scrypt$%d$%s$%s" % (_N, base64.b64encode(salt).decode(), base64.b64encode(h).decode())


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, n, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=_R, p=_P,
                              maxmem=64 * 1024 * 1024, dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:
        return False


COMMON_PASSWORDS = frozenset("""password passw0rd password1 password123 admin admin123 administrator root toor letmein welcome qwerty qwerty123 123456 1234567 12345678 123456789 1234567890
111111 000000 abc123 iloveyou changeme changeit default secret test test123 guest user login master dragon monkey""".split())
MIN_PASSWORD = 12


def weakness(pw: str, username: str = "") -> str | None:
    """Why a password is unacceptable for a normal installation, or None. (Only an explicit, loopback-only demo configuration may use a weak one.)"""
    if len(pw) < MIN_PASSWORD: return f"shorter than {MIN_PASSWORD} characters"
    low = pw.lower()
    if low in COMMON_PASSWORDS or low.strip("0123456789!@#$%^&*") in COMMON_PASSWORDS: return "a commonly used password"
    if username and (low == username.lower() or username.lower() in low and len(username) >= 4): return "contains the username"
    if len(set(pw)) < 5: return "too repetitive"
    return None


def is_weak_for_demo(pw: str, username: str = "") -> bool:
    """Whatever `weakness` would refuse, PLUS any password under 12 characters (the demo exception exists for short local passwords only)."""
    return weakness(pw, username) is not None or len(pw) < MIN_PASSWORD


def new_token() -> str: return secrets.token_urlsafe(32)
def token_hash(t: str) -> str: return hashlib.sha256(t.encode()).hexdigest()


class Throttle:
    """Sliding-window limiter. Used for login (per ip+user) and general API."""
    def __init__(self, limit: int, window_s: float):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        now = now or time.monotonic()
        with self.lock:
            d = self.hits[key]
            while d and d[0] < now - self.window: d.popleft()
            if len(d) >= self.limit: return False
            d.append(now); return True

    def reset(self, key: str):
        with self.lock: self.hits.pop(key, None)
