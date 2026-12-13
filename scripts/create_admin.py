"""Creates an administrator, or sets a new password for an account that is locked out.

    python scripts/create_admin.py alice                  first or additional administrator
    python scripts/create_admin.py alice --reset          new password; also activates the account again

The browser offers the same form on the first visit; this is for servers without one and for a
forgotten administrator password. It may run while LocalMind is running.
"""

import argparse
import ctypes
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from pydantic import ValidationError

from app.config import Settings
from app.db import Database
from app.errors import AppError
from app.schemas.users import SetupAdminIn, UserCreateIn, UserUpdateIn
from app.security import SessionSigner
from app.services.users import CurrentUser, UserService


def _has_terminal() -> bool:
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    if sys.platform != "win32":
        return True
    # For Windows, NUL is a terminal as well. Only a real console has a mode.
    kernel = ctypes.windll.kernel32
    kernel.GetStdHandle.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.GetStdHandle(-10))
    return bool(kernel.GetConsoleMode(handle, ctypes.byref(ctypes.c_ulong())))


def _ask_password() -> str:
    if not _has_terminal():  # getpass would wait forever on Windows
        sys.exit("Run this in a terminal: it asks for the password.")
    password = getpass.getpass("Password (at least 10 characters): ")
    if getpass.getpass("Repeat password: ") != password:
        sys.exit("The two passwords do not match.")
    return password


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an administrator or reset a password.")
    parser.add_argument("username")
    parser.add_argument("--name", help="name shown to others (default: the username)")
    parser.add_argument("--reset", action="store_true", help="set a new password for this account")
    args = parser.parse_args()

    settings = Settings()
    settings.prepare()
    db = Database(settings.db_path)
    db.migrate()
    users = UserService(db, SessionSigner(settings.load_session_secret(), 3600))
    try:
        everyone = users.list_all()
        account = next((user for user in everyone if user.username.lower() == args.username.lower()), None)
        if args.reset:
            if account is None:
                sys.exit(f"There is no account called {args.username}.")
            actor = CurrentUser(account.id, account.username, account.display_name, account.role)
            users.update(actor, account.id, UserUpdateIn(password=_ask_password(), is_active=True))
            print(f"New password set for {account.username}. Open sessions of this account have ended.")
            if not account.is_active:
                print("The account was deactivated and is active again.")
            return 0
        if account is not None:
            sys.exit(f"{account.username} already exists. Use --reset to set a new password.")
        data = {
            "username": args.username,
            "display_name": args.name or args.username,
            "password": _ask_password(),
        }
        first = next((user for user in everyone if user.role == "admin"), None)
        if first is None:
            users.create_first_admin(SetupAdminIn(**data))
        else:
            actor = CurrentUser(first.id, first.username, first.display_name, first.role)
            users.create(actor, UserCreateIn(**data, role="admin"))
        print(f"Administrator {args.username} created.")
        return 0
    except ValidationError as exc:
        # Never print the input: it contains the password.
        sys.exit("\n".join(f"{error['loc'][0]}: {error['msg']}" for error in exc.errors()))
    except AppError as exc:
        sys.exit(exc.message)
    finally:
        db.dispose()


if __name__ == "__main__":
    sys.exit(main())
