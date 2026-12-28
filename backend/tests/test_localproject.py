"""Selecting a local directory as a project: path policy, git safety, the owner-confirmed registration flow, and the native folder dialog wrapper."""
import json, os, subprocess, time
from pathlib import Path
import pytest
import importlib.util
from app import localproject as LP
_spec = importlib.util.spec_from_file_location("addproject_mod", Path(__file__).resolve().parents[2] / "scripts/local/addproject.py"); AP = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(AP)
from app.config import Settings
from app.db import DB
from app import security


@pytest.fixture
def proj(tmp_path):
    home = tmp_path / "home"; home.mkdir(); p = home / "work" / "calc"; (p / "src").mkdir(parents=True)
    (p / "src" / "main.py").write_text("print(1)\n"); (p / "README.md").write_text("# calc\n"); (p / "style.css").write_text("a{}\n")
    return home, p


def v(path, home, **kw): return LP.validate(str(path), home=str(home), **kw)


def test_validate_returns_useful_facts(proj):
    home, p = proj; (p / ".env").write_text("A=1\n"); (p / "keys").mkdir(); (p / "keys" / "x.pem").write_text("k")
    i = v(p, home); assert i["path"] == str(p.resolve()) and i["files"] == 3 and i["primary_language"] in ("Python", "Markdown", "CSS") and i["name_suggestion"] == "calc"
    assert i["excluded_protected"] == 2 and i["git"] == {"is_git": False} and i["directories"] >= 1 and "Python" in i["languages"]


@pytest.mark.parametrize("bad", ["/", "/etc", "/usr/lib", "/var/lib", "/proc", "/root", "/home", "/tmp", ""])
def test_system_locations_are_refused(proj, bad):
    home, _ = proj
    with pytest.raises(LP.Refused): v(bad, home)


def test_home_and_its_ancestors_and_credential_dirs_are_refused(proj):
    home, p = proj
    with pytest.raises(LP.Refused, match="entire home"): v(home, home)
    with pytest.raises(LP.Refused, match="contains your home"): v(home.parent, home)
    for d in (".ssh", ".aws", ".gnupg", ".config", ".kube", ".docker", ".mozilla"):
        (home / d / "sub").mkdir(parents=True); (home / d / "sub" / "f.txt").write_text("x")
        with pytest.raises(LP.Refused): v(home / d, home)
        with pytest.raises(LP.Refused): v(home / d / "sub", home)


def test_symlink_missing_file_and_foreign_ownership_are_refused(proj, tmp_path):
    home, p = proj; ln = home / "ln"; ln.symlink_to(p)
    with pytest.raises(LP.Refused, match="symbolic link"): v(ln, home)
    with pytest.raises(LP.Refused, match="cannot read"): v(home / "nope", home)
    f = home / "f.txt"; f.write_text("x")
    with pytest.raises(LP.Refused, match="not a directory"): v(f, home)
    empty = home / "empty"; empty.mkdir()
    with pytest.raises(LP.Refused, match="no importable"): v(empty, home)


def test_overlap_with_the_applications_own_runtime_is_refused(proj):
    home, p = proj
    with pytest.raises(LP.Refused, match="overlaps"): v(p, home, forbidden=(str(p / "src"),))
    with pytest.raises(LP.Refused, match="overlaps"): v(p, home, forbidden=(str(home),))


def test_size_limits_are_enforced(proj):
    from app.config import Limits
    home, p = proj
    with pytest.raises(LP.Refused, match="too large"): v(p, home, limits=Limits(snapshot_files=2))


def test_the_interllm_checkout_itself_can_be_selected_but_not_its_runtime(proj, tmp_path):
    home, p = proj; (p / "backend").mkdir(); (p / "backend" / "x.py").write_text("x\n"); runtime = tmp_path / "rt"; runtime.mkdir()
    assert v(p, home, forbidden=(str(runtime),))["files"] >= 3                                                # an editable checkout is an ordinary project...
    with pytest.raises(LP.Refused): v(runtime, home, forbidden=(str(runtime),))                                # ...the installed runtime is never one


@pytest.mark.parametrize("name,ok", [("calc", True), ("my-app_2.0", True), ("", False), ("-x", False), ("a b", False), ("../x", False), ("x" * 64, False)])
def test_project_names(name, ok):
    if ok: assert LP.check_name(name) == name
    else:
        with pytest.raises(LP.Refused): LP.check_name(name)


