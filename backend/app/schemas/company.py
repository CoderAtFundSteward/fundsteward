import uuid
from typing import Optional

from pydantic import BaseModel


class CompanyCreate(BaseModel):
    name: str
    description: Optional[str] = None


class CompanyUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class CompanyResponse(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    description: Optional[str] = None
    subscription_status: Optional[str] = None

    model_config = {"from_attributes": True}
