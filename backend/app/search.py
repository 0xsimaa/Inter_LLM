"""Incremental, bounded full-text and symbol index over the SANITIZED import copy (never an original).
One SQLite FTS5 database per project; files are re-indexed only when their (size, mtime) changes."""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

MAX_FILE = 256 * 1024
MAX_FILES = 5000
from .protected import path_reason

SYMBOL = re.compile(r"^\s*(?:async\s+def|def|class|function|export\s+(?:default\s+)?(?:async\s+)?function|export\s+class|export\s+const|const|interface|type)\s+([A-Za-z_$][\w$]*)", re.M)
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", ".next", ".cache"}


def _db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path, timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, size INT, mtime REAL, lang TEXT)")
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS body USING fts5(path UNINDEXED, text, tokenize='unicode61')")
    c.execute("CREATE TABLE IF NOT EXISTS symbols(path TEXT, name TEXT, line INT)")
    c.execute("CREATE INDEX IF NOT EXISTS sym_name ON symbols(name)")
    try: os.chmod(path, 0o600)
    except OSError: pass
    return c


def _text(p: Path) -> str | None:
    try:
        if p.stat().st_size > MAX_FILE: return None
        b = p.read_bytes()
    except OSError:
        return None
    if b"\x00" in b[:4096]: return None
    try: return b.decode("utf-8")
    except UnicodeDecodeError: return None


def update(root: Path, dbpath: Path) -> dict:
    root = Path(root).resolve(); c = _db(dbpath)
    seen, added, changed = set(), 0, 0
    old = {r[0]: (r[1], r[2]) for r in c.execute("SELECT path,size,mtime FROM files")}
    n = 0
    for dp, dns, fns in os.walk(root, followlinks=False):
        dns[:] = sorted(d for d in dns if d not in SKIP_DIRS and not os.path.islink(os.path.join(dp, d)))
        for fn in sorted(fns):
            p = Path(dp, fn)
            if p.is_symlink() or not p.is_file(): continue
            n += 1
            if n > MAX_FILES: break
            rel = p.relative_to(root).as_posix()
            if path_reason(rel): continue          # protected paths are never indexed
            st = p.stat(); seen.add(rel)
            if old.get(rel) == (st.st_size, st.st_mtime): continue
            t = _text(p)
            c.execute("DELETE FROM body WHERE path=?", (rel,)); c.execute("DELETE FROM symbols WHERE path=?", (rel,)); c.execute("DELETE FROM files WHERE path=?", (rel,))
            if t is None: continue
            c.execute("INSERT INTO files VALUES(?,?,?,?)", (rel, st.st_size, st.st_mtime, p.suffix.lstrip(".").lower()))
            c.execute("INSERT INTO body(path,text) VALUES(?,?)", (rel, t))
            for m in SYMBOL.finditer(t): c.execute("INSERT INTO symbols VALUES(?,?,?)", (rel, m.group(1), t.count("\n", 0, m.start()) + 1))
            if rel in old: changed += 1
            else: added += 1
    gone = set(old) - seen
    for rel in gone:
        c.execute("DELETE FROM body WHERE path=?", (rel,)); c.execute("DELETE FROM symbols WHERE path=?", (rel,)); c.execute("DELETE FROM files WHERE path=?", (rel,))
    c.commit(); total = c.execute("SELECT count(*) FROM files").fetchone()[0]; c.close()
    return {"added": added, "changed": changed, "removed": len(gone), "indexed": total}


def _fts_query(q: str) -> str:
    words = re.findall(r"[A-Za-z0-9_]{2,}", q)[:8]
    return " OR ".join(f'"{w}"' for w in words)


def search_content(dbpath: Path, q: str, limit: int = 20) -> list[dict]:
    fq = _fts_query(q)
    if not fq or not Path(dbpath).exists(): return []
    c = _db(Path(dbpath))
    rows = c.execute("SELECT path, snippet(body,1,'[',']','…',12), bm25(body) FROM body WHERE body MATCH ? ORDER BY bm25(body) LIMIT ?", (fq, min(limit, 50))).fetchall()
    c.close()
    return [{"path": r[0], "snippet": r[1], "score": round(-r[2], 3)} for r in rows]


def search_symbol(dbpath: Path, name: str, limit: int = 20) -> list[dict]:
    if not Path(dbpath).exists(): return []
    c = _db(Path(dbpath))
    rows = c.execute("SELECT path,name,line FROM symbols WHERE name LIKE ? ESCAPE '\\' ORDER BY (name=?) DESC, name LIMIT ?",
                     ("%" + name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", name, min(limit, 50))).fetchall()
    c.close()
    return [{"path": r[0], "symbol": r[1], "line": r[2]} for r in rows]


def search_files(dbpath: Path, name: str, limit: int = 30) -> list[str]:
    if not Path(dbpath).exists(): return []
    c = _db(Path(dbpath)); low = name.lower()
    rows = [r[0] for r in c.execute("SELECT path FROM files ORDER BY path")]; c.close()
    return [p for p in rows if low in p.lower()][:limit]
