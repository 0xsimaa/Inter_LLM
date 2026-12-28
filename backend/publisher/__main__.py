"""env: PUBLISHER_STATE, PUBLISHER_KEY (channel secret), PUBLISHER_APPROVERS (root-owned public-key file), PUBLISHER_SOCKET, PUBLISHER_API_UID
   python -m publisher register NAME PATH | import NAME DEST | serve | recover | verify-audit    (state: $PUBLISHER_STATE, key: $PUBLISHER_KEY)"""
import os, sys
from pathlib import Path

from runner import protocol as P

from .core import Publisher, PublishError
from .server import PublisherServer


def main():
    a = sys.argv[1:]; state = Path(os.environ.get("PUBLISHER_STATE", "data/publisher")); key = P.load_token(os.environ["PUBLISHER_KEY"])   # key = IPC channel secret only; it carries NO publishing authority
    from .core import load_approvers
    pub = Publisher(state, load_approvers(os.environ["PUBLISHER_APPROVERS"], trusted_uids=tuple(int(x) for x in os.environ.get("PUBLISHER_TRUSTED_UIDS", "0").split(","))))
    try:
        if a[:1] == ["register"]: print(pub.register(a[1], a[2]))
        elif a[:1] == ["import"]:
            src = pub.db.execute("SELECT id FROM sources WHERE name=?", (a[1],)).fetchone()
            print(pub.import_source(src[0], Path(a[2])))
        elif a[:1] == ["recover"]:
            done = pub.recover(); print({"recovered": done, "conflicts": pub.conflicts})
            if pub.conflicts: sys.exit("recovery stopped on conflicts (backups kept in the journal; nothing was overwritten): resolve them by hand, then run `recover` again")
        elif a[:1] == ["verify-audit"]: print("chain ok" if pub.verify_audit_chain() else "CHAIN BROKEN")
        elif a[:1] == ["serve"]:
            pub.recover()
            if pub.conflicts: print("WARNING: unresolved recovery conflicts (publications to those repositories are refused until resolved):", pub.conflicts, file=sys.stderr, flush=True)
            srv = PublisherServer(pub, key, os.environ["PUBLISHER_SOCKET"], int(os.environ["PUBLISHER_API_UID"]), log=lambda *x: print(*x, file=sys.stderr, flush=True))
            s = srv.bind(); print("publisher listening", os.environ["PUBLISHER_SOCKET"], flush=True); srv.serve(s)
        else: sys.exit(__doc__)
    except (PublishError, KeyError, IndexError) as e: sys.exit(f"error: {e}")


if __name__ == "__main__": main()
