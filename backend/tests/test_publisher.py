import json, os, stat, time
from pathlib import Path
import pytest
from app.config import Limits
from app import snapshots
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from publisher.bundle import assemble, bundle_id_for, change_digest, key_id, make_proposal, sign_proposal
from publisher.core import PublishError, Publisher, load_approvers
from publisher.server import PublisherServer
from app.publisher_client import PublisherClient, PublisherRefused, PublisherUnavailable
from app.config import Settings

KEY = b"k" * 48
HUMAN = Ed25519PrivateKey.generate(); ATTACKER = Ed25519PrivateKey.generate()
APPROVERS = {key_id(HUMAN.public_key()): ("human", HUMAN.public_key())}


class Env:
    pass


@pytest.fixture
def pe(tmp_path):
    e = Env(); e.tmp = tmp_path; e.repo = tmp_path / "repo"; e.repo.mkdir()
    (e.repo / "a.py").write_text("one\n"); (e.repo / "b.py").write_text("bee\n"); (e.repo / "d").mkdir(); (e.repo / "d" / "c.py").write_text("see\n")
    e.clock = {"t": 1000.0}
    e.pub = Publisher(tmp_path / "state", APPROVERS, now=lambda: e.clock["t"]); e.src = e.pub.register("r", str(e.repo))
    e.imp = tmp_path / "imp"; e.meta = e.pub.import_source(e.src["id"], e.imp)
    e.snap = tmp_path / "snap"; e.info = snapshots.create_snapshot(e.imp, e.snap, Limits())
    e.ws = tmp_path / "ws"; snapshots.create_workspace(e.snap, e.ws)
    def proposal(deletions=(), **over):
        cs = snapshots.build_changeset(e.snap, e.ws, e.info["manifest"], list(deletions), Limits())
        kw = dict(source_id=e.src["id"], task_id="0123456789abcdef", snapshot_fingerprint=e.info["fingerprint"], changeset=cs, approved_digest=cs["digest"]); kw.update(over)
        return make_proposal(**kw)
    def bundle(deletions=(), key=HUMAN, validity=900, issued=None, **over):
        p = proposal(deletions, **over)
        return assemble(p, sign_proposal(key, p, now=e.clock["t"] if issued is None else issued, validity_s=validity), "api-user")
    e.proposal, e.bundle = proposal, bundle
    return e


def repo_state(r): return {str(p.relative_to(r)): p.read_text() for p in sorted(r.rglob("*")) if p.is_file()}


def test_import_is_sanitized_and_fingerprint_matches_source(pe):
    assert pe.meta["fingerprint"] == pe.info["fingerprint"]
    (pe.repo / ".env").write_text("S=1"); (pe.repo / "ln").symlink_to("/etc/passwd")
    m = pe.pub.import_source(pe.src["id"], pe.imp)
    assert not (pe.imp / ".env").exists() and not (pe.imp / "ln").exists() and m["fingerprint"] == pe.info["fingerprint"]
    with pytest.raises(PublishError, match="not a previous import"): pe.pub.import_source(pe.src["id"], pe.tmp)       # never overwrites arbitrary dirs
    assert oct(os.stat(pe.pub.state).st_mode & 0o777) == "0o700"


def test_apply_modify_add_delete(pe):
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "n" / "deep").mkdir(parents=True); (pe.ws / "n" / "deep" / "new.py").write_text("n\n")
    r = pe.pub.apply(pe.bundle(deletions=["b.py"]))
    assert sorted(r["applied"]) == ["a.py", "b.py", "n/deep/new.py"]
    assert repo_state(pe.repo) == {"a.py": "two\n", "d/c.py": "see\n", "n/deep/new.py": "n\n"}
    assert pe.pub.verify_audit_chain() and list((pe.pub.state / "journal").iterdir()) == []


def test_replay_refused(pe):
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle(); pe.pub.apply(b)
    (pe.repo / "a.py").write_text("one\n")                                    # attacker restores the old state and replays
    with pytest.raises(PublishError, match="replay"): pe.pub.apply(b)
    assert (pe.repo / "a.py").read_text() == "one\n"