# ------------------------------------------------------------------------------------------------ git safety
def git(args, cwd):
    subprocess.run(["git", "-c", "init.defaultBranch=main", "-c", "user.email=t@example.invalid", "-c", "user.name=t", *args], cwd=cwd, check=True, capture_output=True, env={"PATH": "/usr/bin:/bin", "HOME": str(cwd)})


def test_plain_git_repository_is_summarised_read_only(proj):
    home, p = proj; git(["init", "-q"], p); git(["add", "-A"], p); git(["commit", "-q", "-m", "init"], p); (p / "src" / "main.py").write_text("print(2)\n"); (p / "new.txt").write_text("n\n")
    g = v(p, home)["git"]; assert g["is_git"] and g["branch"] == "main" and len(g["head"]) == 12 and g["uncommitted"] == 2 and g["clean"] is False and g["inspection"] == "ok"
    before = sorted(x.name for x in (p / ".git").iterdir()); v(p, home); assert sorted(x.name for x in (p / ".git").iterdir()) == before          # nothing written inside .git (no index.lock, no gc)


@pytest.mark.parametrize("evil", ['[filter "x"]\n\tclean = touch {m}\n', '[core]\n\tfsmonitor = touch {m}\n', '[core]\n\thooksPath = /tmp/h\n', '[core]\n\tpager = touch {m}\n',
                                  '[alias]\n\tstatus = !touch {m}\n', '[include]\n\tpath = /tmp/x\n', '[diff "x"]\n\ttextconv = touch {m}\n', '[core]\n\tsshCommand = touch {m}\n', '[credential]\n\thelper = !touch {m}\n'])
def test_repository_config_that_could_run_programs_stops_git_inspection(proj, tmp_path, evil):
    home, p = proj; git(["init", "-q"], p); git(["add", "-A"], p); git(["commit", "-q", "-m", "init"], p); marker = tmp_path / "EXECUTED"
    with open(p / ".git" / "config", "a") as f: f.write(evil.format(m=marker))
    (p / ".gitattributes").write_text("* filter=x\n"); (p / "src" / "main.py").write_text("print(3)\n")
    g = v(p, home)["git"]; assert g["is_git"] and g["inspection"].startswith("skipped") and "uncommitted" not in g
    assert not marker.exists()                                                                                      # the planted command never ran


def test_git_dir_that_is_not_a_plain_directory_is_not_inspected(proj, tmp_path):
    home, p = proj; (tmp_path / "elsewhere").mkdir(); (p / ".git").symlink_to(tmp_path / "elsewhere")
    assert v(p, home)["git"]["inspection"].startswith("skipped")


# ------------------------------------------------------------------------------------------------ the owner-confirmed flow
@pytest.fixture
def local(tmp_path, monkeypatch):
    home = tmp_path / "ihome"; home.mkdir(mode=0o700)
    for k, v_ in {"AGENT_DATA_DIR": home / "data", "AGENT_IMPORT_DIR": home / "data" / "imports", "PUBLISHER_STATE": home / "pstate", "PUBLISHER_APPROVERS": home / "approvers.json",
                  "INTERLLM_APPROVER_HOME": home / "approver", "INTERLLM_RUNTIME_DIR": home / "runtime"}.items(): monkeypatch.setenv(k, str(v_))
    (home / "pstate").mkdir(mode=0o700)
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as ser
    from publisher.bundle import key_id
    import base64
    pub = Ed25519PrivateKey.generate().public_key(); raw = pub.public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    (home / "approvers.json").write_text(json.dumps([{"key_id": key_id(pub), "name": "t", "public_key": base64.urlsafe_b64encode(raw).decode().rstrip("=")}])); os.chmod(home / "approvers.json", 0o600)
    s = Settings(); db = DB(s.db_path); db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)", ("me", security.hash_password("a long local passphrase"), "admin", time.time()))
    monkeypatch.setattr(AP, "validate", lambda path, **kw: LP.__dict__["_real_validate"](path, home=str(tmp_path / "home"), **kw)); return home, db, s


LP._real_validate = LP.validate


def test_add_project_end_to_end_binds_everything_to_exactly_that_directory(local, proj, monkeypatch):
    home, db, s = local; _, p = proj; lines = []
    pid = AP.add_project(str(p), None, assume_yes=True, out=lines.append)
    row = db.one("SELECT * FROM projects WHERE id=?", (pid,)); assert row["name"] == "calc" and row["source_id"] and str(p) not in json.dumps({k: row[k] for k in ("name", "technologies")})
    assert (s.import_dir / "calc" / "src" / "main.py").read_text() == "print(1)\n" and (s.import_dir / "calc" / ".interllm-import").exists()
    reg = json.loads((home / "approver" / "originals.json").read_text()); assert reg[row["source_id"]]["path"] == str(p.resolve())            # approval tool bound to this directory only
    assert any("location" in l for l in lines) and any("protected" in l for l in lines) and (p / "src" / "main.py").read_text() == "print(1)\n"   # original untouched
    with pytest.raises(LP.Refused, match="already added"): AP.add_project(str(p), "other", assume_yes=True, out=lines.append)


