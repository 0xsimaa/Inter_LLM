"""Read-only release check for this small textual repository.

Scan visible files, index and local Git objects. Report locations and categories
without printing matches. This heuristic cannot establish credential validity.
"""

import collections
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIMIT = 4 * 1024 * 1024
RULES = {
    "private key": r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----",
    "certificate": r"-----BEGIN (?:TRUSTED )?CERTIFICATE-----",
    "cloud key": r"\b(?:AKIA|ASIA|AIDA|AROA)[0-9A-Z]{16}\b|AIza[\w-]{35}",
    "provider token": (
        r"\b(?:github_pat_|gh[pousr]_|glpat-|xox[baprs]-|sk-(?:proj-)?|npm_)"
        r"[A-Za-z0-9_-]{18,}"
    ),
    "bearer or session": (
        r"(?i:\b(?:bearer|basic)\s+[A-Za-z0-9+_/.=-]{16,})|"
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    ),
    "URI credentials": r"[a-zA-Z][a-zA-Z0-9+.-]*://[^/@\s:]+:[^@\s/]+@",
    "secret assignment": (
        r"""(?i)(?:^|[\s"'])(?:[\w-]*?(?:password|passwd|passphrase|token|api[_-]?key|"""
        r"""secret|private[_-]?key|access[_-]?key|database_url|db_url|credential))["']?"""
        r"""\s*[:=]\s*["']?(?!\x24\{)[^\s"',#;}]{4,}"""
    ),
    "personal path": r"(?i)(?:^|[\s='\x60])/(?:home|Users)/[a-z0-9_.-]+/|[a-z]:\\Users\\[^\\\s]+\\",
    "private network address": (
        r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\."
        r"\d{1,3}\.\d{1,3}(?![\d.])"
    ),
    "email address": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
}
PATTERNS = {name: re.compile(expression) for name, expression in RULES.items()}
SENSITIVE_FILE = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\..*)?|id_(?:rsa|ed25519)|\.netrc|credentials|"
    r".*\.(?:pem|pfx|p12|key|jks|kdbx|sqlite3?|db|log|har|pcap|dump))$"
)


def git(*args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--no-replace-objects", "--no-lazy-fetch", *args],
        cwd=ROOT, stderr=subprocess.DEVNULL,
    )


def categories(text):
    return {name for name, pattern in PATTERNS.items() if pattern.search(text)}


def inspect_text(data, source, findings):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        findings.add((source, 0, "binary requires review"))
        return
    if "\x00" in text:
        findings.add((source, 0, "binary requires review"))
        return
    for number, line in enumerate(text.splitlines(), 1):
        for category in categories(line):
            findings.add((source, number, category))


def review_name(name, findings):
    if categories(name) or not name.isprintable():
        findings.add(("<redacted path>", 0, "sensitive path"))
        return "<redacted path>"
    if SENSITIVE_FILE.search(name) and not name.endswith(".example"):
        findings.add((name, 0, "sensitive filename"))
    return name


def walk_error(error):
    raise error


def scan_worktree(findings):
    count = 0
    for root, directories, files in os.walk(ROOT, onerror=walk_error):
        for directory in list(directories):
            path = Path(root) / directory
            if path == ROOT / ".git":
                directories.remove(directory)
                continue
            display = review_name(path.relative_to(ROOT).as_posix(), findings)
            if path.is_symlink() or directory == ".git":
                directories.remove(directory)
                findings.add((display, 0, "excluded symlink or nested repository"))
        for name in files:
            path = Path(root) / name
            if path == ROOT / ".git":
                continue
            count += 1
            display = review_name(path.relative_to(ROOT).as_posix(), findings)
            meta = path.lstat()
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > LIMIT:
                findings.add((display, 0, "special, linked or oversized file"))
                continue
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
                if not os.path.samestat(meta, os.fstat(f.fileno())):
                    raise ValueError("file changed during scan")
                data = f.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError("size changed during scan")
            inspect_text(data, display, findings)
    return count


def add_paths(data, names, findings):
    for row in data.split(b"\0"):
        if not row:
            continue
        fields, path = row.split(b"\t", 1)
        mode, middle, last = fields.decode("ascii").split()
        oid = last if middle in ("blob", "commit") else middle
        display = review_name(os.fsdecode(path), findings)
        if mode not in ("100644", "100755"):
            findings.add((display, 0, "non-regular index or history entry"))
        names[oid].add(display)


def scan_git(findings):
    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        findings.add(("history", 0, "shallow history"))
    objects = git("cat-file", "--batch-all-objects", "--batch-check").decode().splitlines()
    records = [line.split() for line in objects]
    counts = collections.Counter(kind for _, kind, _ in records)
    names = collections.defaultdict(set)
    add_paths(git("ls-files", "--stage", "-z"), names, findings)
    for oid, kind, size in records:
        if kind == "commit":
            add_paths(git("ls-tree", "-r", "-z", oid), names, findings)
        if kind in ("commit", "tag"):
            if int(size) > LIMIT:
                findings.add((oid[:12], 0, "oversized metadata"))
                continue
            inspect_text(git("cat-file", kind, oid), kind + " " + oid[:12], findings)
    for oid, kind, size in records:
        if kind != "blob":
            continue
        source = "blob " + oid[:12]
        if int(size) > LIMIT:
            findings.add((source, 0, "oversized blob"))
            continue
        data = git("cat-file", "blob", oid)
        for name in names.get(oid, {"unreferenced"}):
            inspect_text(data, source + " " + name, findings)
    return counts


def main():
    findings = set()
    files = scan_worktree(findings)
    objects = scan_git(findings)
    print(f"Visible working files: {files}. Local objects: {dict(objects)}")
    for location, line, kind in sorted(findings):
        print(f"{location}:{line} | {kind}")
    print(f"{len(findings)} indicators require review. No matched values printed.")
    return int(bool(findings))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError):
        raise SystemExit("Release scan incomplete. Check repository access and Git version.")
