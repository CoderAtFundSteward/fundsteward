"""
Pydantic schemas for Codat connection endpoints.

Internal models (prefixed with _Codat) mirror Codat's REST API response shapes
so that the service layer can deserialise and validate API responses rather than
passing raw dicts around.
"""
import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, HttpUrl


# ── Codat API response models (internal, not exposed in OpenAPI) ──────────────

class _CodatCompany(BaseModel):
    """Mirrors the Codat /companies/{id} response."""

    id: str
    name: str
    redirect: str = ""           # The Codat Link UI URL
    status_code: Optional[int] = Field(default=None, alias="statusCode")
    data_connections: List[dict] = Field(default_factory=list, alias="dataConnections")
    description: Optional[str] = None
    platform: Optional[str] = None

    model_config = {"populate_by_name": True}


class _CodatDataConnection(BaseModel):
    """Mirrors the Codat /companies/{id}/connections/{id} response."""

    id: str
    integration_id: str = Field(alias="integrationId", default="")
    source_id: str = Field(alias="sourceId", default="")
    platform_name: str = Field(alias="platformName", default="")
    link_url: str = Field(alias="linkUrl", default="")
    status: str = ""             # "Linked" | "Unlinked" | "Deauthorized" | "PendingAuth"
    created: Optional[str] = None
    source_type: Optional[str] = Field(alias="sourceType", default=None)

    model_config = {"populate_by_name": True}


class _CodatTransaction(BaseModel):
    """Mirrors a single record in Codat banking-transactions results."""

    id: str
    account_id: str = Field(alias="accountId", default="")
    date: str = ""
    description: Optional[str] = None
    amount: float = 0.0
    currency: str = "USD"
    transaction_type: Optional[str] = Field(alias="transactionType", default=None)
    category: Optional[str] = None
    account_name: Optional[str] = Field(alias="accountName", default=None)

    model_config = {"populate_by_name": True}


class _CodatTransactionPage(BaseModel):
    """Codat paginated banking-transactions response."""

    results: List[_CodatTransaction] = Field(default_factory=list)
    page_number: int = Field(alias="pageNumber", default=1)
    page_size: int = Field(alias="pageSize", default=100)
    total_results: int = Field(alias="totalResults", default=0)

    model_config = {"populate_by_name": True}


# ── Public API response schemas (exposed in OpenAPI) ─────────────────────────

class CodatLinkResponse(BaseModel):
    """
    Returned by GET /connections/codat-link and POST /connections/initiate.

    `link_url` is the Codat-hosted Link UI URL. The frontend should redirect
    the user there to authorise QuickBooks.
    """

    link_url: str
    codat_company_id: str
    is_new: bool = Field(
        default=False,
        description="True when a new Codat company was created in this request",
    )


class ConnectionStatusResponse(BaseModel):
    """
    Represents a single CodatConnection row as seen by the API consumer.
    """

    id: uuid.UUID
    codat_company_id: str
    codat_connection_id: Optional[str] = None
    platform_key: Optional[str] = None
    platform_name: Optional[str] = None
    status: str
    last_synced_at: Optional[datetime] = None

    model_config = {"from_attributes": True}