def test_forged_tampered_and_wrong_key_bundles(pe):
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle()
    bad = json.loads(json.dumps(b)); bad["changes"][0]["content"] = "evil\n"
    with pytest.raises(PublishError, match="content hash mismatch"): pe.pub.apply(bad)                    # content swapped after approval
    with pytest.raises(PublishError, match="not trusted"): pe.pub.apply(pe.bundle(key=ATTACKER))          # API-generated key: not in the root-owned trust file
    forged = json.loads(json.dumps(b)); forged["approval"]["key_id"] = key_id(ATTACKER.public_key())
    with pytest.raises(PublishError, match="not trusted"): pe.pub.apply(forged)
    sig = json.loads(json.dumps(b)); sig["approval"]["signature"] = pe.bundle(key=ATTACKER)["approval"]["signature"]
    with pytest.raises(PublishError, match="signature invalid"): pe.pub.apply(sig)
    for field, val in (("digest", "0" * 64), ("task_id", "f" * 16), ("snapshot_fingerprint", "1" * 64), ("source_id", "2" * 16)):
        t = json.loads(json.dumps(b)); t[field] = val
        with pytest.raises(PublishError): pe.pub.apply(t)                                                   # every signed field is bound
    ext = json.loads(json.dumps(b)); ext["approval"]["expires_at"] += 9999
    with pytest.raises(PublishError, match="signature invalid"): pe.pub.apply(ext)                        # cannot extend validity
    assert repo_state(pe.repo)["a.py"] == "one\n"


def test_signature_does_not_bind_unsigned_content_fields_but_publisher_rederives_them(pe):
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle(); b["changes"][0]["mode"] = 0o777
    with pytest.raises(PublishError, match="digest"): pe.pub.apply(b)            # mode is inside the signed change digest


def test_expired_and_future_approval(pe):
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle()
    pe.clock["t"] += 901
    with pytest.raises(PublishError, match="expired"): pe.pub.apply(b)
    pe.clock["t"] -= 1000
    with pytest.raises(PublishError, match="future"): pe.pub.apply(b)
    from publisher.bundle import signed_statement, b64                                                       # a hostile signer-side tool claiming a 5000 s window
    p = pe.proposal(); now = pe.clock["t"]; msg = signed_statement(bundle_id=p["bundle_id"], source_id=p["source_id"], task_id=p["task_id"], snapshot_fingerprint=p["snapshot_fingerprint"], digest=p["digest"], issued_at=now, expires_at=now + 5000)
    long = {"key_id": key_id(HUMAN.public_key()), "issued_at": now, "expires_at": now + 5000, "signature": b64(HUMAN.sign(msg))}
    with pytest.raises(PublishError, match="validity"): pe.pub.apply(assemble(p, long))                      # the publisher enforces its own maximum
    assert (pe.repo / "a.py").read_text() == "one\n"


def test_repository_changed_since_snapshot(pe):
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle(); (pe.repo / "b.py").write_text("changed meanwhile\n")
    with pytest.raises(PublishError, match="changed since the snapshot"): pe.pub.apply(b)
    assert (pe.repo / "b.py").read_text() == "changed meanwhile\n" and (pe.repo / "a.py").read_text() == "one\n"


def test_source_identity_replaced_or_symlinked(pe):
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle()
    moved = pe.tmp / "moved"; pe.repo.rename(moved); pe.repo.mkdir(); (pe.repo / "a.py").write_text("one\n"); (pe.repo / "b.py").write_text("bee\n")
    (pe.repo / "d").mkdir(); (pe.repo / "d" / "c.py").write_text("see\n")                       # identical content, DIFFERENT directory
    with pytest.raises(PublishError, match="identity changed"): pe.pub.apply(b)
    other = pe.tmp / "other"; other.mkdir(); pe.repo.rename(pe.tmp / "x"); pe.repo.symlink_to(other)
    b2 = pe.bundle(task_id="fedcba9876543210")
    with pytest.raises(PublishError, match="identity changed"): pe.pub.apply(b2)
    assert list(other.iterdir()) == []


def test_unknown_source_and_bad_paths(pe):
    (pe.ws / "a.py").write_text("two\n")
    with pytest.raises(PublishError, match="unknown source"): pe.pub.apply(pe.bundle(source_id="f" * 16))
    for bad in ["../escape.py", "/etc/x", "a/../../b", ".git/config", ".env"]:
        p = pe.proposal(); p["changes"][0]["path"] = bad; p["digest"] = change_digest(p["changes"]); p["bundle_id"] = bundle_id_for(p["task_id"], p["digest"])
        with pytest.raises(PublishError): pe.pub.apply(assemble(p, sign_proposal(HUMAN, p, now=pe.clock["t"])))      # even a human-signed bad path is refused by the publisher
    assert not (pe.tmp / "escape.py").exists() and repo_state(pe.repo)["a.py"] == "one\n"


def test_symlink_component_inside_repo_is_refused(pe):
    outside = pe.tmp / "outside"; outside.mkdir(); (outside / "c.py").write_text("see\n")
    (pe.repo / "d" / "c.py").unlink(); (pe.repo / "d").rmdir(); (pe.repo / "d").symlink_to(outside)
    (pe.ws / "d" / "c.py").write_text("hacked\n")
    with pytest.raises(PublishError): pe.pub.apply(pe.bundle())
    assert (outside / "c.py").read_text() == "see\n"


