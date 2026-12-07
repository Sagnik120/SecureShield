"""Password hashing (bcrypt), JWT issue/verify and the RBAC dependencies used by every endpoint."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import Customer, User

AGENT_ISSUER = "secureshield-agent"  # tokens from this service's own /api/auth/login; anything else is a SecureShield api token

bearer_scheme = HTTPBearer(auto_error=False, description="Paste the access_token returned by POST /api/auth/login")

_DUMMY_HASH = bcrypt.hashpw(b"timing-equaliser", bcrypt.gensalt(rounds=settings.bcrypt_rounds)).decode()


def hash_password(password: str) -> str:
    if len(password.encode()) > 72:
        raise ValueError("password too long")
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=settings.bcrypt_rounds)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], hashed.encode())
    except ValueError:
        return False


def create_access_token(user: User) -> tuple[str, int]:
    expires = timedelta(minutes=settings.access_token_minutes)
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user.id), "role": user.role, "iat": now, "exp": now + expires, "iss": AGENT_ISSUER}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm), int(expires.total_seconds())


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm], options={"require": ["exp", "sub"]})


def authenticate(db: Session, email: str, password: str) -> User:
    """Generic failure message (no user enumeration) plus temporary lock-out after repeated failures."""
    bad = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    user = db.scalar(select(User).where(User.email == email))
    now = datetime.now(timezone.utc)
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise bad
    if user.locked_until and user.locked_until > now:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again later.")
    if not user.is_active or not verify_password(password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.max_failed_logins:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_login_count = 0
        db.commit()
        raise bad
    user.failed_login_count, user.locked_until, user.last_login_at = 0, None, now
    db.commit()
    return user


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    unauthorised = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if creds is None or creds.scheme.lower() != "bearer":
        raise unauthorised
    try:
        payload = decode_token(creds.credentials)
        if payload.get("iss") == AGENT_ISSUER:
            user = db.get(User, int(payload["sub"]))
        else:
            user = user_from_secureshield(db, int(payload["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise unauthorised from None
    if user is None or not user.is_active:
        raise unauthorised
    return user  # the role always comes from the database, never from the token


def user_from_secureshield(db: Session, api_user_id: int) -> Optional[User]:
    """A SecureShield login token names a user in the api's public.users table. Find the agent's own user with the same
    e-mail (created on first use, with a Customer profile built from public.customer_profiles). Role and status come
    from public.users, so an admin who is disabled or demoted there is the same here."""
    try:
        row = db.execute(text(
        "SELECT u.email, u.role, u.status, u.mobile, p.full_name, p.dob, p.pin_code, p.city, p.pan_masked, p.kyc_status "
        "FROM public.users u LEFT JOIN public.customer_profiles p ON p.user_id = u.id WHERE u.id = :id"), {"id": api_user_id}).mappings().first()
    except SQLAlchemyError:  # the api's tables are not in this database (agent running on its own)
        db.rollback()
        return None
    if row is None or row["status"] != "ACTIVE":
        return None
    user = db.scalar(select(User).where(User.email == row["email"]))
    if user is None:
        user = User(email=row["email"], password_hash="!secureshield-sso", role=row["role"], is_active=True)  # no password: login is the api's job
        db.add(user)
        db.flush()
    elif user.role != row["role"]:
        user.role = row["role"]
    if user.role == "CUSTOMER" and user.customer is None and row["full_name"]:
        db.add(Customer(user_id=user.id, full_name=row["full_name"], mobile=(row["mobile"] or "")[-15:], date_of_birth=row["dob"],
                        address=row["city"] or "", pin_code=row["pin_code"], pan_masked=row["pan_masked"], kyc_status=row["kyc_status"]))
    db.commit()
    return user


def require_roles(*roles: str) -> Callable[..., User]:
    allowed = set(roles)

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to perform this action")
        return user

    return dependency


def get_current_customer(user: User = Depends(require_roles("CUSTOMER")), db: Session = Depends(get_db)) -> Customer:
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    if customer is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No customer profile for this account")
    return customer
