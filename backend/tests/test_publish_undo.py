"""Partial approval (freshly signed subset) and explicit undo (a new human-signed proposal that refuses to overwrite later edits)."""
from publisher.bundle import sign_proposal
from test_api import reg, submit, EDIT


def _ready(e):
    e.login(); pid = reg(e); tid = submit(e, pid, EDIT); assert e.wait(tid, {"AWAITING_APPROVAL", "FAILED", "BLOCKED"}) == "AWAITING_APPROVAL"; return tid




def test_partial(env):
    tid = _ready(env); orig_readme = (env.repo / "README.md").read_bytes()
    full = env.c.get(f"/api/tasks/{tid}/proposal").json(); sub = env.c.get(f"/api/tasks/{tid}/proposal", params={"paths": "calc.py"}).json()
    assert len(full["changes"]) == 2 and [c["path"] for c in sub["changes"]] == ["calc.py"] and sub["digest"] != full["digest"] and sub["bundle_id"] != full["bundle_id"]
    assert env.c.get(f"/api/tasks/{tid}/proposal", params={"paths": "nope.py"}).status_code == 400
    # a signature over the FULL digest cannot authorise the subset, and the reviewed digest must match the subset
    assert env.c.post(f"/api/tasks/{tid}/approve", json={"digest": full["digest"], "paths": ["calc.py"], "approval": sign_proposal(env.human, full)}).status_code == 409
    r = env.c.post(f"/api/tasks/{tid}/approve", json={"digest": sub["digest"], "paths": ["calc.py"], "approval": sign_proposal(env.human, sub)})
    assert r.status_code == 200 and r.json()["applied"] == ["calc.py"], r.text
    assert "b must be non-zero" in (env.repo / "calc.py").read_text() and not (env.repo / "test_calc.py").exists() and (env.repo / "README.md").read_bytes() == orig_readme
    assert any("PARTIAL" in ev["message"] for ev in env.c.get(f"/api/tasks/{tid}/events").json())


def test_undo_restores_and_is_signed(env):
    tid = _ready(env); before = (env.repo / "calc.py").read_bytes()
    full = env.c.get(f"/api/tasks/{tid}/proposal").json()
    assert env.c.post(f"/api/tasks/{tid}/approve", json={"digest": full["digest"], "approval": sign_proposal(env.human, full)}).status_code == 200
    assert (env.repo / "test_calc.py").exists() and (env.repo / "calc.py").read_bytes() != before
    up = env.c.get(f"/api/tasks/{tid}/undo-proposal"); assert up.status_code == 200, up.text
    up = up.json(); assert {c["path"]: c["op"] for c in up["changes"]} == {"calc.py": "modify", "test_calc.py": "delete"}
    assert env.c.post(f"/api/tasks/{tid}/undo", json={"approval": {"key_id": "0" * 16, "issued_at": 1.0, "expires_at": 2.0, "signature": "A" * 86}}).status_code == 409   # unsigned
    assert (env.repo / "test_calc.py").exists()
    r = env.c.post(f"/api/tasks/{tid}/undo", json={"approval": sign_proposal(env.human, up)}); assert r.status_code == 200, r.text
    assert (env.repo / "calc.py").read_bytes() == before and not (env.repo / "test_calc.py").exists()
    assert env.c.post(f"/api/tasks/{tid}/undo", json={"approval": sign_proposal(env.human, up)}).status_code == 409                   # replay / already undone


def test_undo_refuses_to_overwrite_a_later_human_edit(env):
    tid = _ready(env)
    full = env.c.get(f"/api/tasks/{tid}/proposal").json()
    assert env.c.post(f"/api/tasks/{tid}/approve", json={"digest": full["digest"], "approval": sign_proposal(env.human, full)}).status_code == 200
    mine = (env.repo / "calc.py").read_text() + "# my own later edit\n"; (env.repo / "calc.py").write_text(mine)
    r = env.c.get(f"/api/tasks/{tid}/undo-proposal"); assert r.status_code == 409 and "changed after publication" in r.text
    assert (env.repo / "calc.py").read_text() == mine and (env.repo / "test_calc.py").exists()          # nothing touched


def test_no_undo_without_publication_and_permissions(env):
    from fastapi.testclient import TestClient
    tid = _ready(env)
    assert env.c.get(f"/api/tasks/{tid}/undo-proposal").status_code == 409
    bob = env.login("bob", "another long password", client=TestClient(env.app, base_url="http://testserver"))
    assert bob.get(f"/api/tasks/{tid}/undo-proposal").status_code in (403, 404)
