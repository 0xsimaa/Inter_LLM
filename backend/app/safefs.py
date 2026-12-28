"""Hardened path handling. All model/user supplied paths go through here."""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path, PurePosixPath

from . import protected


class _Names:
    """Backward-compatible `SECRET_NAMES.search(path)` facade over the central policy (app/protected.py): one rule set for every component."""
    @staticmethod
    def search(rel): return True if protected.is_protected(rel) else None


DENY_NAMES = SECRET_NAMES = _Names
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build", ".tox"}


class PathError(ValueError): ...


def clean_rel(p: str) -> str:
    """Validate a project-relative POSIX path. Pure string check, no I/O."""
    if not isinstance(p, str) or not p or len(p) > 300 or "\x00" in p or "\\" in p:
        raise PathError("invalid path")
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise PathError("absolute path not allowed")
    parts = PurePosixPath(p).parts
    if any(x in ("..", "") for x in parts) or not parts:
        raise PathError("path traversal not allowed")
    norm = "/".join(x for x in parts if x != ".")
    if not norm: raise PathError("invalid path")
    why = protected.path_reason(norm)
    if why: raise PathError(f"protected path ({why})")
    return norm


def resolve_in(root: Path, rel: str, *, must_exist: bool = False) -> Path:
    """Join and verify the result stays in root with no symlink in any component."""
    rel = clean_rel(rel)
    cur = root
    parts = rel.split("/")
    for i, part in enumerate(parts):
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            if must_exist: raise PathError("not found")
            continue
        if stat.S_ISLNK(st.st_mode): raise PathError("symlink not allowed")
        if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode): raise PathError("not a directory")
    return cur


def read_text(path: Path, max_bytes: int) -> str:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode): raise PathError("not a regular file")
        if st.st_nlink > 1: raise PathError("hard-linked file refused")
        data = os.read(fd, max_bytes + 1)
    finally:
        os.close(fd)
    if b"\x00" in data[:8192]: raise PathError("binary file")
    text = data[:max_bytes].decode("utf-8", "replace")
    why = protected.content_reason(text)
    if why: raise PathError(f"protected content ({why}): the file is not shown to the model or the UI")
    return text


def write_text(root: Path, rel: str, content: str, max_bytes: int, *, create_only=False, modify_only=False):
    data = content.encode()
    if len(data) > max_bytes: raise PathError("content too large")
    if b"\x00" in data: raise PathError("binary content refused")
    target = resolve_in(root, rel)
    exists = os.path.lexists(target)
    if create_only and exists: raise PathError("file already exists")
    if modify_only and not exists: raise PathError("file does not exist")
    target.parent.mkdir(parents=True, exist_ok=True)
    resolve_in(root, rel)  # re-check after mkdir
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
    fd = os.open(target, flags, 0o644)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            raise PathError("refusing non-regular or hard-linked target")
        os.ftruncate(fd, 0)
        os.write(fd, data)
    finally:
        os.close(fd)
