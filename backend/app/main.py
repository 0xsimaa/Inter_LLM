from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import mfa, security, statemachine as sm
from .config import Settings, app_version
from .db import DB
from .model import ModelGateway, validate_endpoint
from .orchestrator import Orchestrator
from .protected import redact, redact_obj
from .projects import ProjectError, register_import
from .publisher_client import PublisherClient, PublisherRefused, PublisherUnavailable
from .runner_client import RunnerClient
from .tools import REGISTRY

LEVELS = {"read": 1, "submit": 2, "approve": 3}
LOOPBACK_CLIENTS = ("127.0.0.1", "::1")


class Strict(BaseModel): model_config = ConfigDict(extra="forbid")
class ModelSel(Strict): id: str = Field(max_length=120)
class LoginIn(Strict): username: str = Field(max_length=64); password: str = Field(max_length=256); otp: str = Field(default="", max_length=32)
class ProjectIn(Strict): name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$"); path: str = Field(max_length=500)
class TaskIn(Strict):
    project_id: int; prompt: str = Field(min_length=3, max_length=4000)
    max_iterations: int | None = Field(None, ge=1, le=30)
class ApproveIn(Strict):
    digest: str = Field(min_length=64, max_length=64); note: str = Field("", max_length=500); approval: dict
    paths: list[str] | None = Field(None, max_length=40)       # partial approval: only these files, under a freshly signed digest
class UndoIn(Strict): approval: dict; note: str = Field("", max_length=500)
class DecisionIn(Strict): digest: str = Field(min_length=64, max_length=64); note: str = Field("", max_length=500)
class PasswordIn(Strict): current: str = Field(max_length=256); new: str = Field(max_length=256)
class ModelCfgIn(Strict): name: str = Field(max_length=100); endpoint: str = Field(max_length=200)