def test_concurrent_modification_during_publication_rolls_back(pe, monkeypatch):
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "b.py").write_text("bee2\n"); b = pe.bundle()
    orig = Publisher._write; n = {"i": 0}
    def racing(root_fd, rel, data, mode, created):
        orig(root_fd, rel, data, mode, created); n["i"] += 1
        if n["i"] == 1: (pe.repo / "b.py").write_text("someone else edited b\n")      # another process edits the NEXT file mid-publication
    monkeypatch.setattr(Publisher, "_write", staticmethod(racing))
    with pytest.raises(PublishError, match="changed during publication"): pe.pub.apply(b)
    monkeypatch.undo()
    assert repo_state(pe.repo) == {"a.py": "one\n", "b.py": "someone else edited b\n", "d/c.py": "see\n"}       # a.py rolled back, b.py untouched


def test_partial_failure_rolls_back_including_created_dirs(pe, monkeypatch):
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "new" / "x").mkdir(parents=True); (pe.ws / "new" / "x" / "f.py").write_text("n\n"); b = pe.bundle(deletions=["b.py"])
    orig = Publisher._unlink
    def boom(root_fd, rel):
        if rel == "b.py": raise OSError("disk error")
        return orig(root_fd, rel)
    monkeypatch.setattr(Publisher, "_unlink", staticmethod(boom))
    with pytest.raises(OSError): pe.pub.apply(b)
    monkeypatch.undo()
    assert repo_state(pe.repo) == {"a.py": "one\n", "b.py": "bee\n", "d/c.py": "see\n"} and not (pe.repo / "new").exists()
    assert pe.pub.db.execute("SELECT status FROM bundles").fetchone()[0] == "failed"


def test_concurrent_publications_serialised(pe):
    import fcntl
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle()
    fd = os.open(pe.pub.state / f"lock-{pe.src['id']}", os.O_WRONLY | os.O_CREAT, 0o600); fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with pytest.raises(PublishError, match="in progress"): pe.pub.apply(b)
    finally: os.close(fd)


def test_audit_chain_detects_tampering(pe):
    (pe.ws / "a.py").write_text("two\n"); pe.pub.apply(pe.bundle()); assert pe.pub.verify_audit_chain()
    p = pe.pub.state / "audit.log"; lines = p.read_text().splitlines(); i = max(n for n, l in enumerate(lines) if json.loads(l)["event"] == "applied")
    r = json.loads(lines[i]); r["detail"]["approver"] = "mallory"; lines[i] = json.dumps(r, sort_keys=True)
    p.write_text("\n".join(lines) + "\n"); assert not pe.pub.verify_audit_chain()


def test_audit_records_approval_identity_and_rejections(pe):
    (pe.ws / "a.py").write_text("two\n"); b = pe.bundle(); pe.pub.apply(b)
    with pytest.raises(PublishError): pe.pub.apply(b)
    ev = [json.loads(l) for l in (pe.pub.state / "audit.log").read_text().splitlines()]
    ap = next(e for e in ev if e["event"] == "applied"); assert ap["detail"]["approver"] == "human" and ap["detail"]["key_id"] == key_id(HUMAN.public_key()) and ap["detail"]["digest"] == b["digest"]
    assert any(e["event"] == "reject" and e["detail"]["reason"] == "replay" for e in ev)


def test_approvers_file_must_be_root_owned_and_unwritable(tmp_path):
    import base64
    from cryptography.hazmat.primitives import serialization as ser
    d = tmp_path / "etc"; d.mkdir(); f = d / "approvers.json"
    raw = HUMAN.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    f.write_text(json.dumps([{"key_id": key_id(HUMAN.public_key()), "name": "h", "public_key": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}]))
    os.chmod(f, 0o644); os.chmod(d, 0o755)
    assert key_id(HUMAN.public_key()) in load_approvers(str(f), trusted_uids=(os.getuid(),))
    with pytest.raises(PermissionError): load_approvers(str(f), trusted_uids=(os.getuid() + 1,))            # owned by someone we do not trust (e.g. API-owned)
    os.chmod(f, 0o664)
    with pytest.raises(PermissionError): load_approvers(str(f), trusted_uids=(os.getuid(),))
    os.chmod(f, 0o644); os.chmod(d, 0o775)
    with pytest.raises(PermissionError): load_approvers(str(f), trusted_uids=(os.getuid(),))
    os.chmod(d, 0o755); f2 = d / "link.json"; f2.symlink_to(f)
    with pytest.raises(PermissionError): load_approvers(str(f2), trusted_uids=(os.getuid(),))
    f.write_text(json.dumps([{"key_id": "0" * 16, "name": "h", "public_key": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}]))
    with pytest.raises(ValueError): load_approvers(str(f), trusted_uids=(os.getuid(),))


