"""Local human approval utility. Run it in YOUR OWN terminal, under YOUR account, from a TRUSTED install (root-owned, outside any editable project).

  python -m publisher.approver keygen  KEYFILE [--name NAME]          # passphrase-protected Ed25519 key (PEM, 0600); prints the public record for approvers.json
  python -m publisher.approver register-original PROPOSAL.json DIR     # one-time, by YOU: bind this proposal's source_id to the repository directory you trust
  python -m publisher.approver review  PROPOSAL.json --original DIR
  python -m publisher.approver sign    PROPOSAL.json --key KEYFILE --out APPROVAL.json --original DIR [--validity-seconds N]

Signing REQUIRES the trusted original: it must be the directory registered for the proposal's source_id (same real path, device and inode), the whole tree must
still have the snapshot fingerprint the proposal was built from (so nothing was added or changed), every path must be canonical and traversed without
following links, every old file must be a readable plain file with exactly the expected prior content, and every 'add' must really be absent. Anything
unreadable or unexpected REFUSES the signature. All text from the proposal is escaped before it reaches your terminal.
Non-interactive signing (--confirm-digest) works only with keys created by `keygen --test-key` (unprotected, marked, for tests and the disposable demo)."""
from __future__ import annotations

import difflib
import getpass
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.config import Limits
from app.safefs import PathError, clean_rel
from app.snapshots import fingerprint, scan_tree

from .bundle import BundleError, b64, check_proposal_integrity, key_id, sha, sign_proposal

MIN_PASSPHRASE = 12
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def esc(s) -> str:
    """Escape terminal control characters (ESC, CSI, bidi overrides, ...) so proposal text can never rewrite what you are shown."""
    return _CTRL.sub(lambda m: "\\x%02x" % ord(m.group()) if ord(m.group()) < 256 else "\\u%04x" % ord(m.group()), str(s))


def fail(msg: str): sys.exit("approver: " + esc(msg))


def home() -> Path:
    h = Path(os.environ.get("INTERLLM_APPROVER_HOME") or (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "interllm-approver"))
    h.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = os.lstat(h)
    if stat.S_ISLNK(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077: fail(f"{h} must be your own private (0700) directory")
    return h


# ---------------------------------------------------------------- trusted code location
TRUSTED_OWNERS: tuple[int, ...] = (0,)


def check_code_location(original: str | None, *, strict: bool):
    """The code that signs must not live where a project (or the model) can edit it. Real keys: every directory from the module up to / must be root-owned and not
    group/world-writable, and the module must not sit inside the original repository. Test keys are exempt from the ownership rule only."""
    me = Path(__file__).resolve()
    if original and (Path(os.path.realpath(original)) in me.parents): fail("approver code lives INSIDE the repository being approved; install it elsewhere")
    if not strict: return
    for d in [me, *me.parents]:
        st = os.lstat(d)
        if st.st_uid not in TRUSTED_OWNERS or st.st_mode & 0o022: fail(f"approver code is not in a trusted location ({d} is not root-owned or is group/world writable); use the installed copy under /opt/interllm")




def set_trusted_owners(uids):
    """Called only by a launcher. System installs trust root only; the user-local launcher also trusts the invoking user, but ONLY for a read-only runtime (see its docstring)."""
    global TRUSTED_OWNERS; TRUSTED_OWNERS = tuple(uids)


def check_runtime(*, strict: bool):
    """Module-loading safety. Everything this process has imported must come from a root-owned, non-writable location, and (for real keys) the interpreter must
    be isolated so neither the current directory (which may be the repository under review), PYTHONPATH nor user site-packages can supply modules."""
    if not strict: return
    if not sys.flags.isolated: fail("real approvals must be run through the installed launcher (python -I): the current directory and PYTHONPATH must not supply code")
    if any(p in ("", ".") or (p and not os.path.isabs(p)) for p in sys.path): fail("sys.path contains a relative entry; refusing to sign")
    bad = []
    for name, m in list(sys.modules.items()):
        f = getattr(m, "__file__", None)
        if not f or not os.path.exists(f): continue
        real = os.path.realpath(f)
        for d in [real, *Path(real).parents]:
            st = os.lstat(d)
            if st.st_uid not in TRUSTED_OWNERS or st.st_mode & 0o022: bad.append(f"{name} ({d})"); break
    if bad: fail("modules were loaded from locations that are not root-owned/non-writable: " + ", ".join(bad[:4]))


# ---------------------------------------------------------------- keys
def keygen(path: str, name: str, test_key: bool):
    if os.path.lexists(path): fail("refusing to overwrite an existing file")
    if test_key: enc = ser.NoEncryption()
    else:
        if not sys.stdin.isatty(): fail("a protected key needs a terminal for the passphrase (use --test-key only for tests/the disposable demo)")
        p1 = getpass.getpass("New passphrase for the approval key: "); p2 = getpass.getpass("Repeat: ")
        if p1 != p2 or len(p1) < MIN_PASSPHRASE: fail(f"passphrases differ or are shorter than {MIN_PASSPHRASE} characters")
        enc = ser.BestAvailableEncryption(p1.encode())
    k = Ed25519PrivateKey.generate()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f: f.write(k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, enc))
    if test_key:
        mfd = os.open(path + ".testkey", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600); os.close(mfd)
    pub = k.public_key(); raw = pub.public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    print(json.dumps({"key_id": key_id(pub), "name": name, "public_key": b64(raw)}))


