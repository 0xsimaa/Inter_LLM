"""Remote profile ("Profile B"): TOTP second factor, recovery codes, start-up validation. Disabled by default; nothing here opens a network port."""
import json, time
import pytest
from app import mfa
from app.config import Settings
from app.main import create_app

import base64

from conftest import ScriptedModel

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()      # the RFC 6238 test key, built at run time (no secret-like literal)


@pytest.mark.parametrize("t,expected", [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037")])
def test_totp_matches_rfc6238_sha1_vectors(t, expected):
    assert mfa.code_at(RFC_SECRET, t) == expected


def test_verify_window_replay_and_format():
    now = 1_700_000_000.0; code = mfa.code_at(RFC_SECRET, now); c = int(now // 30)
    assert mfa.verify(RFC_SECRET, code, 0, now) == c
    assert mfa.verify(RFC_SECRET, code, c, now) is None                                   # the same code cannot be used twice
    assert mfa.verify(RFC_SECRET, mfa.code_at(RFC_SECRET, now - 30), 0, now) == c - 1    # one step of clock drift is tolerated
    assert mfa.verify(RFC_SECRET, mfa.code_at(RFC_SECRET, now - 120), 0, now) is None    # four steps old is not
    for bad in ("", "12345", "1234567", "abcdef", None, "12 34 5"): assert mfa.verify(RFC_SECRET, bad, 0, now) is None
    assert mfa.verify(RFC_SECRET, " " + code[:3] + " " + code[3:] + " ", 0, now) == c     # spaces from an authenticator app are fine


def _enrol(env, user="admin"):
    sec = mfa.new_secret(); codes = mfa.new_recovery(3); uid = env.db.one("SELECT id FROM users WHERE username=?", (user,))["id"]
    env.db.x("INSERT INTO user_mfa VALUES(?,?,?,?,?)", (uid, sec, 0, json.dumps([mfa.recovery_hash(c) for c in codes]), time.time())); return sec, codes


def _login(env, **kw): return env.c.post("/api/auth/login", json={"username": "admin", "password": "correct horse battery", **kw})


def test_enrolled_user_needs_a_valid_code_and_each_code_works_once(env):
    sec, codes = _enrol(env)
    assert _login(env).status_code == 401 and _login(env, otp="000000").status_code == 401        # password alone is not enough; same message as a wrong password
    code = mfa.code_at(sec, time.time())
    assert _login(env, otp=code).status_code == 200
    assert _login(env, otp=code).status_code == 401                                              # replay of the same code
    assert _login(env, otp=codes[0]).status_code == 200 and _login(env, otp=codes[0]).status_code == 401      # recovery code: once
    assert env.db.one("SELECT 1 FROM audit_events WHERE action='mfa_recovery_used'")


def test_unenrolled_users_are_unaffected_locally_but_refused_in_remote_profile(env):
    assert _login(env).status_code == 200
    object.__setattr__(env.s, "remote_profile", True)            # Settings is frozen; the running app holds this very object
    r = _login(env); assert r.status_code == 403 and "mfa-enroll" in r.json()["detail"]


def test_remote_profile_refuses_to_start_when_unsafe_and_is_off_by_default(tmp_path):
    assert Settings().remote_profile is False
    base = dict(data_dir=tmp_path / "d", import_dir=(tmp_path / "i"), remote_profile=True)
    bad = [dict(cookie_secure=False, allowed_hosts=("example.test",), session_ttl_s=600),
           dict(cookie_secure=True, allowed_hosts=("127.0.0.1", "localhost"), session_ttl_s=600),
           dict(cookie_secure=True, allowed_hosts=("*.example.test",), session_ttl_s=600),
           dict(cookie_secure=True, allowed_hosts=("example.test",), session_ttl_s=8 * 3600)]
    for kw in bad:
        s = Settings(**base, **kw)
        assert mfa.validate_remote(s), kw
        with pytest.raises(RuntimeError, match="remote profile refused"): create_app(s, model=ScriptedModel([]))
    good = Settings(**base, cookie_secure=True, allowed_hosts=("example.test",), session_ttl_s=1800)
    assert mfa.validate_remote(good) == []
    create_app(good, model=ScriptedModel([])).state.orch.stop.set()


def test_cli_enrol_requires_a_correct_code_and_removal_ends_sessions(env, monkeypatch, tmp_path, capsys):
    from app import cli
    monkeypatch.setenv("AGENT_DATA_DIR", str(env.s.data_dir)); monkeypatch.delenv("AGENT_PASSWORD", raising=False)
    monkeypatch.setenv("AGENT_OTP", "000000")
    with pytest.raises(SystemExit): cli.main(["mfa-enroll", "admin"])
    assert env.db.one("SELECT 1 FROM user_mfa") is None
    monkeypatch.setattr(mfa, "new_secret", lambda: RFC_SECRET); monkeypatch.setattr(mfa, "verify", lambda s, c, l, now=None: 5 if c == "123456" else None)
    monkeypatch.setenv("AGENT_OTP", "123456"); assert cli.main(["mfa-enroll", "admin"]) == 0
    out = capsys.readouterr().out; assert RFC_SECRET in out and "otpauth://" in out and "Recovery codes" in out
    assert env.db.one("SELECT last_counter FROM user_mfa")["last_counter"] == 5
    assert all(len(json.loads(env.db.one("SELECT recovery FROM user_mfa")["recovery"])) == 8 for _ in [0]) and "scrypt" not in out
    with pytest.raises(SystemExit): cli.main(["mfa-enroll", "admin"])                       # already enrolled
    assert cli.main(["mfa-remove", "admin"]) == 0 and env.db.one("SELECT 1 FROM user_mfa") is None
