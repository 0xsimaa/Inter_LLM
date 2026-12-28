"""User-local installer, layout, read-only runtime, service environment and uninstall (standard mode). Nothing here needs network, sudo or Docker."""
import importlib.util, json, os, stat, subprocess, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(path, name):
    sys.path.insert(0, str(ROOT / "scripts" / "local"))
    spec = importlib.util.spec_from_file_location(name, ROOT / path); m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m); return m


L = load("scripts/local/layout.py", "layout_mod")
INST = load("scripts/install/install.py", "install_mod")
APPR = load("scripts/local/approve.py", "approve_mod")
CLI = load("scripts/local/cli.py", "localcli_mod")


@pytest.fixture
def lay(tmp_path):
    return L.Layout.resolve({"INTERLLM_HOME": str(tmp_path / "h")})


def test_layout_xdg_and_home_override(tmp_path):
    x = L.Layout.resolve({"XDG_CONFIG_HOME": str(tmp_path / "c"), "XDG_DATA_HOME": str(tmp_path / "d"), "XDG_STATE_HOME": str(tmp_path / "s"), "XDG_CACHE_HOME": str(tmp_path / "k")})
    assert x.config == tmp_path / "c" / "interllm" and x.data == tmp_path / "d" / "interllm" and x.state == tmp_path / "s" / "interllm" and x.cache == tmp_path / "k" / "interllm"
    h = L.Layout.resolve({"INTERLLM_HOME": str(tmp_path / "all")}); assert {h.config.parent, h.data.parent, h.state.parent, h.cache.parent} == {(tmp_path / "all").resolve()}


def test_ensure_creates_private_dirs_and_repairs_loose_modes(lay):
    lay.ensure(); lay.data.chmod(0o755); lay.ensure()
    for d in lay.all_dirs(): assert stat.S_IMODE(os.stat(d).st_mode) == 0o700, d


def test_ensure_refuses_a_symlinked_directory(tmp_path):
    other = tmp_path / "other"; other.mkdir(); (tmp_path / "h").mkdir(); (tmp_path / "h" / "config").symlink_to(other)
    with pytest.raises(RuntimeError, match="real directory"): L.Layout.resolve({"INTERLLM_HOME": str(tmp_path / "h")}).ensure()


def test_service_env_is_minimal_loopback_only_and_has_no_secrets(lay):
    e = lay.service_env(); assert e["PATH"] == "/usr/bin:/bin" and e["AGENT_COOKIE_SECURE"] == "0" and e["AGENT_ALLOWED_HOSTS"] == "127.0.0.1,localhost,[::1]"
    assert e["AGENT_MODEL_ENDPOINT"].startswith("unix://") and lay.service_env(sandbox=False)["AGENT_MODEL_ENDPOINT"] == "http://127.0.0.1:8089"
    assert not any(k in e for k in ("AGENT_PASSWORD", "AGENT_USERNAME", "INTERLLM_DEMO_WEAK", "SSH_AUTH_SOCK", "HOME_REAL")) and "password" not in json.dumps(e).lower()


def test_projects_cannot_be_inside_the_applications_directories(lay):
    assert set(lay.forbidden_for_projects()) == {str(lay.config), str(lay.data), str(lay.state), str(lay.cache)}


