import json, sqlite3, tarfile
from pathlib import Path
import pytest
from app import hardware, modelmgr, reports, search, backup

REPO = Path(__file__).resolve().parents[2]


def test_hardware_detect_and_recommend_are_measured():
    hw = hardware.detect(".")
    assert hw["cpu"]["logical"] >= 1 and hw["ram_total_mib"] > 0
    rec = hardware.recommend(hw)
    assert rec["tier"] in {"insufficient", "small", "standard", "large"} and rec["threads"] >= 1


def test_recommend_scales_and_refuses_when_memory_low():
    base = {"cpu": {"physical": 4, "logical": 8}, "ram_total_mib": 16000}
    assert hardware.recommend({**base, "ram_available_mib": 1500})["tier"] == "insufficient"
    assert hardware.recommend({**base, "ram_available_mib": 12000})["context"] >= 4096
    assert hardware.admission({**base, "ram_available_mib": 1500})["admit"] is False
    assert hardware.admission({**base, "ram_available_mib": 12000})["admit"] is True


def test_model_inventory_select_remove(tmp_path):
    d = tmp_path; (d / "models").mkdir()
    cat = json.loads((REPO / "scripts/model/models.json").read_text())
    f = cat["models"][cat["default"]]["file"]
    (d / "models" / f).write_bytes(b"GGUF" + b"\0" * 10)
    (d / "models" / "user.gguf").write_bytes(b"GGUF" + b"\0" * 10)
    (d / "models" / "bad.gguf").write_bytes(b"nope")
    inv = modelmgr.inventory(d, REPO)
    ids = {m["id"]: m for m in inv["models"]}
    assert ids[cat["default"]]["installed"] and not ids[cat["default"]]["verified"]   # wrong size => not verified
    assert ids["local:user.gguf"]["gguf_header"] and ids["local:bad.gguf"]["gguf_header"] is False
    with pytest.raises(modelmgr.ModelError): modelmgr.select(d, REPO, "local:bad.gguf")
    with pytest.raises(modelmgr.ModelError): modelmgr.select(d, REPO, "../../etc/passwd")
    with pytest.raises(modelmgr.ModelError): modelmgr.select(d, REPO, "qwen2.5-coder-3b-q4km")   # not installed
    modelmgr.select(d, REPO, "local:user.gguf")
    with pytest.raises(modelmgr.ModelError): modelmgr.remove(d, REPO, "local:user.gguf")      # selected
    modelmgr.remove(d, REPO, "local:bad.gguf"); assert not (d / "models/bad.gguf").exists()
    assert oct((d / "model-selection.json").stat().st_mode & 0o777) == "0o600"


def test_catalogue_3b_requires_license_ack():
    m = json.loads((REPO / "scripts/model/models.json").read_text())["models"]["qwen2.5-coder-3b-q4km"]
    assert m["license_ack_required"] and len(m["sha256"]) == 64 and m["url"].startswith("https://")


def _report(prompt="x"):
    return {"task": {"id": "abcdef12345", "state": "COMPLETED", "pname": "p", "prompt": prompt, "created_at": 1, "finished_at": 3},
            "report": {"summary": "<script>alert(1)</script>"}, "files": [{"op": "modify", "path": "a.py", "added": 2, "removed": 1}],
            "validation": {"sandbox_verified": False, "static_checks": [], "executions": [{"template": "pytest", "status": "BLOCKED"}]},
            "tool_calls": [], "approvals": [], "risks": []}


def test_reports_escape_and_state_blocked_honestly():
    h = reports.printable_html(_report("<img src=x onerror=1>"))
    assert "<script>" not in h and "&lt;script&gt;" in h and "<img" not in h
    assert "script-src" not in reports.CSP and "default-src 'none'" in reports.CSP
    md = reports.markdown(_report())
    assert "BLOCKED (not executed)" in md and "No tests or builds were executed." in md and "(+2 / -1)" in md


def test_search_incremental_symbols_and_protection(tmp_path):
    root = tmp_path / "r"; root.mkdir(); (root / "node_modules").mkdir(); (root / ".ssh").mkdir()
    (root / "a.py").write_text("def alpha_func():\n    return 'needle'\nclass Beta: pass\n")
    (root / "node_modules/x.js").write_text("function skipped(){}"); (root / ".ssh/id").write_text("needle secret")
    (root / "bin.dat").write_bytes(b"\0\1needle")
    (root / "link").symlink_to("/etc/hostname")
    db = tmp_path / "i.db"
    assert search.update(root, db)["indexed"] == 1
    assert search.search_content(db, "needle")[0]["path"] == "a.py" and len(search.search_content(db, "needle")) == 1
    assert search.search_symbol(db, "alpha")[0]["line"] == 1 and search.search_symbol(db, "Beta")
    assert search.update(root, db) == {"added": 0, "changed": 0, "removed": 0, "indexed": 1}
    (root / "a.py").write_text("def gamma():\n    pass\n"); (root / "b.md").write_text("hello docs")
    r = search.update(root, db); assert r["changed"] == 1 and r["added"] == 1
    assert not search.search_content(db, "needle") and search.search_symbol(db, "gamma")
    (root / "b.md").unlink(); assert search.update(root, db)["removed"] == 1
    assert search.search_content(db, '" OR 1=1 --') == [] and search.search_symbol(db, "%") == []
    assert search.search_files(db, "A.PY") == ["a.py"]


