import base64, os, socket, stat, threading
from pathlib import Path
import pytest
from app.config import Settings
from app.runner_client import RunnerClient, collect_files
from runner import protocol as P
from runner.config import RunnerConfig
from runner.server import Server
from tests.test_runner import attest, ex_for, fd_for, mk

TOKEN = b"t" * 40


def pair(): return socket.socketpair()


def serve_once(srv: Server, c):
    t = threading.Thread(target=srv.handle, args=(c,), daemon=True); t.start(); return t


def mkserver(tmp, fake=None, **cfgkw):
    cfg, s = mk(tmp, **cfgkw); attest(cfg); fake = fake or fd_for(cfg); fake.job = (0, b"Ran 1 test\nOK\n")
    return Server(cfg, ex_for(cfg, fake), TOKEN), cfg, fake


def exec_frames(c, nfiles=1, **over):
    req = {"t": "exec", "task_id": "0123456789abcdef", "template": "python_unittest", "target": None, "timeout": 30, "nfiles": nfiles, "total_bytes": 100}
    req.update(over); P.send(c, req)
    for i in range(nfiles): P.send(c, {"t": "file", "path": f"test_{i}.py", "mode": 0o644, "data": base64.b64encode(b"x=1\n").decode()})
    P.send(c, {"t": "run"})


# ------------------------------------------------------------------ framing and handshake
def test_frames_and_limits():
    a, b = pair(); P.send(a, {"t": "x"}); assert P.recv(b) == {"t": "x"}
    a.sendall(b"\x7f\xff\xff\xff");
    with pytest.raises(P.ProtocolError): P.recv(b)
    a, b = pair(); a.sendall(b"\x00\x00\x00\x03abc")
    with pytest.raises(P.ProtocolError): P.recv(b)                       # not json
    a, b = pair(); P.send(a, {"t": "x"}); a.close(); P.recv(b)
    with pytest.raises(P.ProtocolError): P.recv(b)                       # closed


def test_mutual_authentication():
    a, b = pair(); th = threading.Thread(target=lambda: P.server_handshake(b, TOKEN)); th.start(); P.client_handshake(a, TOKEN); th.join()
    a, b = pair(); err = []
    def srv():
        try: P.server_handshake(b, TOKEN)
        except P.ProtocolError as e: err.append(e)
        finally: b.close()                                               # what Server.handle does on any failure
    th = threading.Thread(target=srv); th.start()
    with pytest.raises(P.ProtocolError): P.client_handshake(a, b"x" * 40)   # client with wrong token: server rejects, no ok frame
    th.join(); assert err
    # an impostor server that does not know the token cannot satisfy the client
    a, b = pair()
    def fake_srv():
        P.send(b, {"t": "hello", "proto": 1, "nonce": "00" * 32}); P.recv(b); P.send(b, {"t": "ok", "mac": "0" * 64})
    th = threading.Thread(target=fake_srv); th.start()
    with pytest.raises(P.ProtocolError): P.client_handshake(a, TOKEN)
    th.join()


def test_token_file_rules(tmp_path):
    f = tmp_path / "t"; f.write_bytes(TOKEN); os.chmod(f, 0o440); assert P.load_token(str(f)) == TOKEN
    os.chmod(f, 0o660)
    with pytest.raises(P.ProtocolError): P.load_token(str(f))            # group-writable
    f2 = tmp_path / "short"; f2.write_bytes(b"abc"); os.chmod(f2, 0o440)
    with pytest.raises(P.ProtocolError): P.load_token(str(f2))
    ln = tmp_path / "ln"; ln.symlink_to(f2)
    with pytest.raises(P.ProtocolError): P.load_token(str(ln))


# ------------------------------------------------------------------ server request handling
def test_status_and_exec_over_rpc(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN)
    P.send(a, {"t": "status", "force": True}); r = P.recv(a); assert r["qualified"] and r["templates"]
    a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN); exec_frames(a, 2)
    r = P.recv(a); assert r["status"] == "OK" and "Ran 1 test" in r["output"] and len(fake.popens) == 1


def test_wrong_peer_uid_is_dropped_before_any_protocol(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); srv.cfg = RunnerConfig(**{**cfg.__dict__, "api_uid": os.getuid() + 1})
    a, b = pair(); t = serve_once(srv, b); t.join(2)
    with pytest.raises(P.ProtocolError): P.recv(a)                        # closed without even a hello
    assert not fake.popens


