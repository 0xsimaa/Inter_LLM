import argparse

from .loans import LoanDesk


def main(argv=None):
    parser = argparse.ArgumentParser(prog="library")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("loans")
    args = parser.parse_args(argv)
    desk = LoanDesk()
    if args.cmd == "loans":
        for loan in desk.loans:
            print(loan)
    return 0
