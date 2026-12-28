#!/usr/bin/env python3
"""Owner-run project registration (publisher source + sanitized import + approver binding + database row). It lives OUTSIDE the `app` package on purpose:
the API/web tier must never be able to import the publisher or touch an original. Run through `./interllm add-project|pick-project`."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from app.localproject import Refused, check_name, pick_folder, validate


def summary_lines(info: dict, name: str) -> list[str]:
    g = info["git"]; lines = [f"  name          {name}", f"  location      {info['path']}", f"  files         {info['files']} files in {info['directories']} directories, {info['bytes'] / 1024:.0f} KiB",
                              f"  languages     {', '.join(f'{k} ({v})' for k, v in list(info['languages'].items())[:5]) or 'n/a'}"]
    if g.get("is_git"):
        lines.append(f"  git           branch {g.get('branch') or '?'}, HEAD {g.get('head') or '?'}, " + (f"{g['uncommitted']} uncommitted change(s)" if "uncommitted" in g else g.get("inspection", "")))
    else: lines.append("  git           not a git repository (a plain directory is fine)")
    lines.append(f"  protected     {info['excluded_protected']} credential/secret file(s) will NOT be imported or shown to the model; {info['excluded_other']} other file(s) skipped (size/links/binary)")
    return lines


def add_project(path: str, name: str | None, *, env=os.environ, assume_yes=False, ask=input, out=print) -> int:
    """Interactive, owner-run registration. Returns the project id."""
    from publisher.core import Publisher, PublishError, load_approvers
    from publisher import approver
    from app.config import Settings
    from app.db import DB
    from app.projects import ProjectError, register_import
    s = Settings()
    for k in ("PUBLISHER_STATE", "PUBLISHER_APPROVERS"):
        if not env.get(k): raise Refused(f"{k} is not set; run this through ./interllm (it sets up the local environment)")
    forbidden = tuple(x for x in (str(s.data_dir), env.get("INTERLLM_CONFIG_DIR", ""), env.get("INTERLLM_RUNTIME_DIR", ""), env.get("INTERLLM_STATE_DIR", ""), env.get("INTERLLM_CACHE_DIR", "")) if x)
    info = validate(path, forbidden=forbidden, limits=s.limits); name = check_name(name or info["name_suggestion"])
    out("Selected directory:"); [out(l) for l in summary_lines(info, name)]
    if not assume_yes:
        if ask("Give InterLLM a sanitized working copy of this directory and allow reviewed changes to be written back to it? [y/N] ").strip().lower() not in ("y", "yes"): raise Refused("cancelled; nothing was changed")
    db = DB(s.db_path); admin = db.one("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1")
    if not admin: raise Refused("no administrator exists yet; run `./interllm init` first")
    pub = Publisher(Path(env["PUBLISHER_STATE"]), load_approvers(env["PUBLISHER_APPROVERS"], trusted_uids=(os.getuid(),)))
    dup = pub.db.execute("SELECT id, name FROM sources WHERE path=?", (info["path"],)).fetchone()
    reuse = None
    if dup:
        if db.one("SELECT 1 FROM projects WHERE source_id=?", (dup[0],)): raise Refused(f"that directory is already added as {dup[1]!r}")
        reuse = dup                        # the project was removed earlier; the publisher still knows the directory, so re-attach it instead of refusing
        if name != dup[1]: out(f"Note: this directory was registered before as {dup[1]!r}; that name is reused.")
        name = dup[1]
    if db.one("SELECT 1 FROM projects WHERE name=?", (name,)) or (not reuse and pub.db.execute("SELECT 1 FROM sources WHERE name=?", (name,)).fetchone()): raise Refused(f"the name {name!r} is already used; choose another with --name")
    try:
        if reuse: pub.repin(reuse[0])          # the owner has just confirmed this directory; it may be a fresh clone at the same path
        src = {"id": reuse[0]} if reuse else pub.register(name, info["path"]); s.import_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        pub.import_source(src["id"], s.import_dir / name); approver.bind_source(src["id"], info["path"], rebind=bool(reuse))
        pid = register_import(db, s, name, name, admin["id"])
    except (PublishError, ProjectError) as e: raise Refused(f"registration failed: {getattr(e, 'message', e)}")
    out(f"Added project {name!r} (id {pid}). Open the web interface to start a task."); return pid


def refresh_project(name: str, *, env=os.environ, out=print) -> int:
    """Re-import a registered project so InterLLM sees edits you made outside it (your editor, git pull, ...). Same publisher import that runs after every approved
    change; the original is only read. Refused while a task for the project is queued or running. Proposals made earlier become stale and are refused at approval."""
    from publisher.core import Publisher, PublishError, load_approvers
    from app.config import Settings
    from app.db import DB
    s = Settings()
    for k in ("PUBLISHER_STATE", "PUBLISHER_APPROVERS"):
        if not env.get(k): raise Refused(f"{k} is not set; run this through ./interllm (it sets up the local environment)")
    db = DB(s.db_path); proj = db.one("SELECT id, root FROM projects WHERE name=?", (name,))
    if not proj: raise Refused(f"no project named {name!r}; see ./interllm list-projects")
    busy = db.one("SELECT COUNT(*) AS n FROM tasks WHERE project_id=? AND state IN ('QUEUED','PLANNING','RUNNING','VALIDATING')", (proj["id"],))["n"]
    if busy: raise Refused(f"{busy} task(s) for {name!r} are still queued or running; wait for them or cancel them first")
    waiting = db.one("SELECT COUNT(*) AS n FROM tasks WHERE project_id=? AND state='AWAITING_APPROVAL'", (proj["id"],))["n"]
    pub = Publisher(Path(env["PUBLISHER_STATE"]), load_approvers(env["PUBLISHER_APPROVERS"], trusted_uids=(os.getuid(),)))
    src = pub.db.execute("SELECT id FROM sources WHERE name=?", (name,)).fetchone()
    if not src: raise Refused(f"{name!r} has no registered source directory; remove and add the project again")
    try: pub.import_source(src[0], Path(proj["root"]))
    except PublishError as e:
        hint = " If you replaced or re-cloned the directory, run ./interllm remove-project NAME --with-history and add it again." if "identity changed" in str(e) else ""
        raise Refused(f"refresh failed: {getattr(e, 'message', e)}.{hint}")
    db.audit(None, "project_refresh", name)
    out(f"Refreshed {name!r} from its original directory." + (f" {waiting} proposal(s) waiting for approval were made against older content and will be refused; reject and re-run them." if waiting else "")); return 0


def main(a):
    try:
        if a[:1] == ["refresh-project"]:
            if len(a) != 2: sys.exit("usage: refresh-project NAME")
            return refresh_project(a[1])
        if a[:1] == ["pick-project"]:
            path = pick_folder()
            if not path: sys.exit("no folder chosen; nothing was changed")
        elif a[:1] == ["add-project"] and len(a) >= 2: path = a[1]
        else: sys.exit("usage: add-project PATH [--name NAME] [--yes] | pick-project [--name NAME] | refresh-project NAME")
        add_project(path, a[a.index("--name") + 1] if "--name" in a else None, assume_yes="--yes" in a)
    except Refused as e: sys.exit(f"refused: {e}")
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