@pytest.mark.parametrize("mut", [
    {"template": "bash"}, {"template": "pytest"}, {"task_id": "../../x"}, {"extra": 1}, {"timeout": 9999}, {"nfiles": 99999},
    {"target": "x" * 400}, {"total_bytes": -1}])
def test_malformed_exec_rejected(tmp_path, mut):
    srv, cfg, fake = mkserver(tmp_path); a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN)
    P.send(a, {"t": "exec", "task_id": "0123456789abcdef", "template": "python_unittest", "target": None, "timeout": 30, "nfiles": 0, "total_bytes": 0, **mut})
    r = P.recv(a); assert r["status"] == "ERROR" and not fake.popens


def test_file_frame_abuse(tmp_path):
    srv, cfg, fake = mkserver(tmp_path)
    for frame in [{"t": "file", "path": "../x", "mode": 0o644, "data": ""}, {"t": "file", "path": "a", "mode": 0o7777, "data": ""},
                  {"t": "file", "path": "a", "mode": 1, "data": "", "extra": 1}, {"t": "nope"}]:
        a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN)
        P.send(a, {"t": "exec", "task_id": "0123456789abcdef", "template": "python_unittest", "target": None, "timeout": 30, "nfiles": 1, "total_bytes": 10})
        P.send(a, frame); P.send(a, {"t": "run"}); r = P.recv(a)
        assert r["status"] == "ERROR" and not fake.popens, frame
    a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN)                            # more data than declared
    P.send(a, {"t": "exec", "task_id": "0123456789abcdef", "template": "python_unittest", "target": None, "timeout": 30, "nfiles": 1, "total_bytes": 1})
    P.send(a, {"t": "file", "path": "a.py", "mode": 0o644, "data": base64.b64encode(b"x" * 5000).decode()}); r = P.recv(a)
    assert r["status"] == "ERROR" and "declared" in r["detail"]
    a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN); P.send(a, {"t": "shell", "cmd": "id"})   # no generic execution request exists
    assert P.recv(a)["status"] == "ERROR" and not fake.popens


# ------------------------------------------------------------------ socket binding permissions
def mkipc(tmp, mode=0o750):
    d = tmp / "ipc"; d.mkdir(); os.chmod(d, mode); return d


def test_bind_requires_private_directory_and_explicit_ids(tmp_path):
    srv, cfg, fake = mkserver(tmp_path)
    d = mkipc(tmp_path, 0o755)                                           # world-traversable directory
    with pytest.raises(PermissionError): srv.bind()
    os.chmod(d, 0o750); s = srv.bind()
    st = os.lstat(cfg.ipc_path); assert stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o660 and st.st_gid == cfg.ipc_gid
    s.close()
    for bad in [{"api_uid": -1}, {"api_uid": 0}, {"ipc_gid": -1}, {"ipc_gid": os.getgid() + 1}]:
        s2 = Server(RunnerConfig(**{**cfg.__dict__, **bad}), srv.ex, TOKEN)
        with pytest.raises(PermissionError): s2.bind()


def test_bind_never_replaces_foreign_files(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); mkipc(tmp_path); Path(cfg.ipc_path).write_text("not a socket")
    with pytest.raises(FileExistsError): srv.bind()
    assert Path(cfg.ipc_path).read_text() == "not a socket"


# ------------------------------------------------------------------ API client against a real unix socket
def live(tmp_path, **settings_kw):
    srv, cfg, fake = mkserver(tmp_path); mkipc(tmp_path); ls = srv.bind()
    threading.Thread(target=srv.serve, args=(ls,), daemon=True).start()
    tok = tmp_path / "tok"; tok.write_bytes(TOKEN); os.chmod(tok, 0o440)
    st = Settings(data_dir=tmp_path / "d", runner_socket=cfg.ipc_path, runner_uid=os.getuid(), runner_token_file=str(tok), **settings_kw)
    return RunnerClient(st), srv, cfg, fake


def test_client_end_to_end(tmp_path):
    cl, srv, cfg, fake = live(tmp_path); ws = tmp_path / "ws"; ws.mkdir(); (ws / "test_a.py").write_text("x=1\n"); (ws / "sub").mkdir(); (ws / "sub" / "m.py").write_text("y\n")
    st = cl.verify(force=True); assert st.ok and st.templates
    r = cl.run("python_unittest", ws); assert r.status == "OK" and "Ran 1 test" in r.output
    srv.stop.set()


