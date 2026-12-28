import argparse

from .models import Recipe
from .scaling import scale_recipe

BOOK = {"pancakes": Recipe("pancakes", 4, {"flour": 200, "milk": 300, "egg": 2})}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="recipes")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sc = sub.add_parser("scale")
    sc.add_argument("name")
    sc.add_argument("factor", type=float)
    args = parser.parse_args(argv)
    if args.cmd == "list":
        for name in sorted(BOOK):
            print(name)
    elif args.cmd == "scale":
        print(scale_recipe(BOOK[args.name], args.factor))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