def test_approver_tool_end_to_end(pe, tmp_path, monkeypatch, capsys):
    from publisher import approver as A
    (pe.ws / "a.py").write_text("two\n"); prop = pe.proposal(); pf = tmp_path / "p.json"; pf.write_text(json.dumps(prop))
    monkeypatch.setenv("INTERLLM_APPROVER_HOME", str(tmp_path / "ahome")); A.keygen(str(tmp_path / "k.pem"), "me", True); rec = json.loads(capsys.readouterr().out)
    assert oct(os.stat(tmp_path / "k.pem").st_mode & 0o777) == "0o600"
    with pytest.raises(SystemExit): A.keygen(str(tmp_path / "k.pem"), "me", True)                            # never overwrite a key
    A.register_original(str(pf), str(pe.repo)); capsys.readouterr()
    pe.pub.approvers = {rec["key_id"]: ("me", A.load_key(str(tmp_path / "k.pem")).public_key())}
    with pytest.raises(SystemExit): A.main(["sign", str(pf), "--key", str(tmp_path / "k.pem"), "--out", str(tmp_path / "o.json"), "--confirm-digest", "0" * 64, "--original", str(pe.repo)])
    A.main(["sign", str(pf), "--key", str(tmp_path / "k.pem"), "--out", str(tmp_path / "o.json"), "--confirm-digest", prop["digest"], "--original", str(pe.repo)])
    out = capsys.readouterr().out; assert "-one" in out and "+two" in out                                    # the human sees the real diff, recomputed locally
    pe.clock["t"] = time.time(); pe.pub.now = time.time
    assert pe.pub.apply(assemble(prop, json.loads((tmp_path / "o.json").read_text())))["applied"] == ["a.py"]
    os.chmod(tmp_path / "k.pem", 0o644)
    with pytest.raises(SystemExit): A.load_key(str(tmp_path / "k.pem"))
    bad = dict(prop); bad["changes"] = [dict(prop["changes"][0], content="evil\n")]; (tmp_path / "bad.json").write_text(json.dumps(bad))
    with pytest.raises(SystemExit): A.main(["review", str(tmp_path / "bad.json")])                           # inconsistent proposals cannot even be displayed as valid


def test_state_dir_must_be_private(tmp_path):
    d = tmp_path / "s"; d.mkdir(); os.chmod(d, 0o755)
    with pytest.raises(PermissionError): Publisher(d, KEY)


def test_client_end_to_end_over_socket_and_failure_modes(pe):
    sd = pe.tmp / "sock"; sd.mkdir(mode=0o700); key = pe.tmp / "k"; key.write_bytes(KEY); key.chmod(0o440)
    import threading
    srv = PublisherServer(pe.pub, KEY, str(sd / "p.sock"), os.getuid()); ls = srv.bind(); threading.Thread(target=srv.serve, args=(ls,), daemon=True).start()
    st = Settings(data_dir=pe.tmp / "d", publisher_socket=str(sd / "p.sock"), publisher_uid=os.getuid(), publisher_key_file=str(key))
    cl = PublisherClient(st); (pe.ws / "a.py").write_text("two\n"); snapshots.build_changeset(pe.snap, pe.ws, pe.info["manifest"], [], Limits())
    pe.clock["t"] = time.time(); pe.pub.now = time.time
    prop = pe.proposal(); ap = sign_proposal(HUMAN, prop)
    with pytest.raises(PublisherRefused, match="not trusted"): cl.publish(prop, sign_proposal(ATTACKER, prop))
    assert cl.publish(prop, ap) == ["a.py"] and (pe.repo / "a.py").read_text() == "two\n"
    with pytest.raises(PublisherRefused): cl.publish(prop, ap)                                  # replay
    with pytest.raises(PublisherUnavailable): PublisherClient(Settings(data_dir=pe.tmp / "d")).publish(prop, ap)          # unconfigured => fail closed, no local write
    wrong = Settings(data_dir=pe.tmp / "d", publisher_socket=str(sd / "p.sock"), publisher_uid=os.getuid() + 1, publisher_key_file=str(key))
    with pytest.raises(PublisherUnavailable): PublisherClient(wrong).publish(prop, ap)
    srv.stop.set()


def test_server_rejects_other_uids_and_bad_requests(pe):
    import socket, threading
    from runner import protocol as P
    srv = PublisherServer(pe.pub, KEY, str(pe.tmp / "unused"), os.getuid() + 1)
    a, b = socket.socketpair(); th = threading.Thread(target=srv.handle, args=(b,)); th.start(); th.join(2)
    with pytest.raises(P.ProtocolError): P.recv(a)                                            # dropped before any protocol
    srv = PublisherServer(pe.pub, KEY, str(pe.tmp / "unused"), os.getuid())
    a, b = socket.socketpair(); th = threading.Thread(target=srv.handle, args=(b,)); th.start(); P.client_handshake(a, KEY); P.send(a, {"t": "shell", "cmd": "id"})
    assert P.recv(a)["ok"] is False; th.join(2)


