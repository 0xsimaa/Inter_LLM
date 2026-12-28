"""Streaming workspace assembly. Files arrive one frame at a time, are decoded, validated and appended to a tar that lives in an
unlinked spool file on bounded worker storage. At most ONE decoded file (<= MAX_FILE_BYTES) is in memory at any moment; the
whole workspace is never held in memory, and nothing is written under a name anyone could open."""
from __future__ import annotations

import base64
import binascii
import os
import tarfile
import tempfile
from typing import BinaryIO

from app.safefs import PathError, clean_rel

from .contract import MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES, decoded_len

TAR_OVERHEAD_PER_FILE = 1536     # PAX header + padding upper bound; used for spool-size accounting


class Spool:
    def __init__(self, directory: str, uid: int, *, max_files=MAX_FILES, max_total=MAX_TOTAL_BYTES, max_file=MAX_FILE_BYTES):
        self.uid, self.max_files, self.max_total, self.max_file = uid, max_files, max_total, max_file
        self.f: BinaryIO = tempfile.TemporaryFile(dir=directory, mode="w+b")      # unlinked at creation (O_TMPFILE or immediate unlink)
        self.tar = tarfile.open(fileobj=self.f, mode="w", format=tarfile.PAX_FORMAT)
        self.names: set[str] = set(); self.total = 0; self.count = 0; self.closed = False

    def add(self, path: str, mode: int, b64: str):
        if self.closed: raise PathError("spool closed")
        if self.count + 1 > self.max_files: raise PathError("too many files")
        rel = clean_rel(path)
        if rel.lower() in self.names: raise PathError("duplicate path")
        try: n = decoded_len(b64)
        except ValueError as e: raise PathError("invalid base64") from e
        if n > self.max_file: raise PathError("file too large")
        if self.total + n > self.max_total: raise PathError("workspace too large")
        try: data = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as e: raise PathError("invalid base64") from e
        if len(data) != n: raise PathError("size accounting mismatch")
        ti = tarfile.TarInfo(rel); ti.size = n; ti.type = tarfile.REGTYPE
        ti.mode = 0o755 if mode & 0o111 else 0o644; ti.uid = ti.gid = self.uid; ti.mtime = 0; ti.uname = ti.gname = ""
        self.tar.addfile(ti, __import__("io").BytesIO(data))
        del data
        self.names.add(rel.lower()); self.total += n; self.count += 1

    def finish(self) -> BinaryIO:
        self.tar.close(); self.f.flush(); self.f.seek(0, os.SEEK_END); self.size = self.f.tell(); self.f.seek(0); self.closed = True
        return self.f

    def close(self):
        self.closed = True
        try: self.tar.close()
        except Exception: pass
        try: self.f.close()
        except Exception: pass
