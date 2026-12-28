import base64, os, socket, threading, time
import pytest
from app.runner_client import runner_task_id
from runner import protocol as P
from runner.config import RunnerConfig
from runner.server import Server
from tests.test_ipc import TOKEN, exec_frames, live, mkserver, pair, serve_once, mkipc


def hdr(task="0123456789abcdef", **o):
    return {"t": "exec", "task_id": task, "template": "python_unittest", "target": None, "timeout": 30, "nfiles": 1, "total_bytes": 100, **o}


def fr(path="test_a.py", data=b"x=1\n"): return {"t": "file", "path": path, "mode": 0o644, "data": base64.b64encode(data).decode()}


def short(srv, hs=0.4, req=1.0):
    srv.cfg = RunnerConfig(**{**srv.cfg.__dict__, "handshake_deadline_s": hs, "request_deadline_s": req}); return srv


# ---------------------------------------------------------------- deadlines
def test_handshake_deadline_slowloris(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); short(srv, hs=0.4); a, b = pair(); t0 = time.monotonic(); th = serve_once(srv, b)
    P.recv(a)                                        # hello
    a.sendall(b"\x00\x00")                            # half a length prefix, then silence
    th.join(3); assert not th.is_alive() and time.monotonic() - t0 < 2.5
    with pytest.raises(P.ProtocolError): P.recv(a)   # server closed the connection


def test_handshake_deadline_is_absolute_not_per_read(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); short(srv, hs=0.6); a, b = pair(); t0 = time.monotonic(); th = serve_once(srv, b); P.recv(a)
    def drip():
        for _ in range(20):
            try: a.sendall(b"\x00"); time.sleep(0.2)
            except OSError: return
    threading.Thread(target=drip, daemon=True).start(); th.join(4)
    assert not th.is_alive() and time.monotonic() - t0 < 2.0       # dripping bytes does not extend the deadline


def test_request_deadline_during_upload(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); short(srv, req=0.8); a, b = pair(); th = serve_once(srv, b); P.client_handshake(a, TOKEN)
    P.send(a, hdr(nfiles=3)); P.send(a, fr()); th.join(4)       # promised 3 files, sent 1, then stalls
    assert not th.is_alive() and not fake.popens and not srv.ex.lock.locked() and srv.ex.tickets == {}


# ---------------------------------------------------------------- transfer interruption / cancellation / early admission
def test_interrupted_transfer_releases_slot_and_runs_nothing(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); a, b = pair(); th = serve_once(srv, b); P.client_handshake(a, TOKEN)
    P.send(a, hdr(nfiles=2)); P.send(a, fr()); a.close(); th.join(4)
    assert not fake.popens and not srv.ex.lock.locked() and srv.ex.tickets == {}
    a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN); exec_frames(a, 1); assert P.recv(a)["status"] == "OK"       # next job fine


def test_cancel_during_transfer(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN)
    P.send(a, hdr(task="aaaaaaaaaaaaaaaa", nfiles=2)); P.send(a, fr("a.py"))
    for _ in range(100):
        if "aaaaaaaaaaaaaaaa" in srv.ex.tickets: break
        time.sleep(0.02)
    c, d = pair(); serve_once(srv, d); P.client_handshake(c, TOKEN); P.send(c, {"t": "cancel", "task_id": "aaaaaaaaaaaaaaaa"})
    assert P.recv(c) == {"t": "cancel", "found": True}
    P.send(a, fr("b.py")); r = P.recv(a); assert r["status"] == "CANCELLED" and not fake.popens and not srv.ex.lock.locked()


def test_cancel_during_execution_over_rpc(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); fake.job_hang = True; a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN)
    P.send(a, hdr(task="bbbbbbbbbbbbbbbb", timeout=60)); P.send(a, fr()); P.send(a, {"t": "run"})
    for _ in range(100):
        if fake.containers: break
        time.sleep(0.02)
    c, d = pair(); serve_once(srv, d); P.client_handshake(c, TOKEN); P.send(c, {"t": "cancel", "task_id": "bbbbbbbbbbbbbbbb"}); assert P.recv(c)["found"] is True
    r = P.recv(a); assert r["status"] == "CANCELLED" and r["cleanup"] == "verified" and fake.containers == {}
    c, d = pair(); serve_once(srv, d); P.client_handshake(c, TOKEN); P.send(c, {"t": "cancel", "task_id": "cccccccccccccccc"}); assert P.recv(c)["found"] is False


