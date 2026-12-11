from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, HTTPException, status

from .db import db_session
from .models import UserOut

TOKEN_TTL_HOURS = 24 * 30


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), 100_000
    )
    return f"{salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    computed = hash_password(password, salt_hex).split("$", 1)[1]
    return hmac.compare_digest(computed, expected_hex)


def create_session(user_id: str, org_id: str, role: str, supplier_id: Optional[str]) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=TOKEN_TTL_HOURS)
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO sessions (token, user_id, org_id, role, supplier_id, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                token,
                user_id,
                org_id,
                role,
                supplier_id,
                expires.isoformat(),
                now.isoformat(),
            ),
        )
    return token


def delete_session(token: str) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def get_user_from_token(token: str) -> Optional[UserOut]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT s.token, s.expires_at, u.id, u.org_id, u.email, u.name, u.role, u.supplier_id,
                   o.is_demo
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            JOIN organizations o ON o.id = u.org_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at < datetime.now(timezone.utc):
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return UserOut(
            id=row["id"],
            org_id=row["org_id"],
            email=row["email"],
            name=row["name"],
            role=row["role"],
            supplier_id=row["supplier_id"],
            is_demo_org=bool(row["is_demo"]),
        )


def get_optional_user(authorization: Optional[str] = Header(default=None)) -> Optional[UserOut]:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.removeprefix("Bearer ").strip()
    return get_user_from_token(token)


def get_current_user(authorization: Optional[str] = Header(default=None)) -> UserOut:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide Bearer token.",
        )
    token = authorization.removeprefix("Bearer ").strip()
    user = get_user_from_token(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token.",
        )
    return user


def require_roles(*allowed_roles: str):
    def _dep(user: UserOut = Depends(get_current_user)) -> UserOut:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not authorized for this action. Required: {', '.join(allowed_roles)}.",
            )
        return user

    return _dep


def require_internal_user(user: UserOut = Depends(get_current_user)) -> UserOut:
    if user.role == "supplier":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Supplier accounts cannot access internal organization planning data.",
        )
    return user
