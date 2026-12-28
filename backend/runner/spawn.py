"""Process abstraction. The ONLY place that starts processes. Tests inject a fake; nothing here runs at import."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass


@dataclass
class Done:
    rc: int
    out: bytes
    err: bytes = b""


class DefaultSpawner:
    def __init__(self, env: dict):
        self.env = env

    def run(self, argv: list[str], *, timeout: float, input: bytes | None = None) -> Done:
        p = subprocess.run(argv, input=input, capture_output=True, timeout=timeout, env=self.env, shell=False)
        return Done(p.returncode, p.stdout, p.stderr)

    def popen(self, argv: list[str]):
        return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env, shell=False)


def clean_env(config_dir: str) -> dict:
    """Never inherits DOCKER_HOST / DOCKER_CONTEXT / DOCKER_CONFIG / anything else from the caller."""
    return {"PATH": "/usr/bin:/bin", "HOME": config_dir or "/nonexistent", "DOCKER_CONFIG": config_dir or "/nonexistent"}


class Pump:
    """Bounded, incremental reader of a child's output: returns as soon as the marker appears (never waits for EOF or a full buffer), with a monotonic deadline."""
    def __init__(self, stream, limit: int = 1 << 20):
        import threading
        self.stream, self.limit, self.buf, self.eof = stream, limit, bytearray(), threading.Event()
        self.cv = threading.Condition(); self.t = threading.Thread(target=self._run, daemon=True); self.t.start()

    def _run(self):
        read = getattr(self.stream, "read1", None) or (lambda n: self.stream.read(n))      # read1 returns what is available instead of blocking for n bytes
        try:
            while True:
                ch = read(4096)
                if not ch: break
                with self.cv:
                    if len(self.buf) < self.limit: self.buf.extend(ch[: self.limit - len(self.buf)])
                    self.cv.notify_all()
        except (OSError, ValueError): pass
        finally:
            self.eof.set()
            with self.cv: self.cv.notify_all()

    def wait_for(self, marker: bytes, timeout: float) -> bool:
        import time
        end = time.monotonic() + timeout
        with self.cv:
            while marker not in self.buf:
                left = end - time.monotonic()
                if left <= 0 or self.eof.is_set(): return marker in self.buf
                self.cv.wait(min(left, 0.2))
        return True

    def text(self) -> bytes: return bytes(self.buf)
