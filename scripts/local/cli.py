#!/usr/bin/env python3
"""Standard-mode commands behind ./interllm (account setup, projects, approval, lifecycle). Runs the application code from the installed read-only runtime."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from layout import Layout  # noqa: E402
import services  # noqa: E402

KEEP_BY_DEFAULT = "config (approval key, approvers), the database, imports, publisher state, snapshots, workspaces and models"


def app_env(L: Layout) -> dict:
    rt = L.runtime_dir(); sb = services.sandbox_ok(rt)
    e = {**L.service_env(sandbox=sb), "PYTHONPATH": str(rt / "backend"), "INTERLLM_RUNTIME_ROOT": str(rt), "INTERLLM_USER_HOME": os.environ.get("HOME", "")}
    for k in ("AGENT_USERNAME", "AGENT_PASSWORD", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XAUTHORITY", "TERM"):
        if k in os.environ: e[k] = os.environ[k]
    if os.environ.get("AGENT_EXTERNAL_ACCESS") == "1": e.pop(None)
    return e


def need_install(L: Layout):
    if not L.installed(): sys.exit("InterLLM is not installed yet: run ./install.sh first")


def app_cli(L: Layout, *args) -> int:
    need_install(L); services.prepare(L); rt = L.runtime_dir()
    return subprocess.run([str(L.venv / "bin" / "python"), "-B", "-m", "app.cli", *args], cwd=rt / "backend", env=app_env(L)).returncode


def cmd_init(L: Layout, a) -> int:
    need_install(L); services.prepare(L)
    n = subprocess.run([str(L.venv / "bin" / "python"), "-B", "-m", "app.cli", "list-users"], cwd=L.runtime_dir() / "backend", env=app_env(L), capture_output=True, text=True).stdout.strip()
    if n: print("An account already exists; skipping account creation (use `./interllm reset-password NAME` to change a password).")
    else:
        print("Create your administrator account. The password is typed hidden and is never stored in plain text.")
        if app_cli(L, "init") != 0: return 1
    if not L.approvers.exists():
        print("\nNow create your APPROVAL KEY. It signs the changes you accept; the AI and the web server never see it. Choose a long passphrase for it.")
        key = L.approver_home / "approval.key"
        if key.exists(): sys.exit(f"{key} exists but no approvers file does; move the key away or restore your approvers file (nothing was overwritten)")
        r = subprocess.run([str(L.venv / "bin" / "python"), "-I", "-B", str(L.runtime_dir() / "scripts/local/approve.py"), "keygen", str(key), "--name", "owner"], env={**app_env(L), "INTERLLM_APPROVER_HOME": str(L.approver_home)}, capture_output=False, stdout=subprocess.PIPE, text=True)
        if r.returncode != 0: return 1
        entry = json.loads(r.stdout.strip().splitlines()[-1]); tmp = L.config / "approvers.json.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f: json.dump([entry], f, indent=1)
        os.replace(tmp, L.approvers); print(f"approval key created: {key}\nBack this file up privately; without it you cannot approve changes (and nobody else can approve for you).")
    print("\nSetup complete. Next: ./interllm add-project DIR   then   ./interllm start"); return 0


def cmd_approve(L: Layout, a) -> int:
    need_install(L)
    if a and a[0] == "sign" and "--key" not in a: a = [*a, "--key", str(L.approver_home / "approval.key")]
    if a and a[0] not in ("sign", "review", "keygen", "register-original", "bind-source", "list"): sys.exit("usage: ./interllm approve review|sign PROPOSAL.json --original ORIGINAL_DIR | bind-source ID DIR")
    return subprocess.run([str(L.venv / "bin" / "python"), "-I", "-B", str(L.runtime_dir() / "scripts/local/approve.py"), *a], env={**app_env(L), "INTERLLM_APPROVER_HOME": str(L.approver_home)}).returncode


def cmd_version(L: Layout, a) -> int:
    v = (ROOT / "VERSION").read_text().strip(); print(f"InterLLM checkout   {v}")
    if L.installed(): print(f"installed runtime   {L.runtime_dir().name}")
    else: print("installed runtime   none (run ./install.sh)")
    return 0


def cmd_update(L: Layout, a) -> int:
    print("Update is a deliberate, two-step process so nothing changes behind your back:\n  1. fetch the new version yourself (for a git checkout: `git pull --ff-only`, then read what changed)\n  2. ./install.sh --yes --no-model --no-llama     (installs the new read-only runtime next to the old one and switches atomically; the previous one is kept for rollback)")
    cmd_version(L, a)
    if L.installed():
        try: cur = L.runtime_dir().name; print("rollback: previous runtimes in", L.apps, "-", ", ".join(sorted(p.name for p in L.apps.iterdir() if p.is_dir() and p.name != cur and not p.name.startswith(".") and not p.is_symlink())) or "none")
        except OSError: pass
    return 0


def cmd_uninstall(L: Layout, a) -> int:
    purge = "--purge" in a
    print("This stops InterLLM and removes the installed program (runtime, virtualenv, caches, logs, llama.cpp build).")
    print("It KEEPS your " + KEEP_BY_DEFAULT + "." if not purge else f"--purge ALSO DELETES: {L.config}, {L.data}, {L.state} (accounts, approval key, imports, models, history).")
    if "--yes" not in a:
        if not sys.stdin.isatty(): sys.exit("needs a terminal (or --yes)")
        if purge and input("Type DELETE MY DATA to confirm: ").strip() != "DELETE MY DATA": sys.exit("cancelled")
        if not purge and input("Proceed? [y/N] ").strip().lower() not in ("y", "yes"): sys.exit("cancelled")
    if services.down(L): return 1
    for p in (L.apps, L.venv, L.cache, L.logs, L.run, L.llama.parent):
        if p.exists():
            for dp, dn, fn in os.walk(p): os.chmod(dp, 0o700)
            shutil.rmtree(p); print("removed", p)
    if purge:
        for p in (L.config, L.data, L.state):
            if p.exists():
                for dp, dn, fn in os.walk(p): os.chmod(dp, 0o700)
                shutil.rmtree(p); print("removed", p)
    else: (L.state / "install.json").unlink(missing_ok=True); print("kept:", KEEP_BY_DEFAULT)
    return 0


def cmd_models(L: Layout, a) -> int:
    if a and a[0] == "install":
        need_install(L)
        cat = json.loads((ROOT / "scripts/model/models.json").read_text())
        ident = a[1] if len(a) > 1 and not a[1].startswith("-") else cat["default"]
        m = cat["models"].get(ident) or sys.exit(f"unknown model {ident!r}; see ./interllm models list")
        if m.get("license_ack_required") and "--accept-license" not in a: sys.exit(f"{ident} is under: {m['license']}\nRead it, then re-run with --accept-license if you accept it.")
        print(f"downloading {m['file']} ({m['size']/2**30:.2f} GiB) from a pinned URL; SHA-256 is verified before it is made visible")
        return subprocess.run([str(L.venv / "bin" / "python"), "-I", "-B", str(L.runtime_dir() / "scripts/model/install_model.py"), ident], env={"PATH": "/usr/bin:/bin", "AGENT_DATA_DIR": str(L.data), "HOME": str(L.data)}).returncode
    return app_cli(L, "models", *(a or ["list"]))


def cmd_sandbox_status(L: Layout, a) -> int:
    rt = L.runtime_dir() if L.installed() else ROOT
    mb = services.sandbox_ok(rt)
    print(f"model isolation (bubblewrap): {'AVAILABLE' if mb else 'UNAVAILABLE - the model will not start'}")
    print("Project execution: disabled in this release. Project commands, tests and builds are never run on this computer; InterLLM reads, proposes and checks syntax only.")
    return 0


def cmd_repair(L: Layout, a) -> int:
    print("Re-installing the read-only runtime from this checkout (data, accounts and keys are not touched).")
    return subprocess.run([str(ROOT / "install.sh"), "--yes", "--no-model", "--no-llama", *a]).returncode


def main(argv):
    L = Layout.resolve(); cmd = argv[0] if argv else ""; a = argv[1:]
    table = {"init": cmd_init, "approve": cmd_approve, "version": cmd_version, "update": cmd_update, "uninstall": cmd_uninstall, "models": cmd_models, "sandbox-status": cmd_sandbox_status, "repair": cmd_repair}
    if cmd in table: return table[cmd](L, a)
    if cmd in ("add-project", "pick-project", "refresh-project", "list-users", "reset-password", "mfa-enroll", "mfa-remove", "create-user", "list-projects", "remove-project", "backup", "restore", "doctor"):
        if cmd in ("add-project", "pick-project", "refresh-project") and not (L.approvers.exists()): sys.exit("run ./interllm init first (it creates your account and approval key)")
        if cmd in ("add-project", "pick-project", "refresh-project"):
            need_install(L); services.prepare(L)
            if cmd == "add-project" and a and not a[0].startswith("-"): a[0] = os.path.abspath(os.path.expanduser(a[0]))     # the PATH argument (a[0]); options such as --name follow it
            return subprocess.run([str(L.venv / "bin" / "python"), "-B", str(L.runtime_dir() / "scripts/local/addproject.py"), cmd, *a], cwd=L.runtime_dir() / "backend", env=app_env(L)).returncode
        return app_cli(L, cmd, *a)
    if cmd in ("up", "down", "status", "health", "logs"): return services.main([cmd, *a])
    sys.exit("unknown command")


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
