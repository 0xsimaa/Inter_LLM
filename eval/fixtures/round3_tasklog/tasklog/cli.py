import argparse

from .reports import render
from .store import TaskStore

STORE = TaskStore()
STORE.add("write docs")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="tasklog")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    dn = sub.add_parser("done")
    dn.add_argument("id", type=int)
    args = parser.parse_args(argv)
    if args.cmd == "list":
        print(render(STORE.tasks.values()))
    elif args.cmd == "done":
        STORE.finish(args.id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
