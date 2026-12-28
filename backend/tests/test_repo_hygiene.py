"""Public-release hygiene: ignore rules really ignore private material, the secret scanner finds what it should (and never prints values), and the published file set is clean."""
import subprocess, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCAN = ROOT / "scripts" / "release" / "scan_secrets.py"


def ignored(path: str) -> bool:
    if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, capture_output=True).returncode != 0:
        pytest.skip("not a git checkout (for example an extracted release archive): .gitignore rules cannot be evaluated")
    return subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT).returncode == 0


@pytest.mark.parametrize("path", [".env", ".env.local", "config/prod.env", "id_rsa", "keys/server.pem", "a/approval.key", "x.testkey", "data/state.db", "state.db", "models/q.gguf", "data/models/q.gguf",
                                  "data/demo/credentials.json", "approvers.json", "originals.json", ".venv/bin/python", "frontend/node_modules/x/index.js", "frontend/dist/index.html", "__pycache__/x.pyc",
                                  "release/x.tar.gz", "backup.tar.gz", "run/model.sock", "api.pid", "logs/api.log", "snapshots/a/b", "workspaces/a/b", ".interllm-test-inst/x"])
def test_private_and_generated_paths_are_ignored(path): assert ignored(path), path


@pytest.mark.parametrize("path", [".env.example", "install.sh", "interllm", "README.md", "VERSION", "backend/app/main.py", "frontend/src/App.tsx", "scripts/install/install.py", ".gitignore", "backend/requirements.lock"])
def test_project_files_are_not_ignored(path): assert not ignored(path), path


def test_dockerignore_excludes_secrets_and_state():
    t = (ROOT / ".dockerignore").read_text()
    for needle in (".git", ".env", "data", ".venv", "node_modules"): assert needle in t, needle


def test_no_private_material_is_tracked_or_would_be_published():
    if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, capture_output=True).returncode != 0:
        pytest.skip("not a git checkout; the release builder runs this scan before packaging")
    r = subprocess.run([sys.executable, "-I", "-B", str(SCAN)], capture_output=True, text=True); assert r.returncode == 0, r.stdout[-1500:]


def run_scan(tmp_path, files: dict):
    repo = tmp_path / "r"; repo.mkdir(); (repo / "scripts/release").mkdir(parents=True); (repo / "backend").mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True); (repo / "scripts/release/scan_allow.json").write_text("{}")
    import shutil; shutil.copy(SCAN, repo / "scripts/release/scan_secrets.py"); shutil.copytree(ROOT / "backend/app", repo / "backend/app", ignore=shutil.ignore_patterns("__pycache__"))
    for k, v in files.items(): (repo / k).parent.mkdir(parents=True, exist_ok=True); (repo / k).write_text(v)
    return subprocess.run([sys.executable, "-I", "-B", str(repo / "scripts/release/scan_secrets.py")], capture_output=True, text=True, cwd=repo)


def test_scanner_finds_each_class_and_never_prints_the_value(tmp_path):
    secret = "AKIA" + "ABCDEFGHIJKLMNOP"; email = "someone.real" + "@" + "mailhost.test"; home = "/home/" + "alice/projects"
    r = run_scan(tmp_path, {"a.txt": f"key={secret}\n", "b.md": f"contact {email}\n", "c.py": f"P = '{home}'\n", "d.txt": "server 192.168.4.20\n", ".env": "X=1\n", "ok.md": "nothing here\n"})
    assert r.returncode == 1
    for needle in ("a.txt:1: credential-like", "b.md:1: e-mail", "c.py:1: personal home path", "d.txt:1: private network", ".env:0: protected path"): assert needle in r.stdout, r.stdout
    assert "ok.md" not in r.stdout and secret not in r.stdout and email not in r.stdout and "alice" not in r.stdout                  # locations and reasons only


def test_scanner_passes_a_clean_tree(tmp_path):
    r = run_scan(tmp_path, {"README.md": "Use `/home/user/project` and user@example.com.\n"}); assert r.returncode == 0, r.stdout


def test_public_docs_contain_no_credentials_or_personal_paths():
    for f in ROOT.glob("*.md"):
        t = f.read_text(); assert "/home/" not in t.replace("/home/user", "").replace("/home/you", ""), f.name


def test_sbom_cross_check_catches_a_wrong_version_and_a_missing_hash(tmp_path):
    import json, subprocess, sys
    root = Path(__file__).resolve().parents[2]
    sbom = {"components": [{"purl": "pkg:pypi/cryptography@0.0.1", "name": "cryptography", "version": "0.0.1", "scope": "required", "hashes": []},
                           {"purl": "pkg:pypi/not-installed-xyz@1", "name": "not-installed-xyz", "version": "1", "scope": "required", "hashes": [{"alg": "SHA-256", "content": "0" * 64}]}]}
    f = tmp_path / "s.json"; f.write_text(json.dumps(sbom))
    r = subprocess.run([sys.executable, "-I", "-B", str(root / "scripts/release/verify_sbom.py"), str(f), sys.executable], capture_output=True, text=True)
    assert r.returncode == 1 and "version mismatch cryptography" in r.stdout and "not installed" in r.stdout and "without a hash" in r.stdout