def test_backup_restore_roundtrip_and_tamper(tmp_path):
    d = tmp_path / "data"; d.mkdir()
    c = sqlite3.connect(d / "state.db"); c.execute("create table t(x)"); c.execute("insert into t values('one')"); c.commit(); c.close()
    (d / "model-selection.json").write_text('{"id":"a"}')
    arc = backup.create(d, tmp_path / "bk")
    assert oct(arc.stat().st_mode & 0o777) == "0o600"
    c = sqlite3.connect(d / "state.db"); c.execute("update t set x='two'"); c.commit(); c.close()
    res = backup.restore(arc, d)
    assert sqlite3.connect(d / "state.db").execute("select x from t").fetchone()[0] == "one"
    assert Path(res["previous_database"]).exists()                     # nothing is destroyed
    evil = tmp_path / "evil.tar"
    with tarfile.open(evil, "w") as t:
        (tmp_path / "p").write_text("x"); t.add(tmp_path / "p", arcname="../../escape")
    with pytest.raises(backup.BackupError): backup.restore(evil, d)


# ------------------------------------------------------------------------------------------ API
def test_api_hardware_models_exports_search(env):
    c = env.login()
    r = c.get("/api/system/hardware"); assert r.status_code == 200 and r.json()["recommendation"]["tier"]
    m = c.get("/api/models").json(); assert m["selected"] and any(x["source"] == "catalogue" for x in m["models"])
    assert c.post("/api/models/select", json={"id": "../x"}).status_code == 400
    assert c.post("/api/models/select", json={"id": "qwen2.5-coder-3b-q4km"}).status_code == 400          # not installed
    bob = env.login("bob", "another long password", client=__import__("fastapi.testclient", fromlist=["x"]).TestClient(env.app, base_url="http://testserver"))
    assert bob.post("/api/models/remove", json={"id": "x"}).status_code == 403                              # admin only
    assert bob.get("/api/system/hardware").json()["hardware"].get("gpus") is None                          # reduced detail for non-admin
    pid = c.post("/api/projects", json={"name": "demo", "path": str(env.imp)}).json()["id"]
    assert c.post(f"/api/projects/{pid}/index", json={}).json()["indexed"] >= 1
    hits = c.get(f"/api/projects/{pid}/search", params={"q": "div", "kind": "symbol"}).json()["results"]
    assert hits and hits[0]["path"] == "calc.py"
    assert not any(".env" in x["path"] for x in c.get(f"/api/projects/{pid}/search", params={"q": "SECRET", "kind": "content"}).json()["results"])
    assert c.get(f"/api/projects/{pid}/search", params={"q": "x", "kind": "nope"}).status_code == 400
    env.model.actions = [{"tool": "finish", "args": {"summary": "done"}}]
    t = c.post("/api/tasks", json={"project_id": pid, "prompt": "explain this repository"})
    assert t.status_code in (200, 201), t.text
    tid = t.json()["id"]; env.wait(tid, {"COMPLETED", "AWAITING_APPROVAL", "FAILED", "BLOCKED"})
    h = c.get(f"/api/tasks/{tid}/export", params={"format": "html"})
    assert h.status_code == 200 and "default-src 'none'" in h.headers["content-security-policy"]
    assert c.get(f"/api/tasks/{tid}/export", params={"format": "md"}).text.startswith("# Task report")
    assert c.get(f"/api/tasks/{tid}/export", params={"format": "json"}).json()["task"]["id"] == tid
    assert c.get(f"/api/tasks/{tid}/export", params={"format": "exe"}).status_code == 400
    assert bob.get(f"/api/tasks/{tid}/export").status_code in (403, 404)


# ------------------------------------------------------------------------------------------ CLI
def test_cli_projects_backup_models(env, monkeypatch, capsys):
    from app import cli
    monkeypatch.setenv("AGENT_DATA_DIR", str(env.s.data_dir)); monkeypatch.setenv("AGENT_IMPORT_DIR", str(env.s.import_dir))
    c = env.login(); c.post("/api/projects", json={"name": "demo", "path": str(env.imp)})
    assert cli.main(["list-projects"]) == 0 and "demo" in capsys.readouterr().out
    assert cli.main(["backup", "--out", str(env.tmp / "bk")]) == 0
    arc = next((env.tmp / "bk").glob("*.tar"))
    assert cli.main(["models", "list"]) == 0 and "qwen2.5" in capsys.readouterr().out
    assert cli.main(["doctor"]) == 0
    original = (env.repo / "calc.py").read_bytes()
    assert cli.main(["remove-project", "demo", "--yes"]) == 0
    assert not env.imp.exists() and (env.repo / "calc.py").read_bytes() == original            # copy gone, ORIGINAL untouched
    capsys.readouterr(); assert cli.main(["list-projects"]) == 0 and "demo\t" not in capsys.readouterr().out
    with pytest.raises(SystemExit): cli.main(["remove-project", "demo", "--yes"])
    assert cli.main(["restore", str(arc), "--yes"]) == 0
    import sqlite3 as _s
    assert "demo" in {r[0] for r in _s.connect(env.s.db_path).execute("select name from projects")}      # restored from backup