def test_client_refuses_untrusted_endpoints(tmp_path):
    cl, srv, cfg, fake = live(tmp_path)
    assert cl.verify(force=True).ok
    bad = RunnerClient(Settings(data_dir=tmp_path / "d", runner_socket=cfg.ipc_path, runner_uid=os.getuid() + 1, runner_token_file=cl.s.runner_token_file))
    assert not bad.verify(force=True).ok                                  # socket owner is not the expected worker identity
    os.chmod(cfg.ipc_path, 0o666)
    assert not RunnerClient(cl.s).verify(force=True).ok                   # world-accessible socket refused
    os.chmod(cfg.ipc_path, 0o660)
    wt = tmp_path / "wrong"; wt.write_bytes(b"w" * 40); os.chmod(wt, 0o440)
    assert not RunnerClient(Settings(data_dir=tmp_path / "d", runner_socket=cfg.ipc_path, runner_uid=os.getuid(), runner_token_file=str(wt))).verify(force=True).ok
    assert not RunnerClient(Settings(data_dir=tmp_path / "d")).verify(force=True).ok       # unconfigured => BLOCKED
    for sockpath in ("/run/docker.sock", "/var/run/docker.sock", str(tmp_path / "my-docker.sock")):
        c = RunnerClient(Settings(data_dir=tmp_path / "d", runner_socket=sockpath, runner_uid=0, runner_token_file=cl.s.runner_token_file))
        r = c.run("python_unittest", tmp_path); assert r.status == "BLOCKED"
    assert cl.run("pytest", tmp_path).status == "BLOCKED" and cl.run("bash", tmp_path).status == "BLOCKED"
    srv.stop.set()


def test_collect_files_excludes_dangerous(tmp_path):
    ws = tmp_path / "w"; ws.mkdir(); (ws / "ok.py").write_text("1"); (ws / ".env").write_text("S"); (ws / "k.pem").write_text("S")
    (ws / "ln").symlink_to("/etc/passwd"); os.link(ws / "ok.py", ws / "hard.py"); (ws / "node_modules").mkdir(); (ws / "node_modules" / "x.js").write_text("1")
    (ws / "big").write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    assert [f["path"] for f in collect_files(ws)] == []                  # ok.py/hard.py share an inode => hard-linked, refused too
    (ws / "hard.py").unlink(); assert [f["path"] for f in collect_files(ws)] == ["ok.py"]


# ------------------------------------------------------------------ eviction / deferral in the tool layer
def test_tool_exec_evicts_model_once_then_runs(tmp_path):
    from app.runner_client import RunResult
    from app.tools import Gateway, ToolContext
    from app.config import Limits
    from app.db import DB
    class R:
        def __init__(s): s.n = 0
        def run(s, *a, **k):
            s.n += 1; return RunResult("DEFERRED", detail="low", shortfall_mib=400) if s.n == 1 else RunResult("OK", 0, "fine")
    class M:
        ev = 0
        def resident(s): return True
        def evict(s): s.ev += 1; return True
    ws = tmp_path / "w"; ws.mkdir(); (ws / "test_a.py").write_text("x")
    db = DB(tmp_path / "s.db"); db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES('u','x','user',0)")
    db.x("INSERT INTO projects(name,root,created_at) VALUES('p','/x',0)"); db.x("INSERT INTO tasks(id,project_id,user_id,prompt,state,created_at,updated_at) VALUES('t',1,1,'p','RUNNING',0,0)")
    m = M(); r = R()
    ctx = ToolContext("t", ws, ws, {}, Limits(), r, model=m, evict_gain_mib=700, sleep=lambda s: None)
    out = Gateway(db, ctx, 10).call("run_tests", {})
    assert out["ok"] and m.ev == 1 and r.n == 2 and ctx.exec_results[-1]["model_evicted"] is True
    # shortfall larger than what eviction can free: never evict, wait, and finally report DEFERRED (no execution)
    class R2:
        n = 0
        def run(s, *a, **k): s.n += 1; return RunResult("DEFERRED", detail="low", shortfall_mib=5000)
    m2, r2 = M(), R2(); ctx = ToolContext("t", ws, ws, {}, Limits(), r2, model=m2, evict_gain_mib=700, sleep=lambda s: None)
    out = Gateway(db, ctx, 10).call("run_tests", {})
    assert not out["ok"] and out["decision"] == "deferred" and m2.ev == 0 and r2.n == 4
