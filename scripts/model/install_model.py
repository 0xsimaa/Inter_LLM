#!/usr/bin/env python3 -I
"""Download a pinned GGUF model and verify its SHA-256 before it is made visible.
Pins live in scripts/model/models.json. Nothing is executed from the download."""
import hashlib, json, os, sys, urllib.request
from pathlib import Path

root = Path(__file__).resolve().parents[2]
pins = json.loads((Path(__file__).parent / "models.json").read_text())
name = sys.argv[1] if len(sys.argv) > 1 else pins["default"]
m = pins["models"][name]
dest_dir = Path(os.environ.get("AGENT_DATA_DIR", root / "data")) / "models"
dest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
dest = dest_dir / m["file"]
if dest.is_symlink(): sys.exit("model path must be a regular file")
if dest.is_file():
    with dest.open("rb") as existing:
        if hashlib.file_digest(existing, "sha256").hexdigest() == m["sha256"]:
            print("already installed and verified:", dest); sys.exit(0)
import secrets
if not str(m["url"]).startswith("https://"): sys.exit("refusing non-https model URL")
tmp = dest.with_suffix("." + secrets.token_hex(8) + ".part")
h = hashlib.sha256()
resp = urllib.request.urlopen(m["url"], timeout=60)  # nosec B310 - https:// is enforced above and the file is SHA-256 verified before use
with resp as r, open(tmp, "xb") as f:
    while chunk := r.read(1 << 20):
        if f.tell() + len(chunk) > m["size"]: tmp.unlink(); sys.exit("download exceeded pinned size")
        h.update(chunk); f.write(chunk)
if h.hexdigest() != m["sha256"]:
    tmp.unlink(); sys.exit(f"CHECKSUM MISMATCH: got {h.hexdigest()}, expected {m['sha256']}")
os.replace(tmp, dest); os.chmod(dest, 0o440)
print("verified and installed:", dest)
