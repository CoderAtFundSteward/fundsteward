"""
User service — all database operations that involve the User model.

Design notes
------------
* Every method accepts only primitive/Pydantic types as inputs and returns
  ORM instances.  Controllers (route handlers) never touch the ORM directly.
* `flush()` is used instead of `commit()` so that the service stays within
  the transactional unit-of-work started by the FastAPI `get_db` dependency.
  The session is committed (or rolled back) exactly once by that dependency.
"""
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate


class UserService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ── Read ──────────────────────────────────────────────────────────────────

    async def get_by_id(self, user_id: UUID) -> Optional[User]:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> Optional[User]:
        """Email look-up is always case-insensitive."""
        result = await self.db.execute(
            select(User).where(User.email == email.strip().lower())
        )
        return result.scalar_one_or_none()

    # ── Write ─────────────────────────────────────────────────────────────────

    async def create(self, data: UserCreate) -> User:
        user = User(
            email=data.email.strip().lower(),
            hashed_password=hash_password(data.password),
            full_name=data.full_name,
        )
        self.db.add(user)
        await self.db.flush()
        await self.db.refresh(user)
        return user

    async def update(self, user: User, data: UserUpdate) -> User:
        if data.full_name is not None:
            user.full_name = data.full_name
        if data.is_active is not None:
            user.is_active = data.is_active
        self.db.add(user)
        await self.db.flush()
        return user

    async def update_password(self, user: User, current_password: str, new_password: str) -> User:
        """
        Verify `current_password` then replace the hash.

        Raises `ValueError` if the current password does not match so that
        the caller (route handler) can surface an appropriate HTTP error
        without this service layer knowing about HTTP.
        """
        if not verify_password(current_password, user.hashed_password):
            raise ValueError("Current password is incorrect")

        user.hashed_password = hash_password(new_password)
        self.db.add(user)
        await self.db.flush()
        return user

    async def deactivate(self, user: User) -> User:
        """Soft-delete: mark inactive rather than removing the row."""
        user.is_active = False
        self.db.add(user)
        await self.db.flush()
        return user

    async def assign_company(self, user: User, company_id: UUID) -> User:
        user.company_id = company_id
        self.db.add(user)
        await self.db.flush()
        return user
