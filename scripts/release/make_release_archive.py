#!/usr/bin/env python3 -I
"""Build deterministic source archives OUTSIDE the tree.   usage: make_release_archive.py OUTPUT_DIR   (OUTPUT_DIR must not exist)

Writes  InterLLM-v<VERSION>.tar.gz, InterLLM-v<VERSION>.zip, SHA256SUMS (both archives) and MANIFEST.sha256 (every file inside them).
The file list is exactly what git would publish (tracked, plus untracked-but-not-ignored); the secret/personal-data scan runs first and any finding stops the build.
Fixed owner, fixed timestamps, sorted entries and a single top-level directory make the output reproducible; executable bits are preserved. Nothing is uploaded."""
import gzip
import hashlib
import io
import os
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MTIME = 1798416000      # 2026-12-28T00:00:00Z (release preparation date), fixed so that the archives are reproducible


def main(argv):
    if len(argv) != 1: sys.exit(__doc__)
    out = Path(argv[0]).resolve()
    if out.exists(): sys.exit(f"{out} already exists; choose a new directory")
    if ROOT in out.parents or out == ROOT: sys.exit("the output directory must be outside the repository")
    scan = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/release/scan_secrets.py")], capture_output=True, text=True)
    if scan.returncode != 0: sys.exit("secret scan failed; nothing was built:\n" + scan.stdout[-1500:])
    ls = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, check=True).stdout.decode().split("\0")
    files = sorted({p for p in ls if p and (ROOT / p).is_file() and not (ROOT / p).is_symlink()})
    ver = (ROOT / "VERSION").read_text().strip(); top = f"InterLLM-v{ver}"
    out.mkdir(mode=0o755)
    data = {rel: (ROOT / rel).read_bytes() for rel in files}
    mode = {rel: 0o755 if os.access(ROOT / rel, os.X_OK) else 0o644 for rel in files}
    manifest = "".join(f"{hashlib.sha256(data[r]).hexdigest()}  {top}/{r}\n" for r in files).encode()
    tgz = out / f"{top}.tar.gz"
    with open(tgz, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for rel in files:
            ti = tarfile.TarInfo(f"{top}/{rel}"); ti.size = len(data[rel]); ti.mtime = MTIME; ti.uid = ti.gid = 0; ti.uname = ti.gname = ""; ti.mode = mode[rel]
            tf.addfile(ti, io.BytesIO(data[rel]))
    zp = out / f"{top}.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in files:
            zi = zipfile.ZipInfo(f"{top}/{rel}", date_time=(2026, 12, 28, 0, 0, 0)); zi.create_system = 3
            zi.external_attr = (stat.S_IFREG | mode[rel]) << 16; zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, data[rel])
    (out / "MANIFEST.sha256").write_bytes(manifest)
    (out / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (tgz, zp, out / "MANIFEST.sha256")))
    print(f"{out}\nfiles: {len(files)}")
    for p in (tgz, zp): print(f"{p.name}  {p.stat().st_size} bytes  sha256 {hashlib.sha256(p.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