def test_api_modules_contain_no_repository_write_path():
    """Static guard: the API package must not import the publisher's write functions or open arbitrary paths for writing in project dirs."""
    root = Path(__file__).resolve().parents[1] / "app"
    for f in root.glob("*.py"):
        src = f.read_text()
        assert "publisher.core" not in src and "Publisher(" not in src.replace("PublisherClient(", ""), f.name
        assert "def publish(" not in src.replace("def publish(self", ""), f.name


def test_import_is_refreshed_after_publication_so_the_next_task_works(pe):
    import json as _j
    (pe.ws / "a.py").write_text("two\n"); pe.pub.apply(pe.bundle())
    assert (pe.imp / "a.py").read_text() == "two\n"                                   # the import now equals the published original
    meta = _j.loads((pe.imp / ".interllm-import").read_text()); assert meta["source_id"] == pe.src["id"]
    snap2 = pe.tmp / "snap2"; info2 = snapshots.create_snapshot(pe.imp, snap2, Limits()); ws2 = pe.tmp / "ws2"; snapshots.create_workspace(snap2, ws2)
    (ws2 / "a.py").write_text("three\n"); cs = snapshots.build_changeset(snap2, ws2, info2["manifest"], [], Limits())
    p = make_proposal(source_id=pe.src["id"], task_id="aaaaaaaaaaaaaaaa", snapshot_fingerprint=info2["fingerprint"], changeset=cs, approved_digest=cs["digest"])
    assert pe.pub.apply(assemble(p, sign_proposal(HUMAN, p, now=pe.clock["t"])))["applied"] == ["a.py"] and (pe.repo / "a.py").read_text() == "three\n"


def test_failed_refresh_never_undoes_a_publication(pe, monkeypatch):
    (pe.ws / "a.py").write_text("two\n")
    monkeypatch.setattr(pe.pub, "import_source", lambda *a, **k: (_ for _ in ()).throw(PublishError("boom")))
    assert pe.pub.apply(pe.bundle())["applied"] == ["a.py"] and (pe.repo / "a.py").read_text() == "two\n"
    assert any(json.loads(l)["event"] == "import_refresh_failed" for l in (pe.pub.state / "audit.log").read_text().splitlines())


# ================================================================== revision 5: durable per-operation recovery
class Crash(BaseException): ...


def crash_at(pe, n):
    """Kill the 'process' at the n-th journal write (1 = initial). Nothing after it runs - exactly like power loss; cleanup code is bypassed."""
    calls = {"n": 0}; orig = pe.pub._jwrite
    def jw(jd, j):
        calls["n"] += 1
        if calls["n"] == n: raise Crash()
        return orig(jd, j)
    pe.pub._jwrite = jw
    def no_restore(*a, **k): raise Crash()                                       # the crash also prevents the in-process rollback from running
    pe.pub._restore = no_restore


def reopen(pe): return Publisher(pe.pub.state, APPROVERS, now=lambda: pe.clock["t"])           # a fresh process on the same state directory


def setup_two_ops(pe):
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "z.py").write_text("zed\n"); return pe.bundle()


def test_crash_before_the_first_edit_changes_nothing(pe):
    b = setup_two_ops(pe); before = repo_state(pe.repo); crash_at(pe, 2)             # dies before op 0's intent is durable
    with pytest.raises(Crash): pe.pub.apply(b)
    assert repo_state(pe.repo) == before
    p2 = reopen(pe); assert p2.recover() == [b["bundle_id"]] and repo_state(pe.repo) == before and list((p2.state / "journal").iterdir()) == []


def test_crash_after_intent_and_edit_but_before_done_is_undone(pe):
    b = setup_two_ops(pe); before = repo_state(pe.repo); crash_at(pe, 3)             # a.py written, 'done' never recorded
    with pytest.raises(Crash): pe.pub.apply(b)
    assert (pe.repo / "a.py").read_text() == "two\n"
    p2 = reopen(pe); assert p2.recover() == [b["bundle_id"]] and repo_state(pe.repo) == before


def test_crash_after_the_first_edit_only_reverses_what_ran(pe):
    b = setup_two_ops(pe); before = repo_state(pe.repo); crash_at(pe, 4)             # op 0 done; op 1 never started
    with pytest.raises(Crash): pe.pub.apply(b)
    assert (pe.repo / "a.py").read_text() == "two\n" and not (pe.repo / "z.py").exists()
    p2 = reopen(pe); assert p2.recover() == [b["bundle_id"]] and repo_state(pe.repo) == before


