"""Read-only explorer for a registered sanitized import."""
from pathlib import Path
from .safefs import clean_rel, resolve_in, read_text, PathError
from .snapshots import scan_tree
from .protected import redact


def explore(settings, registered, rel=None):
    base = Path(registered)
    if base.is_symlink() or base.resolve().parent != settings.import_dir.resolve() or not base.is_dir():
        raise PathError("unavailable import")
    manifest, _, _ = scan_tree(base, settings.limits)
    if rel is None:
        return {"files": [{"path": x, "size": manifest[x]["size"]} for x in sorted(manifest)
                          if not any(ord(c) < 32 for c in x)]}
    if rel != clean_rel(rel) or rel not in manifest:
        raise PathError("no preview")
    text = read_text(resolve_in(base, rel, must_exist=True), settings.limits.snapshot_file_bytes)
    return {"path": rel, "text": redact(text[:50000]), "truncated": len(text) > 50000}
