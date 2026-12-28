"""Regression tests for local-only editing without a daemon or model download."""
import json
import time
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app import security
from app.config import Settings, Limits
from app.context import relevant_paths
from app.main import create_app
from app.publisher_client import PublisherClient
from app.tools import t_modify, ToolContext, ModifyFile
from app.safefs import PathError
from publisher.bundle import assemble, key_id, sign_proposal
from publisher.core import Publisher
from conftest import ScriptedModel


def test_additive_python(tmp_path):
    dest = tmp_path / "calc.py"
    original = "def add(a,b): return a+b\r\n"
    dest.write_bytes(original.encode())
    ctx = ToolContext("a", tmp_path, tmp_path, {}, Limits(), None, additive=True)
    with pytest.raises(PathError, match="remove existing"):
        t_modify(ctx, ModifyFile(path="calc.py", content="def sub(a,b): return a-b"))
    assert dest.read_bytes() == original.encode()
    t_modify(ctx, ModifyFile(path="calc.py", content=original + "def sub(a,b): return a-b"))
    assert dest.read_bytes() == (original + "def sub(a,b): return a-b\r\n").encode()
    assert relevant_paths("edit @calc.py", tmp_path, ["calc.py", ".env"]) == ["calc.py"]


@pytest.fixture
def localapp(tmp_path):
    key = Ed25519PrivateKey.generate()
    pub = Publisher(tmp_path / "publisher", {key_id(key.public_key()): ("owner", key.public_key())})
    root = tmp_path / "sample"
    root.mkdir()
    (root / "README.md").write_text("First\n")
    (root / "credentials.json").write_text("hidden")
    src = pub.register("sample", str(root))
    s = Settings(data_dir=tmp_path/"state", import_dir=tmp_path/"imports", cookie_secure=False, allowed_hosts=("testserver",))
    s.import_dir.mkdir()
    (s.data_dir/"run").mkdir(parents=True)
    pub.import_source(src["id"], s.import_dir/"sample")

    class InProcess(PublisherClient):
        # Exercise real signed bundles and filesystem updates, independent of IPC transport.
        def publish(self, proposal, approval, requested_by=""):
            return pub.apply(assemble(proposal, approval, requested_by))["applied"]

    model = ScriptedModel([])
    app = create_app(s, model=model, publisher=InProcess(s))
    db = app.state.db
    pw = security.new_token()
    db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)", ("tester", security.hash_password(pw), "admin", time.time()))
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username":"tester","password":pw})
    assert r.status_code == 200, r.text
    c.headers["x-csrf-token"] = r.json()["csrf"]
    result = c.post("/api/projects", json={"name":"sample","path":"sample"})
    assert result.status_code == 200, result.text
    try:
        yield c, model, key, root, s, result.json()["id"]
    finally:
        app.state.orch.stop.set()
        c.close()


def test_picker_and_preview(localapp, monkeypatch):
    c, _, _, root, s, pid = localapp
    monkeypatch.setenv("INTERLLM_PICKER","1")
    assert c.post("/api/desktop/choose", json={"path":str(root)}).status_code == 422
    ticket = c.post("/api/desktop/choose",json={}).json()["ticket"]
    assert (s.data_dir/"run/choose").read_text() == ticket
    assert c.post("/api/desktop/choose",json={}).status_code == 409
    (s.data_dir/"run/choice.json").write_text(json.dumps({"ticket":ticket,"state":"added","private":str(root)}))
    assert c.get("/api/desktop/choice",params={"ticket":ticket}).json() == {"state":"added"}
    endpoint = f"/api/projects/{pid}/files"
    assert [f["path"] for f in c.get(endpoint).json()["files"]] == ["README.md"]
    assert c.get(endpoint,params={"path":"README.md"}).json()["text"] == "First\n"
    for path in ("../README.md","credentials.json",".interllm-import",str(root)):
        assert c.get(endpoint,params={"path":path}).status_code == 404
    assert TestClient(c.app).get(endpoint).status_code == 401


def test_signed_edit_and_reject(localapp):
    c, model, key, root, s, pid = localapp
    for decision in ("reject", "approve"):
        model.actions = [{"tool":"read_file","args":{"path":"README.md"}},
            {"tool":"modify_file","args":{"path":"README.md","old_text":"First","new_text":"Updated"}},
            {"tool":"generate_report","args":{"summary":"Updated documentation."}}]
        tid = c.post("/api/tasks",json={"project_id":pid,"prompt":"Improve README.md"}).json()["id"]
        url = "/api/tasks/" + tid
        for _ in range(100):
            state = c.get(url).json()["state"]
            if state in ("AWAITING_APPROVAL","FAILED"): break
            time.sleep(.05)
        assert state == "AWAITING_APPROVAL", c.get(url).text
        assert (root/"README.md").read_text() == "First\n"
        p = c.get(url + "/proposal").json()
        data = {"digest":p["digest"]}
        if decision == "approve":
            data["approval"] = sign_proposal(key, p)
        response = c.post(url + "/" + decision, json=data)
        assert response.status_code == 200, response.text
        assert (root/"README.md").read_text() == ("Updated\n" if decision == "approve" else "First\n")
        report = c.get(url+"/report").json()
        assert report["files"][0]["added"] == report["files"][0]["removed"] == 1
        assert report["validation"]["sandbox_verified"] is False
        assert c.post(url+"/approve",json={"digest":p["digest"],"approval":sign_proposal(key,p)}).status_code == 409
