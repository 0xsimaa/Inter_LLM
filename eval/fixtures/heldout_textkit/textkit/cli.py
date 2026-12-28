import argparse

from .io import read_lines
from .stats import word_count


def main(argv=None):
    parser = argparse.ArgumentParser(prog="textkit")
    sub = parser.add_subparsers(dest="cmd", required=True)
    count = sub.add_parser("count")
    count.add_argument("path")
    args = parser.parse_args(argv)
    if args.cmd == "count":
        print(word_count("\n".join(read_lines(args.path))))
    return 0