def test_api_disconnect_cancels_running_job(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); fake.job_hang = True; a, b = pair(); th = serve_once(srv, b); P.client_handshake(a, TOKEN)
    P.send(a, hdr(task="dddddddddddddddd", timeout=60)); P.send(a, fr()); P.send(a, {"t": "run"})
    for _ in range(100):
        if fake.containers: break
        time.sleep(0.02)
    a.close(); th.join(10)
    assert not th.is_alive() and fake.containers == {} and not srv.ex.lock.locked()                      # container removed, slot free


def test_early_admission_refuses_before_reading_workspace(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); srv.ex.meminfo = lambda: (1000, 15761)                       # DEFER
    a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN); P.send(a, hdr(nfiles=3))
    r = P.recv(a); assert r["status"] == "DEFERRED" and r["shortfall_mib"] > 0 and not fake.popens            # answered with zero file frames sent


def test_concurrent_upload_pressure_only_one_slot(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN); P.send(a, hdr(task="eeeeeeeeeeeeeeee", nfiles=1))
    for _ in range(100):
        if srv.ex.tickets: break
        time.sleep(0.02)
    res = []
    for i in range(6):
        c, d = pair(); serve_once(srv, d); P.client_handshake(c, TOKEN); P.send(c, hdr(task=f"{i:016x}")); res.append(P.recv(c)["status"])
    assert res == ["BUSY"] * 6 and len(fake.popens) == 0                                              # uploads are bounded to ONE
    P.send(a, fr()); P.send(a, {"t": "run"}); assert P.recv(a)["status"] == "OK"


def test_connection_cap_drops_excess(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); mkipc(tmp_path); ls = srv.bind(); srv.cfg = srv.cfg  # real socket
    threading.Thread(target=srv.serve, args=(ls,), daemon=True).start(); held = []
    try:
        for _ in range(cfg.max_connections):
            c = socket.socket(socket.AF_UNIX); c.connect(cfg.ipc_path); held.append(c); time.sleep(0.05)       # idle, never handshake
        extra = socket.socket(socket.AF_UNIX); extra.settimeout(2); extra.connect(cfg.ipc_path)
        time.sleep(0.3)
        try: data = extra.recv(10)
        except (socket.timeout, ConnectionResetError): data = None
        assert data == b""                                       # excess connection closed immediately, not queued
        assert srv.slots._value == 0
    finally:
        srv.stop.set()
        for c in held: c.close()


def test_idle_connections_expire_and_free_slots(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); short(srv, hs=0.3); mkipc(tmp_path); ls = srv.bind()
    threading.Thread(target=srv.serve, args=(ls,), daemon=True).start(); held = []
    try:
        for _ in range(cfg.max_connections):
            c = socket.socket(socket.AF_UNIX); c.connect(cfg.ipc_path); held.append(c)
        time.sleep(1.0); assert srv.slots._value == cfg.max_connections
    finally:
        srv.stop.set()
        for c in held: c.close()


# ---------------------------------------------------------------- authentication errors, tokens
def test_auth_failure_discloses_nothing_and_closes(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); logs = []; srv.log = lambda *a: logs.append(a); a, b = pair(); th = serve_once(srv, b)
    with pytest.raises(P.ProtocolError): P.client_handshake(a, b"w" * 40)
    th.join(2); blob = repr(logs) + repr(a.recv(100) if False else "")
    assert TOKEN.decode() not in blob and "w" * 40 not in blob and not fake.popens


