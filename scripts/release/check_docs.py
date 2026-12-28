#!/usr/bin/env python3 -I
"""Check every relative Markdown link and #anchor in the repository's documents.   usage: check_docs.py   (exit 1 when a link is broken)
Only files tracked or not ignored by git are read. External http(s) links are not fetched (the check works offline)."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|!\[[^\]]*\]\(([^)\s]+)\)")
HEAD = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")


def slug(h: str) -> str:
    h = re.sub(r"[`*_]|<[^>]+>", "", h.strip().lower())
    h = re.sub(r"[^\w\- ]", "", h, flags=re.UNICODE)
    return h.replace(" ", "-")


def anchors(p: Path) -> set[str]:
    out, seen, fence = set(), {}, False
    for line in p.read_text(errors="replace").splitlines():
        if line.startswith("```"): fence = not fence
        m = None if fence else HEAD.match(line)
        if m:
            s = slug(m.group(1)); n = seen.get(s, 0); seen[s] = n + 1; out.add(s if n == 0 else f"{s}-{n}")
    return out


def main() -> int:
    ls = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, check=True).stdout.decode().split("\0")
    md = [ROOT / p for p in ls if p.endswith(".md") and (ROOT / p).is_file()]
    bad = []
    for f in md:
        fence = False
        for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if line.startswith("```"): fence = not fence; continue
            if fence: continue
            for m in LINK.finditer(re.sub(r"`[^`]*`", "", line)):
                href = m.group(1) or m.group(2)
                if re.match(r"^(https?:|mailto:|tel:)", href): continue
                path, _, frag = href.partition("#")
                target = f if not path else (f.parent / path).resolve()
                if path and not target.exists(): bad.append(f"{f.relative_to(ROOT)}:{n}: missing target {href}"); continue
                if frag and target.suffix == ".md" and slug(frag) not in anchors(target) and frag not in anchors(target): bad.append(f"{f.relative_to(ROOT)}:{n}: missing anchor {href}")
    print(f"checked {len(md)} Markdown files: {len(bad)} broken link(s)")
    for b in bad: print("  " + b)
    return 1 if bad else 0


if __name__ == "__main__": sys.exit(main())
