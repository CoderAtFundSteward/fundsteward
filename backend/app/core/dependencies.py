"""
FastAPI dependency functions and pre-built `Annotated` type aliases.

Usage in route handlers
-----------------------
    from app.core.dependencies import CurrentUser, CurrentCompanyUser, DBSession

    @router.get("/me")
    async def me(user: CurrentUser, db: DBSession): ...

    @router.get("/transactions")
    async def list_transactions(user: CurrentCompanyUser, db: DBSession): ...

Multi-tenancy enforcement
-------------------------
`CurrentCompanyUser` (and therefore `CompanyId`) is the central multi-tenancy
gate.  Any endpoint that reads or writes company-scoped data MUST use one of
these two aliases rather than plain `CurrentUser`.

`CurrentUser`        – authenticated and active, company_id MAY be None
`CurrentCompanyUser` – authenticated, active, AND company_id is not None (403 otherwise)
`CompanyId`          – shortcut that resolves directly to the UUID,
                       useful when the route body only needs the ID

`CurrentSuperuser`   – authenticated, active, and is_superuser=True
"""
import uuid
from typing import Annotated, Optional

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
        user_uuid = uuid.UUID(payload.sub)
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

    This is the primary multi-tenancy gate.  Every endpoint that reads or
    writes company-scoped data (transactions, connections, sync logs) MUST
    declare `current_user: CurrentCompanyUser` rather than `CurrentUser`.

    Returns HTTP 403 if `company_id is None` so the client knows it needs
    to complete company setup before accessing these resources.
    """
    if current_user.company_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not belong to a company. Create or join one first.",
        )
    return current_user


async def get_company_id(
    current_user: Annotated[User, Depends(get_verified_company_user)],
) -> uuid.UUID:
    """
    Resolves directly to the authenticated user's company UUID.

    Use `CompanyId` when a route only needs the ID and not the full User
    object.  Ensures the same 403 gate as `CurrentCompanyUser`.

        @router.get("/connections")
        async def list_connections(company_id: CompanyId, db: DBSession): ...
    """
    # get_verified_company_user already asserts company_id is not None
    return current_user.company_id  # type: ignore[return-value]


# ── Type aliases (import these in route files) ────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentSuperuser = Annotated[User, Depends(get_current_superuser)]
CurrentCompanyUser = Annotated[User, Depends(get_verified_company_user)]
CompanyId = Annotated[uuid.UUID, Depends(get_company_id)]
DBSession = Annotated[AsyncSession, Depends(get_db)]
