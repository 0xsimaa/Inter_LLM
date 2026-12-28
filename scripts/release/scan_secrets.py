#!/usr/bin/env python3 -I
"""Pre-publication scan of the files git would publish (tracked + untracked-not-ignored). Prints locations and reasons ONLY - never the matched value.
Checks: protected file names/suffixes, credential-looking content (backend/app/protected.py), home paths, e-mail addresses, private/CGNAT IPv4 addresses,
and files over a size limit. Exit 1 on any finding.   usage: scan_secrets.py [--allow-file ALLOWLIST.json]"""
import json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app import protected  # noqa: E402

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]{2,}@(?!example\.(com|org|invalid)\b|localhost\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
HOME = re.compile(r"(/home/[a-z_][a-z0-9_-]*/|/Users/[A-Za-z0-9._-]+/|C:\\Users\\)")
PRIV_IP = re.compile(r"\b(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})\b")
PLACEHOLDER_USERS = {"user", "username", "you", "me", "name", "example", "runner", "interllm", "worker", "$user"}
MAX_BYTES = 5 * 1024 * 1024


def files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p and (ROOT / p).is_file()]


def scan(rels, allow=None) -> list[tuple[str, int, str]]:
    allow = allow or {}; found = []; ignore = {(a["file"], a["kind"]) for a in allow.get("ignore", [])}
    for rel in rels:
        if rel in allow.get("files", []): continue
        why = protected.path_reason(rel)
        if why and not rel.endswith((".example", ".sample", ".template")): found.append((rel, 0, f"protected path ({why})"))
        p = ROOT / rel
        try: size = p.stat().st_size
        except OSError: continue
        if size > MAX_BYTES: found.append((rel, 0, f"large file ({size >> 20} MiB)")); continue
        try: text = p.read_bytes().decode("utf-8")
        except UnicodeDecodeError: continue
        for n, line in enumerate(text.splitlines(), 1):
            r = protected.content_reason(line)
            if r and not any(a in line for a in allow.get("line_markers", [])): found.append((rel, n, f"credential-like content ({r})"))
            m = HOME.search(line)
            if m and not any(u in line for u in ("/home/user/", "/home/you/", "/home/runner/", "/home/<", "/Users/you/", "/home/interllm", "/home/example")): found.append((rel, n, "personal home path"))
            if EMAIL.search(line): found.append((rel, n, "e-mail address"))
            if PRIV_IP.search(line): found.append((rel, n, "private network address"))
    return [f for f in found if (f[0], f[2].split(" (")[0]) not in ignore]


def main():
    allow = json.loads(Path(sys.argv[sys.argv.index("--allow-file") + 1]).read_text()) if "--allow-file" in sys.argv else json.loads((ROOT / "scripts/release/scan_allow.json").read_text())
    rels = files(); res = scan(rels, allow)
    for rel, n, why in res: print(f"{rel}:{n}: {why}")
    print(f"scanned {len(rels)} files: {len(res)} finding(s)"); return 1 if res else 0


if __name__ == "__main__": sys.exit(main())