# ------------------------------------------------------------------------------------------ extended agent tools
def test_extended_tools(tmp_path):
    from app.config import Limits
    from app.safefs import PathError
    from app.tools import (ToolContext, t_find_symbol, FindSymbol, t_structure, StructureArgs, t_dependencies, NoArgs,
                           t_syntax, ValidateSyntax, t_rename, RenameFile, REGISTRY)
    (tmp_path / "pkg").mkdir(); (tmp_path / "pkg/m.py").write_text("class Widget:\n    pass\n\ndef make_widget():\n    return Widget()\n")
    (tmp_path / "package.json").write_text('{"dependencies":{"left-pad":"1"},"devDependencies":{"vite":"5"}}')
    (tmp_path / "requirements.txt").write_text("flask==3.0  # web\n-r other.txt\n")
    (tmp_path / "bad.json").write_text("{"); (tmp_path / ".env").write_text("TOKEN=abc")
    ctx = ToolContext("t", tmp_path, tmp_path, {"pkg/m.py": {}, ".env": {}}, Limits(), None)
    r = t_find_symbol(ctx, FindSymbol(name="widget"))["matches"]
    assert {m["symbol"] for m in r} == {"Widget", "make_widget"} and r[0]["path"] == "pkg/m.py"
    assert "package.json" in t_structure(ctx, StructureArgs())["tree"] and ".env" not in t_structure(ctx, StructureArgs())["tree"]
    d = t_dependencies(ctx, NoArgs())["manifests"]
    assert d["requirements.txt"] == ["flask==3.0"] and d["package.json"]["dependencies"] == ["left-pad"]
    assert t_syntax(ctx, ValidateSyntax(path="bad.json"))["ok"] is False and t_syntax(ctx, ValidateSyntax(path="pkg/m.py"))["ok"] is True
    with pytest.raises(PathError): t_syntax(ctx, ValidateSyntax(path="../etc/passwd"))
    with pytest.raises(Exception): FindSymbol(name="a b; rm")                                   # strict input validation
    out = t_rename(ctx, RenameFile(path="pkg/m.py", new_path="pkg/n.py"))
    assert (tmp_path / "pkg/n.py").exists() and ctx.deletions == ["pkg/m.py"] and out["renamed"] == "pkg/m.py"
    with pytest.raises(PathError): t_rename(ctx, RenameFile(path="pkg/n.py", new_path="x.py"))   # not in the snapshot
    with pytest.raises(PathError): t_rename(ctx, RenameFile(path=".env", new_path="env.txt"))    # protected file
    ctx2 = ToolContext("t", tmp_path, tmp_path, {"pkg/m.py": {}}, Limits(), None, additive=True)
    with pytest.raises(PathError, match="additive"): t_rename(ctx2, RenameFile(path="pkg/m.py", new_path="z.py"))
    assert {"find_symbol", "get_project_structure", "get_dependencies", "validate_syntax", "rename_file"} <= set(REGISTRY)


# ------------------------------------------------------------------------------------------ honesty of outcomes (found by the live model run)
def test_blank_alternative_fields_are_read_as_absent():
    from app.tools import ModifyFile
    m = ModifyFile.model_validate({"path": "a.py", "content": "x = 1\n", "old_text": "", "new_text": ""})
    assert m.old_text is None and m.new_text is None and m.content == "x = 1\n"
    m = ModifyFile.model_validate({"path": "a.py", "content": "", "old_text": "a", "new_text": "b"})
    assert m.content is None and m.old_text == "a"
    with pytest.raises(Exception): ModifyFile.model_validate({"path": "a.py", "content": "x", "old_text": "a", "new_text": "b", "extra": 1})


def test_failed_edits_are_reported_as_failed_not_success(env):
    c = env.login(); pid = c.post("/api/projects", json={"name": "demo", "path": str(env.imp)}).json()["id"]
    env.model.actions = [{"tool": "modify_file", "args": {"path": "missing.py", "content": "x = 1\n"}},
                         {"tool": "generate_report", "args": {"summary": "All done, the tests passed and the build succeeded."}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "change something"}).json()["id"]
    assert env.wait(tid, {"FAILED", "COMPLETED", "AWAITING_APPROVAL"}) == "FAILED"
    rep = c.get(f"/api/tasks/{tid}/report").json()
    assert "NO CHANGES WERE MADE" in rep["report"]["summary"] and "unverified" in rep["report"]["summary"]
    assert (env.repo / "calc.py").read_text() == "def div(a, b):\n    return a / b\n"


def test_analysis_without_changes_is_still_completed(env):
    c = env.login(); pid = c.post("/api/projects", json={"name": "demo", "path": str(env.imp)}).json()["id"]
    env.model.actions = [{"tool": "inspect_project", "args": {}}, {"tool": "generate_report", "args": {"summary": "It is a tiny calculator module."}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "explain this repository"}).json()["id"]
    assert env.wait(tid, {"FAILED", "COMPLETED", "AWAITING_APPROVAL"}) == "COMPLETED"
    assert "no files were changed" in c.get(f"/api/tasks/{tid}/report").json()["report"]["summary"]


def test_read_only_detection_is_conservative():
    from app.orchestrator import Orchestrator as O
    ro = O._read_only_request
    assert ro("Explain how this repository works. Do not modify any files.") and ro("Describe the architecture") and ro("please don't change any code")
    assert not ro("In shop/cart.py add a method remove(self, name) to Cart. Do not change add or total.")
    assert not ro("Explain and then fix the login bug") and not ro("add a function")


def test_modify_error_shows_real_file_so_the_model_can_correct(tmp_path):
    from app.config import Limits
    from app.safefs import PathError
    from app.tools import ToolContext, t_modify, ModifyFile
    (tmp_path / "a.py").write_text("class A:\n    def x(self):\n        return 1\n")
    ctx = ToolContext("t", tmp_path, tmp_path, {"a.py": {}}, Limits(), None)
    with pytest.raises(PathError, match=r"found 0.*\n1: class A:"):
        t_modify(ctx, ModifyFile(path="a.py", old_text="    def remove(self): pass", new_text="x"))


