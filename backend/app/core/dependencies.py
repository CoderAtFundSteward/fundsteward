"""
FastAPI dependency functions and pre-built `Annotated` type aliases.

Usage in route handlers
-----------------------
    from app.core.dependencies import CurrentUser, DBSession

    @router.get("/me")
    async def me(user: CurrentUser, db: DBSession): ...
"""
from typing import Annotated, Optional
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import TokenPayload, decode_token
from app.db.session import get_db
from app.models.user import User
from app.services.user_service import UserService

# auto_error=False lets us return a clean 401 instead of FastAPI's default 403
# when the Authorization header is absent.
_bearer_scheme = HTTPBearer(auto_error=False)


# ── Core auth dependency ──────────────────────────────────────────────────────

async def get_current_user(
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(_bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """
    Resolve the currently authenticated user from the Bearer token.

    Raises HTTP 401 for any authentication failure so that clients always
    receive a consistent error shape regardless of *why* auth failed
    (missing header, bad signature, expired, unknown user, etc.).
    """
    _credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise _credentials_exception

    payload: Optional[TokenPayload] = decode_token(credentials.credentials)

    if payload is None or payload.type != "access":
        raise _credentials_exception

    try:
        user_uuid = UUID(payload.sub)
    except ValueError:
        raise _credentials_exception

    user = await UserService(db).get_by_id(user_uuid)
    if user is None:
        raise _credentials_exception
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )

    return user


async def get_current_superuser(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Require the authenticated user to be a superuser (admin)."""
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superuser privileges required",
        )
    return current_user


async def get_verified_company_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """
    Require the user to be authenticated **and** to belong to a company.
    Use this on any endpoint that reads/writes company-scoped data.
    """
    if current_user.company_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not belong to a company. Create or join one first.",
        )
    return current_user


# ── Type aliases (import these in route files) ────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentSuperuser = Annotated[User, Depends(get_current_superuser)]
CurrentCompanyUser = Annotated[User, Depends(get_verified_company_user)]
DBSession = Annotated[AsyncSession, Depends(get_db)]
