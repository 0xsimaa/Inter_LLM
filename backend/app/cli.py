"""Operator CLI (local, no network):
  python -m app.cli init                      first-run setup: creates the first administrator (interactive: username, hidden password + confirmation)
  python -m app.cli create-user NAME [--admin]
  python -m app.cli reset-password NAME       sets a new password (hidden prompt + confirmation) and ends that user's sessions
  python -m app.cli mfa-enroll NAME | mfa-remove NAME   (remote profile second factor; local, never over the network)
  python -m app.cli list-users | list-projects | remove-project NAME [--with-history] [--yes]
  python -m app.cli backup [--out DIR] | restore FILE | models list|select|remove | doctor
Passwords are NEVER taken from command-line arguments. For automation they may come from the AGENT_PASSWORD environment variable.
A weak password (short or common) is always refused."""
import getpass, json, os, sys, time
from pathlib import Path
from .config import Settings
from .db import DB
from . import security


def ask_password(username: str, s: Settings, *, new=True) -> str:
    pw = os.environ.get("AGENT_PASSWORD")
    if pw is None:
        if not sys.stdin.isatty(): sys.exit("a password needs a terminal (or AGENT_PASSWORD in the environment for automation); it is never accepted as an argument")
        pw = getpass.getpass("New password: ")
        if new and getpass.getpass("Repeat password: ") != pw: sys.exit("passwords differ")
    why = security.weakness(pw, username)
    if why: sys.exit(f"password rejected: {why}.")
    return pw


