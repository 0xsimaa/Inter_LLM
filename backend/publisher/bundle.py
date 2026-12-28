"""Publication bundle v2. AUTHORITY COMES FROM A HUMAN-HELD ED25519 SIGNATURE, NOT FROM ANYTHING THE API CAN FORGE.

The API assembles a *proposal* (changes + hashes). A human reviews it with the local approver utility (publisher/approver.py), which holds the
private key in the human's own account and signs a short statement binding: purpose, bundle id, source, task, snapshot fingerprint, change digest
(which covers every path/op/old hash/new hash/mode; content is bound through new_sha), issue time and expiry. The publisher holds only PUBLIC keys
(root-owned file) and re-derives every hash itself. A compromised API can therefore neither mint an approval nor alter an approved proposal; it can
only submit what a human signed, once, before it expires."""
from __future__ import annotations

import base64
import hashlib
import json
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError

VERSION = 2
PURPOSE = "interllm-publish-v2"
MAX_BUNDLE_BYTES = 3 * 1024 * 1024
MAX_VALIDITY_S = 1800          # an approval may not be valid for longer than this, whatever it claims


class S(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Change(S):
    path: str = Field(max_length=300)
    op: str = Field(pattern="^(add|modify|delete)$")
    old_sha: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    new_sha: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    mode: int = Field(ge=0, le=0o777)
    content: str = ""


class Approval(S):
    key_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    issued_at: float
    expires_at: float
    signature: str = Field(pattern=r"^[A-Za-z0-9_-]{80,100}$")


class Bundle(S):
    v: int
    bundle_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    source_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    task_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    snapshot_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    changes: list[Change] = Field(max_length=40)
    requested_by: str = Field("", max_length=64)          # informational only; never trusted
    approval: Approval


def sha(b: bytes) -> str: return hashlib.sha256(b).hexdigest()
def b64(b: bytes) -> str: return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def unb64(s: str) -> bytes: return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def key_id(pub: Ed25519PublicKey) -> str:
    from cryptography.hazmat.primitives import serialization as ser
    return sha(pub.public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw))[:16]


def change_digest(changes: list[dict]) -> str:
    return sha(json.dumps([{k: c[k] for k in ("path", "op", "old_sha", "new_sha", "mode")} for c in changes], sort_keys=True).encode())


def bundle_id_for(task_id: str, digest: str) -> str: return sha(f"{task_id}:{digest}".encode())[:32]


def signed_statement(*, bundle_id, source_id, task_id, snapshot_fingerprint, digest, issued_at, expires_at) -> bytes:
    return json.dumps({"purpose": PURPOSE, "bundle_id": bundle_id, "source_id": source_id, "task_id": task_id, "snapshot_fingerprint": snapshot_fingerprint,
                       "digest": digest, "issued_at": float(issued_at), "expires_at": float(expires_at)}, sort_keys=True, separators=(",", ":")).encode()


def make_proposal(*, source_id: str, task_id: str, snapshot_fingerprint: str, changeset: dict, approved_digest: str) -> dict:
    """Built by the API (untrusted). Contains no authority; it is only what the human is asked to review."""
    changes = [{k: c.get(k) for k in ("path", "op", "old_sha", "new_sha", "mode", "content")} for c in changeset["changes"]]
    for c in changes: c["content"] = c["content"] or ""
    p = {"v": VERSION, "bundle_id": bundle_id_for(task_id, approved_digest), "source_id": source_id, "task_id": task_id,
         "snapshot_fingerprint": snapshot_fingerprint, "digest": approved_digest, "changes": changes}
    if len(json.dumps(p)) > MAX_BUNDLE_BYTES: raise ValueError("proposal too large for the publisher")
    return p


def sign_proposal(priv: Ed25519PrivateKey, proposal: dict, *, now: float | None = None, validity_s: float = 900) -> dict:
    now = time.time() if now is None else now
    msg = signed_statement(bundle_id=proposal["bundle_id"], source_id=proposal["source_id"], task_id=proposal["task_id"], snapshot_fingerprint=proposal["snapshot_fingerprint"],
                           digest=proposal["digest"], issued_at=now, expires_at=now + min(validity_s, MAX_VALIDITY_S))
    return {"key_id": key_id(priv.public_key()), "issued_at": now, "expires_at": now + min(validity_s, MAX_VALIDITY_S), "signature": b64(priv.sign(msg))}


def assemble(proposal: dict, approval: dict, requested_by: str = "") -> dict:
    return {**proposal, "requested_by": requested_by[:64], "approval": approval}


class BundleError(Exception): ...


def check_proposal_integrity(ch: list[dict], digest: str):
    """Shared by the publisher and the human's approver tool: every derived hash is recomputed from the actual content."""
    if change_digest(ch) != digest: raise BundleError("digest does not match the changes")
    for c in ch:
        if c["op"] == "delete":
            if c["new_sha"] is not None or c["content"]: raise BundleError("delete carries content")
        elif c["new_sha"] is None or sha(c["content"].encode()) != c["new_sha"]: raise BundleError(f"content hash mismatch for {c['path']}")
        if c["op"] in ("modify", "delete") and not c["old_sha"]: raise BundleError("missing old_sha")
        if c["op"] == "add" and c["old_sha"] is not None: raise BundleError("add must not have old_sha")
    if len({c["path"].lower() for c in ch}) != len(ch): raise BundleError("duplicate paths")


def verify_bundle(trusted: dict[str, tuple[str, Ed25519PublicKey]], raw: dict, *, now: float) -> tuple[Bundle, str]:
    """Returns (bundle, approver_name). `trusted` maps key_id -> (name, public key), loaded by the publisher from a root-owned file."""
    try: b = Bundle.model_validate(raw)
    except ValidationError as e: raise BundleError("bundle schema invalid") from e
    if b.v != VERSION: raise BundleError("unknown bundle version")
    ap = b.approval
    if ap.key_id not in trusted: raise BundleError("approval key is not trusted")
    name, pub = trusted[ap.key_id]
    if b.bundle_id != bundle_id_for(b.task_id, b.digest): raise BundleError("bundle id is not derived from task and digest")
    msg = signed_statement(bundle_id=b.bundle_id, source_id=b.source_id, task_id=b.task_id, snapshot_fingerprint=b.snapshot_fingerprint, digest=b.digest, issued_at=ap.issued_at, expires_at=ap.expires_at)
    try: pub.verify(unb64(ap.signature), msg)
    except (InvalidSignature, ValueError): raise BundleError("approval signature invalid")
    if ap.expires_at - ap.issued_at > MAX_VALIDITY_S or ap.expires_at <= ap.issued_at: raise BundleError("approval validity window is invalid")
    if now > ap.expires_at: raise BundleError("approval has expired; review and approve again")
    if now < ap.issued_at - 30: raise BundleError("approval timestamp is in the future")
    check_proposal_integrity([c.model_dump() for c in b.changes], b.digest)
    return b, name