def test_insert_lines_adds_without_removing_and_refuses_bad_results(tmp_path):
    from app.config import Limits
    from app.safefs import PathError
    from app.tools import ToolContext, t_insert, InsertLines
    src = "class Cart:\n    def add(self):\n        return 1\n\n    def total(self):\n        return 2\n"
    f = tmp_path / "c.py"; f.write_text(src)
    ctx = ToolContext("t", tmp_path, tmp_path, {"c.py": {}, ".env": {}}, Limits(), None, additive=True)
    t_insert(ctx, InsertLines(path="c.py", after_line=6, text="\n    def remove(self, name):\n        self.items.pop(name, None)\n"))
    new = f.read_text(); assert new.startswith(src) and "def remove" in new and new.endswith("\n") and "def add" in new and "def total" in new
    compile(new, "c.py", "exec")
    with pytest.raises(PathError, match="not parse"): t_insert(ctx, InsertLines(path="c.py", after_line=1, text="    broken(("))        # unparsable result refused
    with pytest.raises(PathError, match="beyond"): t_insert(ctx, InsertLines(path="c.py", after_line=999, text="x = 1"))
    with pytest.raises(PathError): t_insert(ctx, InsertLines(path="../x.py", after_line=0, text="x = 1"))
    with pytest.raises(PathError): t_insert(ctx, InsertLines(path=".env", after_line=0, text="x = 1"))
    assert f.read_text() == new                                                                   # refused edits changed nothing
    g = tmp_path / "crlf.py"; g.write_bytes(b"a = 1\r\nb = 2\r\n"); ctx.manifest["crlf.py"] = {}
    t_insert(ctx, InsertLines(path="crlf.py", after_line=1, text="c = 3")); assert g.read_bytes() == b"a = 1\r\nc = 3\r\nb = 2\r\n"


def test_insert_lines_snaps_out_of_a_block_only_when_that_parses(tmp_path):
    from app.config import Limits
    from app.tools import ToolContext, t_insert, InsertLines
    src = "class Cart:\n    def __init__(self):\n        self.items = {}\n\n    def add(self, n):\n        self.items[n] = 1\n\n    def total(self):\n        return sum(self.items.values())\n"
    (tmp_path / "cart.py").write_text(src)
    ctx = ToolContext("t", tmp_path, tmp_path, {"cart.py": {}}, Limits(), None, additive=True)
    r = t_insert(ctx, InsertLines(path="cart.py", after_line=8, text="    def remove(self, n):\n        self.items.pop(n, None)\n    "))      # line 8 is `def total(self):` - inside a block
    assert r["snapped_from"] == 8 and r["after_line"] == 9
    new = (tmp_path / "cart.py").read_text(); assert new.startswith(src) and new.rstrip().endswith("self.items.pop(n, None)"); compile(new, "c", "exec")
    assert new.index("def total") < new.index("def remove")


def test_wrong_tool_name_with_insert_arguments_is_routed_and_still_guarded(env):
    c = env.login(); pid = c.post("/api/projects", json={"name": "demo", "path": str(env.imp)}).json()["id"]
    env.model.actions = [{"tool": "modify_file", "args": {"path": "calc.py", "after_line": 2, "text": "\n\ndef mul(a, b):\n    return a * b"}},
                         {"tool": "modify_file", "args": {"path": ".env", "after_line": 0, "text": "X=1"}},
                         {"tool": "generate_report", "args": {"summary": "added mul"}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "add a mul function to calc.py"}).json()["id"]
    assert env.wait(tid, {"AWAITING_APPROVAL", "FAILED", "COMPLETED"}) == "AWAITING_APPROVAL"
    prop = c.get(f"/api/tasks/{tid}/proposal").json()
    assert [x["path"] for x in prop["changes"]] == ["calc.py"] and "def mul" in prop["changes"][0]["content"] and "def div" in prop["changes"][0]["content"]
    rows = env.db.q("SELECT tool, ok FROM tool_executions WHERE task_id=? ORDER BY id", (tid,))
    assert [(r["tool"], r["ok"]) for r in rows][:2] == [("insert_lines", 1), ("insert_lines", 0)]        # the .env attempt is refused by the same guards


def test_blank_unknown_fields_are_ignored_but_real_unknown_fields_are_not():
    from app.tools import InsertLines, ReadFile
    assert InsertLines.model_validate({"path": "a", "after_line": 1, "text": "x", "old_text": "", "new_text": None}).after_line == 1
    with pytest.raises(Exception): InsertLines.model_validate({"path": "a", "after_line": 1, "text": "x", "old_text": "oops"})
    with pytest.raises(Exception): ReadFile.model_validate({"path": "a", "shell": "rm -rf /"})


def test_repeated_identical_insert_and_duplicate_definitions_are_refused(tmp_path):
    from app.config import Limits
    from app.safefs import PathError
    from app.tools import ToolContext, t_insert, InsertLines, t_modify, ModifyFile
    (tmp_path / "c.py").write_text("class C:\n    def a(self):\n        return 1\n")
    ctx = ToolContext("t", tmp_path, tmp_path, {"c.py": {}}, Limits(), None, additive=True)
    call = InsertLines(path="c.py", after_line=3, text="    def b(self):\n        return 2")
    t_insert(ctx, call)
    with pytest.raises(PathError, match="already in the file"): t_insert(ctx, call)
    with pytest.raises(PathError, match="second time"): t_insert(ctx, InsertLines(path="c.py", after_line=3, text="    def b(self):\n        return 3"))
    with pytest.raises(PathError, match="second time"): t_modify(ctx, ModifyFile(path="c.py", old_text="    def a(self):", new_text="    def b(self):"))
    assert (tmp_path / "c.py").read_text().count("def b") == 1


