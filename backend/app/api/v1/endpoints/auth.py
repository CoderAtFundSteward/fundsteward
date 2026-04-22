"""
Authentication endpoints: signup, login, token refresh, and current-user lookup.
"""
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.dependencies import CurrentUser, DBSession
from app.core.exceptions import ConflictError
from app.core.security import (
    TokenPayload,
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.schemas.auth import LoginRequest, RefreshRequest, SignupRequest, TokenResponse
from app.schemas.user import UserResponse
from app.services.user_service import UserService

router = APIRouter(prefix="/auth", tags=["auth"])
limiter = Limiter(key_func=get_remote_address)


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def signup(request: Request, payload: SignupRequest, db: DBSession) -> TokenResponse:
    """Create a new user account and return a token pair."""
    service = UserService(db)
    if await service.get_by_email(payload.email):
        raise ConflictError("User with this email already exists")

    user = await service.create(payload)
    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, payload: LoginRequest, db: DBSession) -> TokenResponse:
    """Authenticate with email + password and return a token pair."""
    service = UserService(db)
    user = await service.get_by_email(payload.email)

    # Deliberately give the *same* error for "wrong email" and "wrong password"
    # so the response doesn't leak whether an email is registered.
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is deactivated")

    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(payload: RefreshRequest, db: DBSession) -> TokenResponse:
    """Exchange a valid refresh token for a new token pair (token rotation)."""
    _invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    token_data: TokenPayload | None = decode_token(payload.refresh_token)
    if token_data is None or token_data.type != "refresh":
        raise _invalid

    # Guard against a malformed `sub` claim
    try:
        user_uuid = UUID(token_data.sub)
    except ValueError:
        raise _invalid

    user = await UserService(db).get_by_id(user_uuid)
    if user is None or not user.is_active:
        raise _invalid

    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


@router.get("/me", response_model=UserResponse)
async def me(current_user: CurrentUser) -> UserResponse:
    """Return the authenticated user's profile."""
    return UserResponse.model_validate(current_user)