def test_confirmation_is_required_and_default_is_no(local, proj):
    home, db, s = local; _, p = proj
    for ans in ("", "n", "no", "maybe"):
        with pytest.raises(LP.Refused, match="cancelled"): AP.add_project(str(p), None, ask=lambda *_: ans, out=lambda *_: None)
    assert db.one("SELECT COUNT(*) n FROM projects")["n"] == 0 and not (s.import_dir / "calc").exists()
    assert AP.add_project(str(p), None, ask=lambda *_: "y", out=lambda *_: None)


def test_refused_directories_change_nothing(local, proj, tmp_path):
    home, db, s = local
    for bad in ("/etc", str(tmp_path / "home"), str(tmp_path / "home" / "missing")):
        with pytest.raises(LP.Refused): AP.add_project(bad, None, assume_yes=True, out=lambda *_: None)
    assert db.one("SELECT COUNT(*) n FROM projects")["n"] == 0 and not s.import_dir.exists() or not list(s.import_dir.iterdir())


def test_the_runtime_directory_cannot_be_registered(local, proj, tmp_path):
    home, db, s = local; rt = home / "runtime"; rt.mkdir(); (rt / "app.py").write_text("x\n")
    with pytest.raises(LP.Refused): AP.add_project(str(rt), None, assume_yes=True, out=lambda *_: None)


def test_needs_an_administrator_and_the_local_environment(local, proj, monkeypatch):
    home, db, s = local; _, p = proj; db.x("DELETE FROM users")
    with pytest.raises(LP.Refused, match="init"): AP.add_project(str(p), None, assume_yes=True, out=lambda *_: None)
    monkeypatch.delenv("PUBLISHER_STATE")
    with pytest.raises(LP.Refused, match="PUBLISHER_STATE"): AP.add_project(str(p), None, assume_yes=True, out=lambda *_: None)


def test_name_collisions_are_reported_before_anything_is_created(local, proj, tmp_path):
    home, db, s = local; _, p = proj; q = tmp_path / "home" / "work" / "other"; q.mkdir(); (q / "a.py").write_text("x\n")
    AP.add_project(str(p), "same", assume_yes=True, out=lambda *_: None)
    with pytest.raises(LP.Refused, match="already used"): AP.add_project(str(q), "same", assume_yes=True, out=lambda *_: None)
    assert db.one("SELECT COUNT(*) n FROM projects")["n"] == 1


