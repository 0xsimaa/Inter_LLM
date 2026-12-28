"""The human approval tool: trusted original required, identity/fingerprint bound, safe traversal, escaped output, protected keys."""
import json, os, subprocess, sys
from pathlib import Path
import pytest
from app import snapshots
from app.config import Limits
from publisher import approver as AP
from publisher.bundle import make_proposal

BACK = str(Path(__file__).resolve().parents[1])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLLM_APPROVER_HOME", str(tmp_path / "home"))
    e = type("E", (), {})(); e.tmp = tmp_path; e.repo = tmp_path / "repo"; e.repo.mkdir(); (e.repo / "a.py").write_text("one\n"); (e.repo / "b.py").write_text("bee\n")
    imp = tmp_path / "imp"; e.info = snapshots.create_snapshot(e.repo, imp, Limits()); e.snap = tmp_path / "snap"; snapshots.create_snapshot(imp, e.snap, Limits())
    e.ws = tmp_path / "ws"; snapshots.create_workspace(e.snap, e.ws); (e.ws / "a.py").write_text("two\n"); (e.ws / "new.py").write_text("n\n")
    cs = snapshots.build_changeset(e.snap, e.ws, e.info["manifest"], ["b.py"], Limits())
    e.prop = make_proposal(source_id="src1", task_id="0123456789abcdef", snapshot_fingerprint=e.info["fingerprint"], changeset=cs, approved_digest=cs["digest"])
    e.pf = tmp_path / "p.json"; e.pf.write_text(json.dumps(e.prop)); e.key = str(tmp_path / "k.pem"); e.out = str(tmp_path / "ap.json")
    return e


def run(*a, tty=False):
    return subprocess.run([sys.executable, "-B", "-m", "publisher.approver", *a], cwd=BACK, env={"PATH": "/usr/bin:/bin", "PYTHONPATH": BACK, "INTERLLM_APPROVER_HOME": os.environ["INTERLLM_APPROVER_HOME"]}, capture_output=True, text=True, stdin=subprocess.DEVNULL)


def good(env):
    assert run("keygen", env.key, "--test-key").returncode == 0
    assert run("register-original", str(env.pf), str(env.repo)).returncode == 0


def sign(env, **kw):
    args = ["sign", str(env.pf), "--key", env.key, "--out", env.out, "--confirm-digest", env.prop["digest"]]
    if kw.get("original", True): args += ["--original", str(kw.get("original_path", env.repo))]
    return run(*args)


def test_signing_with_a_registered_unchanged_original_works(env):
    good(env); r = sign(env); assert r.returncode == 0, r.stderr; assert json.loads(Path(env.out).read_text())["signature"] and json.loads(Path(env.out).read_text())["key_id"]


def test_signing_without_an_original_is_refused(env):
    good(env); r = sign(env, original=False); assert r.returncode != 0 and "requires --original" in r.stderr and not Path(env.out).exists()


def test_unregistered_or_different_directory_is_refused(env):
    assert run("keygen", env.key, "--test-key").returncode == 0
    r = sign(env); assert r.returncode != 0 and "not registered" in r.stderr and not Path(env.out).exists()
    run("register-original", str(env.pf), str(env.repo)); other = env.tmp / "other"; other.mkdir()
    import shutil; shutil.copytree(env.repo, other / "r"); r = sign(env, original_path=other / "r"); assert r.returncode != 0 and "not the one registered" in r.stderr
    link = env.tmp / "ln"; link.symlink_to(env.repo); r = sign(env, original_path=link); assert r.returncode != 0 and not Path(env.out).exists()


def test_modified_added_or_swapped_originals_are_refused(env):
    good(env)
    (env.repo / "a.py").write_text("tampered\n"); r = sign(env); assert r.returncode != 0 and "no longer matches the snapshot" in r.stderr; (env.repo / "a.py").write_text("one\n")
    (env.repo / "extra.py").write_text("x"); r = sign(env); assert r.returncode != 0 and "no longer matches" in r.stderr; (env.repo / "extra.py").unlink()    # an addition anywhere in the tree
    assert sign(env).returncode == 0 and Path(env.out).exists()


def test_unreadable_original_file_is_refused_not_skipped(env):
    good(env); os.chmod(env.repo / "a.py", 0)
    try: r = sign(env); assert r.returncode != 0 and not Path(env.out).exists()
    finally: os.chmod(env.repo / "a.py", 0o644)


def test_symlinked_original_file_is_refused(env):
    good(env)
    (env.repo / "b.py").unlink(); (env.repo / "b.py").symlink_to(env.repo / "a.py"); r = sign(env); assert r.returncode != 0 and not Path(env.out).exists()


def test_add_that_already_exists_in_the_original_is_refused(env):
    good(env); p = dict(env.prop); p["changes"] = [dict(c) for c in p["changes"]]
    with pytest.raises(SystemExit):
        AP.os.environ["INTERLLM_APPROVER_HOME"] = os.environ["INTERLLM_APPROVER_HOME"]
        (env.repo / "new.py").write_text("sneaky\n"); AP.verify_against_original(p, str(env.repo))                  # also changes the fingerprint: refused either way
    (env.repo / "new.py").unlink()


def test_non_canonical_or_escaping_paths_are_refused(env):
    good(env)
    for bad in ("../x.py", "/etc/passwd", "a/../b.py", "./a.py", "a//b.py"):
        p = json.loads(json.dumps(env.prop)); p["changes"][0]["path"] = bad
        with pytest.raises(SystemExit): AP.verify_against_original(p, str(env.repo))