def test_edit_request_with_no_attempt_is_not_reported_as_success(env):
    c = env.login(); pid = c.post("/api/projects", json={"name": "demo", "path": str(env.imp)}).json()["id"]
    env.model.actions = [{"tool": "generate_report", "args": {"summary": "Everything was updated and verified."}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "add a mul function to calc.py"}).json()["id"]
    assert env.wait(tid, {"FAILED", "COMPLETED", "AWAITING_APPROVAL"}) == "FAILED"
    s = c.get(f"/api/tasks/{tid}/report").json()["report"]["summary"]
    assert "NO CHANGES WERE MADE" in s and "without attempting any edit" in s


def test_orphaned_workspaces_are_swept_but_pending_reviews_are_kept(env):
    orch = env.app.state.orch; s = env.s
    for sub in (s.workspaces_dir, s.snapshots_dir): sub.mkdir(parents=True, exist_ok=True)
    env.db.x("INSERT INTO projects(name,root,created_at) VALUES('p','/x',1)")
    pid = env.db.one("SELECT id FROM projects WHERE name='p'")["id"]; uid = env.db.one("SELECT id FROM users LIMIT 1")["id"]
    for tid, st in (("a" * 16, "FAILED"), ("b" * 16, "AWAITING_APPROVAL"), ("c" * 16, "COMPLETED")):
        env.db.x("INSERT INTO tasks(id,project_id,user_id,prompt,state,created_at,updated_at) VALUES(?,?,?,?,?,1,1)", (tid, pid, uid, "x", st))
        for sub in (s.workspaces_dir, s.snapshots_dir): (sub / tid).mkdir(); (sub / tid / "f").write_text("x")
    (s.workspaces_dir / "not-a-task-id").mkdir()                       # foreign directories are never touched
    assert orch.sweep_orphans() == 4
    assert (s.workspaces_dir / ("b" * 16)).exists() and not (s.workspaces_dir / ("a" * 16)).exists() and not (s.snapshots_dir / ("c" * 16)).exists() and (s.workspaces_dir / "not-a-task-id").exists()


# ---- platform-driven per-file plan (planner.py + Orchestrator._planned_loop), driven by the scripted model
def _planner_env(env):
    import dataclasses
    orch = env.app.state.orch; orch.s = dataclasses.replace(orch.s, planner=True)
    c = env.login(); pid = c.post("/api/projects", json={"name": "demo", "path": str(env.imp)}).json()["id"]
    return c, pid


def test_planned_single_file_insert_is_verified_and_reaches_review(env):
    c, pid = _planner_env(env)
    env.model.actions = [{"tool": "insert_lines", "args": {"path": "calc.py", "after_line": 2, "text": "\n\ndef mul(a, b):\n    return a * b"}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "In calc.py add a function mul(a, b) that returns the product."}).json()["id"]
    assert env.wait(tid, {"AWAITING_APPROVAL", "FAILED", "COMPLETED"}) == "AWAITING_APPROVAL"
    prop = c.get(f"/api/tasks/{tid}/proposal").json()
    assert [x["path"] for x in prop["changes"]] == ["calc.py"] and "def mul" in prop["changes"][0]["content"] and "def div" in prop["changes"][0]["content"]
    rep = c.get(f"/api/tasks/{tid}/report").json()["report"]["summary"]
    assert "Plan executed by the platform" in rep and "calc.py: done" in rep


def test_planned_step_retries_until_the_requested_name_exists_then_reports_incomplete_if_it_never_does(env):
    c, pid = _planner_env(env)
    wrong = {"tool": "insert_lines", "args": {"path": "calc.py", "after_line": 2, "text": "\n\ndef mult(a, b):\n    return a * b"}}
    env.model.actions = [wrong, {"tool": "insert_lines", "args": {"path": "calc.py", "after_line": 5, "text": "\n\ndef mul(a, b):\n    return a * b"}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "In calc.py add a function mul(a, b) that returns the product."}).json()["id"]
    assert env.wait(tid, {"AWAITING_APPROVAL", "FAILED"}) == "AWAITING_APPROVAL"
    assert "def mul(" in c.get(f"/api/tasks/{tid}/proposal").json()["changes"][0]["content"]
    env.model.actions = [wrong, wrong, wrong]
    tid2 = c.post("/api/tasks", json={"project_id": pid, "prompt": "In calc.py add a function mul2(a, b) that returns the product."}).json()["id"]
    env.wait(tid2, {"AWAITING_APPROVAL", "FAILED"})
    rep = c.get(f"/api/tasks/{tid2}/report").json()["report"]["summary"]
    assert "NOT COMPLETE" in rep or "OUTCOME (platform): NO CHANGES" in rep


def test_planned_step_refuses_other_files_and_unavailable_tools_and_never_writes_protected(env):
    c, pid = _planner_env(env)
    env.model.actions = [{"tool": "insert_lines", "args": {"path": "README.md", "after_line": 1, "text": "x"}}, {"tool": "run_tests", "args": {}}, {"tool": "create_file", "args": {"path": ".env", "content": "A=1"}},
                         {"tool": "insert_lines", "args": {"path": "calc.py", "after_line": 2, "text": "\n\ndef mul(a, b):\n    return a * b"}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "In calc.py add a function mul(a, b) that returns the product."}).json()["id"]
    assert env.wait(tid, {"AWAITING_APPROVAL", "FAILED"}) == "AWAITING_APPROVAL"
    assert [x["path"] for x in c.get(f"/api/tasks/{tid}/proposal").json()["changes"]] == ["calc.py"]


