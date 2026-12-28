"""python -m runner serve | qualify | status   (run as the worker identity, never as root)"""
import json, os, sys

from . import protocol as P
from .config import from_env
from .executor import Executor
from .qualify import Qualifier
from .report import ReportError, check_destination, write_report
from .server import Server
from .spawn import DefaultSpawner, clean_env


def main():
    if os.geteuid() == 0: sys.exit("refusing to run as root")
    cfg = from_env()
    ex = Executor(cfg, DefaultSpawner(clean_env(cfg.docker_config_dir)))
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "status": print(json.dumps(ex.verify(force=True), indent=1))
    elif cmd == "qualify":
        base = os.environ.get("RUNNER_REPORT_PATH", "")
        if base:
            try: check_destination(base)                         # fail BEFORE the long run: a bad destination must not cost a whole qualification
            except ReportError as e: sys.exit(f"cannot start: {e}")
        rep = Qualifier(ex).run(); text = json.dumps(rep, indent=1)
        if base:
            try: print("report: " + str(write_report(text, base)), file=sys.stderr)         # a NEW private file per attempt; earlier reports are never touched
            except (ReportError, OSError) as e: print(text); print(f"REPORT NOT SAVED ({e}); the full report is printed above", file=sys.stderr)
        else: print(text)
        print("qualified" if rep.get("qualified") else "NOT QUALIFIED: " + str(rep.get("reason", "see report")), file=sys.stderr)
        sys.exit(0 if rep.get("qualified") is True and rep.get("reconciled") is True else 1)
    elif cmd == "serve":
        srv = Server(cfg, ex, P.load_token(cfg.token_path), log=lambda *a: print(*a, file=sys.stderr, flush=True))
        s = srv.bind(); print("runner listening", cfg.ipc_path, flush=True); srv.serve(s)
    else: sys.exit("usage: python -m runner serve|qualify|status")


if __name__ == "__main__": main()
