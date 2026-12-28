"""Snapshot, workspace and changeset (diff). NOTHING in this module writes to an original repository: that capability lives only in the
separate `publisher` package."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
import stat
from pathlib import Path

from .config import Limits
from . import protected
from .safefs import (PathError, SECRET_NAMES, SKIP_DIRS, clean_rel)


def sha(b: bytes) -> str: return hashlib.sha256(b).hexdigest()


def scan_tree(root: Path, lim: Limits) -> tuple[dict[str, dict], list[dict], int]:
    """Walk root without following symlinks. Returns manifest, skipped, total bytes."""
    manifest: dict[str, dict] = {}
    skipped: list[dict] = []
    total = 0
    root = root.resolve()
    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d)))
        for name in sorted(files):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel == ".interllm-import": continue          # publisher bookkeeping, not project content
            try:
                st = os.lstat(full)
            except OSError:
                skipped.append({"path": rel, "reason": "unreadable"}); continue
            if not stat.S_ISREG(st.st_mode):
                skipped.append({"path": rel, "reason": "not a regular file (symlink/special)"}); continue
            if SECRET_NAMES.search(rel):
                skipped.append({"path": rel, "reason": "secret-like name excluded"}); continue
            if st.st_nlink > 1:
                skipped.append({"path": rel, "reason": "hard-linked file excluded"}); continue
            if st.st_size > lim.snapshot_file_bytes:
                skipped.append({"path": rel, "reason": "file too large"}); continue
            if len(manifest) >= lim.snapshot_files or total + st.st_size > lim.snapshot_bytes:
                raise PathError("project exceeds snapshot limits (files/bytes)")
            fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                data = os.read(fd, st.st_size + 1)
            finally:
                os.close(fd)
            why = protected.data_reason(data)
            if why:
                skipped.append({"path": rel, "reason": f"credential content excluded ({why})"}); continue
            manifest[rel] = {"sha": sha(data), "size": len(data), "mode": st.st_mode & 0o777}
            total += len(data)
    return manifest, skipped, total


def fingerprint(manifest: dict) -> str:
    """Normalize modes for the group-readable import while retaining the owner execute bit."""
    norm = {p: {**m, "mode": 0o755 if m.get("mode", 0) & 0o100 else 0o644} for p, m in manifest.items()}
    return sha(json.dumps(norm, sort_keys=True).encode())


def create_snapshot(src: Path, dest: Path, lim: Limits) -> dict:
    manifest, skipped, total = scan_tree(src, lim)
    dest.mkdir(parents=True, exist_ok=False, mode=0o700)
    for rel, meta in manifest.items():
        t = dest / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(src / rel, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            data = os.read(fd, meta["size"] + 1)
        finally:
            os.close(fd)
        if sha(data) != meta["sha"]:
            shutil.rmtree(dest, ignore_errors=True)
            raise PathError(f"{rel} changed while snapshotting")
        t.write_bytes(data); os.chmod(t, meta["mode"] | 0o200)
    return {"manifest": manifest, "skipped": skipped, "bytes": total, "fingerprint": fingerprint(manifest)}


def create_workspace(snapshot: Path, ws: Path):
    shutil.copytree(snapshot, ws, symlinks=False)
    os.chmod(ws, 0o700)


def remove_tree(p: Path):
    if p.exists(): shutil.rmtree(p, ignore_errors=True)


def tree_bytes(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file() and not f.is_symlink())


# ---------------------------------------------------------------- changeset
def _is_text(b: bytes) -> bool:
    if b"\x00" in b: return False
    try: b.decode("utf-8"); return True
    except UnicodeDecodeError: return False


RISKY = ("package.json", "requirements", "pyproject.toml", "setup.py", "Makefile", "Dockerfile", ".github/", "docker-compose", ".gitlab-ci", "Cargo.toml", "go.mod", "pom.xml", "build.gradle")


def build_changeset(snapshot: Path, workspace: Path, manifest: dict, deletions: list[str], lim: Limits) -> dict:
    """Compare workspace to the snapshot manifest. Only safe text changes are allowed."""
    changes: list[dict] = []
    rejected: list[dict] = []
    seen = set()
    for dirpath, dirs, files in os.walk(workspace, followlinks=False):
        for d in list(dirs):
            if os.path.islink(os.path.join(dirpath, d)):
                rejected.append({"path": os.path.relpath(os.path.join(dirpath, d), workspace), "reason": "symlink"}); dirs.remove(d)
        for name in sorted(files):
            full = Path(dirpath) / name
            rel = os.path.relpath(full, workspace).replace(os.sep, "/")
            seen.add(rel)
            st = os.lstat(full)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
                rejected.append({"path": rel, "reason": "symlink/special/hard-link"}); continue
            data = full.read_bytes()
            old = manifest.get(rel)
            if old and old["sha"] == sha(data): continue
            try: clean_rel(rel)
            except PathError as e:
                rejected.append({"path": rel, "reason": str(e)}); continue
            if not _is_text(data):
                rejected.append({"path": rel, "reason": "binary payload"}); continue
            if len(data) > lim.max_file_write_bytes * 4:
                rejected.append({"path": rel, "reason": "file too large"}); continue
            old_text = (snapshot / rel).read_text("utf-8", "replace") if old else ""
            changes.append({"path": rel, "op": "modify" if old else "add", "old_sha": old["sha"] if old else None,
                            "new_sha": sha(data), "mode": (st.st_mode & 0o777) if not old else old["mode"],
                            "content": data.decode(), "old": old_text})
    for rel in deletions:
        if rel in manifest and rel not in {c["path"] for c in changes}:
            changes.append({"path": rel, "op": "delete", "old_sha": manifest[rel]["sha"], "new_sha": None,
                            "mode": manifest[rel]["mode"], "content": "", "old": (snapshot / rel).read_text("utf-8", "replace")})
    for rel in manifest:   # files removed from the workspace without a proposal are rejected
        if rel not in seen and rel not in deletions:
            rejected.append({"path": rel, "reason": "removed without propose_delete_file"})
    changes.sort(key=lambda c: c["path"])
    patches = [_udiff(c) for c in changes]
    patch = "".join(patches)
    line_counts = {}
    for change, diff in zip(changes, patches):
        body = diff.partition("\n@@ ")[2].split("\n")[1:]
        line_counts[change["path"]] = {"added": sum(l.startswith("+") for l in body), "removed": sum(l.startswith("-") for l in body)}
    risks = []
    if rejected: risks.append(f"{len(rejected)} workspace item(s) excluded from the change set")
    for c in changes:
        if any(k in c["path"] for k in RISKY): risks.append(f"{c['path']}: build/dependency/CI file modified")
        if c["mode"] & 0o111: risks.append(f"{c['path']}: executable file")
        if c["op"] == "delete": risks.append(f"{c['path']}: deletion")
    if len(changes) > lim.max_changed_files: risks.append("too many changed files")
    slim = [{k: v for k, v in c.items() if k != "old"} for c in changes]
    digest = sha(json.dumps([{k: c[k] for k in ("path", "op", "old_sha", "new_sha", "mode")} for c in changes], sort_keys=True).encode())
    return {"line_counts": line_counts, "changes": slim, "rejected": rejected, "patch": patch, "digest": digest, "risks": risks,
            "counts": {"added": sum(c["op"] == "add" for c in changes), "modified": sum(c["op"] == "modify" for c in changes),
                       "deleted": sum(c["op"] == "delete" for c in changes)}}


def _udiff(c: dict) -> str:
    a = c["old"].splitlines(keepends=True); b = c["content"].splitlines(keepends=True)
    fa = "/dev/null" if c["op"] == "add" else "a/" + c["path"]
    fb = "/dev/null" if c["op"] == "delete" else "b/" + c["path"]
    out = [f"diff --git a/{c['path']} b/{c['path']}\n"]
    if c["op"] == "add": out.append("new file mode 100644\n")
    if c["op"] == "delete": out.append("deleted file mode 100644\n")
    d = list(difflib.unified_diff(a, b, fa, fb))
    for line in d:
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)
