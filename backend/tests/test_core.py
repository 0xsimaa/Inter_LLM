import os, pytest
from app import safefs, snapshots, statemachine as sm
from app.config import Limits
from app.model import validate_endpoint


def test_path_validation():
    for bad in ["../x", "/etc/passwd", "a/../../b", "a\\b", "", ".git/config", ".env", "a/.env.local", "k/id_rsa", "x\x00y", "C:/x"]:
        with pytest.raises(safefs.PathError): safefs.clean_rel(bad)
    assert safefs.clean_rel("./src//a.py") == "src/a.py"


def test_symlink_and_hardlink_refused(tmp_path):
    ws = tmp_path / "ws"; ws.mkdir(); out = tmp_path / "outside.txt"; out.write_text("secret")
    (ws / "link").symlink_to(out)
    with pytest.raises(safefs.PathError): safefs.resolve_in(ws, "link", must_exist=True)
    (ws / "d").symlink_to(tmp_path)
    with pytest.raises(safefs.PathError): safefs.resolve_in(ws, "d/outside.txt")
    os.link(out, ws / "hard")
    with pytest.raises(safefs.PathError): safefs.read_text(ws / "hard", 100)
    with pytest.raises(safefs.PathError): safefs.write_text(ws, "hard", "pwn", 100)
    assert out.read_text() == "secret"   # hard-linked file was NOT truncated


def test_snapshot_excludes_secrets_symlinks(tmp_path):
    src = tmp_path / "src"; src.mkdir(); (src / "a.py").write_text("x"); (src / ".env").write_text("S")
    (src / "ln").symlink_to("/etc/passwd"); (src / "node_modules").mkdir(); (src / "node_modules/m.js").write_text("1")
    info = snapshots.create_snapshot(src, tmp_path / "snap", Limits())
    assert set(info["manifest"]) == {"a.py"}
    assert {s["path"] for s in info["skipped"]} >= {".env", "ln"}


def _setup(tmp_path):
    repo = tmp_path / "repo"; repo.mkdir(); (repo / "a.py").write_text("one\n"); (repo / "b.py").write_text("bee\n")
    snap = tmp_path / "snap"; info = snapshots.create_snapshot(repo, snap, Limits())
    ws = tmp_path / "ws"; snapshots.create_workspace(snap, ws)
    return repo, snap, ws, info


def test_changeset_building(tmp_path):
    repo, snap, ws, info = _setup(tmp_path)
    (ws / "a.py").write_text("two\n"); (ws / "new.py").write_text("n\n"); (ws / "bin").write_bytes(b"\x00\x01")
    (ws / "sneaky").symlink_to("/etc/passwd")
    cs = snapshots.build_changeset(snap, ws, info["manifest"], ["b.py"], Limits())
    ops = {c["path"]: c["op"] for c in cs["changes"]}
    assert ops == {"a.py": "modify", "new.py": "add", "b.py": "delete"}
    assert {r["path"] for r in cs["rejected"]} >= {"bin", "sneaky"}
    assert "+two" in cs["patch"]
    assert not hasattr(snapshots, "publish")                     # the API-side module has no write capability at all


def test_state_machine():
    sm.check("QUEUED", "PLANNING")
    for cur, new in [("QUEUED", "COMPLETED"), ("COMPLETED", "RUNNING"), ("AWAITING_APPROVAL", "APPLYING"), ("REJECTED", "APPROVED"), ("RUNNING", "APPROVED")]:
        with pytest.raises(sm.InvalidTransition): sm.check(cur, new)


def test_model_endpoint_must_be_loopback():
    validate_endpoint("http://127.0.0.1:8089"); validate_endpoint("http://localhost:1")
    for bad in ["http://192.168.1.5:8080", "https://api.example.com", "http://0.0.0.0:80", "ftp://127.0.0.1"]:
        with pytest.raises(ValueError): validate_endpoint(bad)


def test_numbered_listing_rejected(tmp_path):
    from app.tools import _looks_numbered
    assert _looks_numbered("1: a\n2: b\n3: c") and not _looks_numbered("x = 1\ny = 2\nprint(x: int)")


def test_test_isolation_guard_prevents_not_just_reports():
    import subprocess, socket
    IsolationViolation = RuntimeError          # the guard's own exception subclasses RuntimeError (module identity differs under pytest's conftest loading)
    with pytest.raises(IsolationViolation): subprocess.Popen(["docker", "ps"])
    with pytest.raises(IsolationViolation): subprocess.run(["/usr/bin/sudo", "id"])
    s = socket.socket();
    with pytest.raises(IsolationViolation): s.connect(("93.184.216.34", 80))
    u = socket.socket(socket.AF_UNIX)
    with pytest.raises(IsolationViolation): u.connect("/run/docker.sock")


def test_model_endpoint_exception_is_exact_private_internal_name_only(monkeypatch):
    import socket
    from app.model import validate_endpoint as v
    def fake(addr): return lambda host, port, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port))]
    monkeypatch.setattr(socket, "getaddrinfo", fake("172.30.0.2")); v("http://model:8089", ("model",))
    for bad in ("http://other:8089", "http://model.example.com:8089", "https://model:8089"):
        with pytest.raises(ValueError): v(bad, ("model",))
    monkeypatch.setattr(socket, "getaddrinfo", fake("93.184.216.34"))
    with pytest.raises(ValueError, match="non-private"): v("http://model:8089", ("model",))             # a public address is never accepted
    with pytest.raises(ValueError): v("http://model:8089", ())                                           # default: loopback only
