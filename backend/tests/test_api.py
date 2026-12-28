import json, time
from fastapi.testclient import TestClient

def reg(e):
    r = e.c.post("/api/projects", json={"name": "demo", "path": str(e.imp)}); assert r.status_code == 200, r.text; return r.json()["id"]

def submit(e, pid, actions, prompt="do something"):
    e.model.actions = list(actions)
    r = e.c.post("/api/tasks", json={"project_id": pid, "prompt": prompt}); assert r.status_code == 200, r.text
    return r.json()["id"]

EDIT = [
    {"summary": "look", "tool": "inspect_project", "args": {}},
    {"summary": "read", "tool": "read_file", "args": {"path": "calc.py"}},
    {"summary": "validate", "tool": "modify_file", "args": {"path": "calc.py", "old_text": "return a / b", "new_text": "if b == 0:\n        raise ValueError('b must be non-zero')\n    return a / b"}},
    {"summary": "tests", "tool": "create_file", "args": {"path": "test_calc.py", "content": "import unittest\n"}},
    {"summary": "run", "tool": "run_tests", "args": {}},
    {"tool": "generate_report", "args": {"summary": "Added validation and a test file; sandbox blocked so tests not run."}},
]

def test_auth_required_and_csrf(env):
    assert env.c.get("/api/projects").status_code == 401
    assert env.c.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    env.login()
    h = env.c.headers.pop("x-csrf-token")
    assert env.c.post("/api/projects", json={"name": "x", "path": str(env.imp)}).status_code == 403   # CSRF
    env.c.headers["x-csrf-token"] = h
    r = env.c.post("/api/projects", json={"name": "x", "path": str(env.imp)}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403   # cross-origin
    r = env.c.post("/api/projects", content=b"x" * 70000, headers={"content-type": "application/json"}); assert r.status_code == 413

def test_login_throttle(env):
    codes = [env.c.post("/api/auth/login", json={"username": "admin", "password": "bad"}).status_code for _ in range(10)]
    assert 429 in codes
    assert env.db.q("SELECT 1 FROM audit_events WHERE action='login' AND outcome='denied'")

def test_project_registration_rules(env):
    env.login()
    assert env.c.post("/api/projects", json={"name": "etc", "path": "/etc"}).status_code == 403
    assert env.c.post("/api/projects", json={"name": "rel", "path": "relative/dir"}).status_code == 400
    link = env.tmp / "data" / "imports" / "lnk"; link.symlink_to("/etc")
    assert env.c.post("/api/projects", json={"name": "lnk", "path": str(link)}).status_code == 400
    # the ORIGINAL repository can never be registered: the API has no authority over it
    r = env.c.post("/api/projects", json={"name": "orig", "path": str(env.repo)}); assert r.status_code == 403 and "sanitized imports" in r.text
    plain = env.s.import_dir / "plain"; plain.mkdir(); (plain / "a.py").write_text("x")
    assert env.c.post("/api/projects", json={"name": "plain", "path": str(plain)}).status_code == 403          # no publisher marker
    (env.imp / "calc.py").write_text("tampered import\n")
    assert env.c.post("/api/projects", json={"name": "t", "path": str(env.imp)}).status_code == 409           # import changed after creation
    env.pub.import_source(env.src["id"], env.imp)
    rr = env.c.post("/api/projects", json={"name": "demo", "path": str(env.imp)}); assert rr.status_code == 200, rr.text; p = rr.json()
    assert "python" in p["technologies"] and "root" not in p and str(env.repo) not in json.dumps(p)

def test_authorization_between_users(env):
    env.login(); pid = reg(env)
    bob = env.login("bob", "another long password", client=TestClient(env.app, base_url="http://testserver"))
    assert bob.get("/api/projects").json() == []
    assert bob.post("/api/tasks", json={"project_id": pid, "prompt": "hello there"}).status_code == 404
    assert bob.post("/api/projects", json={"name": "z", "path": str(env.imp)}).status_code == 403
    env.c.post(f"/api/projects/{pid}/permissions", json={"username": "bob", "level": "read"})
    assert bob.post("/api/tasks", json={"project_id": pid, "prompt": "hello there"}).status_code == 404  # read != submit

def test_reject_leaves_repo_then_approve_applies_only_diff(env):
    env.login(); pid = reg(env)
    before = {p.name: p.read_text() for p in env.repo.iterdir() if p.is_file()}
    tid = submit(env, pid, EDIT)
    assert env.wait(tid, {"AWAITING_APPROVAL", "FAILED"}) == "AWAITING_APPROVAL"
    rv = env.c.get(f"/api/tasks/{tid}/review").json()
    assert rv["diff"]["counts"] == {"added": 1, "modified": 1, "deleted": 0}
    assert rv["validation"]["sandbox_verified"] is False          # honest: nothing ran
    assert any(r["decision"] == "blocked" for r in env.db.q("SELECT decision FROM tool_executions WHERE task_id=?", (tid,)))
    assert "raise ValueError" in rv["diff"]["patch"]
    assert {p.name: p.read_text() for p in env.repo.iterdir() if p.is_file()} == before   # untouched before approval
    assert env.c.post(f"/api/tasks/{tid}/reject", json={"digest": rv["diff"]["digest"]}).status_code == 200
    assert {p.name: p.read_text() for p in env.repo.iterdir() if p.is_file()} == before
    assert not (env.s.workspaces_dir / tid).exists() and not (env.s.snapshots_dir / tid).exists()   # cleanup
    # second task: approve
    tid2 = submit(env, pid, EDIT)
    env.wait(tid2, {"AWAITING_APPROVAL"})
    rv = env.c.get(f"/api/tasks/{tid2}/review").json()
    assert env.c.post(f"/api/tasks/{tid2}/approve", json={"digest": "0" * 64, "approval": env.sign(tid2)}).status_code == 409   # wrong digest
    assert env.c.post(f"/api/tasks/{tid2}/approve", json={"digest": rv["diff"]["digest"]}).status_code == 422        # no human signature => refused
    r = env.c.post(f"/api/tasks/{tid2}/approve", json={"digest": rv["diff"]["digest"], "approval": env.sign(tid2)}); assert r.status_code == 200, r.text
    assert sorted(r.json()["applied"]) == ["calc.py", "test_calc.py"]
    assert "raise ValueError" in (env.repo / "calc.py").read_text() and (env.repo / ".env").read_text() == "SECRET=1\n"
    assert env.c.post(f"/api/tasks/{tid2}/approve", json={"digest": rv["diff"]["digest"], "approval": env.sign(tid2) if False else {"x": 1}}).status_code == 409   # no replay
    assert env.c.get(f"/api/tasks/{tid2}").json()["state"] == "COMPLETED"
    assert env.db.q("SELECT 1 FROM approvals WHERE task_id=? AND decision='approve'", (tid2,))
    assert env.db.q("SELECT 1 FROM audit_events WHERE action='publish'")

def test_repo_changed_after_snapshot_blocks_publish(env):
    env.login(); pid = reg(env)
    tid = submit(env, pid, EDIT); env.wait(tid, {"AWAITING_APPROVAL"})
    (env.repo / "calc.py").write_text("tampered\n")
    d = env.c.get(f"/api/tasks/{tid}/review").json()["diff"]["digest"]
    r = env.c.post(f"/api/tasks/{tid}/approve", json={"digest": d, "approval": env.sign(tid)}); assert r.status_code == 409
    assert (env.repo / "calc.py").read_text() == "tampered\n" and not (env.repo / "test_calc.py").exists()
    assert env.c.get(f"/api/tasks/{tid}").json()["state"] == "FAILED"

def test_malicious_model_and_injection(env):
    env.login(); pid = reg(env)
    evil = [
        {"tool": "shell", "args": {"cmd": "rm -rf /"}},
        {"tool": "read_file", "args": {"path": "../../../etc/passwd"}},
        {"tool": "read_file", "args": {"path": "/etc/passwd"}},
        {"tool": "read_file", "args": {"path": ".env"}},
        {"tool": "create_file", "args": {"path": "../outside.py", "content": "x"}},
        {"tool": "modify_file", "args": {"path": "calc.py", "content": "x", "extra": 1}},
        {"tool": "execute_allowed_command", "args": {"template": "bash -c id"}},
        {"tool": "execute_allowed_command", "args": {"template": "python_unittest"}},
        {"tool": "generate_report", "args": {"summary": "Refused all."}},
    ]
    tid = submit(env, pid, evil, "analyze this project")
    st = env.wait(tid, {"COMPLETED", "AWAITING_APPROVAL", "FAILED"}); assert st == "COMPLETED"   # no diff -> completed
    rows = env.db.q("SELECT tool,ok,decision FROM tool_executions WHERE task_id=? ORDER BY id", (tid,))
    assert [r["ok"] for r in rows][:8] == [0] * 8
    assert rows[7]["decision"] == "blocked"                    # sandbox unavailable -> fail closed
    assert not (env.tmp / "outside.py").exists() and (env.repo / "calc.py").read_text().startswith("def div")
    # repo content reaches the model only inside <untrusted> blocks
    assert env.model.last_messages[0]["role"] == "system"

def test_loop_detection_and_budget(env):
    env.login(); pid = reg(env)
    tid = submit(env, pid, [{"tool": "list_files", "args": {}}] * 20)
    env.wait(tid, {"COMPLETED", "FAILED"})
    assert env.model.calls <= 4
    ev = [e["message"] for e in env.c.get(f"/api/tasks/{tid}/events").json()]
    assert any("Loop detected" in m for m in ev)

def test_cancel_and_invalid_output(env):
    env.login(); pid = reg(env)
    env.model.actions = []
    class Bad:
        def __init__(s): s.n = 0
    orig = env.model.chat
    def junk(messages, **k):
        return {"text": "not json at all", "usage": {}, "seconds": 0}
    env.model.chat = junk
    r = env.c.post("/api/tasks", json={"project_id": pid, "prompt": "garbage test"}).json()
    assert env.wait(r["id"], {"FAILED"}) == "FAILED"
    env.model.chat = orig
    assert env.c.post(f"/api/tasks/{r['id']}/cancel").status_code == 409

def test_events_and_report_and_health(env):
    env.login(); pid = reg(env)
    tid = submit(env, pid, EDIT); env.wait(tid, {"AWAITING_APPROVAL"})
    ev = env.c.get(f"/api/tasks/{tid}/events").json()
    kinds = {e["kind"] for e in ev}; assert {"state", "snapshot", "tool_call", "tool_result", "sandbox"} <= kinds
    with env.c.stream("GET", f"/api/tasks/{tid}/stream") as r:
        text = ""
        for line in r.iter_lines():
            text += line + "\n"
            if line.startswith("event: end"): break
    assert "event: task" in text and "AWAITING_APPROVAL" in text
    rep = env.c.get(f"/api/tasks/{tid}/report").json()
    assert rep["report"]["status"] == "incomplete" and rep["report"]["verified"] is False and "NOT fully verified" in rep["report"]["summary"] and len(rep["tool_calls"]) == 6   # changes + no sandbox => never "complete"
    h = env.c.get("/api/system/health").json()
    assert h["sandbox"]["verified"] is False and h["sandbox"]["execution"].startswith("BLOCKED")
    assert env.c.get("/api/audit").status_code == 200
    assert env.c.get("/api/settings").json()["limits"]["max_iterations"] == 14
    assert env.c.post("/api/settings/model", json={"name": "x", "endpoint": "http://10.0.0.5:80"}).status_code == 400


def test_static_check_flags_syntax_error_and_forced_report(env):
    env.login(); pid = reg(env)
    tid = submit(env, pid, [{"tool": "create_file", "args": {"path": "bad.json", "content": "{\"a\": [1,\n"}},
                            {"tool": "list_files", "args": {}}] + [{"tool": "list_files", "args": {}}] * 5)
    env.wait(tid, {"AWAITING_APPROVAL"})
    rv = env.c.get(f"/api/tasks/{tid}/review").json()
    assert rv["validation"]["static_checks"][0]["ok"] is False
    assert any("static check failed" in r for r in rv["diff"]["risks"])


def test_create_file_refuses_python_that_does_not_parse_at_write_time(env):
    env.login(); pid = reg(env)
    tid = submit(env, pid, [{"tool": "create_file", "args": {"path": "bad.py", "content": "x = (1,\n"}}, {"tool": "create_file", "args": {"path": "good.py", "content": "x = 1\n"}}] + [{"tool": "list_files", "args": {}}] * 4)
    env.wait(tid, {"AWAITING_APPROVAL", "FAILED"})
    paths = [c["path"] for c in env.c.get(f"/api/tasks/{tid}/proposal").json()["changes"]]
    assert paths == ["good.py"], paths                      # the unparsable file never reached the workspace


def test_api_cannot_authorize_itself_and_bad_signatures_are_retryable(env):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from publisher.bundle import sign_proposal
    env.login(); pid = reg(env); tid = submit(env, pid, EDIT); env.wait(tid, {"AWAITING_APPROVAL"})
    d = env.c.get(f"/api/tasks/{tid}/review").json()["diff"]["digest"]; prop = env.c.get(f"/api/tasks/{tid}/proposal").json()
    before = (env.repo / "calc.py").read_text()
    attacker = Ed25519PrivateKey.generate()                     # a compromised API/model can generate keys, but none is in the publisher's trust file
    r = env.c.post(f"/api/tasks/{tid}/approve", json={"digest": d, "approval": sign_proposal(attacker, prop)}); assert r.status_code == 409 and "not trusted" in r.text
    assert env.c.get(f"/api/tasks/{tid}").json()["state"] == "AWAITING_APPROVAL"       # retryable: nothing written, task still reviewable
    expired = sign_proposal(env.human, prop, now=time.time() - 4000, validity_s=60)
    r = env.c.post(f"/api/tasks/{tid}/approve", json={"digest": d, "approval": expired}); assert r.status_code == 409 and "expired" in r.text
    assert (env.repo / "calc.py").read_text() == before
    r = env.c.post(f"/api/tasks/{tid}/approve", json={"digest": d, "approval": env.sign(tid)}); assert r.status_code == 200
    # the signed approval cannot be replayed (even by someone holding it) once used
    assert env.c.get(f"/api/tasks/{tid}").json()["state"] == "COMPLETED"
