"""Authentication, salted password hashing, and backend role enforcement."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from sqlalchemy.orm import Session

from backend.models import User
from backend.repositories import UserRepository

ADMIN_ROLES = frozenset({"hr_admin", "system_admin"})
_PBKDF2_ITERATIONS = 260_000


class AuthorizationError(PermissionError):
    """Raised when a user lacks permission for an action or resource."""


def hash_password(password: str) -> str:
    """Hash a password with a per-user random salt using PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash in constant time."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def authenticate_user(session: Session, email: str, password: str) -> User | None:
    """Authenticate an active user by email and password."""
    user = UserRepository.get_by_email(session, email)
    if user is None or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def get_or_create_demo_employee(session: Session) -> User:
    """Return the default employee account used when AUTH_ENABLED=false."""
    return UserRepository.get_or_create_user(
        session,
        email="employee@zyrodynamics.local",
        display_name="Zyro Employee (Demo)",
        role="employee",
    )


def get_or_create_demo_admin(session: Session) -> User:
    """Return the local operator HR admin account for local_demo mode."""
    return UserRepository.get_or_create_user(
        session,
        email="hr-admin@zyrodynamics.local",
        display_name="HR Knowledge Admin",
        role="hr_admin",
    )


def is_admin_user(user: User | None) -> bool:
    """Return True if the user holds an HR or system admin role."""
    return bool(user is not None and user.is_active and user.role in ADMIN_ROLES)


def require_admin(user: User | None) -> None:
    """Enforce backend admin role check."""
    if not is_admin_user(user):
        raise AuthorizationError("HR administrator permissions are required for this action.")
