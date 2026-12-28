import argparse

from .report import render
from .store import Store


def main(argv=None):
    parser = argparse.ArgumentParser(prog="inventory")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("value")
    args = parser.parse_args(argv)
    store = Store()
    if args.cmd == "list":
        print(render(store))
    elif args.cmd == "value":
        print(store.total_value())
    return 0