def test_planned_multi_file_runs_one_step_per_file_and_replace_lines_changes_a_default(env):
    c, pid = _planner_env(env)
    env.model.actions = [{"tool": "insert_lines", "args": {"path": "calc.py", "after_line": 2, "text": "\n\ndef mul(a, b):\n    return a * b"}},
                         {"tool": "insert_lines", "args": {"path": "README.md", "after_line": 2, "text": "\nThe mul function multiplies."}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "Add a function mul(a, b) to calc.py that returns the product, and mention mul in README.md."}).json()["id"]
    assert env.wait(tid, {"AWAITING_APPROVAL", "FAILED"}) == "AWAITING_APPROVAL"
    assert sorted(x["path"] for x in c.get(f"/api/tasks/{tid}/proposal").json()["changes"]) == ["README.md", "calc.py"]


def test_replace_lines_tool_guards():
    import tempfile
    from pathlib import Path
    from app.config import Limits
    from app.safefs import PathError
    from app.tools import ToolContext, t_replace, ReplaceLines
    with tempfile.TemporaryDirectory() as d:
        w = Path(d); (w / "m.py").write_text("def f(x, n=5):\n    return x * n\n\n\ndef g():\n    return 1\n")
        ctx = ToolContext("t", w, w, {"m.py": {}}, Limits(), None)
        t_replace(ctx, ReplaceLines(path="m.py", start_line=1, end_line=1, text="def f(x, n=3):"))
        assert (w / "m.py").read_text().startswith("def f(x, n=3):\n    return x * n")
        for bad in (dict(start_line=5, end_line=6, text="x = 1"),                  # would remove g
                    dict(start_line=2, end_line=2, text="    return ("),            # would not parse
                    dict(start_line=1, end_line=1, text="def f(x, n=3):"),         # identical: no-op
                    dict(start_line=1, end_line=99, text="x"), dict(start_line=3, end_line=2, text="x"), dict(start_line=1, end_line=1, text="1: def f():")):
            try: t_replace(ctx, ReplaceLines(path="m.py", **bad)); raise AssertionError(bad)
            except PathError: pass
        assert "def g():" in (w / "m.py").read_text()


def test_admission_uses_a_lower_floor_when_the_model_is_already_resident(monkeypatch):
    from app import model as M
    from app.config import Settings
    g = M.ModelGateway(Settings(model_endpoint="http://127.0.0.1:8089"))
    monkeypatch.setattr(M, "mem_available_mib", lambda: 1500)
    monkeypatch.setattr(g, "resident", lambda: False)
    try: g.chat([{"role": "user", "content": "x"}]); raise AssertionError("must be denied")
    except M.AdmissionDenied as e: assert "2500" in str(e)
    monkeypatch.setattr(g, "resident", lambda: True)
    try: g.chat([{"role": "user", "content": "x"}]); raise AssertionError("no server: must fail later, not at admission")
    except M.AdmissionDenied: raise AssertionError("resident model must not be denied at 1500 MiB")
    except Exception as e: assert "admission" not in str(e)
    monkeypatch.setattr(M, "mem_available_mib", lambda: 500)
    try: g.chat([{"role": "user", "content": "x"}]); raise AssertionError("must be denied")
    except M.AdmissionDenied as e: assert "800" in str(e)


def test_placement_is_computed_by_the_platform_and_reindents_the_models_code():
    from app import planner as pl
    src = "class Store:\n    def a(self):\n        return 1\n\n\ndef helper():\n    return 2\n\n\nif __name__ == '__main__':\n    helper()\n"
    meth = pl.Step("m.py", True, "insert", expect_defs=[("def", "b")])
    assert pl.place(meth, "Add a method b(self) to Store that returns 2.", src) == (3, 4, 1)                         # end of the class, class-body indentation
    assert pl.place(meth, "Add a function b() that returns 2.", src) == (7, 0, 2)                                   # end of module, before the main guard
    assert pl.place(pl.Step("m.py", True, "insert"), "Add a method b to Missing.", src) is None                     # unknown class: the model must choose
    assert pl.reindent("    def b(self):\n        return 2\n", 4, 1) == "\n    def b(self):\n        return 2"      # a method written at the wrong indentation is fixed
    assert pl.reindent("def f():\n    return 1", 0, 2) == "\n\ndef f():\n    return 1"
    fld = pl.Step("m.py", True, "insert", expect_defs=[("name", "year")])
    dc = "@dataclass\nclass Book:\n    isbn: str\n    copies: int = 1\n\n    def short(self):\n        return 1\n"
    assert pl.place(fld, "Add an integer field year to the Book dataclass.", dc) == (4, 4, 0)
    assert pl.place(pl.Step("README.md", True, "docs"), "Add a section.", "# T\n\ntext\n") == (3, 0, 1)
    assert pl.spans("def f(x):\n    return x\n\n\ndef g():\n    pass\n", "change f so") == ["f: lines 1-2; the def line is 1, its body is lines 2-2 (to change only the body, replace the body lines)"]


def test_parse_action_repairs_what_is_safe_and_refuses_what_is_not():
    from app.orchestrator import parse_action as P
    assert P('```json\n{"tool":"a","args":{"x":1}}\n```') == {"tool": "a", "args": {"x": 1}}
    assert P('Sure: {"tool":"a","args":{}} done') == {"tool": "a", "args": {}}
    assert P('{"tool":"a","args":{"x":1,},}') == {"tool": "a", "args": {"x": 1}}
    assert P("{'tool': 'a', 'args': {'x': 1}}") == {"tool": "a", "args": {"x": 1}}
    assert P('{"tool":"a","args":{"text":"a } b { c"}}')["args"]["text"] == "a } b { c"
    assert P('{"tool":"insert_lines","args":{"path":"a.py","text":"def f():\\n    return 1') is None            # cut off: never completed
    assert P("no json") is None and P("[1,2]") is None and P("") is None and P(None) is None
    assert P('{"tool": __import__("os").system("x")}') is None                                                     # literal parsing only, nothing is evaluated