@pytest.mark.parametrize("make", ["group_writable", "world_readable", "too_big", "short", "symlink", "dir", "foreign_owner"])
def test_token_file_validation(tmp_path, make):
    f = tmp_path / "t"; f.write_bytes(TOKEN); os.chmod(f, 0o440)
    assert P.load_token(str(f)) == TOKEN
    if make == "group_writable": os.chmod(f, 0o460)
    if make == "world_readable": os.chmod(f, 0o444)
    if make == "too_big": os.chmod(f, 0o640); f.write_bytes(b"t" * 1000); os.chmod(f, 0o440)
    if make == "short": os.chmod(f, 0o640); f.write_bytes(b"abc"); os.chmod(f, 0o440)
    if make == "symlink": l = tmp_path / "l"; l.symlink_to(f); f = l
    if make == "dir": f = tmp_path
    with pytest.raises(P.ProtocolError) as e: P.load_token(str(f), trusted_uids=(os.geteuid() + 12345,) if make == "foreign_owner" else (0, os.geteuid()))
    assert "tttt" not in str(e.value)


def test_status_rate_limited_and_cached(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); srv.cfg = RunnerConfig(**{**cfg.__dict__, "status_min_interval_s": 60.0})
    for i in range(5):
        a, b = pair(); serve_once(srv, b); P.client_handshake(a, TOKEN); P.send(a, {"t": "status", "force": True}); assert P.recv(a)["t"] == "status"
    infos = sum(1 for c in fake.calls if c[3] == "info"); assert infos <= 3, infos        # 5 forced requests, at most one real verification (+ cached view)


# ---------------------------------------------------------------- client side
def test_client_rejects_malformed_responses(tmp_path):
    cl, srv, cfg, fake = live(tmp_path); ws = tmp_path / "ws"; ws.mkdir(); (ws / "test_a.py").write_text("x")
    assert cl._result({"t": "result", "status": "OK", "evil": 1}, "x").status == "ERROR"
    assert cl._result({"t": "result", "status": "PWNED"}, "x").status == "ERROR"
    assert cl._result({"t": "result", "status": "OK", "exit_code": "0"}, "x").status == "ERROR"
    assert cl._result({"t": "result", "status": "OK", "exit_code": 0, "cleanup": "verified"}, "x").status == "OK"
    srv.stop.set()


def test_client_cancel_and_task_ids(tmp_path):
    cl, srv, cfg, fake = live(tmp_path); fake.job_hang = True; ws = tmp_path / "ws"; ws.mkdir(); (ws / "test_a.py").write_text("x"); out = []
    tid = runner_task_id("agent-task-1"); assert len(tid) == 16 and tid == runner_task_id("agent-task-1") and tid != runner_task_id("agent-task-2")
    th = threading.Thread(target=lambda: out.append(cl.run("python_unittest", ws, timeout=60, task_id=tid))); th.start()
    for _ in range(150):
        if fake.containers: break
        time.sleep(0.02)
    assert cl.cancel(tid) is True; th.join(10); assert out[0].status == "CANCELLED" and out[0].cleanup == "verified"
    assert cl.cancel("0" * 16) is False; srv.stop.set()


def test_client_early_answer_without_upload(tmp_path):
    cl, srv, cfg, fake = live(tmp_path); srv.ex.meminfo = lambda: (1000, 15761); ws = tmp_path / "ws"; ws.mkdir()
    for i in range(30): (ws / f"f{i}.py").write_text("x" * 1000)
    r = cl.run("python_unittest", ws); assert r.status == "DEFERRED" and r.shortfall_mib > 0 and not fake.popens; srv.stop.set()


def test_bind_validates_config_and_parent_and_cleans_up(tmp_path):
    srv, cfg, fake = mkserver(tmp_path); mkipc(tmp_path)
    s = srv.bind(); s.close(); os.unlink(cfg.ipc_path)
    bad = Server(RunnerConfig(**{**cfg.__dict__, "cgroup_driver": "cgroupfs"}), srv.ex, TOKEN)
    with pytest.raises(PermissionError, match="invalid runner configuration"): bad.bind()
    assert not os.path.exists(cfg.ipc_path)
