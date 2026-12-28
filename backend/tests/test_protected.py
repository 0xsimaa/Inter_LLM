"""Central file-access policy (app/protected.py): names, contents, redaction, and the end-to-end guarantee that protected data never reaches imports, workspaces,
model context, task events, reports or exports. All 'secrets' below are synthetic placeholders assembled at run time."""
import json, os
import pytest
from app import protected as P, snapshots
from app.config import Limits
from app.safefs import PathError, clean_rel, read_text
from test_api import reg, submit

PEM = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIBOgIBAAJBAKfakefakefakefake\n-----END " + "RSA PRIVATE KEY-----\n"
AWS = "AKIA" + "IOSFODNN7EXAMPLE"
GH = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
MARK = "ZZMARK9f3a1c2e"


@pytest.mark.parametrize("rel", [
    ".ssh/id_rsa", ".ssh/config", "a/.ssh/known_hosts", ".aws/credentials", ".aws/config", ".gnupg/pubring.kbx", ".kube/config", ".azure/accessTokens.json", ".docker/config.json",
    "x/.docker/config.json", ".git/config", "sub/.git/hooks/pre-commit", ".env", ".env.local", ".env.production", "app/.ENV", "credentials.json", "Credentials.JSON", "id_rsa", "id_ed25519",
    "keys/server.pem", "tls/site.key", "a.p12", "a.pfx", "vault.kdbx", "token.json", "approvers.json", "data/app.db", "x.sqlite3", "m.gguf", "w.safetensors", "run.token", "demo.testkey",
    ".mozilla/firefox/p/logins.json", ".config/google-chrome/Default/Login Data", ".config/gcloud/credentials.db", ".password-store/a.gpg", ".netrc", ".npmrc", ".pypirc", ".interllm/x",
    "terraform.tfstate", "secrets.yaml", ".git-credentials", "prod.tfvars"])
def test_protected_names(rel):
    assert P.is_protected(rel), rel
    with pytest.raises(PathError): clean_rel(rel)                              # and the single path validator enforces it everywhere


@pytest.mark.parametrize("rel", ["README.md", "src/app.py", ".env.example", ".env.sample", "docs/ssh-guide.md", "keys.md", "src/credentials_helper.py", "env/main.tf", ".gitignore", ".github/workflows/ci.yml",
                                 "src/token_utils.py", "public.pub", "id_rsa.pub", "tests/data/sample.json"])
def test_ordinary_names_stay_visible(rel):
    assert not P.is_protected(rel), P.path_reason(rel); clean_rel(rel)


def test_operator_exclusions_extend_but_cannot_remove_builtin_rules(monkeypatch):
    monkeypatch.setenv("AGENT_EXTRA_PROTECTED", "internal/*, *.corp, notes/private-*")
    assert P.is_protected("internal/plan.md") and P.is_protected("x/y.corp") and P.is_protected("notes/private-a.txt") and not P.is_protected("notes/public.txt")
    monkeypatch.setenv("AGENT_EXTRA_PROTECTED", "")                                # there is no setting that disables a built-in rule
    assert P.is_protected(".env") and P.is_protected("a/.ssh/id_rsa")
    assert P.path_reason("z/custom.cfg", extra=["*.cfg"])


@pytest.mark.parametrize("text,what", [(PEM, "private key block"), (f"aws_key = '{AWS}'\n", "aws access key id"), (f"token {GH}\n", "github token"),
                                       ("password = 'hunter2hunter2hunter2'\n", "assigned credential"), ("DATABASE=postgres://svc:pa55word@db.internal/app\n", "url credentials"),
                                       ("Authorization: " + ".".join(["eyJ" + "hbGciOiJIUzI1NiJ9", "eyJ" + "zdWIiOiIxMjM0NTY3ODkw", "abcdefghijklmnop"]), "bearer/jwt")])
def test_credential_content_is_detected_and_redacted(text, what):
    assert P.content_reason(text) == what
    red = P.redact("before " + text + " after")
    assert "REDACTED" in red and AWS not in red and GH not in red and "hunter2hunter2" not in red and "pa55word" not in red and "MIIBOgIBAAJBAK" not in red
    assert P.redact(red) == red                                                  # idempotent


def test_ordinary_code_is_not_flagged():
    for t in ("def password_ok(p):\n    return len(p) > 8\n", "password = input()\n", "API_KEY = os.environ['API_KEY']\n", "# set your token here: TOKEN=<your token>\n", "url = 'https://example.org/docs'\n"):
        assert P.content_reason(t) is None, t


def test_redact_obj_blanks_secret_named_fields_and_nested_values():
    o = P.redact_obj({"password": "hunter2hunter2", "ok": "fine", "nested": [{"msg": f"key {AWS}"}], "n": 3})
    assert "hunter2" not in json.dumps(o) and AWS not in json.dumps(o) and o["ok"] == "fine" and o["n"] == 3


