"""Small bounded, per-task search over files the publisher has already filtered."""
import re
from .safefs import read_text, resolve_in, PathError


def relevant_paths(prompt, root, manifest):
    text = prompt.casefold()
    words = set(re.findall(r"[a-z0-9_]{3,}", text)) - {"the", "this", "and", "for", "file", "add", "with", "from", "project", "change"}
    if not words:
        return []
    def rank(name):
        low = name.casefold()
        return (100 if low in text else 0) + (40 if low.split("/")[-1] in text else 0) + sum(4 for w in words if w in low)
    ranked = sorted(((rank(p), p) for p in manifest if len(p) <= 300 and p.isprintable()), key=lambda row: (-row[0], row[1]))
    found = []
    for score, path in ranked[:80]:
        try:
            sample = read_text(resolve_in(root, path, must_exist=True), 8192).casefold()
        except (OSError, PathError):
            continue
        hits = sum(w in sample for w in words)
        if score + hits:
            found.append((score + min(hits, 15), path))
    return [path for _, path in sorted(found, key=lambda x: (-x[0], x[1]))[:6]]
