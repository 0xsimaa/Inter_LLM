"""Local account setup and protection: first-run init, hidden-password flows, reset, weak-password rules, host-header (DNS rebinding) validation, password change."""
import sys, time
import pytest
from fastapi.testclient import TestClient
from app import cli, security
from app.config import Settings
from app.db import DB


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path / "d")); monkeypatch.delenv("AGENT_PASSWORD", raising=False); monkeypatch.delenv("AGENT_USERNAME", raising=False)
    monkeypatch.delenv("INTERLLM_DEMO_WEAK", raising=False); monkeypatch.delenv("AGENT_EXTERNAL_ACCESS", raising=False); return tmp_path


def users(home): return {r["username"]: r for r in DB(Settings().db_path).q("SELECT * FROM users")}


def tty(monkeypatch, *answers):
    it = iter(answers)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False); monkeypatch.setattr(cli.getpass, "getpass", lambda *a: next(it)); return it


# ------------------------------------------------------------------------------------------ password policy
@pytest.mark.parametrize("pw,user,bad", [("short1!", "u", True), ("password", "u", True), ("Password123", "u", True), ("administrator", "administrator", True), ("aaaaaaaaaaaaaaaa", "u", True),
                                         ("qwerty123456", "u", True), ("correct horse battery", "u", False), ("alicealice-secret!", "alice", True), ("x7#kQ9vLm2$pR4", "someone", False)])
def test_password_policy(pw, user, bad):
    assert (security.weakness(pw, user) is not None) is bad, (pw, security.weakness(pw, user))


# ------------------------------------------------------------------------------------------ first-run init
def test_init_creates_the_first_admin_interactively_with_a_default_name(home, monkeypatch, capsys):
    tty(monkeypatch, "a long local passphrase", "a long local passphrase"); monkeypatch.setattr("builtins.input", lambda *_: "")           # accept the suggested name
    assert cli.main(["init"]) == 0
    u = users(home); assert list(u) == ["admin"] and u["admin"]["role"] == "admin"
    assert "a long local passphrase" not in u["admin"]["pw_hash"] and u["admin"]["pw_hash"].startswith("scrypt$")                 # hashed, never plaintext
    assert "a long local passphrase" not in capsys.readouterr().out


def test_init_refuses_when_already_initialised_and_when_passwords_differ(home, monkeypatch):
    tty(monkeypatch, "one long passphrase!", "different passphrase!"); monkeypatch.setattr("builtins.input", lambda *_: "me")
    with pytest.raises(SystemExit, match="differ"): cli.main(["init"])
    assert users(home) == {}
    tty(monkeypatch, "one long passphrase!", "one long passphrase!"); cli.main(["init"]); assert "me" in users(home)
    with pytest.raises(SystemExit, match="already initialised"): cli.main(["init"])


def test_password_is_never_accepted_on_the_command_line_or_without_a_terminal(home, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit, match="needs a terminal"): cli.main(["init"])
    with pytest.raises(SystemExit): cli.main(["create-user", "bob", "--password", "x"])                                          # no such option exists
    src = open(cli.__file__).read(); assert "argv" not in src.replace("argv=None", "").replace("sys.argv[1:] if argv is None else argv", "")


def test_env_automation_works_for_init(home, monkeypatch):
    monkeypatch.setenv("AGENT_USERNAME", "root-admin"); monkeypatch.setenv("AGENT_PASSWORD", "automation passphrase 1"); assert cli.main(["init"]) == 0 and "root-admin" in users(home)


def test_weak_password_refused_by_default_and_username_validated(home, monkeypatch):
    monkeypatch.setenv("AGENT_USERNAME", "admin"); monkeypatch.setenv("AGENT_PASSWORD", "password")
    with pytest.raises(SystemExit, match="password rejected"): cli.main(["init"])
    assert users(home) == {}
    monkeypatch.setenv("AGENT_USERNAME", "../x"); monkeypatch.setenv("AGENT_PASSWORD", "a long local passphrase")
    with pytest.raises(SystemExit, match="username must be"): cli.main(["init"])


def test_weak_password_is_always_refused_even_if_a_demo_flag_is_set(home, monkeypatch):
    monkeypatch.setenv("INTERLLM_DEMO_WEAK", "1"); monkeypatch.setenv("AGENT_USERNAME", "admin"); monkeypatch.setenv("AGENT_PASSWORD", "password")
    with pytest.raises(SystemExit, match="password rejected"): cli.main(["init"])
    assert users(home) == {}