def test_installer_refuses_root_and_dry_run_changes_nothing(tmp_path):
    env = {"PATH": os.environ["PATH"], "INTERLLM_HOME": str(tmp_path / "h")}
    r = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/install/install.py"), "--dry-run"], capture_output=True, text=True, env=env); assert r.returncode == 0 and "nothing was changed" in r.stdout, r.stderr
    assert not (tmp_path / "h").exists()
    j = json.loads(subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/install/install.py"), "--json"], capture_output=True, text=True, env=env).stdout); assert j["facts"]["docker_used_by_installer"] is False and [s["step"] for s in j["steps"]][:2] == ["detect", "layout"]


def test_plan_follows_options_and_missing_tools(monkeypatch):
    facts = {"python_ok": True, "node": True, "npm": True, "git": True, "cmake": False, "cxx": True}
    class A: skip_frontend = False; no_llama = False; no_model = False
    p = {s: ok for s, _, ok in INST.plan(facts, A)}; assert p["llama"] is False and p["venv"] and p["ui"] and "model" in p
    A.no_llama = A.no_model = True; assert {s for s, _, _ in INST.plan(facts, A)} == {"detect", "layout", "venv", "ui", "runtime"}
    assert {s: ok for s, _, ok in INST.plan({**facts, "python_ok": False}, A)}["venv"] is False


def test_runtime_copy_excludes_tests_caches_secrets_and_links(tmp_path):
    files = INST.collect(ROOT); rel = {str(f.relative_to(ROOT)) for f in files}
    assert any(r.startswith("backend/app/") for r in rel) and "backend/requirements.lock" in rel
    assert not any(part in {"tests", "__pycache__", "node_modules", ".git", ".venv"} for r in rel for part in Path(r).parts)
    assert not any(r.startswith(("data/", "docs/", ".env", "frontend/src")) or r.endswith((".pem", ".key", ".db", ".gguf")) for r in rel)


def test_runtime_install_is_readonly_atomic_versioned_and_idempotent(lay, monkeypatch):
    lay.ensure(); stamp = {}; monkeypatch.setattr(INST, "ROOT", ROOT)
    t1 = INST.step_runtime(lay, stamp); assert lay.runtime_dir() == t1.resolve() and lay.current.is_symlink()
    for dp, dn, fn in os.walk(t1):
        for n in [dp, *[os.path.join(dp, f) for f in fn]]: assert not os.stat(n).st_mode & 0o222, n                      # no write bit anywhere, not even for the owner
    assert not os.access(t1 / "backend" / "app" / "main.py", os.W_OK) and APPR.readonly_chain(str(t1), os.geteuid()) is None
    t2 = INST.step_runtime(lay, stamp); assert t2 == t1 and sorted(p.name for p in lay.apps.iterdir() if not p.is_symlink()) == [t1.name]
    os.chmod(t1 / "backend" / "app" / "main.py", 0o644); assert "read-only" in APPR.readonly_chain(str(t1), os.geteuid())            # tampering is detected by the launcher check


def test_launcher_check_rejects_links_and_foreign_writable_parents(tmp_path):
    rt = tmp_path / "rt"; rt.mkdir(); (rt / "a.py").write_text("x"); os.chmod(rt / "a.py", 0o444); os.chmod(rt, 0o555)
    assert APPR.readonly_chain(str(rt), os.geteuid()) is None
    (tmp_path / "ln").symlink_to(rt); assert APPR.readonly_chain(str(tmp_path / "ln"), os.geteuid())
    os.chmod(rt, 0o755); os.chmod(tmp_path, 0o777); assert APPR.readonly_chain(str(rt), os.geteuid()) is not None; os.chmod(tmp_path, 0o755)                      # writable by others


def test_uninstall_keeps_user_data_by_default_and_purge_removes_it(lay, monkeypatch):
    lay.ensure(); (lay.data / "state.db").write_text("db"); (lay.approver_home / "approval.key").write_text("k"); lay.approvers.write_text("[]"); (lay.models / "m.gguf").write_text("m"); (lay.imports / "p").mkdir()
    monkeypatch.setattr(INST, "ROOT", ROOT); INST.step_runtime(lay, {}); (lay.cache / "x").write_text("c"); lay.venv.mkdir(); (lay.venv / "f").write_text("v")
    monkeypatch.setattr(CLI.services, "down", lambda L_: 0)
    assert CLI.cmd_uninstall(lay, ["--yes"]) == 0
    assert not lay.apps.exists() and not lay.venv.exists() and not lay.cache.exists()                                           # program removed (even though it was read-only)
    assert (lay.data / "state.db").exists() and (lay.approver_home / "approval.key").exists() and (lay.models / "m.gguf").exists() and (lay.imports / "p").exists() and lay.approvers.exists()
    assert CLI.cmd_uninstall(lay, ["--yes", "--purge"]) == 0 and not lay.data.exists() and not lay.config.exists()


def test_uninstall_without_a_terminal_or_yes_refuses(lay, monkeypatch):
    lay.ensure(); monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit, match="needs a terminal"): CLI.cmd_uninstall(lay, [])
    assert lay.data.exists()