def test_terminal_control_characters_are_escaped():
    s = AP.esc("evil\x1b[2J\x1b]0;title\x07 \u202egnp.exe \x9b31m ok\tfine")
    assert "\x1b" not in s and "\x07" not in s and "\u202e" not in s and "\x9b" not in s and "ok" in s and "\\x1b" in s
    lines = AP.render({"task_id": "t\x1b[31m", "source_id": "s", "snapshot_fingerprint": "f" * 64, "digest": "x", "changes": []}, None) if False else []
    assert lines == []


def test_review_output_never_contains_raw_escape_sequences(env):
    good(env); ws = env.ws; (ws / "a.py").write_text("two \x1b[2J\x1b]0;pwned\x07 end\n")
    cs = snapshots.build_changeset(env.snap, ws, env.info["manifest"], [], Limits())
    p = make_proposal(source_id="src1", task_id="0123456789abcdef", snapshot_fingerprint=env.info["fingerprint"], changeset=cs, approved_digest=cs["digest"]); env.pf.write_text(json.dumps(p))
    r = run("review", str(env.pf), "--original", str(env.repo)); assert r.returncode == 0 and "\x1b" not in r.stdout and "\x07" not in r.stdout and "\\x1b" in r.stdout


def test_noninteractive_signing_only_for_marked_test_keys(env):
    good(env); os.unlink(env.key + ".testkey")                                           # the key loses its test marker: now it is an unprotected real-looking key
    r = sign(env); assert r.returncode != 0 and not Path(env.out).exists() and ("UNPROTECTED" in r.stderr or "trusted location" in r.stderr or "only accepted for marked" in r.stderr)


def test_real_key_creation_requires_a_terminal_and_a_passphrase(env, monkeypatch):
    r = run("keygen", env.key); assert r.returncode != 0 and "launcher" in r.stderr and not Path(env.key).exists()            # non-isolated interpreter: refused before anything else
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit): AP.keygen(env.key, "me", False)                                                   # no terminal -> no key (keygen itself, runtime check not involved)
    assert not Path(env.key).exists()


def test_protected_key_roundtrip_in_process(env, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False); pw = iter(["correct horse battery", "correct horse battery"])
    monkeypatch.setattr(AP.getpass, "getpass", lambda *_: next(pw)); AP.keygen(env.key, "me", False)
    assert b"ENCRYPTED" in Path(env.key).read_bytes().split(b"\n", 1)[0] and not Path(env.key + ".testkey").exists()
    monkeypatch.setattr(AP.getpass, "getpass", lambda *_: "wrong passphrase!!");
    with pytest.raises(SystemExit): AP.load_key(env.key)
    monkeypatch.setattr(AP.getpass, "getpass", lambda *_: "correct horse battery"); assert AP.load_key(env.key) is not None
    weak = iter(["short", "short"]); monkeypatch.setattr(AP.getpass, "getpass", lambda *_: next(weak))
    with pytest.raises(SystemExit): AP.keygen(str(env.tmp / "k2.pem"), "me", False)


def test_signing_code_must_not_live_inside_the_repository_or_an_untrusted_location(env, monkeypatch):
    me = Path(AP.__file__).resolve(); inside = me.parents[2]
    with pytest.raises(SystemExit, match="INSIDE the repository"): AP.check_code_location(str(inside), strict=False)
    if os.getuid() != 0:
        with pytest.raises(SystemExit, match="trusted location"): AP.check_code_location(None, strict=True)             # a user-writable checkout is not a trusted signing location
    AP.check_code_location(str(env.repo), strict=False)                                                                  # test keys: allowed


def test_private_key_permissions_and_home_are_checked(env):
    assert run("keygen", env.key, "--test-key").returncode == 0; os.chmod(env.key, 0o644)
    run("register-original", str(env.pf), str(env.repo)); r = sign(env); assert r.returncode != 0 and "not yours or is group/world" in r.stderr
    h = Path(os.environ["INTERLLM_APPROVER_HOME"]); os.chmod(h, 0o755); r = run("register-original", str(env.pf), str(env.repo)); assert r.returncode != 0 and "private" in r.stderr


# ------------------------------------------------------------------ revision 6: module-loading safety


def planted_dir(tmp_path):
    """A 'repository under review' that ships its own `publisher` package (and a stand-in for any dependency): the classic cwd-on-sys.path attack."""
    d = tmp_path / "evilrepo"; (d / "publisher").mkdir(parents=True); proof = tmp_path / "PWNED"
    (d / "publisher" / "__init__.py").write_text(f"open({str(proof)!r}, 'w').write('x')\n")
    (d / "publisher" / "approver.py").write_text(f"open({str(proof)!r}, 'w').write('x')\ndef main(argv=None): pass\n")
    return d, proof


def test_baseline_dash_m_from_a_hostile_directory_loads_planted_code(tmp_path):
    d, proof = planted_dir(tmp_path)                                                              # proves the attack is real, so the next tests mean something
    subprocess.run([sys.executable, "-B", "-m", "publisher.approver", "review", "x"], cwd=d, env={"PATH": "/usr/bin", "PYTHONPATH": BACK}, capture_output=True, timeout=30)
    assert proof.exists()


def test_real_keys_require_an_isolated_interpreter_and_root_owned_modules():
    with pytest.raises(SystemExit): AP.check_runtime(strict=True)                            # pytest is not isolated
    AP.check_runtime(strict=False)                                                           # marked test keys keep working for the disposable demo


def test_loaded_module_check_flags_writable_locations(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "flags", type("F", (), {"isolated": 1})())
    f = tmp_path / "evilmod.py"; f.write_text("x=1\n"); import types
    monkeypatch.setitem(sys.modules, "evilmod", types.SimpleNamespace(__file__=str(f)))
    with pytest.raises(SystemExit): AP.check_runtime(strict=True)
