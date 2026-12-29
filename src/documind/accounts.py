"""Accounts, passwords and sessions (Stage 6.4, docs/DEPLOYMENT_DESIGN.md, ADR-0042).

- **Passwords:** Argon2id (argon2-cffi, its recommended parameters), at least MIN_PASSWORD
  characters, no other composition rules (NIST SP 800-63B). Never logged, never stored in clear.
- **Guessing:** MAX_FAILED wrong passwords for a username lock it for LOCK_MINUTES. The answer
  to a failed sign-in is the same whether the user exists, the password is wrong or the account is
  locked or disabled, and a missing user still costs one hash (no timing hint).
- **Sessions:** a random 256-bit token in the cookie; only its SHA-256 is stored. A session ends
  after IDLE_MINUTES without use, after MAX_HOURS in any case, at sign-out, and when its user is
  disabled or their password changes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select

from documind.storage import db
from documind.storage.models import ROLES, LoginSession, User

MIN_PASSWORD = 12
MAX_FAILED = 5
LOCK_MINUTES = 15
IDLE_MINUTES = 30
MAX_HOURS = 12
TOUCH_SECONDS = 60  # last use is written at most once a minute
USERNAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789._-")

_hasher = PasswordHasher()
_DUMMY = _hasher.hash("not-a-real-password-just-for-timing")


class AccountError(ValueError):
    pass


@dataclass(frozen=True)
class Principal:
    """Who is making a request: a signed-in person, or a program with the API key."""

    username: str
    role: str  # reviewer | admin | api_key

    @property
    def can_review(self) -> bool:
        return self.role in ("reviewer", "admin")

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize(username: str) -> str:
    name = username.strip().lower()
    if not 2 <= len(name) <= 64 or not set(name) <= USERNAME_CHARS:
        raise AccountError("a username is 2-64 characters: letters, digits, '.', '_' or '-'")
    return name


def _check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"a password needs at least {MIN_PASSWORD} characters")
    if len(password) > 1024:
        raise AccountError("a password has at most 1024 characters")


def add_user(url: str, username: str, password: str, role: str) -> None:
    name = normalize(username)
    if role not in ROLES:
        raise AccountError(f"role must be one of {', '.join(ROLES)}")
    _check_password(password)
    with db.session_scope(url) as session:
        if session.scalar(select(User).where(User.username == name)) is not None:
            raise AccountError(f"user {name!r} exists")
        session.add(User(username=name, password_hash=_hasher.hash(password), role=role))


def set_password(url: str, username: str, password: str) -> None:
    _check_password(password)
    with db.session_scope(url) as session:
        user = _user(session, username)
        user.password_hash = _hasher.hash(password)
        user.failed_logins, user.locked_until = 0, None
        session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))


def set_disabled(url: str, username: str, disabled: bool = True) -> None:
    with db.session_scope(url) as session:
        user = _user(session, username)
        user.disabled = disabled
        if disabled:
            session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))


def list_users(url: str) -> list[dict]:
    with db.session_scope(url) as session:
        return [
            {
                "username": u.username,
                "role": u.role,
                "disabled": u.disabled,
                "locked": bool(u.locked_until and u.locked_until > _now()),
                "created_at": u.created_at.isoformat(),
            }
            for u in session.scalars(select(User).order_by(User.username))
        ]


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == normalize(username)))
    if user is None:
        raise AccountError(f"no user {username!r}")
    return user


def sign_in(url: str, username: str, password: str) -> tuple[str, Principal] | None:
    """A new session token and who it is, or None (one answer for every kind of failure)."""
    try:
        name = normalize(username)
    except AccountError:
        name = None
    with db.session_scope(url) as session:
        user = (
            session.scalar(select(User).where(User.username == name).with_for_update())
            if name
            else None
        )
        if user is None:
            _verify(_DUMMY, password)
            return None
        now = _now()
        if user.disabled or (user.locked_until and user.locked_until > now):
            _verify(_DUMMY, password)
            return None
        if not _verify(user.password_hash, password):
            user.failed_logins += 1
            if user.failed_logins >= MAX_FAILED:
                user.locked_until = now + dt.timedelta(minutes=LOCK_MINUTES)
                user.failed_logins = 0
            return None
        user.failed_logins, user.locked_until = 0, None
        if _hasher.check_needs_rehash(user.password_hash):
            user.password_hash = _hasher.hash(password)
        token = secrets.token_urlsafe(32)
        session.add(
            LoginSession(
                token_sha256=_token_hash(token),
                user_id=user.id,
                created_at=now,
                last_seen_at=now,
                expires_at=now + dt.timedelta(hours=MAX_HOURS),
            )
        )
        return token, Principal(user.username, user.role)


def _verify(stored: str, password: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False


def session_principal(url: str, token: str | None) -> Principal | None:
    """Who a session cookie belongs to, if the session is still valid; using it extends it."""
    if not token or len(token) > 100:
        return None
    with db.session_scope(url) as session:
        row = session.get(LoginSession, _token_hash(token))
        if row is None:
            return None
        now = _now()
        if now >= row.expires_at or now - row.last_seen_at > dt.timedelta(minutes=IDLE_MINUTES):
            session.delete(row)
            return None
        user = session.get(User, row.user_id)
        if user is None or user.disabled:
            session.delete(row)
            return None
        if (now - row.last_seen_at).total_seconds() > TOUCH_SECONDS:
            row.last_seen_at = now
        return Principal(user.username, user.role)


def sign_out(url: str, token: str | None) -> None:
    if token:
        with db.session_scope(url) as session:
            session.execute(
                delete(LoginSession).where(LoginSession.token_sha256 == _token_hash(token))
            )


def purge_sessions(url: str) -> int:
    """Delete expired sessions (run with the nightly retention task)."""
    now = _now()
    with db.session_scope(url) as session:
        return session.execute(
            delete(LoginSession).where(
                (LoginSession.expires_at <= now)
                | (LoginSession.last_seen_at < now - dt.timedelta(minutes=IDLE_MINUTES))
            )
        ).rowcount