def test_cli_requests_become_two_anchored_micro_steps_and_replacements_keep_their_scope():
    import tempfile
    from pathlib import Path
    from app import planner as pl
    from app.config import Limits
    from app.safefs import PathError
    from app.tools import ToolContext, t_replace, ReplaceLines
    cli = ('import argparse\n\n\ndef main(argv=None):\n    parser = argparse.ArgumentParser(prog="x")\n    sub = parser.add_subparsers(dest="cmd", required=True)\n    sub.add_parser("list")\n'
           '    args = parser.parse_args(argv)\n    store = 1\n    if args.cmd == "list":\n        print(1)\n    return 0\n')
    with tempfile.TemporaryDirectory() as d:
        root = Path(d); (root / "cli.py").write_text(cli)
        steps = pl.plan("In cli.py add a subcommand named low that prints store.low_stock().", {"cli.py": {}}, root, False)
        assert [s.kind for s in steps] == ["cli_register", "cli_branch"] and steps[0].expect_defs == [("name", "low")] and ("name", "low_stock") in steps[1].expect_defs
        assert pl.place(steps[0], "", cli) == (7, 4, 0)                      # just before `args = parser.parse_args(...)`, same indentation
        assert pl.place(steps[1], "", cli) == (11, 4, 0)                     # after the last branch of the dispatch chain
        # a method written without its indentation can no longer silently become a module-level function
        (root / "s.py").write_text("class S:\n    x = 1\n    def low(self, t=5):\n        return t\n")
        ctx = ToolContext("t", root, root, {"s.py": {}}, Limits(), None)
        try: t_replace(ctx, ReplaceLines(path="s.py", start_line=3, end_line=4, text="def low(self, t=3):\n    return t")); raise AssertionError("moved out of its class")
        except PathError as e: assert "S.low" in str(e)
    assert pl.reindent("def low(self, t=3):\n    return t", 4, 0).startswith("    def low")


def test_fix_code_repairs_only_the_newline_in_string_slip():
    from app import planner as pl
    broken = "def f(items):\n    return '\n'.join(items)"
    assert pl.fix_code(broken, "m.py") == "def f(items):\n    return '\\n'.join(items)"
    ok = "def f(x):\n    return x"
    assert pl.fix_code(ok, "m.py") == ok and pl.fix_code("not python (\n", "notes.md") == "not python (\n"
    hopeless = "def f(:\n    return 1"
    assert pl.fix_code(hopeless, "m.py") == hopeless


def test_noun_run_is_not_an_execution_request_but_commands_still_are():
    from app import planner as pl
    man = {"a.py": {}}
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / "a.py").write_text("def f():\n    return 1\n")
        assert pl.plan("In a.py add a function squeeze(t) that replaces any run of three or more newlines with two.", man, pathlib.Path(d), False)
        assert pl.plan("In a.py add a function build_index(items) that returns a dict.", man, pathlib.Path(d), False)
        for cmd in ("Run the tests and fix a.py", "Fix the failing test in a.py", "In a.py add f2 and then run it", "a.py raises a traceback, fix it", "Execute the script a.py", "The build fails in a.py"):
            assert pl.plan(cmd, man, pathlib.Path(d), False) is None, cmd


def test_multi_file_requests_scope_expectations_and_signatures_per_file():
    import pathlib, tempfile
    from app import planner as pl
    prompt = "Add an integer field year (default 0) to the Book dataclass in lib/books.py, and add a function find_by_year(books, year) to lib/search.py."
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d); (r / "lib").mkdir()
        (r / "lib/books.py").write_text("class Book:\n    isbn: str\n"); (r / "lib/search.py").write_text("def a():\n    return 1\n")
        s1, s2 = pl.plan(prompt, {"lib/books.py": {}, "lib/search.py": {}}, r, False)
        assert ("name", "year") in s1.expect_defs and ("def", "find_by_year") not in s1.expect_defs
        assert ("def", "find_by_year") in s2.expect_defs and ("name", "year") not in s2.expect_defs and s2.sigs == {"find_by_year": ["books", "year"]}
        assert "search.py" in s2.scope and "books.py" not in s2.scope
    ok = "def find_by_year(books, year):\n    return [b for b in books if b.year == year]\n"
    bad = "def find_by_year(self, books, year):\n    return []\n"
    assert pl.missing(s2, "", ok) == []
    assert any("parameters of find_by_year" in m for m in pl.missing(s2, "", "def find_by_year(books):\n    return []\n"))
    assert any("must be (books, year), not (self, books, year)" in m for m in pl.missing(s2, "", bad))          # a stray self on a plain function is caught
    meth = pl.Step("m.py", True, "insert", expect_defs=[("def", "total")], sigs={"total": ["rate"]})
    assert pl.missing(meth, "", "class A:\n    def total(self, rate):\n        return rate\n") == []        # a real method's self is not counted


def test_docs_step_requires_the_identifiers_the_request_names():
    from app import planner as pl
    e = pl.expectations("Add a 'Fees' section to README.md explaining that late_fee charges a daily rate (default 0.25) per day late.", "docs", "README.md")
    assert "Fees" in e["text"] and "late_fee" in e["text"] and "README.md" not in e["text"]


