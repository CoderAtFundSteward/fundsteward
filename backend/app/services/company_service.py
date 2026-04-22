import re
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.company import Company
from app.schemas.company import CompanyCreate, CompanyUpdate


def _slugify(name: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", name.lower())
    slug = re.sub(r"[\s_]+", "-", slug).strip("-")
    return slug[:100]


class CompanyService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, company_id: UUID) -> Optional[Company]:
        result = await self.db.execute(select(Company).where(Company.id == company_id))
        return result.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Optional[Company]:
        result = await self.db.execute(select(Company).where(Company.slug == slug))
        return result.scalar_one_or_none()

    async def create(self, data: CompanyCreate) -> Company:
        base_slug = _slugify(data.name)
        slug = await self._unique_slug(base_slug)
        company = Company(name=data.name, slug=slug, description=data.description)
        self.db.add(company)
        await self.db.flush()
        return company

    async def update(self, company: Company, data: CompanyUpdate) -> Company:
        if data.name is not None:
            company.name = data.name
        if data.description is not None:
            company.description = data.description
        self.db.add(company)
        await self.db.flush()
        return company

    async def _unique_slug(self, base: str) -> str:
        slug, counter = base, 1
        while await self.get_by_slug(slug):
            slug = f"{base}-{counter}"
            counter += 1
        return slug
