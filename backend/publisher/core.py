"""Restricted publisher: the ONLY component that can write to an original repository.
 - verifies an approved bundle independently (MAC, schema, freshness, replay, source identity, snapshot fingerprint, per-file hashes);
 - applies it with directory-fd operations (no path-based TOCTOU through symlinks), a durable journal and rollback;
 - records a hash-chained audit log.
It never trusts the API process: a compromised API can at most submit bundles that still pass every check above."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import time
import uuid
from pathlib import Path

from app.config import Limits
from app.safefs import PathError, clean_rel
from app.snapshots import fingerprint, scan_tree

from .bundle import Bundle, BundleError, key_id as _kid, sha, verify_bundle


class PublishError(Exception): ...



def _exact_mode(mode) -> int:
    """Permission bits to apply: exactly what the approved change set carries (or the file already had). A missing mode falls back to the conservative 0640 (0750 if executable intent is unknown)."""
    return (mode & 0o777) if isinstance(mode, int) else 0o640


class Publisher:
    def __init__(self, state_dir: Path, approvers: dict, lim: Limits = Limits(), now=time.time):
        """`approvers`: key_id -> (name, Ed25519PublicKey). The publisher holds public keys only; see load_approvers()."""
        self.state, self.approvers, self.lim, self.now = Path(state_dir), approvers, lim, now
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.stat(self.state).st_mode & 0o077: raise PermissionError("publisher state directory must be private (0700)")
        (self.state / "journal").mkdir(exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(str(self.state / "publisher.db"), isolation_level=None, check_same_thread=False, timeout=15)
        self.db.executescript("""CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, path TEXT NOT NULL, dev INTEGER NOT NULL, ino INTEGER NOT NULL, registered_at REAL NOT NULL);
                                 CREATE TABLE IF NOT EXISTS imports(source_id TEXT PRIMARY KEY, dest TEXT NOT NULL);
                                 CREATE TABLE IF NOT EXISTS bundles(bundle_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, task_id TEXT NOT NULL, status TEXT NOT NULL, ts REAL NOT NULL, detail TEXT NOT NULL DEFAULT '');""")
        os.chmod(self.state / "publisher.db", 0o600)
        self._last = self._tail_hash()

    # ------------------------------------------------------------------ audit (hash chained)
    def _tail_hash(self) -> str:
        p = self.state / "audit.log"
        if not p.exists(): return "0" * 64
        last = p.read_text().strip().splitlines()[-1:]
        return json.loads(last[0])["h"] if last else "0" * 64

    def audit(self, event: str, **detail):
        rec = {"ts": self.now(), "event": event, "detail": detail, "prev": self._last}
        rec["h"] = hashlib.sha256(json.dumps(rec, sort_keys=True, default=str).encode()).hexdigest()
        fd = os.open(self.state / "audit.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try: os.write(fd, (json.dumps(rec, sort_keys=True, default=str) + "\n").encode()); os.fsync(fd)
        finally: os.close(fd)
        self._last = rec["h"]

    def verify_audit_chain(self) -> bool:
        prev = "0" * 64; p = self.state / "audit.log"
        if not p.exists(): return True
        for line in p.read_text().splitlines():
            r = json.loads(line); h = r.pop("h")
            if r["prev"] != prev or hashlib.sha256(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest() != h: return False
            prev = h
        return True

    # ------------------------------------------------------------------ source registration and sanitized import (owner action)
    def register(self, name: str, path: str) -> dict:
        p = Path(path)
        if not p.is_absolute() or p.is_symlink() or not p.is_dir(): raise PublishError("source must be an absolute real directory")
        st = os.stat(p); sid = uuid.uuid4().hex[:16]
        self.db.execute("INSERT INTO sources VALUES(?,?,?,?,?,?)", (sid, name, str(p.resolve()), st.st_dev, st.st_ino, self.now()))
        self.audit("register", source=sid, name=name, path=str(p.resolve())); return {"id": sid, "name": name}

    def repin(self, source_id: str) -> None:
        """Owner action (run only after the owner confirmed the directory interactively): pin a registered source to the directory that NOW stands at its path,
        for example after the project was re-cloned. Never reachable from the API tier. Audited."""
        src = self.source(source_id); p = Path(src["path"])
        if not p.is_absolute() or p.is_symlink() or not p.is_dir(): raise PublishError("source must be an absolute real directory")
        st = os.stat(p); self.db.execute("UPDATE sources SET dev=?, ino=? WHERE id=?", (st.st_dev, st.st_ino, source_id))
        self.audit("repin", source=source_id, path=str(p.resolve()))

    def source(self, source_id: str) -> dict:
        r = self.db.execute("SELECT id,name,path,dev,ino FROM sources WHERE id=?", (source_id,)).fetchone()
        if not r: raise PublishError("unknown source")
        return dict(zip(("id", "name", "path", "dev", "ino"), r))

    def import_source(self, source_id: str, dest: Path) -> dict:
        """Sanitized copy (no secrets, symlinks, hard links, VCS/cache dirs, oversize files) into `dest`, which the API may read."""
        from app.snapshots import create_snapshot
        src = self.source(source_id); self._check_identity(src)
        d = Path(dest)
        marker = d / ".interllm-import"
        if d.exists():
            if not marker.exists(): raise PublishError("refusing to overwrite a directory that is not a previous import")
            shutil.rmtree(d)
        info = create_snapshot(Path(src["path"]), d, self.lim)
        self._normalize_import(d)
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640)
        with os.fdopen(fd, "w") as fh: fh.write(json.dumps({"source_id": source_id, "fingerprint": info["fingerprint"], "imported_at": self.now()}))
        if os.stat(marker).st_gid != os.stat(d).st_gid: raise PublishError("import marker did not inherit the import directory's group (the API could not read it); the imports directory must be setgid")
        meta = {"source_id": source_id, "fingerprint": info["fingerprint"], "files": len(info["manifest"]), "skipped": info["skipped"]}
        self.db.execute("INSERT OR REPLACE INTO imports VALUES(?,?)", (source_id, str(d)))
        self.audit("import", **{k: v for k, v in meta.items() if k != "skipped"}); return meta

    @staticmethod
    def _normalize_import(d: Path):
        """The API reads imports through GROUP access only: directories 0750, files 0640 (0750 when executable). The parent is setgid, so the group is inherited."""
        for dp, dns, fns in os.walk(d, followlinks=False):
            keep = stat.S_IMODE(os.lstat(dp).st_mode) & stat.S_ISGID                 # setgid is what makes everything created INSIDE (the marker, later files) inherit the API's group: never clear it
            os.chmod(dp, 0o750 | keep)
            for f in fns:
                fp = os.path.join(dp, f); st = os.lstat(fp)
                if stat.S_ISREG(st.st_mode): os.chmod(fp, 0o750 if st.st_mode & 0o111 else 0o640)

    def _check_identity(self, src: dict):
        try: st = os.lstat(src["path"])
        except OSError as e: raise PublishError("source repository is missing") from e
        if stat.S_ISLNK(st.st_mode) or st.st_dev != src["dev"] or st.st_ino != src["ino"]:
            raise PublishError("source repository identity changed (replaced or moved)")

    # ------------------------------------------------------------------ directory-fd helpers
    @staticmethod
    def _dirfd(root_fd: int, parts: list[str], create: list | None = None) -> int:
        fd = os.dup(root_fd)
        try:
            for part in parts:
                try: nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except FileNotFoundError:
                    if create is None: raise
                    pmode = stat.S_IMODE(os.fstat(fd).st_mode) & 0o777                      # a new directory takes the parent's permission bits (never wider), the setgid bit/group come from the parent itself
                    os.mkdir(part, pmode, dir_fd=fd); os.chmod(part, pmode, dir_fd=fd); create.append("/".join(parts[:parts.index(part) + 1])); nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd); fd = nfd
            return fd
        except BaseException:
            os.close(fd); raise

    @staticmethod
    def _read(root_fd: int, rel: str) -> tuple[bytes, int] | None:
        parts = rel.split("/")
        try: pfd = Publisher._dirfd(root_fd, parts[:-1])
        except (FileNotFoundError, NotADirectoryError): return None
        except OSError as e: raise PublishError(f"unsafe path component in {rel}") from e
        try:
            try: fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=pfd)
            except FileNotFoundError: return None
            except OSError as e: raise PublishError(f"{rel} is not a plain file") from e
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1: raise PublishError(f"{rel} is not a plain single-link file")
                return os.read(fd, st.st_size + 1), st.st_mode & 0o777
            finally: os.close(fd)
        finally: os.close(pfd)

    @staticmethod
    def _write(root_fd: int, rel: str, data: bytes, mode: int, created: list):
        parts = rel.split("/"); pfd = Publisher._dirfd(root_fd, parts[:-1], created)
        try:
            tmp = f".{parts[-1]}.agent-{os.urandom(4).hex()}"
            mode = _exact_mode(mode)                                       # exactly the approved/original permission bits: a private file stays private, nothing becomes group-writable or world-readable
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=pfd)
            try: os.fchmod(fd, mode); os.write(fd, data); os.fsync(fd)
            finally: os.close(fd)
            os.replace(tmp, parts[-1], src_dir_fd=pfd, dst_dir_fd=pfd); os.fsync(pfd)
            got = stat.S_IMODE(os.stat(parts[-1], dir_fd=pfd, follow_symlinks=False).st_mode)
            if got != mode: raise PublishError(f"{rel}: permissions after writing are {got:04o}, approved {mode:04o}")
        finally: os.close(pfd)

    @staticmethod
    def _owner_ids(root_fd: int) -> tuple[int, set]:
        """The repository owner = owner of the registered root directory; their groups come from the account database (never from this process)."""
        st = os.fstat(root_fd); gids = {st.st_gid}
        try:
            import pwd
            gids |= set(os.getgrouplist(pwd.getpwuid(st.st_uid).pw_name, pwd.getpwuid(st.st_uid).pw_gid))
        except (KeyError, OSError): pass
        return st.st_uid, gids

    @staticmethod
    def _owner_can(st, uid: int, gids: set, need: int) -> bool:
        """Discretionary-access simulation for the repository owner (r=4, w=2, x=1); the owner's own bits apply to files they own, group bits to a shared group, else 'other'."""
        m = stat.S_IMODE(st.st_mode)
        bits = (m >> 6) if st.st_uid == uid else (m >> 3) if st.st_gid in gids else m
        return (bits & 7) & need == need

    def _verify_owner_usable(self, root_fd: int, ops: list, created: list):
        """After writing: the repository owner must still be able to read every published file and to work in every directory the publication created.
        The publisher cannot chown and never widens modes to compensate, so an unusable result is a refusal (the publication is rolled back)."""
        uid, gids = self._owner_ids(root_fd)
        def stat_of(rel):
            parts = rel.split("/"); pfd = self._dirfd(root_fd, parts[:-1])
            try: return os.stat(parts[-1], dir_fd=pfd, follow_symlinks=False)
            finally: os.close(pfd)
        for rel in created:
            if not self._owner_can(stat_of(rel), uid, gids, 7): raise PublishError(f"directory {rel} would not be usable by the repository owner (grant the owner group access or a default ACL on the repository); nothing was widened")
        for o in ops:
            if o["op"] == "delete": continue
            if not self._owner_can(stat_of(o["path"]), uid, gids, 4): raise PublishError(f"{o['path']} would not be readable by the repository owner; the publisher cannot change its owner and will not widen its permissions")

    @staticmethod
    def _unlink(root_fd: int, rel: str):
        parts = rel.split("/"); pfd = Publisher._dirfd(root_fd, parts[:-1])
        try: os.unlink(parts[-1], dir_fd=pfd); os.fsync(pfd)
        finally: os.close(pfd)

    # ------------------------------------------------------------------ apply
    def apply(self, raw: dict) -> dict:
        try: b, approver = verify_bundle(self.approvers, raw, now=self.now())
        except BundleError as e:
            self.audit("reject", reason=str(e), bundle=str(raw.get("bundle_id"))[:32] if isinstance(raw, dict) else "?"); raise PublishError(str(e)) from e
        try: self.db.execute("INSERT INTO bundles VALUES(?,?,?,?,?,?)", (b.bundle_id, b.source_id, b.task_id, "pending", self.now(), ""))
        except sqlite3.IntegrityError:
            self.audit("reject", reason="replay", bundle=b.bundle_id); raise PublishError("bundle already used (replay refused)")
        try:
            applied = self._apply(b)
        except BaseException as e:
            self.db.execute("UPDATE bundles SET status=?, detail=? WHERE bundle_id=?", ("refused" if isinstance(e, PublishError) else "failed", str(e)[:300], b.bundle_id))
            self.audit("refused", bundle=b.bundle_id, task=b.task_id, reason=str(e)[:300]); raise
        self.db.execute("UPDATE bundles SET status='applied' WHERE bundle_id=?", (b.bundle_id,))
        self.audit("applied", bundle=b.bundle_id, task=b.task_id, source=b.source_id, approver=approver, key_id=b.approval.key_id, requested_by=b.requested_by, files=applied, digest=b.digest)
        self._consume_undo(b)
        self._refresh_import(b.source_id)
        return {"applied": applied}

    def _refresh_import(self, source_id: str):
        """After a publication the sanitized import is stale (its fingerprint no longer equals the original). Refresh it so the NEXT task can be approved;
        a failure here never undoes the publication, it is only audited (the owner can re-run `import`)."""
        r = self.db.execute("SELECT dest FROM imports WHERE source_id=?", (source_id,)).fetchone()
        if not r: return
        try: self.import_source(source_id, Path(r[0]))
        except Exception as e: self.audit("import_refresh_failed", source=source_id, reason=f"{type(e).__name__}: {str(e)[:120]}")

    def _apply(self, b: Bundle) -> list[str]:
        src = self.source(b.source_id); self._check_identity(src)
        if len(b.changes) > self.lim.max_changed_files: raise PublishError("too many changed files")
        if self.unresolved(b.source_id): raise PublishError("an earlier publication to this repository is unresolved (crash or rollback conflict); run recovery and resolve it first")
        root = Path(src["path"])
        cur, _, _ = scan_tree(root, self.lim)
        if fingerprint(cur) != b.snapshot_fingerprint: raise PublishError("original repository changed since the snapshot; re-import and re-run the task")
        lock = os.open(self.state / f"lock-{b.source_id}", os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise PublishError("another publication to this repository is in progress")
            root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try: return self._apply_locked(b, root_fd)
            finally: os.close(root_fd)
        finally: os.close(lock)

    def _apply_locked(self, b: Bundle, root_fd: int) -> list[str]:
        ops = []
        for c in b.changes:
            try: rel = clean_rel(c.path)
            except PathError as e: raise PublishError(f"unsafe path {c.path!r}: {e}") from e
            if rel != c.path: raise PublishError(f"non-canonical path {c.path!r}")
            cur = self._read(root_fd, rel)
            if c.op == "add" and cur is not None: raise PublishError(f"{rel} appeared in the repository")
            if c.op in ("modify", "delete"):
                if cur is None: raise PublishError(f"{rel} no longer exists")
                if sha(cur[0]) != c.old_sha: raise PublishError(f"{rel} differs from the approved snapshot")
            if c.op != "delete" and c.mode is not None and (not isinstance(c.mode, int) or c.mode & ~0o777): raise PublishError(f"{rel}: setuid/setgid/sticky or invalid mode bits are never published")
            ops.append({"path": rel, "op": c.op, "mode": c.mode, "new": c.content, "old": cur[0] if cur else None, "old_mode": cur[1] if cur else None})
        jdir = self.state / "journal" / b.bundle_id; jdir.mkdir(mode=0o700)
        manifest = []
        for i, o in enumerate(ops):
            if o["old"] is not None: (jdir / f"{i}.bak").write_bytes(o["old"]); os.chmod(jdir / f"{i}.bak", 0o600)
            manifest.append({"i": i, "path": o["path"], "op": o["op"], "had": o["old"] is not None, "old_mode": o["old_mode"], "state": "pending",
                             "old_sha": sha(o["old"]) if o["old"] is not None else None, "new_sha": None if o["op"] == "delete" else sha(o["new"].encode())})
        j = {"bundle": b.bundle_id, "source": b.source_id, "ops": manifest, "state": "applying"}; self._jwrite(jdir, j)      # durable BEFORE the first edit
        created: list = []
        try:
            for i, o in enumerate(ops):
                cur = self._read(root_fd, o["path"])                             # re-verify immediately before touching the file
                if o["op"] == "add" and cur is not None: raise PublishError(f"{o['path']} appeared during publication")
                if o["op"] != "add" and (cur is None or sha(cur[0]) != sha(o["old"])): raise PublishError(f"{o['path']} changed during publication")
                manifest[i]["state"] = "intent"; self._jwrite(jdir, j)           # recorded durably before the edit: recovery knows this op may have happened
                if o["op"] == "delete": self._unlink(root_fd, o["path"])
                else: self._write(root_fd, o["path"], o["new"].encode(), o["mode"] if o["op"] == "add" else (o["old_mode"] or 0o644), created)
                manifest[i]["state"] = "done"; self._jwrite(jdir, j)
            for i, o in enumerate(ops):                                           # post-verify what is on disk
                cur = self._read(root_fd, o["path"])
                if o["op"] == "delete":
                    if cur is not None: raise PublishError(f"{o['path']} reappeared")
                elif cur is None or sha(cur[0]) != sha(o["new"].encode()): raise PublishError(f"{o['path']} does not match the approved content after writing")
            self._verify_owner_usable(root_fd, ops, created)
        except BaseException as e:
            conflicts = self._restore(root_fd, jdir, j, created)
            if conflicts:
                j["state"] = "conflict"; j["conflicts"] = conflicts; self._jwrite(jdir, j)           # backups retained; NEVER reported as rolled back
                self.db.execute("UPDATE bundles SET status='recovery_conflict' WHERE bundle_id=?", (b.bundle_id,))
                self.audit("rollback_conflict", bundle=b.bundle_id, paths=conflicts)
                raise PublishError(f"publication failed and automatic rollback stopped: {conflicts} changed since it was written; backups are kept in the journal, nothing was overwritten") from e
            self.audit("rolled_back", bundle=b.bundle_id, paths=[m["path"] for m in manifest if m["state"] != "pending"])
            shutil.rmtree(jdir, ignore_errors=True); raise
        j["state"] = "complete"; j["task"] = b.task_id; j["ts"] = self.now(); self._jwrite(jdir, j)
        self._retain_undo(jdir, b)
        return [o["path"] for o in ops]

    # ------------------------------------------------------------------ explicit undo (a NEW human-signed proposal; never automatic)
    UNDO_KEEP = 20

    def _retain_undo(self, jdir: Path, b: Bundle):
        """Keep the pre-change backups of a COMPLETED publication (private, bounded) so the human can later ask to reverse it."""
        udir = self.state / "undo"; udir.mkdir(exist_ok=True, mode=0o700)
        try:
            os.replace(jdir, udir / b.bundle_id)
            recs = sorted(udir.iterdir(), key=lambda p: p.stat().st_mtime)
            for old in recs[: max(0, len(recs) - self.UNDO_KEEP)]: shutil.rmtree(old, ignore_errors=True)
        except OSError: shutil.rmtree(jdir, ignore_errors=True)        # retention is best effort; the publication itself already succeeded

    def _undo_record(self, source_id: str, task_id: str):
        udir = self.state / "undo"
        if not udir.is_dir(): return None
        for d in sorted(udir.iterdir(), key=lambda p: -p.stat().st_mtime):
            try: j = json.loads((d / "journal.json").read_text())
            except (OSError, ValueError): continue
            if j.get("source") == source_id and j.get("task") == task_id and j.get("state") == "complete": return d, j
        return None

    def undo_proposal(self, source_id: str, task_id: str) -> dict:
        """Read-only. Builds the REVERSE change set, but only if every touched file still has exactly the content the publication wrote. A later human edit
        makes it refuse, so nothing a person wrote afterwards can ever be overwritten. The result still needs a fresh human signature."""
        from .bundle import bundle_id_for, change_digest
        src = self.source(source_id); self._check_identity(src)
        rec = self._undo_record(source_id, task_id)
        if not rec: raise PublishError("no undo record is retained for this task")
        d, j = rec
        root = Path(src["path"]); root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            changes = []
            for o in j["ops"]:
                cur = self._read(root_fd, o["path"])
                if o["op"] == "delete":
                    if cur is not None: raise PublishError(f"{o['path']} exists again; it was changed after publication, so the undo is refused")
                elif cur is None or sha(cur[0]) != o["new_sha"]: raise PublishError(f"{o['path']} was changed after publication; the undo is refused to protect that change")
                if o["had"]:
                    try: old = (d / f"{o['i']}.bak").read_bytes().decode()
                    except (OSError, UnicodeError): raise PublishError(f"{o['path']}: the earlier version is not retained as text; undo it manually")
                if o["op"] == "add": changes.append({"path": o["path"], "op": "delete", "old_sha": o["new_sha"], "new_sha": None, "mode": cur[1] & 0o777, "content": ""})
                elif o["op"] == "modify": changes.append({"path": o["path"], "op": "modify", "old_sha": o["new_sha"], "new_sha": o["old_sha"], "mode": (o["old_mode"] or 0o644) & 0o777, "content": old})
                else: changes.append({"path": o["path"], "op": "add", "old_sha": None, "new_sha": o["old_sha"], "mode": (o["old_mode"] or 0o644) & 0o777, "content": old})
        finally: os.close(root_fd)
        cur_tree, _, _ = scan_tree(root, self.lim)
        digest = change_digest(changes)
        return {"v": 2, "bundle_id": bundle_id_for(task_id, digest), "source_id": source_id, "task_id": task_id, "snapshot_fingerprint": fingerprint(cur_tree),
                "digest": digest, "changes": changes}

    def _consume_undo(self, b: Bundle):
        """Another bundle for the same task just applied = the undo. Drop the older retained record(s); the new bundle keeps its own (so it can be reversed again)."""
        udir = self.state / "undo"
        if not udir.is_dir(): return
        for d in list(udir.iterdir()):
            try: j = json.loads((d / "journal.json").read_text())
            except (OSError, ValueError): continue
            if j.get("source") == b.source_id and j.get("task") == b.task_id and j.get("bundle") != b.bundle_id:
                shutil.rmtree(d, ignore_errors=True); self.audit("undo_applied", bundle=b.bundle_id, task=b.task_id)

    def _jwrite(self, jdir: Path, j: dict):
        tmp = jdir / "journal.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try: os.write(fd, json.dumps(j).encode()); os.fsync(fd)
        finally: os.close(fd)
        os.replace(tmp, jdir / "journal.json"); self._fsync_dir(jdir)

    def _restore(self, root_fd: int, jdir: Path, j: dict, created: list | None = None) -> list[str]:
        """Undo ONLY what this publication provably did. Per operation: untouched ('pending', or content still equals the pre-image) -> leave alone; content equals
        what the publication wrote -> restore the verified backup; anything else (a later human edit, a replaced file) -> CONFLICT: preserved, reported."""
        conflicts = []
        for o in reversed(j["ops"]):
            if o.get("state") not in ("pending", "intent", "done"): conflicts.append(o["path"]); continue          # legacy/unknown journal format: never guess
            if o["state"] == "pending": continue
            try:
                cur = self._read(root_fd, o["path"]); now = sha(cur[0]) if cur else None
                if now == o["old_sha"]: continue                                   # untouched or already restored
                if now != o["new_sha"]: conflicts.append(o["path"]); continue     # someone else's content: never overwrite
                if o["op"] == "add": self._unlink(root_fd, o["path"])
                else:
                    bak = (jdir / f"{o['i']}.bak").read_bytes()
                    if sha(bak) != o["old_sha"]: conflicts.append(o["path"]); continue
                    self._write(root_fd, o["path"], bak, o["old_mode"] or 0o644, [])
            except (OSError, PublishError): conflicts.append(o["path"])
        for rel in reversed(created or []):                                        # directories this publication created; only if EMPTY (rmdir refuses otherwise)
            try:
                parts = rel.split("/"); pfd = self._dirfd(root_fd, parts[:-1])
                try: os.rmdir(parts[-1], dir_fd=pfd)
                finally: os.close(pfd)
            except OSError: pass
        return conflicts

    @staticmethod
    def _fsync_dir(p: Path):
        fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)

    # ------------------------------------------------------------------ recovery after a crash mid-publication
    def recover(self) -> list[str]:
        """Journals still 'applying' (crash) or 'conflict' (an earlier rollback stopped) are re-examined with the same identity-checked restore: only operations
        that provably ran are undone, later human edits are preserved, and a journal with conflicts is KEPT (never marked complete)."""
        out = []; self.conflicts: dict[str, list[str]] = {}
        for jd in sorted((self.state / "journal").iterdir()):
            jf = jd / "journal.json"
            if not jf.exists(): shutil.rmtree(jd, ignore_errors=True); continue
            j = json.loads(jf.read_text())
            if j.get("state") not in ("applying", "conflict"): shutil.rmtree(jd, ignore_errors=True); continue
            lock = os.open(self.state / f"lock-{j['source']}", os.O_WRONLY | os.O_CREAT, 0o600)
            try:
                try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError: self.audit("recovery_deferred", bundle=j["bundle"], reason="publication in progress"); continue
                try: src = self.source(j["source"]); self._check_identity(src)                           # the repository must still be the one that was registered
                except PublishError as e:
                    self.conflicts[j["bundle"]] = ["<repository>"]; self.audit("recovery_refused", bundle=j["bundle"], reason=str(e)); continue
                root_fd = os.open(src["path"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try: conflicts = self._restore(root_fd, jd, j)
                finally: os.close(root_fd)
            finally: os.close(lock)
            if conflicts:
                j["state"] = "conflict"; j["conflicts"] = conflicts; self._jwrite(jd, j); self.conflicts[j["bundle"]] = conflicts
                self.db.execute("UPDATE bundles SET status='recovery_conflict' WHERE bundle_id=?", (j["bundle"],)); self.audit("recovery_conflict", bundle=j["bundle"], paths=conflicts); continue
            self.db.execute("UPDATE bundles SET status='recovered' WHERE bundle_id=?", (j["bundle"],))
            self.audit("recovered", bundle=j["bundle"]); out.append(j["bundle"]); shutil.rmtree(jd, ignore_errors=True)
        return out

    def unresolved(self, source_id: str) -> list[str]:
        out = []
        for jd in (self.state / "journal").iterdir():
            try: j = json.loads((jd / "journal.json").read_text())
            except (OSError, ValueError): continue
            if j.get("source") == source_id and j.get("state") in ("applying", "conflict"): out.append(j["bundle"])
        return out


def load_approvers(path: str, *, trusted_uids=(0,)) -> dict:
    """approvers.json: [{"key_id": "...", "name": "...", "public_key": "<urlsafe b64 raw ed25519>"}]. The file and its directory must not be writable by
    anyone but a trusted uid, so neither the API nor the model can add a key."""
    import stat as _st
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from .bundle import unb64
    st = os.lstat(path)
    if _st.S_ISLNK(st.st_mode) or not _st.S_ISREG(st.st_mode) or st.st_uid not in trusted_uids or st.st_mode & 0o022: raise PermissionError("approvers file must be a regular file owned by a trusted uid and not group/world writable")
    pst = os.lstat(os.path.dirname(os.path.abspath(path)))
    if pst.st_uid not in trusted_uids or pst.st_mode & 0o022: raise PermissionError("approvers directory must be owned by a trusted uid and not group/world writable")
    out = {}
    for e in json.loads(Path(path).read_text()):
        pub = Ed25519PublicKey.from_public_bytes(unb64(e["public_key"]))
        if _kid(pub) != e["key_id"]: raise ValueError("approver key_id does not match its public key")
        out[e["key_id"]] = (str(e["name"])[:64], pub)
    if not out: raise ValueError("no approver keys configured")
    return out
