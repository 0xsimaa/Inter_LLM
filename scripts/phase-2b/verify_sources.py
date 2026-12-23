"""Compare local pacman metadata, offline package cache and distribution keyrings.

This checks cached bytes, never installs, extracts, refreshes or executes a package.
A valid signature against a local ring is only one input to an operator trust review.
"""

import base64
import hashlib
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

KEYS = Path("/usr/share/pacman/keyrings")
CACHE = Path("/var/cache/pacman/pkg")
REPOSITORIES = {
    "core": ("python", "systemd", "shadow", "libseccomp"),
    "extra": (
        "docker", "rootlesskit", "slirp4netns", "fuse-overlayfs", "llama-cpp",
        "go", "nodejs", "caddy", "containerd", "runc", "docker-compose",
        "firecracker",
    ),
    "chaotic-aur": ("docker-rootless-extras",),
}
ENV = {"PATH": "/usr/bin", "LC_ALL": "C"}


def public_ring(name):
    data = (KEYS / f"{name}.gpg").read_bytes()
    if data.startswith(b"-----BEGIN PGP PUBLIC KEY BLOCK-----"):
        # gpgv needs a binary keyring. Keep the conversion in memory.
        data = subprocess.run(
            ["/usr/bin/gpg", "--no-options", "--homedir", str(KEYS), "--no-autostart",
             "--batch", "--dearmor", "--output", "-"],
            env=ENV, input=data, capture_output=True, check=True, timeout=15,
        ).stdout
    revoked = (KEYS / f"{name}-revoked").read_text().split()
    return data, set(revoked)


def verify_signature(data, signature, ring):
    keys, revoked = ring
    fd = os.memfd_create("distribution-public-keys")
    try:
        with os.fdopen(fd, "wb") as keyfile:
            keyfile.write(keys)
            keyfile.seek(0)
            data.seek(0)
            proc = subprocess.run(
                ["/usr/bin/gpgv", "--keyring", f"/proc/self/fd/{fd}", "--status-fd", "1",
                 "-", f"/proc/self/fd/{data.fileno()}"],
                input=signature, env=ENV, capture_output=True,
                pass_fds=(fd, data.fileno()), timeout=60, check=True,
            )
    except subprocess.CalledProcessError as exc:
        raise ValueError("signature verification failed") from exc
    lines = proc.stdout.decode("utf-8", "replace").splitlines()
    sigs = [line.split() for line in lines if line.startswith("[GNUPG:] VALIDSIG ")]
    bad = {"BADSIG", "ERRSIG", "EXPKEYSIG", "EXPSIG", "REVKEYSIG", "KEYREVOKED", "KEYEXPIRED"}
    if len(sigs) != 1 or any(line.split()[1] in bad for line in lines if len(line.split()) > 1):
        raise ValueError("missing, ambiguous or invalid signature status")
    signing_key, primary_key = sigs[0][2], sigs[0][-1]
    for fingerprint in (signing_key, primary_key):
        if not re.fullmatch("[A-F0-9]{40,64}", fingerprint) or fingerprint in revoked:
            raise ValueError("invalid or locally revoked signer")
    return primary_key


def open_regular(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError("expected regular cached file")
    return os.fdopen(fd, "rb")


def verify_package(package, ring):
    filename = package.filename
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+_:@~-]*\.pkg\.tar\.[a-z0-9]+", filename):
        raise ValueError("invalid package filename")
    path = CACHE / filename
    if not os.path.lexists(path):
        return "no cached archive"
    with open_regular(path) as archive:
        digest = hashlib.file_digest(archive, "sha256").hexdigest()
        if digest != package.sha256sum:
            raise ValueError("archive hash mismatch")
        sigfile = CACHE / (filename + ".sig")
        if not os.path.lexists(sigfile) or not package.base64_sig:
            return "hash matched, detached or index signature missing"
        with open_regular(sigfile) as stream:
            signature = stream.read(65537)
        if len(signature) > 65536 or signature != base64.b64decode(package.base64_sig, validate=True):
            raise ValueError("signature differs from sync database")
        return "matched " + verify_signature(archive, signature, ring)


def main():
    import pyalpm  # Arch binding, needed only for this optional inventory command.

    alpm = pyalpm.Handle("/", "/var/lib/pacman")
    installed = alpm.get_localdb()
    rings = {}
    failures = 0
    incomplete = 0
    for repo, names in REPOSITORIES.items():
        db = alpm.register_syncdb(repo, 0)
        key = "chaotic" if repo == "chaotic-aur" else "archlinux"
        if key not in rings:
            rings[key] = public_ring(key)
        for name in names:
            package = db.get_pkg(name)
            if not package:
                print(f"{repo}/{name}: missing index entry")
                incomplete += 1
                continue
            local = installed.get_pkg(name)
            print(f"{repo}/{name} {package.version} installed={local.version if local else '-'} "
                  f"sha256={package.sha256sum} index_sig={bool(package.base64_sig)}")
            try:
                result = verify_package(package, rings[key])
                print(" ", result)
                incomplete += int(not result.startswith("matched "))
            except (ValueError, OSError, subprocess.SubprocessError) as problem:
                print("  ERROR", problem)
                failures += 1
    count = sum(map(len, REPOSITORIES.values()))
    print(f"{count - failures - incomplete} matched, {failures} failed, {incomplete} incomplete.")
    if failures:
        return 1
    return 2 if incomplete else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, OSError, subprocess.SubprocessError) as problem:
        raise SystemExit(f"Cannot complete offline check: {problem}") from problem
