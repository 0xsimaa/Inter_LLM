"""Project registration shared by the API route and the local CLI: ONE validated path from a publisher-made sanitized import to a registered project.
Nothing here ever touches an original repository."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import snapshots
from .config import Settings
from .db import DB
from .tools import detect_technologies


class ProjectError(Exception):
    def __init__(self, status: int, message: str, audit: str | None = None): super().__init__(message); self.status, self.message, self.audit = status, message, audit


def register_import(db: DB, s: Settings, name: str, path: str, user_id: int) -> int:
    """Validate an import (bare name under AGENT_IMPORT_DIR, or absolute path inside it) and register it. Returns the project id."""
    p = Path(path)
    if "/" not in path and path not in ("", ".", ".."): p = s.import_dir / path
    if not p.is_absolute() or p.is_symlink(): raise ProjectError(400, "path must be an absolute, non-symlink directory")
    real = p.resolve()
    if not real.is_dir(): raise ProjectError(400, "not a directory")
    if s.import_dir not in real.parents: raise ProjectError(403, "only sanitized imports under AGENT_IMPORT_DIR can be registered (use `python -m publisher import`)", "outside AGENT_IMPORT_DIR")
    try: marker = json.loads((real / ".interllm-import").read_text())
    except (OSError, ValueError): raise ProjectError(403, "missing publisher import marker: this is not a sanitized import")
    if not isinstance(marker.get("source_id"), str) or not re.fullmatch(r"[0-9a-f]{16}", marker["source_id"]): raise ProjectError(403, "invalid import marker")
    if db.one("SELECT 1 FROM projects WHERE name=? OR root=?", (name, str(real))): raise ProjectError(409, "project already registered")
    try: manifest, skipped, total = snapshots.scan_tree(real, s.limits)
    except Exception as e: raise ProjectError(400, f"project cannot be snapshotted: {e}")
    if snapshots.fingerprint(manifest) != marker.get("fingerprint"): raise ProjectError(409, "import changed after the publisher created it; re-import")
    pid = db.x("INSERT INTO projects(name,root,technologies,is_git,created_by,created_at,source_id) VALUES(?,?,?,?,?,?,?)",
               (name, str(real), json.dumps(detect_technologies(real)), 0, user_id, time.time(), marker["source_id"]))
    db.x("INSERT INTO project_permissions VALUES(?,?,?)", (pid, user_id, "approve"))
    db.audit(user_id, "project_register", name, files=len(manifest), bytes=total, source=marker["source_id"], skipped=len(skipped))
    return pid
