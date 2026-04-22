"""
Authentication helpers: password hashing and JWT token management.

Token design
------------
Every JWT carries four standard claims:
  sub  – user UUID (str)
  exp  – expiry (datetime)
  iat  – issued-at (datetime)  — lets us detect tokens issued before a password change
  jti  – JWT ID (uuid4 str)    — unique token identifier for future revocation/blacklist

Token types are tracked in a custom "type" claim ("access" | "refresh") to
prevent a refresh token from being used as a bearer token and vice-versa.
"""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ── Pydantic model for validated token payload ────────────────────────────────

class TokenPayload(BaseModel):
    sub: str                    # user UUID as string
    exp: datetime
    iat: datetime
    jti: str                    # unique token ID
    type: str                   # "access" | "refresh"


# ── Password helpers ──────────────────────────────────────────────────────────

def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ── Token creation ────────────────────────────────────────────────────────────

def _build_token(subject: str, expires_delta: timedelta, token_type: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "exp": now + expires_delta,
        "iat": now,
        "jti": str(uuid.uuid4()),
        "type": token_type,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_access_token(user_id: str) -> str:
    return _build_token(
        subject=user_id,
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        token_type="access",
    )


def create_refresh_token(user_id: str) -> str:
    return _build_token(
        subject=user_id,
        expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        token_type="refresh",
    )


# ── Token decoding / validation ───────────────────────────────────────────────

def decode_token(token: str) -> Optional[TokenPayload]:
    """
    Decode and validate a JWT.

    Returns a typed `TokenPayload` on success, or `None` when the token is
    invalid, expired, or structurally malformed.  Callers should treat
    `None` as an authentication failure — never attempt to inspect the raw
    payload on failure.
    """
    try:
        raw = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        return TokenPayload(**raw)
    except (JWTError, Exception):
        return None