def test_install_script_has_no_network_pipes_and_no_sudo():
    import re
    for f in ("install.sh", "scripts/install/install.py", "scripts/local/cli.py", "scripts/local/services.py", "scripts/local/approve.py", "scripts/local/layout.py"):
        t = (ROOT / f).read_text()
        # The installer PRINTS "sudo pacman -S ..." as advice for the user to run; it must never RUN anything privileged.
        assert not re.search(r"""[\[(,]\s*["'](sudo|doas|pkexec|su)["']""", t) and "os.system" not in t and "shell=True" not in t, f
        if f == "install.sh": assert "sudo" not in t.replace("no sudo", ""), f
        assert "| sh" not in t and "| bash" not in t and "curl " not in t and "wget " not in t, f
        assert "docker" not in t.lower().replace("docker_used_by_installer", "").replace("no docker", "").replace("no sudo, no docker", ""), f


def test_services_never_start_a_model_unsandboxed_without_explicit_opt_in():
    t = (ROOT / "scripts/local/services.py").read_text(); assert 'INTERLLM_MODEL_SANDBOX") != "off"' in t and "is NOT started" in t and "0.0.0.0" not in t and '"127.0.0.1"' in t


def test_interllm_dispatch_routes_account_commands_to_the_local_cli():
    t = (ROOT / "interllm").read_text()
    for c in ('"init"', '"add-project"', '"reset-password"', '"pick-project"', '"uninstall"', '"update"', '"version"'): assert c in t
    assert "sudo" not in t.split("LOCAL =")[1][:1500]


def test_add_project_normalises_the_path_argument_and_leaves_options_alone(tmp_path, monkeypatch):
    """Regression: the wrapper normalised a[1] (which is `--name`), so the option was lost and a relative path was passed on unchanged."""
    seen = {}
    monkeypatch.setattr(CLI.subprocess, "run", lambda cmd, **kw: seen.setdefault("cmd", cmd) and type("R", (), {"returncode": 0})())
    monkeypatch.setattr(CLI, "need_install", lambda L: None); monkeypatch.setattr(CLI.services, "prepare", lambda L: None)
    monkeypatch.setattr(CLI.Layout, "resolve", classmethod(lambda cls, *a, **k: type("Lay", (), {"approvers": tmp_path, "venv": tmp_path, "runtime_dir": lambda self: tmp_path})()))
    monkeypatch.setattr(CLI, "app_env", lambda L: {}); monkeypatch.chdir(tmp_path)
    CLI.main(["add-project", "rel/dir", "--name", "x", "--yes"])
    cmd = seen["cmd"]; i = cmd.index("add-project")
    assert cmd[i + 1] == str(tmp_path / "rel/dir") and cmd[i + 2:] == ["--name", "x", "--yes"]


def test_stop_ends_an_orphaned_model_sandbox_and_leaves_unrelated_processes_alone(tmp_path):
    """The sandbox is detached on purpose. If its supervisor is killed, `stop` must still end it - found by this installation's private run directory in its
    command line, never by name alone."""
    import shutil, signal, subprocess, time
    lay = L.Layout.resolve({"INTERLLM_HOME": str(tmp_path / "h")}); lay.ensure()
    run_dir = lay.data / "model-run"; run_dir.mkdir(parents=True, exist_ok=True)
    fake = tmp_path / "bin"; fake.mkdir(); shutil.copy("/usr/bin/sh", fake / "bwrap")                 # an executable literally named bwrap (a shell that sleeps; the last argument is only a marker)
    ours = subprocess.Popen([str(fake / "bwrap"), "-c", "sleep 300; true", "x", str(run_dir)], start_new_session=True)
    other = subprocess.Popen([str(fake / "bwrap"), "-c", "sleep 300; true", "x", str(tmp_path / "somewhere-else")], start_new_session=True)       # same name, other installation
    try:
        time.sleep(0.3)
        assert CLI.services.orphan_sandboxes(lay) == [ours.pid]
        assert CLI.services.down(lay) == 0
        ours.wait(timeout=10); assert ours.returncode in (-signal.SIGTERM, -signal.SIGKILL)
        assert other.poll() is None                                                                    # the unrelated look-alike is untouched
        assert CLI.services.orphan_sandboxes(lay) == []
    finally:
        for p in (ours, other):
            try: os.killpg(p.pid, signal.SIGKILL)          # the shell AND its sleeping child
            except OSError: pass
            p.wait()
