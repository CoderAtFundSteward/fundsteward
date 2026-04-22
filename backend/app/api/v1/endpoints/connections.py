"""
Endpoints for Codat connection management:
  - Initiate Link flow
  - Webhook callback for connection status updates
  - Get current connection status
"""
from typing import List

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select

from app.core.config import settings
from app.core.dependencies import CurrentCompanyUser, CurrentUser, DBSession
from app.core.exceptions import NotFoundError
from app.models.connection import CodatConnection
from app.schemas.connection import CodatLinkResponse, ConnectionStatusResponse
from app.services.codat_service import CodatService

router = APIRouter(prefix="/connections", tags=["connections"])


@router.post("/initiate", response_model=CodatLinkResponse, status_code=status.HTTP_201_CREATED)
async def initiate_codat_link(current_user: CurrentCompanyUser, db: DBSession) -> CodatLinkResponse:
    """
    Creates a Codat company (if needed) and returns the Link URL
    so the frontend can redirect the user to authenticate QuickBooks.
    """

    codat = CodatService()

    # Check if we already have a Codat company for this tenant
    result = await db.execute(
        select(CodatConnection).where(CodatConnection.company_id == current_user.company_id)
    )
    existing = result.scalar_one_or_none()

    if existing:
        link_url = await codat.get_link_url(existing.codat_company_id)
        return CodatLinkResponse(link_url=link_url, codat_company_id=existing.codat_company_id)

    codat_data = await codat.create_codat_company(name=str(current_user.company_id))
    codat_company_id: str = codat_data["id"]
    link_url: str = codat_data.get("redirect", "")

    conn = CodatConnection(
        company_id=current_user.company_id,
        codat_company_id=codat_company_id,
        status="pending",
    )
    db.add(conn)
    await db.flush()

    return CodatLinkResponse(link_url=link_url, codat_company_id=codat_company_id)


@router.get("", response_model=List[ConnectionStatusResponse])
async def list_connections(current_user: CurrentCompanyUser, db: DBSession) -> List[ConnectionStatusResponse]:
    result = await db.execute(
        select(CodatConnection).where(CodatConnection.company_id == current_user.company_id)
    )
    connections = result.scalars().all()
    return [ConnectionStatusResponse.model_validate(c) for c in connections]


@router.post("/webhook", include_in_schema=False)
async def codat_webhook(request: Request, db: DBSession):
    """
    Receives Codat webhook events and updates local connection status.
    In production, verify the Codat webhook signature here.
    """
    body = await request.json()
    event_type: str = body.get("type", "")
    codat_company_id: str = body.get("companyId", "")

    if not codat_company_id:
        return {"ok": True}

    result = await db.execute(
        select(CodatConnection).where(CodatConnection.codat_company_id == codat_company_id)
    )
    conn = result.scalar_one_or_none()
    if not conn:
        return {"ok": True}

    if event_type == "DataConnectionStatusChanged":
        data_connection = body.get("data", {})
        new_status: str = data_connection.get("newStatus", "").lower()
        conn.codat_connection_id = data_connection.get("dataConnectionId")
        conn.platform_key = data_connection.get("platformKey")
        conn.status = "linked" if new_status == "linked" else new_status
        db.add(conn)

    return {"ok": True}