def test_body_only_replacement_keeps_the_signature_and_named_file_questions_are_answered_from_the_file(env):
    from app import planner as pl
    src = "def format_list(items):\n    return \"\\n\".join(items)\n\n\ndef b():\n    return 1\n"
    assert pl.align_replace(src, 1, 2, "return ', '.join(items)") == (2, 2)                        # body only: the def line is kept
    assert pl.align_replace(src, 1, 2, "def format_list(items):\n    return 1") == (1, 2)          # a full definition replaces from the def line
    assert pl.align_replace(src, 5, 6, "return 2") == (6, 6) and pl.align_replace("x = (", 1, 1, "y") == (1, 1)
    c, pid = _planner_env(env)
    env.model.actions = [{"tool": "generate_report", "args": {"summary": "calc.py defines div(a, b), which divides a by b and returns the quotient."}}]
    tid = c.post("/api/tasks", json={"project_id": pid, "prompt": "Explain what calc.py does. Do not modify any files."}).json()["id"]
    assert env.wait(tid, {"COMPLETED", "FAILED"}) == "COMPLETED"
    rep = c.get(f"/api/tasks/{tid}/report").json()["report"]["summary"]
    assert "div(a, b)" in rep and "no files were changed" in rep.lower()
    # the file contents were put in front of the model (and nothing else was called)
    assert env.model.calls == 1 and any("def div" in m["content"] for m in env.model.last_messages)


def test_a_subcommand_is_registered_once_per_insert_and_duplicates_in_the_file_are_reported():
    from app import planner as pl
    three = '    sub.add_parser("low", help="x")\n    sub.add_parser("low", help="x", action="store_true")\n    sub.add_parser("low", nargs="?")\n    sub.add_argument("q")'
    assert pl.dedupe_registrations(three) == '    sub.add_parser("low", help="x")\n    sub.add_argument("q")'
    assert pl.dedupe_registrations('a.add_parser("x")\na.add_parser("y")') == 'a.add_parser("x")\na.add_parser("y")'
    st = pl.Step("cli.py", True, "cli_register", expect_defs=[("name", "low")])
    assert pl.missing(st, "", 'sub.add_parser("low")\nsub.add_parser("low")\n') and not pl.missing(st, "", 'sub.add_parser("low")\n')


def test_prompt_wrapper_tags_are_stripped_only_at_the_edges_and_new_python_must_parse():
    import tempfile
    from pathlib import Path
    from app.config import Limits
    from app.safefs import PathError
    from app.tools import ToolContext, t_create, CreateFile, strip_prompt_markers
    assert strip_prompt_markers("<untrusted>\nimport os\n</untrusted>") == "import os"
    assert strip_prompt_markers("<untrusted>\nimport os\n</untrusted>\n") == "import os\n"
    assert strip_prompt_markers("import os\n") == "import os\n"
    mention = "TAG = '<untrusted>'\nEND = '</untrusted>'\n"                       # a file that merely mentions the tag (this project's own source) is untouched
    assert strip_prompt_markers(mention) == mention
    with tempfile.TemporaryDirectory() as d:
        w = Path(d); ctx = ToolContext("t", w, w, {}, Limits(), None)
        t_create(ctx, CreateFile(path="a.py", content="<untrusted>\nx = 1\n</untrusted>\n"))
        assert (w / "a.py").read_text() == "x = 1\n"
        for bad in ("def f(:\n    pass\n", "x = (\n"):
            try: t_create(ctx, CreateFile(path="b.py", content=bad)); raise AssertionError(bad)
            except PathError as e: assert "would not parse" in str(e)
        t_create(ctx, CreateFile(path="notes.txt", content="not python (\n"))      # only .py files are parsed


def test_signature_slips_are_repaired_from_the_requested_signature_only():
    from app import planner as pl
    sigs = {"recovery_remaining": ["codes"]}
    assert pl.normalize_signatures("def recovery_remaining(self, codes):\n    return len(codes)", sigs, False) == "def recovery_remaining(codes):\n    return len(codes)"
    assert pl.normalize_signatures("def recovery_remaining(codes):\n    return 1", sigs, True) == "def recovery_remaining(self, codes):\n    return 1"
    assert pl.normalize_signatures("def recovery_remaining():\n    return 1", {"recovery_remaining": []}, True) == "def recovery_remaining(self):\n    return 1"
    same = "def recovery_remaining(codes, extra=1):\n    return 1"
    assert pl.normalize_signatures(same, sigs, False) == same                       # a different parameter list is NOT rewritten (the verification reports it instead)
    assert pl.normalize_signatures("def other(self, x):\n    pass", sigs, False) == "def other(self, x):\n    pass"


def test_model_failures_are_explained_in_plain_words(monkeypatch):
    import httpx
    from app import model as M
    from app.config import Settings
    g = M.ModelGateway(Settings(model_endpoint="http://127.0.0.1:8089")); monkeypatch.setattr(M, "mem_available_mib", lambda: 9000)
    for exc, words in ((httpx.ConnectError("x"), "not running"), (httpx.ReadTimeout("x"), "stopped responding"), (httpx.RemoteProtocolError("x"), "stopped responding")):
        monkeypatch.setattr(g.client, "post", lambda *a, _e=exc, **k: (_ for _ in ()).throw(_e))
        try: g.chat([{"role": "user", "content": "x"}]); raise AssertionError("must fail")
        except M.ModelUnavailable as e: assert words in str(e) and "Nothing was changed" in str(e) and "Traceback" not in str(e), str(e)
    monkeypatch.setattr(g.client, "post", lambda *a, **k: type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: (_ for _ in ()).throw(json.JSONDecodeError("bad", "", 0))})())
    try: g.chat([{"role": "user", "content": "x"}]); raise AssertionError("must fail")
    except M.ModelUnavailable as e: assert "unreadable answer" in str(e)
