"""Loads the invented demo documents and the published evaluation results.

    python scripts/seed_demo.py              the documents belong to the first administrator
    python scripts/seed_demo.py --people     also creates Bob and Carol and shares some documents

Create the administrator first. The script may run while LocalMind is running: it stores the files
and queues them, and the running application processes them. Files that are already there stay as they
are, so running it twice changes nothing.
"""

import argparse
import hashlib
import importlib
import json
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import or_, select

from app.config import PROJECT_ROOT, Settings
from app.db import Database
from app.errors import AppError
from app.models import Document, User
from app.schemas.users import UserCreateIn
from app.security import SessionSigner
from app.services.documents import DocumentService
from app.services.settings import SettingsService
from app.services.users import CurrentUser, UserService

SAMPLES = PROJECT_ROOT / "sample-data"
MANIFEST = PROJECT_ROOT / "evaluation" / "corpus" / "manifest.json"
PEOPLE = {"eval_bob": ("bob", "Bob (HR)"), "eval_carol": ("carol", "Carol (Operations)")}


class NotPossible(Exception):
    """Told to the user before anything was changed."""


def _demo_people(everyone: list[User]) -> dict[str, User]:
    """Bob and Carol, if this script created them before."""
    by_name = {user.username.lower(): user for user in everyone}
    return {
        key: by_name[username]
        for key, (username, display_name) in PEOPLE.items()
        if username in by_name and by_name[username].display_name == display_name
    }


def _create_people(users: UserService, admin: CurrentUser) -> dict[str, User]:
    """Creates whoever is missing, with a random password that is shown once."""
    everyone = users.list_all()
    people = _demo_people(everyone)
    taken = {user.username.lower() for user in everyone}
    missing = {key: person for key, person in PEOPLE.items() if key not in people}
    for username, _ in missing.values():
        if username in taken:
            raise NotPossible(
                f"There is already an account called {username} that does not belong to the demo. "
                "Load the demo without --people."
            )
    for key, (username, display_name) in missing.items():
        password = secrets.token_urlsafe(9)
        data = UserCreateIn(username=username, display_name=display_name, password=password)
        people[key] = users.create(admin, data)
        print(f"Account {username}, password {password} (shown only now)")
    return people


def _current(user: User) -> CurrentUser:
    return CurrentUser(user.id, user.username, user.display_name, user.role)


def _loaded(db: Database, demo_people: list[User]) -> set[str]:
    """Contents that administrators or the demo people own. A private copy of anybody else does not
    count, and nothing is said about it."""
    with db.read() as session:
        administrators = select(User.id).where(User.role == "admin")
        owners = or_(
            Document.owner_id.in_(administrators), Document.owner_id.in_([user.id for user in demo_people])
        )
        return set(session.scalars(select(Document.sha256).where(owners)))


def main() -> int:
    parser = argparse.ArgumentParser(description="Load the demo documents.")
    parser.add_argument("--people", action="store_true", help="create Bob and Carol as well")
    args = parser.parse_args()

    settings = Settings()
    settings.prepare()
    db = Database(settings.db_path)
    db.migrate()
    runtime = SettingsService(db, settings)
    users = UserService(db, SessionSigner(settings.load_session_secret(), 3600))
    documents = DocumentService(db, settings, runtime)
    try:
        everyone = users.list_all()
        first = next((user for user in everyone if user.role == "admin" and user.is_active), None)
        if first is None:
            print(
                "Create the administrator first: open LocalMind in the browser, or scripts/create_admin.py."
            )
            return 1
        admin = _current(first)
        entries = json.loads(MANIFEST.read_text(encoding="utf-8"))["documents"]
        content = {
            entry["file"]: hashlib.sha256((SAMPLES / entry["file"]).read_bytes()).hexdigest()
            for entry in entries
        }
        demo_people = _demo_people(everyone)
        loaded = _loaded(db, list(demo_people.values()))
        if args.people:
            if not demo_people and loaded & set(content.values()):
                raise NotPossible(
                    "An administrator already has some of the demo documents. To get the version with Bob and "
                    "Carol, delete all demo documents in the library first."
                )
            demo_people = _create_people(users, admin)
        # Once Bob and Carol exist, their documents stay theirs, with or without --people.
        people = {"eval_alice": admin} | {key: _current(user) for key, user in demo_people.items()}
        active = {user.id for user in demo_people.values() if user.is_active}

        added = 0
        for entry in entries:
            if content[entry["file"]] in loaded:
                print(f"{entry['file']}: already there")
                continue
            owner = people.get(entry["owner"], admin)
            readers = [people[name].id for name in entry["shared_with"] if name in people]
            readers = [reader for reader in readers if reader in active]
            visibility = entry["visibility"] if entry["visibility"] != "SHARED" or readers else "PRIVATE"
            try:
                with (SAMPLES / entry["file"]).open("rb") as handle:
                    document = documents.upload(owner, handle, entry["file"], "PRIVATE")
            except AppError as exc:
                print(f"{entry['file']}: {exc.message}")
                continue
            documents.share(owner, document.id, visibility, readers)
            added += 1
        print(f"{added} documents added. LocalMind processes them as soon as it is running.")

        run_eval = importlib.import_module("evaluation.run_eval")
        runs = [run_eval.import_run(db, path) for path in sorted(run_eval.RESULTS.glob("*.json"))]
        print(f"{sum(run is not None for run in runs)} evaluation results added.")
        return 0
    except NotPossible as exc:
        print(f"{exc} Nothing was changed.")
        return 1
    finally:
        db.dispose()


if __name__ == "__main__":
    sys.exit(main())
