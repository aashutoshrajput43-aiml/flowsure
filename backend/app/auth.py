from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, HTTPException, status

from .db import DATA_DIR, db_session
from .models import UserOut

TOKEN_TTL_HOURS = 24 * 30
_FALLBACK_AUTH_SECRET: Optional[str] = None


def _get_auth_secret() -> bytes:
    """Return signing secret from AUTH_SECRET/RELAY_TOKEN_SECRET or a persisted local key."""
    global _FALLBACK_AUTH_SECRET
    env_secret = (os.environ.get("AUTH_SECRET") or os.environ.get("RELAY_TOKEN_SECRET") or "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    if _FALLBACK_AUTH_SECRET:
        return _FALLBACK_AUTH_SECRET.encode("utf-8")
    secret_file = DATA_DIR / ".auth_secret"
    try:
        if secret_file.exists():
            val = secret_file.read_text(encoding="utf-8").strip()
            if val:
                _FALLBACK_AUTH_SECRET = val
                return val.encode("utf-8")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_hex(32)
        secret_file.write_text(generated, encoding="utf-8")
        _FALLBACK_AUTH_SECRET = generated
        return generated.encode("utf-8")
    except Exception:
        _FALLBACK_AUTH_SECRET = secrets.token_hex(32)
        return _FALLBACK_AUTH_SECRET.encode("utf-8")


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(val: str) -> bytes:
    pad = "=" * (-len(val) % 4)
    return base64.urlsafe_b64decode((val + pad).encode("ascii"))


def _sign_token_payload(payload: dict) -> str:
    body = _b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(_get_auth_secret(), body.encode("ascii"), hashlib.sha256).digest()
    return f"v1.{body}.{_b64u_encode(sig)}"


def _verify_signed_token(token: str) -> Optional[dict]:
    if not token.startswith("v1."):
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    _, body, sig_b64 = parts
    try:
        expected_sig = hmac.new(_get_auth_secret(), body.encode("ascii"), hashlib.sha256).digest()
        provided_sig = _b64u_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        payload = json.loads(_b64u_decode(body).decode("utf-8"))
        exp = float(payload.get("exp", 0))
        if exp <= datetime.now(timezone.utc).timestamp():
            return None
        return payload
    except Exception:
        return None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ensure_token_user_in_db(conn, payload: dict) -> None:
    """Re-hydrate registered workspace/user metadata on ephemeral serverless containers."""
    uid = str(payload.get("sub") or "").strip()
    org_id = str(payload.get("org_id") or "").strip()
    if not uid or not org_id:
        return
    if conn.execute("SELECT 1 FROM users WHERE id = ?", (uid,)).fetchone():
        return
    now = datetime.now(timezone.utc).isoformat()
    is_demo = 1 if payload.get("is_demo_org") else 0
    conn.execute(
        """
        INSERT OR IGNORE INTO organizations (id, name, is_demo, currency, dataset_version, created_at)
        VALUES (?, ?, ?, 'INR', 'v0', ?)
        """,
        (org_id, "My Supply Workspace", is_demo, now),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO users (id, org_id, email, name, role, supplier_id, password_hash, created_at)
        VALUES (?, ?, ?, ?, ?, ?, '!', ?)
        """,
        (
            uid,
            org_id,
            str(payload.get("email") or f"{uid}@flowsure.local"),
            str(payload.get("name") or "Workspace User"),
            str(payload.get("role") or "admin"),
            payload.get("supplier_id"),
            now,
        ),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO scenarios (
            id, org_id, name, description, preset_type, horizon_start, horizon_days,
            events_json, demand_multiplier, parent_scenario_id, version, is_active, is_baseline, created_by, updated_at
        ) VALUES (?, ?, 'Current Operations', 'Live workspace baseline.', 'baseline', ?, 30, '[]', 1.0, NULL, 1, 1, 1, ?, ?)
        """,
        (f"{org_id}-SCN-BASE", org_id, datetime.now(timezone.utc).date().isoformat(), uid, now),
    )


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
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=TOKEN_TTL_HOURS)
    email = ""
    name = ""
    is_demo_org = False
    with db_session() as conn:
        u_row = conn.execute(
            """
            SELECT u.email, u.name, o.is_demo
            FROM users u
            JOIN organizations o ON o.id = u.org_id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
        if u_row:
            email = u_row["email"]
            name = u_row["name"]
            is_demo_org = bool(u_row["is_demo"])

        token = _sign_token_payload(
            {
                "sub": user_id,
                "org_id": org_id,
                "role": role,
                "supplier_id": supplier_id,
                "email": email,
                "name": name,
                "is_demo_org": is_demo_org,
                "exp": int(expires.timestamp()),
                "jti": secrets.token_hex(8),
            }
        )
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
        conn.execute(
            "INSERT OR IGNORE INTO revoked_tokens (token_hash, revoked_at) VALUES (?, ?)",
            (_token_hash(token), datetime.now(timezone.utc).isoformat()),
        )


def get_user_from_token(token: str) -> Optional[UserOut]:
    payload = _verify_signed_token(token)
    with db_session() as conn:
        if payload is not None:
            revoked = conn.execute(
                "SELECT 1 FROM revoked_tokens WHERE token_hash = ?",
                (_token_hash(token),),
            ).fetchone()
            if revoked:
                return None
            _ensure_token_user_in_db(conn, payload)
            u_row = conn.execute(
                """
                SELECT u.id, u.org_id, u.email, u.name, u.role, u.supplier_id, o.is_demo
                FROM users u
                JOIN organizations o ON o.id = u.org_id
                WHERE u.id = ?
                """,
                (payload["sub"],),
            ).fetchone()
            if u_row:
                return UserOut(
                    id=u_row["id"],
                    org_id=u_row["org_id"],
                    email=u_row["email"],
                    name=u_row["name"],
                    role=u_row["role"],
                    supplier_id=u_row["supplier_id"],
                    is_demo_org=bool(u_row["is_demo"]),
                )
            return None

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