def test_reset_password_ends_sessions_and_audits(home, monkeypatch):
    monkeypatch.setenv("AGENT_USERNAME", "me"); monkeypatch.setenv("AGENT_PASSWORD", "first long passphrase"); cli.main(["init"])
    db = DB(Settings().db_path); uid = users(home)["me"]["id"]; db.x("INSERT INTO sessions VALUES(?,?,?,?,?)", ("h", uid, "c", time.time(), time.time() + 100)); old = users(home)["me"]["pw_hash"]
    monkeypatch.setenv("AGENT_PASSWORD", "second long passphrase"); assert cli.main(["reset-password", "me"]) == 0
    assert users(home)["me"]["pw_hash"] != old and security.verify_password("second long passphrase", users(home)["me"]["pw_hash"]) and not DB(Settings().db_path).q("SELECT 1 FROM sessions")
    assert DB(Settings().db_path).q("SELECT 1 FROM audit_events WHERE action='password_reset'")
    with pytest.raises(SystemExit, match="no such user"): cli.main(["reset-password", "ghost"])


# ------------------------------------------------------------------------------------------ the running API
def test_status_reveals_only_whether_setup_is_needed(env):
    r = env.c.get("/api/auth/status"); assert r.status_code == 200 and r.json() == {"initialized": True}


def test_host_header_must_be_a_loopback_name(env):
    assert env.c.get("/api/auth/status").status_code == 200
    for bad in ("evil.example", "evil.example:8100", "192.168.1.5:8100", "127.0.0.1.evil.example", ""):
        r = env.c.get("/api/auth/status", headers={"host": bad}); assert r.status_code == 421, bad                              # DNS rebinding: refused before any route runs
    assert env.c.get("/api/auth/status", headers={"host": "127.0.0.1:8100"}).status_code == 200 and env.c.get("/api/auth/status", headers={"host": "localhost:9"}).status_code == 200
    assert env.c.get("/", headers={"host": "evil.example"}).status_code == 421                                                    # the UI too


def test_weak_account_cannot_sign_in(env):
    env.db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)", ("weak", security.hash_password("password"), "admin", time.time()))
    r = env.c.post("/api/auth/login", json={"username": "weak", "password": "password"}); assert r.status_code == 403 and "reset-password" in r.text
    assert env.db.q("SELECT 1 FROM audit_events WHERE action='login' AND outcome='denied' AND detail LIKE '%weak%'")



def test_change_password_flow(env):
    env.login(); other = env.login(client=TestClient(env.app, base_url="http://testserver"))                                       # a second session
    bad = env.c.post("/api/auth/change-password", json={"current": "wrong", "new": "a brand new passphrase"}); assert bad.status_code == 403
    assert env.c.post("/api/auth/change-password", json={"current": "correct horse battery", "new": "short"}).status_code == 400
    assert env.c.post("/api/auth/change-password", json={"current": "correct horse battery", "new": "correct horse battery"}).status_code == 400
    ok = env.c.post("/api/auth/change-password", json={"current": "correct horse battery", "new": "a brand new passphrase"}); assert ok.status_code == 200
    assert env.c.get("/api/auth/me").status_code == 200 and other.get("/api/auth/me").status_code == 401                              # this session stays, every other one ends
    assert TestClient(env.app, base_url="http://testserver").post("/api/auth/login", json={"username": "admin", "password": "correct horse battery"}).status_code == 401
    assert TestClient(env.app, base_url="http://testserver").post("/api/auth/login", json={"username": "admin", "password": "a brand new passphrase"}).status_code == 200


def test_change_password_requires_login_and_csrf(env):
    assert env.c.post("/api/auth/change-password", json={"current": "a", "new": "b"}).status_code == 401
    env.login(); h = env.c.headers.pop("x-csrf-token")
    assert env.c.post("/api/auth/change-password", json={"current": "correct horse battery", "new": "a brand new passphrase"}).status_code == 403
    env.c.headers["x-csrf-token"] = h


def test_no_credentials_appear_in_source_defaults_or_public_docs():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    for f in ("README.md", "INSTALLATION.md", "SECURITY.md", "CONFIGURATION.md", "backend/app/config.py", "backend/app/main.py", "backend/app/cli.py"):
        t = (root / f).read_text().lower()
        assert "password: password" not in t and "admin/password" not in t and "admin:password" not in t and "username: admin\npassword" not in t, f


def test_unknown_api_path_is_a_json_404_not_the_html_page(env, tmp_path):
    r = env.c.get("/api/does-not-exist"); assert r.status_code in (404, 401) and "<html" not in r.text.lower()