def create_app(settings: Settings | None = None, model: ModelGateway | None = None, runner: RunnerClient | None = None,
               start_worker: bool = True, publisher: PublisherClient | None = None) -> FastAPI:
    s = settings or Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = DB(s.db_path)
    model = model or ModelGateway(s)
    runner = runner or RunnerClient(s)
    publisher = publisher or PublisherClient(s)
    orch = Orchestrator(s, db, model, runner)
    if s.remote_profile:
        problems = mfa.validate_remote(s)
        if problems: raise RuntimeError("remote profile refused to start: " + "; ".join(problems))
    login_throttle = security.Throttle(8, 300)
    api_throttle = security.Throttle(240, 60)
    app = FastAPI(title="Local LLM Dev Agent", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db, app.state.orch, app.state.settings = db, orch, s
    if start_worker:
        orch.start()

    # ------------------------------------------------------------ middleware
    @app.middleware("http")
    async def guard(request: Request, call_next):
        ip = request.client.host if request.client else "?"
        hostname = re.sub(r":\d+$", "", (request.headers.get("host") or "").lower())
        if hostname not in s.allowed_hosts: return JSONResponse({"detail": "host not allowed"}, 421)           # DNS rebinding / host-header attacks never reach a route
        if request.url.path.startswith("/api/"):
            if not api_throttle.allow(ip): return JSONResponse({"detail": "rate limited"}, 429)
            cl = request.headers.get("content-length")
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                if cl is None or not cl.isdigit() or int(cl) > s.limits.request_body_bytes:
                    return JSONResponse({"detail": "bad or oversize body"}, 413)
                origin = request.headers.get("origin")
                if origin and urlhost(origin) != request.headers.get("host"):
                    return JSONResponse({"detail": "cross-origin request refused"}, 403)
        resp = await call_next(request)
        own_csp = resp.headers.get("content-security-policy")        # a route may only TIGHTEN the policy (exports use default-src 'none')
        resp.headers.update({
            "Content-Security-Policy": own_csp or "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
            "Cross-Origin-Opener-Policy": "same-origin", "Cache-Control": "no-store" if request.url.path.startswith("/api/") else "no-cache"})
        return resp

    def urlhost(o: str) -> str: return re.sub(r"^https?://", "", o).split("/")[0]

    # ------------------------------------------------------------ auth deps
    class Auth:
        def __init__(self, user, csrf): self.user, self.csrf = user, csrf
        @property
        def id(self): return self.user["id"]
        @property
        def admin(self): return self.user["role"] == "admin"

    def current(request: Request) -> Auth:
        sid = request.cookies.get("sid")
        if not sid: raise HTTPException(401, "not authenticated")
        row = db.one("SELECT s.*, u.username, u.role, u.disabled FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.id_hash=?", (security.token_hash(sid),))
        if not row or row["expires_at"] < time.time() or row["disabled"]: raise HTTPException(401, "session expired")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if not security.hmac.compare_digest(request.headers.get("x-csrf-token", ""), row["csrf"]):
                db.audit(row["user_id"], "csrf_reject", request.url.path, "denied"); raise HTTPException(403, "CSRF token missing or invalid")
        return Auth({"id": row["user_id"], "username": row["username"], "role": row["role"]}, row["csrf"])

    def need_admin(a: Auth = Depends(current)) -> Auth:
        if not a.admin: raise HTTPException(403, "admin only")
        return a

    def level(a: Auth, project_id: int, need: str):
        if a.admin: return
        r = db.one("SELECT level FROM project_permissions WHERE project_id=? AND user_id=?", (project_id, a.id))
        if not r or LEVELS[r["level"]] < LEVELS[need]:
            db.audit(a.id, "authz_deny", f"project:{project_id}", "denied", need=need)
            raise HTTPException(404, "not found")   # do not reveal existence

    def task_for(a: Auth, tid: str, need="read"):
        t = db.one("SELECT t.*, p.name pname FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", (tid,))
        if not t: raise HTTPException(404, "not found")
        level(a, t["project_id"], need); return t

    # ------------------------------------------------------------ auth routes
    @app.post("/api/auth/login")
    def login(body: LoginIn, request: Request, response: Response):
        ip = request.client.host if request.client else "?"
        key = f"{ip}:{body.username.lower()}"
        if not login_throttle.allow(key): raise HTTPException(429, "too many attempts; wait and retry")
        u = db.one("SELECT * FROM users WHERE username=?", (body.username,))
        ok = security.verify_password(body.password, u["pw_hash"] if u else "scrypt$32768$AAAA$AAAA") and u and not u["disabled"]
        if not ok:
            db.audit(u["id"] if u else None, "login", body.username[:64], "denied"); raise HTTPException(401, "invalid credentials")
        weak = security.is_weak_for_demo(body.password, u["username"])
        if weak:
            db.audit(u["id"], "login", u["username"], "denied", reason="weak password")
            raise HTTPException(403, "this account still has a weak password, which is not accepted here; run `./interllm reset-password " + u["username"] + "`")
        m = db.one("SELECT * FROM user_mfa WHERE user_id=?", (u["id"],))
        if s.remote_profile and not m:
            db.audit(u["id"], "login", u["username"], "denied", reason="no second factor enrolled")
            raise HTTPException(403, "this deployment requires a second factor; enrol one on the host with `./interllm mfa-enroll " + u["username"] + "`")
        if m:
            hit = mfa.verify(m["secret"], body.otp, m["last_counter"])
            if hit is not None: db.x("UPDATE user_mfa SET last_counter=? WHERE user_id=?", (hit, u["id"]))
            else:
                rec = json.loads(m["recovery"]); h = mfa.recovery_hash(body.otp or "")
                if body.otp and h in rec:
                    rec.remove(h); db.x("UPDATE user_mfa SET recovery=? WHERE user_id=?", (json.dumps(rec), u["id"])); db.audit(u["id"], "mfa_recovery_used", u["username"], remaining=len(rec))
                else:
                    db.audit(u["id"], "login", u["username"], "denied", reason="second factor"); raise HTTPException(401, "invalid credentials")
        login_throttle.reset(key)
        sid, csrf = security.new_token(), security.new_token()
        now = time.time()
        db.x("DELETE FROM sessions WHERE expires_at<?", (now,))
        db.x("INSERT INTO sessions VALUES(?,?,?,?,?)", (security.token_hash(sid), u["id"], csrf, now, now + s.session_ttl_s))
        response.set_cookie("sid", sid, max_age=s.session_ttl_s, httponly=True, samesite="strict", secure=s.cookie_secure, path="/")
        db.audit(u["id"], "login", u["username"])
        return {"username": u["username"], "role": u["role"], "csrf": csrf}

    @app.get("/api/auth/status")
    def auth_status():
        """Unauthenticated, reveals only whether first-run setup is still needed (setup itself is local-only: `./interllm init`)."""
        return {"initialized": bool(db.one("SELECT 1 FROM users LIMIT 1"))}

    @app.post("/api/auth/change-password")
    def change_password(body: PasswordIn, request: Request, a: Auth = Depends(current)):
        u = db.one("SELECT * FROM users WHERE id=?", (a.id,))
        if not login_throttle.allow(f"pw:{a.id}"): raise HTTPException(429, "too many attempts; wait and retry")
        if not security.verify_password(body.current, u["pw_hash"]):
            db.audit(a.id, "password_change", u["username"], "denied", reason="wrong current password"); raise HTTPException(403, "current password is wrong")
        why = security.weakness(body.new, u["username"])
        if why: raise HTTPException(400, f"new password rejected: {why}")
        if body.new == body.current: raise HTTPException(400, "new password must differ from the current one")
        db.x("UPDATE users SET pw_hash=? WHERE id=?", (security.hash_password(body.new), a.id))
        db.x("DELETE FROM sessions WHERE user_id=? AND id_hash!=?", (a.id, security.token_hash(request.cookies["sid"])))        # every OTHER session ends
        db.audit(a.id, "password_change", u["username"]); return {"ok": True}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response, a: Auth = Depends(current)):
        db.x("DELETE FROM sessions WHERE id_hash=?", (security.token_hash(request.cookies["sid"]),))
        response.delete_cookie("sid", path="/"); db.audit(a.id, "logout"); return {"ok": True}

    @app.get("/api/auth/me")
    def me(a: Auth = Depends(current)): return {**a.user, "csrf": a.csrf}

    # ------------------------------------------------------------ projects
    def proj_row(p, a=None):
        last = db.one("SELECT id,state,created_at FROM tasks WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (p["id"],))
        return {"id": p["id"], "name": p["name"], "technologies": json.loads(p["technologies"]), "is_git": bool(p["is_git"]),
                "created_at": p["created_at"], "last_task": dict(last) if last else None,
                "snapshot": "created per task, deleted after review"}   # logical id only; host path is never returned

    @app.get("/api/projects")
    def projects(a: Auth = Depends(current)):
        rows = db.q("SELECT * FROM projects ORDER BY name") if a.admin else db.q(
            "SELECT p.* FROM projects p JOIN project_permissions pp ON pp.project_id=p.id WHERE pp.user_id=? ORDER BY p.name", (a.id,))
        return [proj_row(p) for p in rows]

    # The API can request a native picker, but cannot specify a directory or confirm it.
    picker_limit = security.Throttle(5, 60)
    picker_dir = s.data_dir / "run"

    @app.post("/api/desktop/choose")
    def choose(body: Strict, a: Auth = Depends(need_admin)):
        if os.environ.get("INTERLLM_PICKER") != "1":
            raise HTTPException(409, "Desktop picker unavailable. Run ./interllm add-project DIR in your terminal.")
        if not picker_limit.allow(str(a.id)):
            raise HTTPException(429, "Wait a minute before opening another dialog.")
        ticket = uuid.uuid4().hex
        tmp = picker_dir / ("request-" + ticket)
        try:
            with tmp.open("x") as f:
                f.write(ticket)
            os.link(tmp, picker_dir / "choose")
        except FileExistsError:
            raise HTTPException(409, "A folder dialog is already open.")
        finally:
            tmp.unlink(missing_ok=True)
        return {"ticket": ticket}

    @app.get("/api/desktop/choice")
    def choice(ticket: str, a: Auth = Depends(need_admin)):
        try:
            result = json.loads((picker_dir / "choice.json").read_text())
            if result["ticket"] == ticket and result["state"] in ("added", "cancelled", "refused"):
                return {"state": result["state"]}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return {"state": "waiting"}

    @app.get("/api/projects/{pid}/files")
    def files(pid: int, path: str | None = None, a: Auth = Depends(current)):
        from .explorer import explore
        level(a, pid, "read")
        project = db.one("SELECT root FROM projects WHERE id=?", (pid,))
        if not project:
            raise HTTPException(404, "Unknown project")
        try:
            return explore(s, project["root"], path)
        except (ValueError, OSError):
            raise HTTPException(404, "Preview unavailable")

    @app.post("/api/model/unload")
    def unload(body: Strict, a: Auth = Depends(need_admin)):
        if db.one("SELECT 1 FROM tasks WHERE state IN ('RUNNING','VALIDATING','PLANNING','QUEUED')"):
            raise HTTPException(409, "Wait until active tasks finish.")
        if not model.evict():
            raise HTTPException(409, "No model was unloaded. Check the model server.")
        return {"ok": True}

    @app.post("/api/projects")
    def add_project(body: ProjectIn, a: Auth = Depends(need_admin)):
        """Registers a sanitized IMPORT created by the publisher. Original repositories can never be registered here: the API has no
        authority over them. `path` must be a directory under AGENT_IMPORT_DIR that carries the publisher's import marker."""
        try: pid = register_import(db, s, body.name, body.path, a.id)
        except ProjectError as e:
            if e.audit: db.audit(a.id, "project_register", body.name, "denied", reason=e.audit)
            raise HTTPException(e.status, e.message)
        return proj_row(db.one("SELECT * FROM projects WHERE id=?", (pid,)))

    class GrantIn(Strict): username: str; level: str = Field(pattern="^(read|submit|approve)$")

    @app.get("/api/imports")
    def imports(a: Auth = Depends(need_admin)):
        """Sanitized imports the publisher has created (names only; no host paths). `registered` tells whether a project already uses it."""
        out = []
        if s.import_dir.is_dir():
            for d in sorted(s.import_dir.iterdir()):
                try: m = json.loads((d / ".interllm-import").read_text())
                except (OSError, ValueError): continue
                if d.is_symlink() or not d.is_dir(): continue
                out.append({"name": d.name, "source_id": m.get("source_id"), "imported_at": m.get("imported_at"), "registered": bool(db.one("SELECT 1 FROM projects WHERE root=?", (str(d.resolve()),)))})
        return out

    @app.post("/api/projects/{pid}/permissions")
    def grant(pid: int, body: GrantIn, a: Auth = Depends(need_admin)):
        u = db.one("SELECT id FROM users WHERE username=?", (body.username,))
        if not u or not db.one("SELECT 1 FROM projects WHERE id=?", (pid,)): raise HTTPException(404, "not found")
        db.x("INSERT OR REPLACE INTO project_permissions VALUES(?,?,?)", (pid, u["id"], body.level))
        db.audit(a.id, "grant", f"project:{pid}", user=body.username, level=body.level); return {"ok": True}

    # ------------------------------------------------------------ tasks
    def task_json(t, full=False):
        d = {k: t[k] for k in ("id", "project_id", "pname", "prompt", "state", "summary", "error", "created_at", "updated_at", "finished_at")}
        d["stats"] = json.loads(t["stats"]); return d

    @app.post("/api/tasks")
    def create_task(body: TaskIn, a: Auth = Depends(current)):
        from .protected import content_reason
        if content_reason(body.prompt): raise HTTPException(400, "Remove credentials from the prompt first.")
        level(a, body.project_id, "submit")
        if db.one("SELECT 1 FROM tasks WHERE state IN('QUEUED','PLANNING','RUNNING','VALIDATING')") and \
           len(db.q("SELECT id FROM tasks WHERE state='QUEUED'")) >= 3:
            raise HTTPException(429, "task queue is full")
        tid = uuid.uuid4().hex[:16]; now = time.time()
        db.x("INSERT INTO tasks(id,project_id,user_id,prompt,state,settings,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
             (tid, body.project_id, a.id, body.prompt, "QUEUED", json.dumps({"max_iterations": body.max_iterations}), now, now))
        db.event(tid, "state", "Task queued", state="QUEUED"); db.audit(a.id, "task_create", tid)
        orch.submit(tid)
        return task_json(task_for(a, tid))

    @app.get("/api/tasks")
    def list_tasks(a: Auth = Depends(current), project_id: int | None = None, limit: int = 50):
        limit = max(1, min(limit, 200))
        rows = db.q("SELECT t.*, p.name pname FROM tasks t JOIN projects p ON p.id=t.project_id ORDER BY t.created_at DESC LIMIT 500")
        out = []
        for t in rows:
            if project_id and t["project_id"] != project_id: continue
            try: level(a, t["project_id"], "read")
            except HTTPException: continue
            out.append(task_json(t))
        return out[:limit]

    @app.get("/api/tasks/{tid}")
    def get_task(tid: str, a: Auth = Depends(current)): return task_json(task_for(a, tid))

    @app.post("/api/tasks/{tid}/cancel")
    def cancel(tid: str, a: Auth = Depends(current)):
        t = task_for(a, tid, "submit")
        if t["state"] in sm.TERMINAL: raise HTTPException(409, "task already finished")
        db.audit(a.id, "task_cancel", tid)
        if t["state"] == "AWAITING_APPROVAL":
            orch.set_state(tid, "CANCELLED"); orch.cleanup(tid)
        elif t["state"] == "QUEUED":
            orch.cancel(tid)
            try: orch.set_state(tid, "CANCELLED")
            except sm.InvalidTransition: pass
        else: orch.cancel(tid)
        return {"ok": True}

    def ev_rows(tid, after):
        return [{"seq": r["seq"], "ts": r["ts"], "kind": r["kind"], "message": redact(r["message"]), "data": redact_obj(json.loads(r["data"]))}
                for r in db.q("SELECT * FROM task_events WHERE task_id=? AND seq>? ORDER BY seq LIMIT 500", (tid, after))]

    @app.get("/api/tasks/{tid}/events")
    def events(tid: str, after: int = 0, a: Auth = Depends(current)):
        task_for(a, tid); return ev_rows(tid, after)

    @app.get("/api/tasks/{tid}/stream")
    async def stream(tid: str, request: Request, a: Auth = Depends(current)):
        task_for(a, tid)
        last = int(request.headers.get("last-event-id", request.query_params.get("after", 0)) or 0)

        async def gen():
            nonlocal last
            idle = 0
            while not await request.is_disconnected():
                rows = await asyncio.to_thread(ev_rows, tid, last)
                for r in rows:
                    last = r["seq"]; yield f"id: {r['seq']}\nevent: task\ndata: {json.dumps(r)}\n\n"
                st = (await asyncio.to_thread(db.one, "SELECT state FROM tasks WHERE id=?", (tid,)))["state"]
                if not rows and st in sm.TERMINAL | {"AWAITING_APPROVAL"}:
                    yield f"event: end\ndata: {json.dumps({'state': st})}\n\n"; idle += 1
                    if idle > 1: return
                else: idle = 0
                if not rows: yield ": keepalive\n\n"
                await asyncio.sleep(0.7)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/tasks/{tid}/review")
    def review(tid: str, a: Auth = Depends(current)):
        t = task_for(a, tid)
        d = db.one("SELECT * FROM diffs WHERE task_id=?", (tid,))
        val = db.one("SELECT content FROM artifacts WHERE task_id=? AND kind='validation' ORDER BY id DESC", (tid,))
        out = {"state": t["state"], "diff": None, "validation": json.loads(val["content"]) if val else None}
        if d:
            cs = json.loads(d["changeset"])
            out["diff"] = {"patch": d["patch"], "digest": d["digest"], "risks": json.loads(d["risks"]), "counts": cs["counts"],
                           "files": [{"path": c["path"], "op": c["op"]} for c in cs["changes"]], "excluded": cs["rejected"]}
        return out

    def build_proposal(t, d, paths=None):
        from publisher.bundle import change_digest
        snap = db.one("SELECT * FROM snapshots WHERE task_id=?", (t["id"],))
        proj = db.one("SELECT source_id FROM projects WHERE id=?", (t["project_id"],))
        if not proj["source_id"]: raise HTTPException(409, "project has no publisher source (not an import)")
        cs = json.loads(d["changeset"]); digest = d["digest"]
        if paths is not None:
            want = list(dict.fromkeys(paths)); have = {c["path"]: c for c in cs["changes"]}
            if not want or any(p not in have for p in want): raise HTTPException(400, "paths must be a non-empty subset of the changed files")
            cs = {**cs, "changes": [c for c in cs["changes"] if c["path"] in set(want)]}
            digest = change_digest([{**c, "content": c.get("content") or ""} for c in cs["changes"]]) if len(want) != len(have) else d["digest"]
        return publisher.proposal(source_id=proj["source_id"], task_id=t["id"], snapshot_fingerprint=snap["fingerprint"], changeset=cs, approved_digest=digest)

    @app.get("/api/tasks/{tid}/proposal")
    def proposal(tid: str, paths: str | None = Query(None, max_length=4000), a: Auth = Depends(current)):
        """The exact data a human must review and sign with the LOCAL approver tool. It carries no authority by itself.
        With ?paths=a,b it describes a PARTIAL proposal: a different digest, which the human signs separately."""
        t = task_for(a, tid, "approve"); d = db.one("SELECT * FROM diffs WHERE task_id=?", (tid,))
        if t["state"] != "AWAITING_APPROVAL" or not d: raise HTTPException(409, "task is not awaiting approval")
        db.audit(a.id, "proposal_export", tid, partial=bool(paths))
        return build_proposal(t, d, paths.split(",") if paths else None)

    def source_of(t):
        pr = db.one("SELECT source_id FROM projects WHERE id=?", (t["project_id"],))
        if not pr or not pr["source_id"]: raise HTTPException(409, "project has no publisher source")
        return pr["source_id"]

    @app.get("/api/tasks/{tid}/undo-proposal")
    def undo_proposal(tid: str, a: Auth = Depends(current)):
        """Reverse change set of a published task. Refused when any file was edited after publication. Needs a fresh human signature to apply."""
        t = task_for(a, tid, "approve")
        if t["state"] != "COMPLETED" or not db.one("SELECT 1 FROM publications WHERE task_id=? AND status='applied'", (tid,)): raise HTTPException(409, "this task has no published changes to undo")
        try: p = publisher.undo_proposal(source_of(t), tid)
        except (PublisherRefused, PublisherUnavailable) as e: raise HTTPException(409, str(e)[:300])
        db.audit(a.id, "undo_proposal_export", tid); return p

    @app.post("/api/tasks/{tid}/undo")
    def undo(tid: str, body: UndoIn, a: Auth = Depends(current)):
        t = task_for(a, tid, "approve")
        if t["state"] != "COMPLETED" or not db.one("SELECT 1 FROM publications WHERE task_id=? AND status='applied'", (tid,)): raise HTTPException(409, "this task has no published changes to undo")
        try:
            p = publisher.undo_proposal(source_of(t), tid)
            applied = publisher.publish(p, body.approval, a.user["username"])
        except (PublisherRefused, PublisherUnavailable) as e:
            db.audit(a.id, "undo", tid, "denied", reason=str(e)[:200]); raise HTTPException(409, "undo refused: " + str(e)[:300])
        db.x("UPDATE publications SET status='undone' WHERE task_id=? AND status='applied'", (tid,))
        db.event(tid, "publish", f"Undo applied to {len(applied)} file(s) via the restricted publisher (human signature)", files=applied); db.audit(a.id, "undo", tid, files=applied)
        return {"reverted": applied}

    RETRYABLE = ("expired", "signature invalid", "not trusted", "future", "in progress", "unreachable", "not configured", "schema invalid")

    @app.post("/api/tasks/{tid}/approve")
    def approve(tid: str, body: ApproveIn, a: Auth = Depends(current)):
        """Applies a change set ONLY with a human-made approval signature (see publisher/approver.py). The API itself can authorize nothing."""
        t = task_for(a, tid, "approve")
        d = db.one("SELECT * FROM diffs WHERE task_id=?", (tid,))
        if t["state"] != "AWAITING_APPROVAL" or not d: raise HTTPException(409, "task is not awaiting approval")
        prop = build_proposal(t, d, body.paths)
        if body.digest != prop["digest"]:
            db.audit(a.id, "approve", tid, "denied", reason="digest mismatch"); raise HTTPException(409, "diff digest does not match what was reviewed")
        orch.set_state(tid, "APPROVED")   # compare-and-swap: a double click loses here
        orch.set_state(tid, "APPLYING")
        try:
            applied = publisher.publish(prop, body.approval, a.user["username"])
        except (PublisherRefused, PublisherUnavailable, Exception) as e:
            msg = str(e)[:300]; retry = any(k in msg for k in RETRYABLE)
            db.audit(a.id, "publish", tid, "denied", reason=msg); db.event(tid, "error", "Publish refused: " + msg)
            if retry: orch.set_state(tid, "AWAITING_APPROVAL")
            else: orch.set_state(tid, "FAILED", error="publish refused: " + msg); orch.cleanup(tid)
            raise HTTPException(409, "publish refused: " + msg + (" (you can approve again)" if retry else ""))
        db.x("INSERT INTO approvals(task_id,user_id,decision,diff_digest,ts,note) VALUES(?,?,?,?,?,?)", (tid, a.id, "approve", prop["digest"], time.time(), body.note))
        db.x("INSERT OR IGNORE INTO publications VALUES(?,?,?,?,?)", (uuid.uuid4().hex, tid, time.time(), "applied", ",".join(applied)[:500]))
        orch.set_state(tid, "COMPLETED"); db.event(tid, "publish", f"Applied {len(applied)} file(s) via the restricted publisher (human signature)" + (f" - PARTIAL approval, {len(json.loads(d['changeset'])['changes']) - len(applied)} proposed change(s) were not applied" if body.paths else ""), files=applied)
        db.audit(a.id, "publish", tid, files=applied); orch.cleanup(tid)
        return {"applied": applied}

    @app.post("/api/tasks/{tid}/reject")
    def reject(tid: str, body: DecisionIn, a: Auth = Depends(current)):
        t = task_for(a, tid, "approve")
        if t["state"] != "AWAITING_APPROVAL": raise HTTPException(409, "task is not awaiting approval")
        orch.set_state(tid, "REJECTED")
        db.x("INSERT INTO approvals(task_id,user_id,decision,diff_digest,ts,note) VALUES(?,?,?,?,?,?)", (tid, a.id, "reject", body.digest, time.time(), body.note))
        db.audit(a.id, "reject", tid); db.event(tid, "review", "Changes rejected; repository untouched"); orch.cleanup(tid)
        return {"ok": True}

    @app.get("/api/tasks/{tid}/report")
    def report(tid: str, a: Auth = Depends(current)):
        t = task_for(a, tid)
        rep = db.one("SELECT content FROM artifacts WHERE task_id=? AND kind='report' ORDER BY id DESC", (tid,))
        val = db.one("SELECT content FROM artifacts WHERE task_id=? AND kind='validation' ORDER BY id DESC", (tid,))
        tools = db.q("SELECT tool,args,decision,ok,duration_ms FROM tool_executions WHERE task_id=? ORDER BY id", (tid,))
        ap = db.q("SELECT a.decision,a.ts,u.username,a.diff_digest FROM approvals a JOIN users u ON u.id=a.user_id WHERE task_id=?", (tid,))
        d = db.one("SELECT changeset,risks FROM diffs WHERE task_id=?", (tid,))
        changeset = json.loads(d["changeset"]) if d else {}
        counts = changeset.get("line_counts", {})
        files = [{"path": c["path"], "op": c["op"], **counts.get(c["path"], {})} for c in changeset.get("changes", [])]
        v = json.loads(val["content"]) if val else None
        if v: v.pop("outputs", None)
        return redact_obj({"task": task_json(t), "report": json.loads(rep["content"]) if rep else None, "files": files, "validation": v,
                "tool_calls": [dict(r) for r in tools], "approvals": [dict(r) for r in ap], "risks": json.loads(d["risks"]) if d else []})

    # ------------------------------------------------------------ system
    def disk(): u = shutil.disk_usage(s.data_dir); return {"total_gib": round(u.total / 2**30, 1), "free_gib": round(u.free / 2**30, 1)}

    @app.get("/api/system/health")
    def health(a: Auth = Depends(current)):
        rt = runner.verify()
        la = os.getloadavg()
        mi = {l.split(":")[0]: int(l.split()[1]) // 1024 for l in open("/proc/meminfo")}
        act = db.q("SELECT id,state FROM tasks WHERE state IN('QUEUED','PLANNING','RUNNING','VALIDATING','APPLYING')")
        info = dict(model.health())
        if s.model_endpoint.startswith("unix:"):
            info["endpoint"] = "Private local socket"
            if info.get("status") != "ready":
                info["isolation"] = {"sandboxed": False, "detail": "Waiting for the private inference service"}
        return {"version": app_version(), "project_execution": "disabled" if not rt.ok else "enabled", "time": time.time(), "api": "ok", "db": "ok", "model": info, "model_usage": model.totals,
                "sandbox": {"verified": rt.ok, "checks": rt.checks, "execution": "enabled" if rt.ok else "BLOCKED (fail-closed)", "templates": list(getattr(rt, "templates", []) or []), "measured": dict(getattr(rt, "measured", {}) or {}), "reconciled": bool(getattr(rt, "reconciled", False))},
                "pending_approvals": db.one("SELECT COUNT(*) n FROM tasks WHERE state='AWAITING_APPROVAL'")["n"],
                "cpu": {"load1": la[0], "cores": os.cpu_count()},
                "memory": {"total_mib": mi["MemTotal"], "available_mib": mi["MemAvailable"]}, "disk": disk(),
                "active_tasks": [dict(r) for r in act], "worker_alive": orch.thread.is_alive(),
                "publisher": {"configured": publisher.available(), "note": "the API cannot write original repositories; approved changes are applied only by the restricted publisher"},
                "counts": {r["state"]: r["n"] for r in db.q("SELECT state, COUNT(*) n FROM tasks GROUP BY state")}}

    @app.get("/api/settings")
    def settings_view(a: Auth = Depends(current)):
        from dataclasses import asdict
        return {"limits": asdict(s.limits), "model": {"endpoint": "Private local socket" if s.model_endpoint.startswith("unix:") else s.model_endpoint, "name": s.model_name},
                "runtime": {"version": app_version(), "project_execution": "disabled in this release" if not s.runner_socket else "configured (experimental)", "docker_access": "none"},
                "tools": [{"name": t.name, "kind": t.kind, "timeout_s": t.timeout_s} for t in REGISTRY.values()],
                "security": {"cookie_secure": s.cookie_secure, "publisher_configured": publisher.available(), "import_dir": s.import_dir.name,
                             "note": "Limits and runtime policy are fixed at start-up from the environment; the model and API cannot change them."}}

    @app.post("/api/settings/model")
    def set_model(body: ModelCfgIn, a: Auth = Depends(need_admin)):
        try: validate_endpoint(body.endpoint)
        except ValueError as e: raise HTTPException(400, str(e))
        if s.model_endpoint.startswith("unix:") and body.endpoint != s.model_endpoint:
            raise HTTPException(403, "Managed inference must use the installed private socket")
        object.__setattr__(s, "model_name", body.name); object.__setattr__(s, "model_endpoint", body.endpoint)
        model.s = s; model.set_endpoint(body.endpoint)
        db.audit(a.id, "model_config", body.name, endpoint=body.endpoint); return {"ok": True}

    @app.get("/api/audit")
    def audit(a: Auth = Depends(need_admin), limit: int = 100):
        return [dict(r) for r in db.q("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),))]

    # ------------------------------------------------------------ hardware / models / exports / search
    REPO_ROOT = Path(__file__).resolve().parents[2]

    @app.get("/api/system/hardware")
    def hardware_view(a: Auth = Depends(current)):
        from . import hardware
        hw = hardware.detect(s.data_dir)
        if not a.admin: hw = {k: hw[k] for k in ("arch", "cpu", "ram_total_mib", "ram_available_mib", "disk")}
        return {"hardware": hw, "recommendation": hardware.recommend(hardware.detect(s.data_dir)), "admission": hardware.admission()}

    @app.get("/api/models")
    def models_view(a: Auth = Depends(current)):
        from . import modelmgr
        inv = modelmgr.inventory(s.data_dir, REPO_ROOT)
        inv["active_model_name"] = s.model_name
        inv["install_hint"] = "Install with: ./interllm models install <id> [--accept-license]"
        return inv

    @app.post("/api/models/select")
    def models_select(body: ModelSel, a: Auth = Depends(need_admin)):
        from . import modelmgr
        try: m = modelmgr.select(s.data_dir, REPO_ROOT, body.id)
        except modelmgr.ModelError as e: raise HTTPException(400, str(e))
        db.audit(a.id, "model_select", body.id)
        return {"ok": True, "selected": m["id"], "note": "Restart InterLLM (./interllm restart) to load the selected model."}

    @app.post("/api/models/remove")
    def models_remove(body: ModelSel, a: Auth = Depends(need_admin)):
        from . import modelmgr
        if db.one("SELECT 1 FROM tasks WHERE state NOT IN ('COMPLETED','REJECTED','FAILED','CANCELLED','BLOCKED','AWAITING_APPROVAL')"):
            raise HTTPException(409, "Wait until active tasks finish.")
        try: modelmgr.remove(s.data_dir, REPO_ROOT, body.id)
        except modelmgr.ModelError as e: raise HTTPException(400, str(e))
        db.audit(a.id, "model_remove", body.id); return {"ok": True}

    @app.get("/api/tasks/{tid}/export")
    def export_report(tid: str, format: str = "md", a: Auth = Depends(current)):
        from . import reports
        d = report(tid, a)
        if format == "json": return JSONResponse(d, headers={"Content-Disposition": f'attachment; filename="report-{tid[:8]}.json"'})
        if format == "md": return Response(reports.markdown(d), media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="report-{tid[:8]}.md"', "X-Content-Type-Options": "nosniff"})
        if format == "html": return Response(reports.printable_html(d), media_type="text/html; charset=utf-8", headers={"Content-Security-Policy": reports.CSP, "X-Content-Type-Options": "nosniff", "Content-Disposition": f'inline; filename="report-{tid[:8]}.html"'})
        raise HTTPException(400, "format must be md, json or html")

    def _index_path(pid: int) -> Path: return s.data_dir / "index" / f"project-{pid}.db"

    @app.post("/api/projects/{pid}/index")
    def index_project(pid: int, body: Strict, a: Auth = Depends(current)):
        from . import search
        level(a, pid, "read")
        pr = db.one("SELECT root FROM projects WHERE id=?", (pid,))
        if not pr: raise HTTPException(404, "not found")
        return search.update(Path(pr["root"]), _index_path(pid))

    @app.get("/api/projects/{pid}/search")
    def search_project(pid: int, q: str = Query(max_length=200), kind: str = "content", a: Auth = Depends(current)):
        from . import search
        level(a, pid, "read")
        if not isinstance(q, str) or not q.strip() or len(q) > 200: raise HTTPException(400, "bad query")
        if kind == "content": r = search.search_content(_index_path(pid), q)
        elif kind == "symbol": r = search.search_symbol(_index_path(pid), q)
        elif kind == "file": r = search.search_files(_index_path(pid), q)
        else: raise HTTPException(400, "kind must be content, symbol or file")
        return redact_obj({"results": r})

    # ------------------------------------------------------------ static UI
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.is_dir():
        @app.get("/{path:path}")
        def spa(path: str):
            if path == "api" or path.startswith("api/"): raise HTTPException(404, "no such API route")        # an unknown API path is an error, never the HTML page
            f = (dist / path).resolve()
            if path and dist in f.parents and f.is_file(): return FileResponse(f)
            return FileResponse(dist / "index.html")
    return app
