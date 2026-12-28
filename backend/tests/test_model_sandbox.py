"""Model process isolation: the launcher's command line, the unix:// endpoint rules, the gateway over a real Unix socket, and (where the host allows
unprivileged user namespaces) a LIVE probe of what a process inside the sandbox can and cannot reach. No model is loaded by these tests."""
import http.server, importlib.machinery, json, os, socket, subprocess, threading
from pathlib import Path
import pytest
from app import model as M
from app.config import Settings

ROOT = Path(__file__).resolve().parents[2]
MS = importlib.machinery.SourceFileLoader("model_sandbox", str(ROOT / "scripts" / "model_sandbox.py")).load_module()
HAVE = MS.available()[0]
live = pytest.mark.skipif(not HAVE, reason="unprivileged bubblewrap is not usable on this host")


@pytest.fixture
def dirs(tmp_path):
    b, m, r = tmp_path / "bin", tmp_path / "models", tmp_path / "run"
    for d in (b, m): d.mkdir()
    r.mkdir(mode=0o700); os.chmod(r, 0o700); return b, m, r


def test_command_line_has_every_isolation_property(dirs):
    c = MS.command(*dirs); j = " ".join(c)
    for flag in ("--unshare-user", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--disable-userns"): assert flag in c, flag
    assert c[c.index("--cap-drop") + 1] == "ALL"
    assert "--share-net" not in c                      # --unshare-all already covers the network namespace; --share-net must never appear
    assert "--share-net" not in c
    assert "--bind-try" not in c and c.count("--bind") == 1                                   # exactly ONE writable mount: the private run directory
    wb = c[c.index("--bind") + 1: c.index("--bind") + 3]; assert wb == [str(dirs[2].resolve()), "/run/model"]
    assert ["--ro-bind", str(dirs[1].resolve()), "/opt/models"] == c[c.index("/opt/models") - 2: c.index("/opt/models") + 1]       # models read-only
    for forbidden in ("/home", "/root", ".ssh", "docker.sock", "/etc", "/var", "/run/user", "/sys", "/dev/shm"):
        assert not any(a == forbidden or a.endswith(forbidden) and a.startswith("/") and "--tmpfs" != c[i - 1] for i, a in enumerate(c) if a not in ("/home",)), forbidden
    assert c[c.index("--tmpfs", c.index("--tmpfs") + 1) + 1] == "/home"                       # /home exists only as an EMPTY tmpfs
    assert "--host" in c and c[c.index("--host") + 1] == "/run/model/model.sock" and "127.0.0.1" not in j and "--port" not in c   # no TCP listener at all


def test_detached_mode_only_drops_die_with_parent(dirs):
    a = MS.command(*dirs); b = MS.command(*dirs, die_with_parent=False)
    assert "--die-with-parent" in a and "--die-with-parent" not in b and [x for x in a if x != "--die-with-parent"] == b


@pytest.mark.parametrize("bad", [{"ctx": 0}, {"ctx": 10**9}, {"threads": 0}, {"threads": 9999}])
def test_numeric_arguments_are_bounded(dirs, bad):
    with pytest.raises(ValueError): MS.command(*dirs, **bad)


def test_run_directory_must_be_private_and_real(dirs, tmp_path):
    b, m, r = dirs; os.chmod(r, 0o750)
    with pytest.raises(ValueError, match="0700"): MS.command(b, m, r)
    os.chmod(r, 0o700); ln = tmp_path / "ln"; ln.symlink_to(r)
    with pytest.raises(ValueError): MS.command(b, m, ln)
    with pytest.raises(ValueError): MS.command(tmp_path / "missing", m, r)


def test_endpoint_helper_and_exec_refuses_when_unavailable(dirs, monkeypatch):
    assert MS.endpoint(dirs[2]) == "unix://" + str(dirs[2].resolve() / "model.sock")
    monkeypatch.setattr(MS, "available", lambda: (False, "no userns"))
    with pytest.raises(SystemExit, match="refusing to start the model unsandboxed"): MS.main(["exec", *map(str, dirs)])


# ---------------------------------------------------------------------------------------------------------- unix:// endpoints
def test_unix_endpoint_rules(dirs, tmp_path):
    ok = "unix://" + str(dirs[2] / "model.sock"); assert M.unix_socket_path(ok) == str(dirs[2] / "model.sock"); M.validate_endpoint(ok)
    assert M.unix_socket_path("http://127.0.0.1:8089") is None
    for bad in ("unix://host/run/model.sock", "unix:///run/../etc/x.sock", "unix://relative/x.sock", "unix:///nodir/at/all/model.sock", "unix://" + str(dirs[2] / "model.txt")):
        with pytest.raises(ValueError): M.validate_endpoint(bad)
    os.chmod(dirs[2], 0o755)
    with pytest.raises(ValueError, match="private"): M.validate_endpoint(ok)                    # a socket in a group/world-accessible directory is refused
    os.chmod(dirs[2], 0o700); ln = tmp_path / "lnk"; ln.symlink_to(dirs[2])
    with pytest.raises(ValueError): M.validate_endpoint("unix://" + str(ln / "model.sock"))


def test_non_unix_endpoints_are_still_loopback_only():
    for bad in ("http://10.0.0.5:8089", "http://example.org", "https://127.0.0.1:1", "ftp://127.0.0.1"):
        with pytest.raises(ValueError): M.validate_endpoint(bad)
    M.validate_endpoint("http://127.0.0.1:8089"); M.validate_endpoint("http://localhost:8089")


def test_isolation_report_is_honest(dirs):
    assert M.isolation_of("unix://" + str(dirs[2] / "model.sock"))["sandboxed"] is True
    d = M.isolation_of("http://127.0.0.1:8089"); assert d["sandboxed"] is False and "NOT sandboxed" in d["detail"]
    assert M.isolation_of("unix://garbage")["sandboxed"] is False                                 # an invalid unix endpoint is never reported as sandboxed


class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = json.dumps({"status": "ok"} if self.path == "/health" else {"data": [{"status": {"value": "loaded"}}]}).encode()
        self.send_response(200); self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers.get("content-length", 0)); self.rfile.read(n); body = json.dumps({"choices": [{"message": {"content": "pong"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode()
        self.send_response(200); self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)


class _UServer(http.server.HTTPServer):
    address_family = socket.AF_UNIX
    def server_bind(self): self.socket.bind(self.server_address); self.server_name, self.server_port = "uds", 0


def test_gateway_talks_to_the_model_only_through_the_unix_socket(dirs):
    sock = str(dirs[2] / "model.sock"); srv = _UServer(sock, _H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        s = Settings(model_endpoint="unix://" + sock); g = M.ModelGateway(s)
        h = g.health(); assert h["status"] == "ready" and h["isolation"]["sandboxed"] is True
        assert g.resident() is True
        assert g.chat([{"role": "user", "content": "ping"}], json_mode=False)["text"] == "pong"
        g.set_endpoint("http://127.0.0.1:1"); assert g.health()["status"] == "offline" and g.health()["isolation"]["sandboxed"] is False       # switching to plain loopback is visible
        g.set_endpoint("unix://" + sock); assert g.health()["status"] == "ready"
        with pytest.raises(ValueError): g.set_endpoint("http://10.1.2.3:80")                                                                 # and the loopback rule still holds
    finally: srv.shutdown(); srv.server_close()


# ---------------------------------------------------------------------------------------------------------- LIVE: what the sandbox really allows
def _probe(dirs, script: str) -> str:
    c = MS.command(*dirs, die_with_parent=True); head = c[:c.index("/opt/llama/llama-server")]
    r = subprocess.run(head + ["/usr/bin/sh", "-c", script], capture_output=True, text=True, timeout=30, env={"PATH": "/usr/bin"}); assert r.returncode == 0, r.stderr
    return r.stdout


@live
def test_live_sandbox_hides_home_keys_network_and_docker(dirs, tmp_path):
    home = Path.home(); bait = tmp_path / "bait"; bait.write_text("secret")
    out = _probe(dirs, f'ls -A /home | wc -l; ls {home} 2>&1 | head -1; ls {tmp_path} 2>&1 | head -1; cat /proc/net/dev | tail -n +3 | cut -d: -f1 | tr -d " "; ls /var/run/docker.sock /run/docker.sock 2>&1 | head -1; grep CapEff /proc/self/status; env | wc -l')
    lines = out.splitlines()
    assert lines[0] == "0" and "No such file" in lines[1] and "No such file" in lines[2]       # empty /home, your home and the repo/data area do not exist inside
    assert "lo" in lines and not [l for l in lines if l.startswith(("eth", "en", "wl", "docker", "br-", "veth"))]       # a private loopback only: no route anywhere
    assert any("docker.sock" in l and "No such file" in l for l in lines) and "0000000000000000" in out


@live
def test_live_sandbox_cannot_reach_a_listener_on_the_host(dirs):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1); port = s.getsockname()[1]
    try: out = _probe(dirs, f'(echo > /dev/tcp/127.0.0.1/{port}) 2>&1 && echo CONNECTED || echo REFUSED')
    finally: s.close()
    assert "CONNECTED" not in out and "REFUSED" in out                                           # host loopback services (the API, a database, SSH) are invisible to the model


@live
def test_live_sandbox_filesystem_is_read_only_except_the_run_directory(dirs):
    out = _probe(dirs, 'touch /opt/models/x 2>&1 | head -1; touch /opt/llama/x 2>&1 | head -1; touch /usr/x 2>&1 | head -1; touch /run/model/ok && echo RUNDIR_WRITABLE; touch /tmp/t && echo TMP_OK')
    assert out.count("Read-only file system") == 3 and "RUNDIR_WRITABLE" in out and "TMP_OK" in out
    assert (dirs[2] / "ok").exists() and not (dirs[1] / "x").exists()


@live
def test_live_sandbox_blocks_nested_namespaces_and_privilege_changes(dirs):
    out = _probe(dirs, 'unshare -U true 2>&1 | head -1; id -u; grep NoNewPrivs /proc/self/status')
    assert "unshare" in out and ("Operation not permitted" in out or "Cannot" in out or "failed" in out)
