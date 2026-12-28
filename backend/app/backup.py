"""Backup / restore of the application database and settings (never project originals, keys or model weights)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tarfile
import time
from pathlib import Path

KEEP = ("model-selection.json",)


class BackupError(Exception):
    pass


def create(data_dir: Path, out_dir: Path) -> Path:
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True); os.chmod(out_dir, 0o700)
    dbf = data_dir / "state.db"
    if not dbf.is_file(): raise BackupError("no database to back up")
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    snap = out_dir / f".snap-{stamp}.db"
    src = sqlite3.connect(dbf); dst = sqlite3.connect(snap)
    with dst: src.backup(dst)                       # consistent online copy
    ok = dst.execute("PRAGMA integrity_check").fetchone()[0]; src.close(); dst.close()
    if ok != "ok": snap.unlink(); raise BackupError("integrity check failed on the copy")
    digest = hashlib.sha256(snap.read_bytes()).hexdigest()
    target = out_dir / f"interllm-backup-{stamp}.tar"
    with tarfile.open(target, "w") as t:
        t.add(snap, arcname="state.db")
        for k in KEEP:
            if (data_dir / k).is_file(): t.add(data_dir / k, arcname=k)
        meta = out_dir / f".meta-{stamp}.json"; meta.write_text(json.dumps({"db_sha256": digest, "created": stamp}))
        t.add(meta, arcname="meta.json"); meta.unlink()
    snap.unlink(); os.chmod(target, 0o600)
    return target


def restore(archive: Path, data_dir: Path) -> dict:
    data_dir = Path(data_dir)
    with tarfile.open(archive) as t:
        names = t.getnames()
        allowed = {"state.db", "meta.json", *KEEP}
        for m in t.getmembers():
            if m.name not in allowed or not m.isreg() or m.size > 2**31: raise BackupError(f"unexpected archive member {m.name!r}")
        if "state.db" not in names or "meta.json" not in names: raise BackupError("incomplete backup")
        meta = json.loads(t.extractfile("meta.json").read()); blob = t.extractfile("state.db").read()
        if hashlib.sha256(blob).hexdigest() != meta["db_sha256"]: raise BackupError("checksum mismatch")
        extras = {k: t.extractfile(k).read() for k in KEEP if k in names}
    tmp = data_dir / ".restore.db"; tmp.write_bytes(blob); os.chmod(tmp, 0o600)
    c = sqlite3.connect(tmp); ok = c.execute("PRAGMA integrity_check").fetchone()[0]; c.close()
    if ok != "ok": tmp.unlink(); raise BackupError("restored database failed integrity check")
    live = data_dir / "state.db"; kept = None
    if live.exists():
        kept = data_dir / f"state.db.before-restore-{int(time.time())}"; os.replace(live, kept)
    for ext in ("-wal", "-shm"):
        p = data_dir / ("state.db" + ext)
        if p.exists(): p.unlink()
    os.replace(tmp, live)
    for k, v in extras.items(): (data_dir / k).write_bytes(v)
    return {"restored": True, "previous_database": str(kept) if kept else None}