def test_recovery_never_touches_a_path_the_publication_never_reached(pe):
    b = setup_two_ops(pe); crash_at(pe, 4)
    with pytest.raises(Crash): pe.pub.apply(b)
    (pe.repo / "z.py").write_text("my own z\n")                                      # the owner created z.py meanwhile (op 1 never ran)
    p2 = reopen(pe); assert p2.recover() == [b["bundle_id"]]
    assert (pe.repo / "z.py").read_text() == "my own z\n" and (pe.repo / "a.py").read_text() == "one\n"      # old code would have unlinked z.py


def test_human_edit_of_an_applied_path_is_a_conflict_that_preserves_everything(pe):
    b = setup_two_ops(pe); crash_at(pe, 4)
    with pytest.raises(Crash): pe.pub.apply(b)
    (pe.repo / "a.py").write_text("human edit after publication\n")
    p2 = reopen(pe); assert p2.recover() == [] and p2.conflicts[b["bundle_id"]] == ["a.py"]
    assert (pe.repo / "a.py").read_text() == "human edit after publication\n"                 # never overwritten
    jd = p2.state / "journal" / b["bundle_id"]; j = json.loads((jd / "journal.json").read_text())
    assert j["state"] == "conflict" and (jd / "0.bak").read_text() == "one\n"                    # journal and backup retained; NOT marked complete/rolled back
    assert p2.db.execute("SELECT status FROM bundles WHERE bundle_id=?", (b["bundle_id"],)).fetchone()[0] == "recovery_conflict"
    assert [json.loads(l)["event"] for l in (p2.state / "audit.log").read_text().splitlines()][-1] == "recovery_conflict" and p2.verify_audit_chain()
    (pe.ws / "a.py").write_text("three\n")                                                       # new publications to this repository are refused while unresolved
    with pytest.raises(PublishError, match="unresolved"): p2.apply(pe.bundle())
    (pe.repo / "a.py").write_text("one\n")                                                       # owner resolves it (back to the pre-image)
    p3 = reopen(pe); assert p3.recover() == [b["bundle_id"]] and list((p3.state / "journal").iterdir()) == []


def test_live_rollback_stops_on_conflict_and_never_reports_success(pe):
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "b.py").write_text("bee2\n"); b = pe.bundle()
    orig = Publisher._write; n = {"c": 0}
    def w(root_fd, rel, data, mode, created):
        n["c"] += 1
        if n["c"] == 2: (pe.repo / "a.py").write_text("owner typed this\n"); raise OSError("disk full")      # op 1 fails while the owner edits an already-published path
        return orig(root_fd, rel, data, mode, created)
    Publisher._write = staticmethod(w)
    try:
        with pytest.raises(PublishError, match="rollback stopped"): pe.pub.apply(b)
    finally: Publisher._write = staticmethod(orig)
    assert (pe.repo / "a.py").read_text() == "owner typed this\n" and (pe.repo / "b.py").read_text() == "bee\n"
    assert json.loads((pe.pub.state / "journal" / b["bundle_id"] / "journal.json").read_text())["state"] == "conflict"
    assert "rolled_back" not in [json.loads(l)["event"] for l in (pe.pub.state / "audit.log").read_text().splitlines()]


def test_live_rollback_restores_cleanly_when_nothing_else_changed(pe):
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "b.py").write_text("bee2\n"); b = pe.bundle(); before = repo_state(pe.repo)
    orig = Publisher._write; n = {"c": 0}
    def w(root_fd, rel, data, mode, created):
        n["c"] += 1
        if n["c"] == 2: raise OSError("disk full")
        return orig(root_fd, rel, data, mode, created)
    Publisher._write = staticmethod(w)
    try:
        with pytest.raises(OSError): pe.pub.apply(b)
    finally: Publisher._write = staticmethod(orig)
    assert repo_state(pe.repo) == before and list((pe.pub.state / "journal").iterdir()) == []


def test_recovery_refuses_when_the_repository_identity_changed(pe):
    b = setup_two_ops(pe); crash_at(pe, 4)
    with pytest.raises(Crash): pe.pub.apply(b)
    moved = pe.tmp / "repo-moved"; pe.repo.rename(moved); pe.repo.mkdir(); (pe.repo / "a.py").write_text("an unrelated repository\n")
    p2 = reopen(pe); assert p2.recover() == [] and p2.conflicts[b["bundle_id"]] == ["<repository>"]
    assert (pe.repo / "a.py").read_text() == "an unrelated repository\n" and (p2.state / "journal" / b["bundle_id"]).is_dir()


def test_recovery_defers_while_a_publication_holds_the_lock(pe):
    import fcntl
    b = setup_two_ops(pe); crash_at(pe, 4)
    with pytest.raises(Crash): pe.pub.apply(b)
    p2 = reopen(pe); fd = os.open(p2.state / f"lock-{pe.src['id']}", os.O_WRONLY | os.O_CREAT, 0o600); fcntl.flock(fd, fcntl.LOCK_EX)
    try: assert p2.recover() == [] and (pe.repo / "a.py").read_text() == "two\n"
    finally: os.close(fd)
    assert p2.recover() == [b["bundle_id"]]


