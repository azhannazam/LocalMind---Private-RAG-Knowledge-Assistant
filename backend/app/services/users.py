"""Accounts, login and session validation."""

from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db import Database
from app.errors import AppError, forbidden, not_found
from app.models import RevokedSession, User
from app.schemas.users import SetupAdminIn, UserCreateIn, UserUpdateIn
from app.security import LoginThrottle, SessionSigner, hash_password, verify_password
from app.services import audit
from app.timeutil import utcnow_iso

REFRESH_AFTER_SECONDS = 300


@dataclass(frozen=True)
class CurrentUser:
    id: int
    username: str
    display_name: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _as_current(user: User) -> CurrentUser:
    return CurrentUser(user.id, user.username, user.display_name, user.role)


def not_authenticated(message: str = "Sign in to continue.") -> AppError:
    return AppError(401, "NOT_AUTHENTICATED", message)


class UserService:
    def __init__(self, db: Database, signer: SessionSigner) -> None:
        self.db = db
        self.signer = signer
        self.throttle = LoginThrottle()

    # --- setup and accounts ---

    def setup_required(self) -> bool:
        with self.db.read() as session:
            return session.scalar(select(User.id).limit(1)) is None

    def create_first_admin(self, data: SetupAdminIn) -> tuple[CurrentUser, str]:
        password_hash = hash_password(data.password)
        with self.db.write() as session:
            if session.scalar(select(User.id).limit(1)) is not None:
                raise forbidden("Setup has already been completed.")
            user = self._insert(session, data, "admin", password_hash)
            audit.record(session, "ADMIN_CREATED", "user", user.id, actor_id=user.id)
        return _as_current(user), self.signer.issue(user.id, password_hash)

    def create(self, actor: CurrentUser, data: UserCreateIn) -> User:
        password_hash = hash_password(data.password)
        with self.db.write() as session:
            user = self._insert(session, data, data.role, password_hash)
            audit.record(
                session, "USER_CREATED", "user", user.id, actor_id=actor.id, detail={"role": data.role}
            )
        return user

    @staticmethod
    def _insert(session: Session, data: SetupAdminIn, role: str, password_hash: str) -> User:
        if session.scalar(select(User.id).where(func.lower(User.username) == data.username.lower())):
            raise AppError(400, "VALIDATION_ERROR", "That username is already taken.")
        user = User(
            username=data.username,
            display_name=data.display_name,
            password_hash=password_hash,
            role=role,
            created_at=utcnow_iso(),
        )
        session.add(user)
        session.flush()
        return user

    def update(self, actor: CurrentUser, user_id: int, data: UserUpdateIn) -> User:
        changes = data.model_dump(exclude_none=True)
        password = changes.pop("password", None)
        if password:
            changes["password_hash"] = hash_password(password)
        with self.db.write() as session:
            user = session.get(User, user_id)
            if user is None:
                raise not_found()
            for field, value in changes.items():
                setattr(user, field, value)
            if not changes:
                return user
            session.flush()
            admins = select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))
            if not session.scalar(admins):
                raise AppError(400, "VALIDATION_ERROR", "At least one active administrator is required.")
            names = sorted("password" if f == "password_hash" else f for f in changes)
            audit.record(
                session, "USER_UPDATED", "user", user.id, actor_id=actor.id, detail={"fields": names}
            )
        return user

    def list_all(self) -> list[User]:
        with self.db.read() as session:
            return list(session.scalars(select(User).order_by(func.lower(User.username))))

    def directory(self) -> list[User]:
        with self.db.read() as session:
            statement = select(User).where(User.is_active.is_(True)).order_by(func.lower(User.display_name))
            return list(session.scalars(statement))

    # --- sessions ---

    def login(self, username: str, password: str) -> tuple[CurrentUser, str]:
        if retry := self.throttle.begin(username):
            raise AppError(
                429,
                "RATE_LIMITED",
                f"Too many failed attempts. Try again in {retry // 60 + 1} minutes.",
                headers={"Retry-After": str(retry)},
            )
        with self.db.read() as session:
            user = session.scalar(select(User).where(func.lower(User.username) == username.lower()))
        valid = verify_password(user.password_hash if user else None, password)
        if user is None or not valid or not user.is_active:
            with self.db.write() as session:
                audit.record(session, "LOGIN_FAILED", "user", user.id if user else None)
            raise not_authenticated("Incorrect username or password.")
        self.throttle.reset(username)
        with self.db.write() as session:
            user = session.merge(user)
            user.last_login_at = utcnow_iso()
            audit.record(session, "LOGIN", "user", user.id, actor_id=user.id)
        return _as_current(user), self.signer.issue(user.id, user.password_hash)

    def authenticate(self, raw_token: str | None) -> tuple[CurrentUser, str | None]:
        """Returns the user and, when the cookie is due for renewal, a refreshed token."""
        token = self.signer.read(raw_token) if raw_token else None
        if token is None:
            raise not_authenticated()
        with self.db.read() as session:
            user = session.get(User, token.user_id)
            revoked = session.get(RevokedSession, token.session_id) is not None
        if user is None or not user.is_active or revoked:
            raise not_authenticated()
        if token.fingerprint != self.signer.fingerprint(user.password_hash):
            raise not_authenticated()
        refreshed = None
        if token.age_seconds > REFRESH_AFTER_SECONDS:
            refreshed = self.signer.issue(user.id, user.password_hash, token.session_id)
        return _as_current(user), refreshed

    def is_signed_in(self, raw_token: str | None) -> bool:
        try:
            self.authenticate(raw_token)
        except AppError:
            return False
        return True

    def logout(self, raw_token: str | None) -> None:
        token = self.signer.read(raw_token) if raw_token else None
        if token is None:
            return
        with self.db.write() as session:
            session.execute(delete(RevokedSession).where(RevokedSession.expires_at < utcnow_iso()))
            session.merge(
                RevokedSession(session_id=token.session_id, expires_at=utcnow_iso(self.signer.idle_seconds))
            )
            audit.record(session, "LOGOUT", "user", token.user_id, actor_id=token.user_id)