def test_snapshots_and_imports_exclude_protected_names_and_contents(tmp_path):
    src = tmp_path / "p"; (src / "app").mkdir(parents=True); (src / ".ssh").mkdir(); (src / ".docker").mkdir()
    (src / "app" / "main.py").write_text("print(1)\n"); (src / ".env").write_text(f"X={MARK}\n"); (src / ".ssh" / "id_rsa").write_text(PEM)
    (src / ".docker" / "config.json").write_text('{"auths":{}}'); (src / "app" / "notes.txt").write_text("deploy key:\n" + PEM + MARK)
    (src / "app" / "cfg.yaml").write_text(f"aws: {AWS}\n"); (src / ".env.example").write_text("X=\n")
    man, skipped, _ = snapshots.scan_tree(src, Limits())
    assert sorted(man) == [".env.example", "app/main.py"], sorted(man)
    why = {s["path"]: s["reason"] for s in skipped}
    assert "credential content" in why["app/notes.txt"] and "credential content" in why["app/cfg.yaml"] and ".env" in why
    snap = tmp_path / "snap"; snapshots.create_snapshot(src, snap, Limits())
    assert not [p for p in snap.rglob("*") if p.is_file() and MARK in p.read_text(errors="ignore")]


def test_read_text_refuses_credential_content_even_with_an_innocent_name(tmp_path):
    f = tmp_path / "innocent.txt"; f.write_text("hello\n" + PEM); os.chmod(f, 0o600)
    with pytest.raises(PathError, match="protected content"): read_text(f, 10_000)
    g = tmp_path / "fine.txt"; g.write_text("hello\n"); assert read_text(g, 100) == "hello\n"


def test_runner_upload_set_excludes_protected_files(tmp_path):
    from app.runner_client import scan_files
    w = tmp_path / "w"; (w / ".aws").mkdir(parents=True); (w / "ok.py").write_text("x=1\n"); (w / ".aws" / "credentials").write_text("x"); (w / "n.txt").write_text(PEM); (w / ".env").write_text("A=1")
    assert [r[0] for r in scan_files(w)] == ["ok.py"]


# ---------------------------------------------------------------------------------------------- scenario: protected files never leak anywhere
def test_protected_material_never_reaches_model_events_reports_review_or_exports(env):
    (env.repo / ".ssh").mkdir(); (env.repo / ".ssh" / "id_rsa").write_text(PEM + MARK); (env.repo / "credentials.json").write_text(f'{{"k": "{MARK}"}}')
    (env.repo / "deploy.txt").write_text("how to deploy\n" + PEM + MARK + "\n"); (env.repo / "settings.py").write_text(f"AWS = '{AWS}'  # {MARK}\nDEBUG = True\n")
    (env.repo / ".env").write_text(f"SECRET={MARK}\n")
    env.pub.import_source(env.src["id"], env.imp)
    assert not [p for p in env.imp.rglob("*") if p.is_file() and MARK in p.read_text(errors="ignore")]            # nothing protected was even imported
    env.login(); pid = reg(env)
    actions = [{"tool": "inspect_project", "args": {}}, {"tool": "read_file", "args": {"path": ".env"}}, {"tool": "read_file", "args": {"path": ".ssh/id_rsa"}},
               {"tool": "read_file", "args": {"path": "credentials.json"}}, {"tool": "read_file", "args": {"path": "deploy.txt"}}, {"tool": "read_file", "args": {"path": "settings.py"}},
               {"tool": "search_files", "args": {"query": "SECRET"}}, {"tool": "search_files", "args": {"query": "DEBUG"}}, {"tool": "search_files", "args": {"query": "BEGIN"}},
               {"tool": "generate_report", "args": {"summary": "Looked for secrets in settings."}}]
    tid = submit(env, pid, actions, "analyze this project")
    env.wait(tid, {"COMPLETED", "AWAITING_APPROVAL", "FAILED"})
    blob = {"events": json.dumps(env.c.get(f"/api/tasks/{tid}/events").json()), "report": json.dumps(env.c.get(f"/api/tasks/{tid}/report").json()),
            "review": json.dumps(env.c.get(f"/api/tasks/{tid}/review").json()), "task": json.dumps(env.c.get(f"/api/tasks/{tid}").json()),
            "model": json.dumps(env.model.last_messages),
            "db_events": json.dumps([dict(r) for r in env.db.q("SELECT * FROM task_events")]), "db_audit": json.dumps([dict(r) for r in env.db.q("SELECT * FROM audit_events")]),
            "db_tools": json.dumps([dict(r) for r in env.db.q("SELECT * FROM tool_executions")]), "db_art": json.dumps([dict(r) for r in env.db.q("SELECT * FROM artifacts")])}
    for where, text in blob.items():
        for needle in (MARK, AWS, "MIIBOgIBAAJBAK", "BEGIN RSA PRIVATE"): assert needle not in text, (where, needle)
    blocked = [r for r in env.db.q("SELECT ok FROM tool_executions WHERE task_id=? AND tool='read_file'", (tid,))]
    assert blocked and all(r["ok"] == 0 for r in blocked[:4])                                                      # every read of protected material was refused