def test_legacy_or_unknown_journal_is_never_guessed(pe):
    (pe.pub.state / "journal" / "feedfeedfeed").mkdir(mode=0o700); jd = pe.pub.state / "journal" / "feedfeedfeed"
    (jd / "journal.json").write_text(json.dumps({"bundle": "feedfeedfeed", "source": pe.src["id"], "state": "applying", "ops": [{"i": 0, "path": "a.py", "op": "modify", "had": True, "old_mode": 420}]}))
    p2 = reopen(pe); assert p2.recover() == [] and p2.conflicts["feedfeedfeed"] == ["a.py"] and (pe.repo / "a.py").read_text() == "one\n" and jd.is_dir()


def test_owner_keeps_working_with_published_files_and_dirs(pe):
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "n" / "deep").mkdir(parents=True); (pe.ws / "n" / "deep" / "x.py").write_text("n\n")
    pe.pub.apply(pe.bundle())
    assert (pe.repo / "a.py").read_text() == "two\n"
    (pe.repo / "a.py").write_text("owner edits\n"); (pe.repo / "n" / "deep" / "x.py").unlink()                           # and the owner can change/remove them
    again = pe.pub.import_source(pe.src["id"], pe.imp); assert again["files"] >= 3                                         # re-import still works


mode_of = lambda p: stat.S_IMODE(os.stat(p).st_mode)


def test_published_permissions_are_preserved_never_widened(pe):
    os.chmod(pe.repo / "a.py", 0o600); os.chmod(pe.repo / "b.py", 0o660)                 # (the fixture snapshot was taken before; only non-exec bits differ, which the fingerprint ignores)
    (pe.ws / "a.py").write_text("two\n"); (pe.ws / "b.py").write_text("bee2\n")
    pe.pub.apply(pe.bundle())
    assert mode_of(pe.repo / "a.py") == 0o600                         # private stays private (no group-write, no world-read)
    assert mode_of(pe.repo / "b.py") == 0o660                         # exactly the bits the file had (not rounded up to 0664 or 0644)
    assert (pe.repo / "a.py").read_text() == "two\n"


def test_new_file_gets_exactly_the_approved_mode_and_new_directories_never_exceed_their_parent(pe):
    os.chmod(pe.repo, 0o750)
    (pe.ws / "new.py").write_text("n\n"); os.chmod(pe.ws / "new.py", 0o640); (pe.ws / "sub" / "deeper").mkdir(parents=True); (pe.ws / "sub" / "deeper" / "t.py").write_text("t\n"); os.chmod(pe.ws / "sub" / "deeper" / "t.py", 0o600)
    pe.pub.apply(pe.bundle())
    assert mode_of(pe.repo / "new.py") == 0o640 and mode_of(pe.repo / "sub" / "deeper" / "t.py") == 0o600
    assert mode_of(pe.repo / "sub") & ~mode_of(pe.repo) == 0 and mode_of(pe.repo / "sub" / "deeper") & ~mode_of(pe.repo) == 0       # not a bit wider than the parent
    assert not mode_of(pe.repo / "new.py") & 0o022 and not mode_of(pe.repo / "sub") & 0o002


def test_publication_that_would_lock_the_repository_owner_out_is_refused_and_rolled_back(pe, monkeypatch):
    os.chmod(pe.repo / "a.py", 0o600)
    before = repo_state(pe.repo)
    # the repository belongs to someone else than the (simulated) publisher identity, who shares no group with the file
    monkeypatch.setattr(Publisher, "_owner_ids", staticmethod(lambda fd: (os.getuid() + 4242, {os.getgid() + 4242})))
    (pe.ws / "a.py").write_text("two\n")
    with pytest.raises(PublishError, match="not be readable by the repository owner"): pe.pub.apply(pe.bundle())
    assert repo_state(pe.repo) == before and mode_of(pe.repo / "a.py") == 0o600       # fully rolled back, nothing widened to compensate


def test_new_directory_unusable_by_the_owner_is_refused(pe, monkeypatch):
    monkeypatch.setattr(Publisher, "_owner_ids", staticmethod(lambda fd: (os.getuid() + 4242, {os.getgid() + 4242})))
    before = repo_state(pe.repo)
    (pe.ws / "newdir").mkdir(); (pe.ws / "newdir" / "f.py").write_text("x\n"); os.chmod(pe.ws / "newdir" / "f.py", 0o644)
    with pytest.raises(PublishError, match="directory newdir would not be usable"): pe.pub.apply(pe.bundle())
    assert repo_state(pe.repo) == before and not (pe.repo / "newdir").exists()