def is_test_key(path: str) -> bool: return os.path.lexists(path + ".testkey")


def load_key(path: str) -> Ed25519PrivateKey:
    st = os.stat(path)
    if st.st_mode & 0o077 or st.st_uid != os.getuid(): fail("refusing a private key that is not yours or is group/world accessible")
    data = Path(path).read_bytes(); protected = b"ENCRYPTED" in data.split(b"\n", 1)[0]
    if not protected and not is_test_key(path): fail("refusing an UNPROTECTED key that is not a marked test key; create a protected one with `keygen`")
    pw = None
    if protected:
        if not sys.stdin.isatty(): fail("a protected key needs a terminal for the passphrase")
        pw = getpass.getpass("Passphrase: ").encode()
    try: k = ser.load_pem_private_key(data, password=pw)
    except (ValueError, TypeError): fail("cannot load the key (wrong passphrase or damaged file)")
    if not isinstance(k, Ed25519PrivateKey): fail("not an Ed25519 key")
    return k


# ---------------------------------------------------------------- trusted original
def load_registry() -> dict:
    p = home() / "originals.json"
    try:
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077: fail("originals registry has unsafe ownership/mode")
        return json.loads(p.read_text())
    except FileNotFoundError: return {}


def register_original(proposal_path: str, directory: str):
    p = json.loads(Path(proposal_path).read_text()); bind_source(str(p["source_id"]), directory)


def bind_source(sid: str, directory: str, *, rebind: bool = False):
    """Owner action: this source id belongs to THIS directory (path, device, inode). Signing later requires exactly that directory.
    `rebind` is passed only by `add-project`, after the owner confirmed the directory interactively (for example a project that was re-cloned at the same path)."""
    d = os.path.realpath(directory); st = os.stat(d)
    if not stat.S_ISDIR(st.st_mode) or os.path.islink(directory): fail("the original must be a real directory")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid): fail("bad source id")
    reg = load_registry()
    if sid in reg and not rebind and (reg[sid]["dev"], reg[sid]["ino"]) != (st.st_dev, st.st_ino): fail(f"source {esc(sid)} is already registered to a different directory")
    reg[sid] = {"path": d, "dev": st.st_dev, "ino": st.st_ino, "registered": int(time.time())}
    home().mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = home() / "originals.json.tmp"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f: json.dump(reg, f, indent=1)
    os.replace(tmp, home() / "originals.json"); print(f"registered source {esc(sid)} -> {d}")


