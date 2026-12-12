"""Administer workspace accounts without printing passwords.

Passwords are read from a hidden prompt, or from the AAT_NEW_PASSWORD environment variable for automation.

  uv run --locked python -m scripts.manage_users list
  uv run --locked python -m scripts.manage_users create <username>
  uv run --locked python -m scripts.manage_users reset-password <username>
  uv run --locked python -m scripts.manage_users disable <username> | enable <username>
  uv run --locked python -m scripts.manage_users assign-unowned <username>   # legacy projects without an owner
"""

import argparse
import getpass
import os
import secrets

from sqlalchemy import delete, select

from app.auth import AuthError, check_password, hash_password, normalize_username, set_password
from app.config import Settings
from app.db import Project, ProjectOwner, User, UserSession, database


def read_password(username):
    value = os.environ.get("AAT_NEW_PASSWORD")
    if value is None:
        value = getpass.getpass("New password: ")
        if value != getpass.getpass("Repeat password: "):
            raise SystemExit("Passwords do not match.")
    check_password(value, username)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["list", "create", "reset-password", "disable", "enable", "assign-unowned"])
    parser.add_argument("username", nargs="?")
    args = parser.parse_args()
    engine, sessions = database(Settings().database_url)
    try:
        if args.action == "list":
            with sessions() as db:
                for user in db.scalars(select(User).order_by(User.created_at)):
                    owned = len(db.scalars(select(ProjectOwner.project_id).where(ProjectOwner.owner_key == user.owner_key)).all())
                    print(f"{user.username:32} {'disabled' if user.disabled else 'active':8} projects={owned} "
                          f"created={user.created_at:%Y-%m-%d}")
            return
        if not args.username:
            raise SystemExit("A username is required for this action.")
        name = normalize_username(args.username)
        if args.action == "create":
            password = read_password(name)
            with sessions.begin() as db:
                if db.scalar(select(User).where(User.username == name)):
                    raise SystemExit("That username already exists.")
                db.add(User(username=name, password_hash=hash_password(password), owner_key=secrets.token_hex(32)))
            print(f"Created {name}.")
        elif args.action == "reset-password":
            set_password(sessions, name, read_password(name))
            print(f"Password reset for {name}; existing sessions were ended.")
        elif args.action in {"disable", "enable"}:
            with sessions.begin() as db:
                user = db.scalar(select(User).where(User.username == name))
                if user is None:
                    raise SystemExit("No such user.")
                user.disabled = args.action == "disable"
                db.execute(delete(UserSession).where(UserSession.user_id == user.id))
            print(f"{name} is now {'disabled' if args.action == 'disable' else 'active'}.")
        elif args.action == "assign-unowned":
            with sessions.begin() as db:
                user = db.scalar(select(User).where(User.username == name))
                if user is None:
                    raise SystemExit("No such user.")
                owned = select(ProjectOwner.project_id)
                ids = db.scalars(select(Project.id).where(Project.id.notin_(owned))).all()
                for project_id in ids:
                    db.add(ProjectOwner(project_id=project_id, owner_key=user.owner_key))
            print(f"Assigned {len(ids)} previously unowned project(s) to {name}.")
    except AuthError as error:
        raise SystemExit(str(error)) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