def test_world_readable_file_stays_usable_for_a_separate_owner_without_any_widening(pe, monkeypatch):
    os.chmod(pe.repo / "a.py", 0o644)
    monkeypatch.setattr(Publisher, "_owner_ids", staticmethod(lambda fd: (os.getuid() + 4242, {os.getgid() + 4242})))
    (pe.ws / "a.py").write_text("two\n"); pe.pub.apply(pe.bundle())
    assert mode_of(pe.repo / "a.py") == 0o644


def test_owner_access_rule_is_a_pure_discretionary_check():
    St = lambda m, u, g: type("S", (), {"st_mode": m, "st_uid": u, "st_gid": g})()
    can = Publisher._owner_can
    assert can(St(0o600, 5, 9), 5, {9}, 6) and not can(St(0o600, 7, 9), 5, {9}, 4)           # someone else's private file: group/other bits only
    assert can(St(0o640, 7, 9), 5, {9}, 4) and not can(St(0o640, 7, 9), 5, {1}, 4)            # shared group needed
    assert can(St(0o644, 7, 8), 5, {1}, 4) and not can(St(0o644, 7, 8), 5, {1}, 2)            # other-read only
    assert can(St(0o2770, 7, 9), 5, {9}, 7) and not can(St(0o2750, 7, 9), 5, {9}, 7)


@pytest.mark.parametrize("bad", [0o4755, 0o2755, 0o1777, -1, 0o10000])
def test_setuid_setgid_sticky_and_invalid_modes_are_never_published(pe, bad):
    (pe.ws / "new.py").write_text("n\n"); raw = pe.bundle()
    raw = json.loads(json.dumps(raw)); raw["changes"][0]["mode"] = bad                      # tampered after signing
    with pytest.raises(PublishError): pe.pub.apply(raw)
    assert not (pe.repo / "new.py").exists()


def test_sanitized_import_is_group_readable_and_not_world_readable(pe):
    (pe.repo / "secret_mode.py").write_text("x\n"); os.chmod(pe.repo / "secret_mode.py", 0o600); (pe.repo / "run.sh").write_text("#!/bin/sh\n"); os.chmod(pe.repo / "run.sh", 0o700)
    pe.pub.import_source(pe.src["id"], pe.imp); mode = lambda p: os.stat(p).st_mode & 0o777
    for p in pe.imp.rglob("*"):
        if p.is_dir(): assert mode(p) == 0o750, p
        elif p.name == "run.sh": assert mode(p) == 0o750
        else: assert mode(p) == 0o640, (p, oct(mode(p)))                               # the API's group can read every file; others cannot
    assert mode(pe.imp / ".interllm-import") == 0o640


# ------------------------------------------------------------------ revision 6: import marker/group inheritance
def _setgid_imports(tmp_path, group_pick=True):
    parent = tmp_path / "imports"; parent.mkdir(); gids = [g for g in os.getgroups() if g != os.getgid()]
    if gids: os.chown(parent, -1, gids[0])                                                       # a group different from the process's primary group, as on the real host
    os.chmod(parent, 0o2750); return parent, (gids[0] if gids else os.getgid())


def test_import_keeps_setgid_on_every_directory_and_marker_inherits_the_api_group(pe, tmp_path):
    parent, gid = _setgid_imports(tmp_path); (pe.repo / "d" / "deep").mkdir(); (pe.repo / "d" / "deep" / "z.py").write_text("z\n")
    dest = parent / "proj"; pe.pub.import_source(pe.src["id"], dest)
    for p in [dest, *[x for x in dest.rglob("*") if x.is_dir()]]:
        assert os.stat(p).st_mode & stat.S_ISGID, p                                              # normalisation must not clear setgid
        assert os.stat(p).st_gid == gid, p
    marker = dest / ".interllm-import"; assert os.stat(marker).st_gid == gid and mode_of(marker) == 0o640
    for f in dest.rglob("*"):
        if f.is_file(): assert os.stat(f).st_gid == gid, f


def test_marker_group_mismatch_is_refused(pe, tmp_path, monkeypatch):
    parent, gid = _setgid_imports(tmp_path)
    real = os.stat
    def fake(p, *a, **k):
        r = real(p, *a, **k)
        if str(p).endswith(".interllm-import"):
            class R:                                                                                   # the marker ended up in the publisher's own group
                st_gid = gid + 4242
            return R()
        return r
    monkeypatch.setattr("publisher.core.os.stat", fake)
    with pytest.raises(PublishError, match="inherit the import directory's group"): pe.pub.import_source(pe.src["id"], parent / "p2")


def test_reimport_over_an_existing_import_still_inherits(pe, tmp_path):
    parent, gid = _setgid_imports(tmp_path); dest = parent / "proj"
    pe.pub.import_source(pe.src["id"], dest); pe.pub.import_source(pe.src["id"], dest)
    assert os.stat(dest / ".interllm-import").st_gid == gid and os.stat(dest).st_mode & stat.S_ISGID
