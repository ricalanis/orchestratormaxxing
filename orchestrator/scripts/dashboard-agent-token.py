#!/usr/bin/env python3
"""Issue, list or revoke dashboard member credentials. Tokens print only on add."""
import argparse
import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard.outline.proposals import issue_token, token_members, revoke_token


def validate_name(name):
    # Read the authoritative default without importing api.py and booting the dashboard.
    tree = ast.parse((Path(__file__).resolve().parents[1] / "dashboard/api.py").read_text())
    comment = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "CommentCreate")
    author = next(node for node in comment.body if isinstance(node, ast.AnnAssign) and node.target.id == "author")
    operator = ast.literal_eval(author.value)
    if (not re.fullmatch(r"[a-z0-9][a-z0-9_.:@-]{1,39}", name)
            or name.lower() in {operator.lower(), "operator", "operador", "tu", "tú"}):
        raise ValueError("Invalid member name: use 2 to 40 lowercase characters; operator names are reserved")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(1, "Invalid command or member name\n")


def main():
    parser = Parser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("add", "revoke"):
        sub.add_parser(command).add_argument("name")
    sub.add_parser("list")
    args = parser.parse_args()
    path = Path.home() / ".config" / "orchestratormaxxing" / "agent-tokens.json"
    try:
        if args.command in ("add", "revoke"):
            validate_name(args.name)
        if args.command == "add":
            print(issue_token(path, args.name))
        elif args.command == "list":
            print("\n".join(token_members(path)))
        else:
            revoke_token(path, args.name)
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