# ------------------------------------------------------------------------------------------------ native folder dialog
def test_pick_folder_uses_a_local_dialog_and_handles_cancel(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0"); calls = []
    def run(cmd, **kw): calls.append((cmd, kw)); return subprocess.CompletedProcess(cmd, 0, "/home/u/project\n", "")
    assert LP.pick_folder(run=run, which=lambda n: "/usr/bin/zenity" if n == "zenity" else None) == "/home/u/project"
    assert calls[0][0][0] == "/usr/bin/zenity" and "--directory" in calls[0][0] and calls[0][1]["stdin"] == subprocess.DEVNULL and "AGENT_PASSWORD" not in calls[0][1]["env"]
    assert LP.pick_folder(run=lambda c, **k: subprocess.CompletedProcess(c, 1, "", ""), which=lambda n: "/usr/bin/zenity") is None            # cancelled
    with pytest.raises(LP.Refused, match="no folder-dialog"): LP.pick_folder(which=lambda n: None)
    monkeypatch.delenv("DISPLAY"); monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with pytest.raises(LP.Refused, match="graphical session"): LP.pick_folder(which=lambda n: "/usr/bin/zenity")


def test_api_has_no_endpoint_that_accepts_a_filesystem_path_to_read_or_add_originals(env):
    env.login()
    for r in (env.c.post("/api/projects", json={"name": "x", "path": "/etc"}), env.c.post("/api/projects", json={"name": "x", "path": str(env.repo)}), env.c.post("/api/projects", json={"name": "x", "path": str(Path.home())})):
        assert r.status_code in (400, 403)
    for path in ("/api/fs", "/api/browse", "/api/files", "/api/projects/browse", "/api/pick", "/api/projects/pick"):
        r = env.c.get(path); assert r.status_code in (404, 405) or "json" not in r.headers.get("content-type", ""), path                  # (a missing route may fall through to the static UI, never to data)


def test_home_protection_uses_the_real_home_even_when_services_use_a_private_one(tmp_path, monkeypatch):
    real = tmp_path / "realhome"; (real / "proj").mkdir(parents=True); (real / "proj" / "a.py").write_text("x\n")
    monkeypatch.setenv("HOME", str(tmp_path / "private")); monkeypatch.setenv("INTERLLM_USER_HOME", str(real))
    with pytest.raises(LP.Refused, match="entire home"): LP.validate(str(real))
    assert LP.validate(str(real / "proj"))["files"] == 1


def test_refresh_project_picks_up_edits_made_outside_interllm(local, proj):
    home, db, s = local; _, p = proj
    pid = AP.add_project(str(p), None, assume_yes=True, out=lambda *_: None)
    (p / "src" / "main.py").write_text("print(2)\n"); (p / "src" / "new.py").write_text("x = 1\n"); (p / ".env").write_text("A=1\n")     # edited in an editor; a secret appears
    assert (s.import_dir / "calc" / "src" / "main.py").read_text() == "print(1)\n"                                                  # not visible yet
    lines = []; assert AP.refresh_project("calc", out=lines.append) == 0
    assert (s.import_dir / "calc" / "src" / "main.py").read_text() == "print(2)\n" and (s.import_dir / "calc" / "src" / "new.py").exists()
    assert not (s.import_dir / "calc" / ".env").exists()                                                                              # protected files still never imported
    assert (p / "src" / "main.py").read_text() == "print(2)\n" and (p / ".env").read_text() == "A=1\n"                                 # the original is only read
    assert db.one("SELECT 1 FROM audit_events WHERE action='project_refresh'") and "Refreshed" in lines[0]
    with pytest.raises(LP.Refused, match="no project named"): AP.refresh_project("nope", out=lambda *_: None)
    db.x("INSERT INTO tasks(id,project_id,user_id,prompt,state,settings,created_at,updated_at) VALUES('t1',?,1,'x','RUNNING','{}',0,0)", (pid,))
    with pytest.raises(LP.Refused, match="still queued or running"): AP.refresh_project("calc", out=lambda *_: None)


def test_a_removed_project_can_be_added_again(local, proj):
    import shutil
    home, db, s = local; _, p = proj
    pid = AP.add_project(str(p), None, assume_yes=True, out=lambda *_: None); sid = db.one("SELECT source_id FROM projects WHERE id=?", (pid,))["source_id"]
    with pytest.raises(LP.Refused, match="already added"): AP.add_project(str(p), "other", assume_yes=True, out=lambda *_: None)          # still registered: refused
    db.x("DELETE FROM project_permissions WHERE project_id=?", (pid,)); db.x("DELETE FROM projects WHERE id=?", (pid,)); shutil.rmtree(s.import_dir / "calc")   # what `remove-project` does
    lines = []; pid2 = AP.add_project(str(p), "other", assume_yes=True, out=lines.append)
    assert db.one("SELECT source_id, name FROM projects WHERE id=?", (pid2,))["source_id"] == sid and (s.import_dir / "calc" / "src" / "main.py").exists() and any("registered before" in l for l in lines)


def test_re_adding_a_replaced_directory_repins_it_but_refresh_refuses(local, proj):
    import shutil
    home, db, s = local; _, p = proj
    pid = AP.add_project(str(p), None, assume_yes=True, out=lambda *_: None)
    keep = home / "keep"; shutil.copytree(p, keep); p.rename(home / "old"); shutil.copytree(keep, p)         # re-cloned: same path, new directory identity (the old directory is moved away, not deleted: a freed inode number may be reused, for example on ext4)
    with pytest.raises(LP.Refused, match="remove-project"): AP.refresh_project("calc", out=lambda *_: None)   # refresh never re-pins silently
    db.x("DELETE FROM project_permissions WHERE project_id=?", (pid,)); db.x("DELETE FROM projects WHERE id=?", (pid,)); shutil.rmtree(s.import_dir / "calc")
    assert AP.add_project(str(p), None, assume_yes=True, out=lambda *_: None)                                  # owner-confirmed re-add re-pins
    assert AP.refresh_project("calc", out=lambda *_: None) == 0
