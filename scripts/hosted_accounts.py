"""Manage hosted pilot accounts. Passwords are never accepted as command arguments.

    uv run --locked python -m scripts.hosted_accounts --file /etc/ai-agent-team/accounts.json list
    uv run --locked python -m scripts.hosted_accounts --file ... add ali            # asks for a password
    uv run --locked python -m scripts.hosted_accounts --file ... add bandar --generate
    uv run --locked python -m scripts.hosted_accounts --file ... remove bandar

Changes apply to new sign-ins at once. Removing an account or changing its password ends its sessions.
"""

import argparse
import getpass
import secrets
import sys
from pathlib import Path

from app.hosted import MIN_PASSWORD_LENGTH, USERNAME, Accounts, hash_password


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    add = commands.add_parser("add", help="add an account or replace its password")
    add.add_argument("username")
    add.add_argument("--generate", action="store_true", help="create and print a random password once")
    remove = commands.add_parser("remove")
    remove.add_argument("username")
    args = parser.parse_args(argv)

    accounts = Accounts(args.file)
    entries = dict(accounts.load()) if args.file.exists() else {}
    if args.command == "list":
        print("\n".join(sorted(entries)) or "No accounts.")
        return 0
    username = args.username.strip().lower()
    if not USERNAME.fullmatch(username):
        parser.error("Account names use 2-32 lowercase letters, digits, dots, dashes or underscores")
    if args.command == "remove":
        if entries.pop(username, None) is None:
            parser.error(f"No account named {username}")
        accounts.save(entries)
        print(f"Removed {username}.")
        return 0
    if args.generate:
        password = secrets.token_urlsafe(12)
    else:
        password = getpass.getpass(f"Password for {username} (at least {MIN_PASSWORD_LENGTH} characters): ")
        if password != getpass.getpass("Repeat the password: "):
            parser.error("The passwords do not match")
    entries[username] = hash_password(password)
    accounts.save(entries)
    print(f"Saved {username}.")
    if args.generate:
        print(f"Password (shown once, give it to {username} privately): {password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
