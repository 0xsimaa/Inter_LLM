"""Qualification report persistence. Every attempt gets its OWN new private file (never overwritten, never written through a link), the destination is checked BEFORE the
long qualification run starts, and a failed write can never lose the evidence (it is printed instead)."""
from __future__ import annotations

import os
import re
import secrets
import stat
import time
from pathlib import Path


class ReportError(RuntimeError): ...


def check_destination(base: str) -> Path:
    """`base` is the configured RUNNER_REPORT_PATH (e.g. .../qualification-report.json). Returns its directory after proving it is usable."""
    p = Path(base)
    if not p.is_absolute() or ".." in p.parts or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", p.name): raise ReportError("RUNNER_REPORT_PATH must be an absolute path with a plain file name")
    try: st = os.lstat(p.parent)
    except OSError as e: raise ReportError(f"report directory is not usable: {e.strerror}") from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077: raise ReportError("report directory must be a real directory owned by this identity and private (0700)")
    return p.parent


def unique_path(base: str, now: float | None = None) -> Path:
    p = Path(base); ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() if now is None else now))
    return p.with_name(f"{p.stem}-{ts}-{secrets.token_hex(4)}{p.suffix}")


def write_report(text: str, base: str, now: float | None = None) -> Path:
    check_destination(base)
    for _ in range(5):
        path = unique_path(base, now)
        try: fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError: continue
        with os.fdopen(fd, "w") as f: f.write(text); f.flush(); os.fsync(f.fileno())
        return path
    raise ReportError("could not create a unique report file")