def read_plain(root_fd: int, rel: str) -> bytes:
    """Read a file below root WITHOUT following any link; must be a readable, regular, single-link file."""
    parts = rel.split("/"); fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd); os.close(fd); fd = nfd
        ffd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        try:
            st = os.fstat(ffd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1: fail(f"{rel} in the original is not a plain single-link file")
            return os.read(ffd, st.st_size + 1)
        finally: os.close(ffd)
    except OSError as e: fail(f"cannot read {rel} in the original ({e.strerror}); nothing was signed")
    finally: os.close(fd)


def verify_against_original(p: dict, original: str) -> dict[str, bytes | None]:
    reg = load_registry(); sid = str(p["source_id"]); ent = reg.get(sid)
    if not ent: fail(f"source {esc(sid)} is not registered on this machine; run `register-original` yourself first")
    real = os.path.realpath(original)
    try: st = os.stat(real)
    except OSError: fail("the original cannot be read")
    if real != ent["path"] or (st.st_dev, st.st_ino) != (ent["dev"], ent["ino"]) or os.path.islink(original): fail("the directory is not the one registered for this source (path/device/inode differ)")
    try: manifest, _, _ = scan_tree(Path(real), Limits())
    except Exception as e: fail(f"cannot scan the original: {type(e).__name__}")
    if fingerprint(manifest) != p["snapshot_fingerprint"]: fail("the original no longer matches the snapshot this proposal was built from (files were added, removed or changed); do not approve")
    root_fd = os.open(real, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); olds: dict[str, bytes | None] = {}
    try:
        for c in p["changes"]:
            try: rel = clean_rel(c["path"])
            except PathError as e: fail(f"unsafe path in the proposal: {e}")
            if rel != c["path"]: fail(f"non-canonical path {c['path']!r}")
            if c["op"] == "add":
                try: os.lstat(Path(real) / rel); fail(f"{rel} already exists in the original but the proposal says it is new")
                except FileNotFoundError: olds[rel] = None
            else:
                data = read_plain(root_fd, rel)
                if sha(data) != c["old_sha"]: fail(f"{rel} in the original differs from the content the proposal was built on")
                olds[rel] = data
    finally: os.close(root_fd)
    return olds


def render(p: dict, olds: dict | None) -> list[str]:
    ch = p["changes"]
    try: check_proposal_integrity(ch, p["digest"])
    except BundleError as e: fail(f"PROPOSAL IS INCONSISTENT: {e}")
    out = [f"task {esc(p['task_id'])}  source {esc(p['source_id'])}  snapshot {esc(p['snapshot_fingerprint'][:16])}", f"change digest {esc(p['digest'])}", ""]
    for c in ch:
        out.append(f"=== {esc(c['op'].upper())} {esc(c['path'])}  (mode {oct(c['mode'])})")
        new = c["content"]
        if olds is not None:
            a = (olds.get(c["path"]) or b"").decode("utf-8", "replace").splitlines(keepends=True); b = new.splitlines(keepends=True)
            out += [esc(l.rstrip("\n")) for l in difflib.unified_diff(a, b, esc("a/" + c["path"]), esc("b/" + c["path"]))] or ["  (no textual difference)"]
        else: out += ["  (original not supplied: the content below is NOT verified against the repository)"] + ["+" + esc(l) for l in new.splitlines()]
        out.append("")
    if olds is None: out.append("NOTE: pass --original DIR (required for signing) to diff against the repository yourself.")
    return out


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a: sys.exit(__doc__)
    opt = lambda n, d=None: a[a.index(n) + 1] if n in a else d
    if a[0] == "keygen" and len(a) >= 2: check_runtime(strict="--test-key" not in a); return keygen(a[1], opt("--name", "approver"), "--test-key" in a)
    if a[0] == "register-original" and len(a) >= 3: return register_original(a[1], a[2])
    if a[0] == "bind-source" and len(a) >= 3: return bind_source(a[1], a[2])
    if a[0] in ("review", "sign") and len(a) >= 2:
        p = json.loads(Path(a[1]).read_text()); orig = opt("--original")
        if a[0] == "sign":
            if not orig: fail("signing requires --original (the trusted repository directory registered with `register-original`)")
            key = opt("--key") or fail("--key is required"); check_code_location(orig, strict=not is_test_key(key)); check_runtime(strict=not is_test_key(key))
        else: check_code_location(orig, strict=False)
        olds = verify_against_original(p, orig) if orig else None
        print("\n".join(render(p, olds)))
        if a[0] == "review": return
        digest = p["digest"]; conf = opt("--confirm-digest")
        if conf is None:
            if not sys.stdin.isatty(): fail("interactive confirmation requires a terminal")
            conf = input(f"Type the first 12 characters of the change digest ({digest[:12]}) to APPROVE, anything else cancels: ").strip()
            if conf != digest[:12]: fail("not approved")
        elif not is_test_key(key): fail("--confirm-digest is only accepted for marked test keys; real approvals are typed by you")
        elif conf != digest: fail("supplied digest does not match the proposal; not signing")
        ap = sign_proposal(load_key(key), p, validity_s=float(opt("--validity-seconds", 900)))
        out = opt("--out")
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f: json.dump(ap, f)
        print("signed; valid until", time.strftime("%H:%M:%S", time.localtime(ap["expires_at"]))); return
    sys.exit(__doc__)


if __name__ == "__main__": main()
