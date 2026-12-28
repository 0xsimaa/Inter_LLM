"""Cross-process coordination: exactly ONE process (the serving runner OR a qualification run) may own the worker's containers at a time,
so neither can ever reconcile (remove) the other's live jobs. flock is released by the kernel if the owner dies."""
from __future__ import annotations

import fcntl
import os


class LockHeld(Exception): ...


class ProcessLock:
    def __init__(self, path: str):
        if not os.path.isabs(path or ""): raise LockHeld("runner lock path must be absolute")
        self.path, self.fd = path, -1

    def acquire(self) -> "ProcessLock":
        try: fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        except OSError as e: raise LockHeld(f"cannot open runner lock: {e.strerror}") from None
        try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: os.close(fd); raise LockHeld("another runner or qualification process owns the sandbox containers") from None
        self.fd = fd; return self

    def release(self):
        if self.fd >= 0: os.close(self.fd); self.fd = -1

    def __enter__(self): return self.acquire()
    def __exit__(self, *a): self.release()