def valid_name(n: str) -> str:
    import re
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,31}", n or ""): sys.exit("username must be 2-32 characters: letters, digits, '_', '.', '-'")
    return n


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv); s = Settings(); cmd = a[0] if a else ""
    if cmd == "list-users":
        db = DB(s.db_path)
        for r in db.q("SELECT username, role, disabled FROM users ORDER BY id"): print(f"{r['username']}\t{r['role']}\t{'disabled' if r['disabled'] else 'active'}")
        return 0
    if cmd == "init":
        db = DB(s.db_path)
        if db.one("SELECT 1 FROM users LIMIT 1"): sys.exit("already initialised: users exist. Use `create-user` or `reset-password`.")
        name = os.environ.get("AGENT_USERNAME")
        if name is None:
            if not sys.stdin.isatty(): sys.exit("first-run setup needs a terminal (or AGENT_USERNAME and AGENT_PASSWORD in the environment)")
            name = input("Administrator username [admin]: ").strip() or "admin"
        name = valid_name(name); pw = ask_password(name, s)
        db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)", (name, security.hash_password(pw), "admin", time.time())); db.audit(None, "init", name)
        print(f"created administrator {name!r}"); return 0
    if cmd == "create-user" and len(a) >= 2:
        db = DB(s.db_path); name = valid_name(a[1]); pw = ask_password(name, s)
        if db.one("SELECT 1 FROM users WHERE username=?", (name,)): sys.exit("user exists")
        db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)", (name, security.hash_password(pw), "admin" if "--admin" in a else "user", time.time()))
        print("created", name); return 0
    if cmd in ("mfa-enroll", "mfa-remove") and len(a) >= 2:
        from . import mfa
        db = DB(s.db_path); u = db.one("SELECT id FROM users WHERE username=?", (a[1],))
        if not u: sys.exit("no such user")
        if cmd == "mfa-remove":
            db.x("DELETE FROM user_mfa WHERE user_id=?", (u["id"],)); db.x("DELETE FROM sessions WHERE user_id=?", (u["id"],)); db.audit(u["id"], "mfa_removed", a[1]); print("second factor removed; sessions ended"); return 0
        if db.one("SELECT 1 FROM user_mfa WHERE user_id=?", (u["id"],)): sys.exit("already enrolled; run mfa-remove first")
        sec, codes = mfa.new_secret(), mfa.new_recovery()
        print("Add this account to an authenticator app (type the key by hand or use the URI):\n  key: " + sec + "\n  uri: " + mfa.uri(sec, a[1]))
        print("Recovery codes (each works once; store them offline, they are shown only now):"); [print("  " + c) for c in codes]
        got = os.environ.get("AGENT_OTP") or (input("Enter the 6-digit code now showing in the app to confirm: ") if sys.stdin.isatty() else "")
        hit = mfa.verify(sec, got, 0)
        if hit is None: sys.exit("code did not match; nothing was enrolled")
        db.x("INSERT INTO user_mfa VALUES(?,?,?,?,?)", (u["id"], sec, hit, json.dumps([mfa.recovery_hash(c) for c in codes]), time.time())); db.audit(u["id"], "mfa_enrolled", a[1]); print("second factor enrolled"); return 0
    if cmd == "reset-password" and len(a) >= 2:
        db = DB(s.db_path); u = db.one("SELECT id FROM users WHERE username=?", (a[1],))
        if not u: sys.exit("no such user")
        pw = ask_password(a[1], s)
        db.x("UPDATE users SET pw_hash=?, disabled=0 WHERE id=?", (security.hash_password(pw), u["id"])); db.x("DELETE FROM sessions WHERE user_id=?", (u["id"],)); db.audit(u["id"], "password_reset", a[1])
        print("password updated; all sessions of that user ended"); return 0
    if cmd == "list-projects":
        db = DB(s.db_path)
        for r in db.q("SELECT p.id, p.name, (SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id) n FROM projects p ORDER BY p.id"): print(f"{r['id']}\t{r['name']}\t{r['n']} task(s)")
        return 0
    if cmd == "remove-project" and len(a) >= 2:
        # Unregisters the project and deletes only InterLLM's sanitized COPY. The original repository is never touched (this process cannot write it).
        import shutil
        db = DB(s.db_path); p = db.one("SELECT * FROM projects WHERE name=?", (a[1],))
        if not p: sys.exit("no such project")
        n = db.one("SELECT COUNT(*) n FROM tasks WHERE project_id=?", (p["id"],))["n"]
        if db.one("SELECT 1 FROM tasks WHERE project_id=? AND state NOT IN ('COMPLETED','REJECTED','FAILED','CANCELLED','BLOCKED')", (p["id"],)): sys.exit("project has unfinished tasks; cancel or finish them first")
        if n and "--with-history" not in a: sys.exit(f"project has {n} task(s) of history; re-run with --with-history to delete that history too (your original repository is never deleted)")
        if "--yes" not in a:
            if not sys.stdin.isatty() or input(f"Unregister {a[1]!r} and delete its task history and sanitized copy? Your original files stay. [y/N] ").strip().lower() not in ("y", "yes"): sys.exit("cancelled")
        db.x("DELETE FROM tasks WHERE project_id=?", (p["id"],)); db.x("DELETE FROM project_permissions WHERE project_id=?", (p["id"],)); db.x("DELETE FROM projects WHERE id=?", (p["id"],))
        root = Path(p["root"]).resolve(); imp = s.import_dir.resolve()
        if imp in root.parents and not root.is_symlink() and root.is_dir(): shutil.rmtree(root)
        idx = s.data_dir / "index" / f"project-{p['id']}.db"
        if idx.exists(): idx.unlink()
        db.audit(None, "remove_project", a[1]); print("removed", a[1]); return 0
    if cmd == "backup":
        from . import backup as bk
        out = Path(a[a.index("--out") + 1]) if "--out" in a else s.data_dir / "backups"
        try: print("backup written:", bk.create(s.data_dir, out)); return 0
        except bk.BackupError as e: sys.exit(f"backup failed: {e}")
    if cmd == "restore" and len(a) >= 2:
        from . import backup as bk
        if "--yes" not in a and (not sys.stdin.isatty() or input("Restore replaces the current database (a copy of it is kept). Stop InterLLM first. Continue? [y/N] ").strip().lower() not in ("y", "yes")): sys.exit("cancelled")
        try: print(bk.restore(Path(a[1]), s.data_dir)); return 0
        except (bk.BackupError, OSError, ValueError) as e: sys.exit(f"restore failed: {e}")
    if cmd == "models":
        from . import modelmgr
        repo = Path(os.environ.get("INTERLLM_RUNTIME_ROOT", Path(__file__).resolve().parents[2]))
        sub = a[1] if len(a) > 1 else "list"
        try:
            if sub == "list":
                inv = modelmgr.inventory(s.data_dir, repo)
                for m in inv["models"]: print(f"{'*' if m['selected'] else ' '} {m['id']:34} {m['size_bytes']/2**30:5.2f} GiB  {'installed' if m['installed'] else 'not installed':13} {'verified' if m['verified'] else ''}  license: {m['license']}")
                print("recommendation:", inv["recommendation"]); return 0
            if sub == "select" and len(a) > 2: modelmgr.select(s.data_dir, repo, a[2]); print("selected; run ./interllm restart to load it"); return 0
            if sub == "remove" and len(a) > 2: modelmgr.remove(s.data_dir, repo, a[2]); print("removed"); return 0
        except modelmgr.ModelError as e: sys.exit(str(e))
        sys.exit("usage: models list | select ID | remove ID | install ID [--accept-license]")
    if cmd == "doctor":
        from . import hardware
        hw = hardware.detect(s.data_dir); rec = hardware.recommend(hw)
        print(json.dumps({"hardware": hw, "recommendation": rec, "admission": hardware.admission(hw)}, indent=1)); return 0
    sys.exit(__doc__)


if __name__ == "__main__": sys.exit(main())
