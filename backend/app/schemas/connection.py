import uuid
from typing import Optional

from pydantic import BaseModel


class CodatLinkResponse(BaseModel):
    """Returned when initiating a Codat Link flow."""
    link_url: str
    codat_company_id: str


class ConnectionStatusResponse(BaseModel):
    id: uuid.UUID
    codat_company_id: str
    codat_connection_id: Optional[str] = None
    platform_key: Optional[str] = None
    status: str

    model_config = {"from_attributes": True}
