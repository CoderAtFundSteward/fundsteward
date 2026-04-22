"""
Codat connection endpoints.

Endpoints
---------
GET  /connections/codat-link   Idempotent: create Codat company if needed,
                               return the Link URL for QuickBooks auth
GET  /connections              List all Codat connections for the tenant
POST /connections/initiate     Alias kept for backward compatibility
POST /connections/webhook      Codat webhook receiver (not in OpenAPI schema)
"""
import hashlib
import hmac
import logging
from typing import List

from fastapi import APIRouter, Header, HTTPException, Request, status
from sqlalchemy import select

from sqlalchemy import func

from app.core.config import settings
from app.core.dependencies import CurrentCompanyUser, DBSession
from app.core.enums import ConnectionStatus
from app.core.exceptions import CodatAPIError
from app.core.plans import get_plan
from app.models.company import Company
from app.models.connection import CodatConnection
from app.models.subscription import Subscription
from app.schemas.connection import CodatLinkResponse, ConnectionStatusResponse
from app.services.codat_service import codat_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/connections", tags=["connections"])


# ── Shared helper ─────────────────────────────────────────────────────────────

async def _get_or_create_codat_link(
    current_user,
    db,
) -> CodatLinkResponse:
    """
    Core business logic shared by the GET and POST link endpoints.

    Algorithm
    ---------
    1. Look up whether this tenant already has a CodatConnection row.
    2. If yes → fetch the link URL from Codat (the redirect URL is live).
    3. If no  → create a Codat company using the tenant's real name,
               persist a CodatConnection row, return the link URL.

    Using the real company name (not a UUID) makes the Codat portal legible
    for support and auditing.
    """
    # Fetch the tenant's real company name for Codat's portal
    company_result = await db.execute(
        select(Company).where(Company.id == current_user.company_id)
    )
    company = company_result.scalar_one_or_none()
    company_name: str = company.name if company else str(current_user.company_id)

    # ── Connection limit enforcement ──────────────────────────────────────────
    # Count existing linked/pending connections and compare against the plan's
    # max_connections.  -1 means unlimited (enterprise plan).
    sub_result = await db.execute(
        select(Subscription).where(Subscription.company_id == current_user.company_id)
    )
    subscription = sub_result.scalar_one_or_none()
    plan_name = subscription.plan if subscription else "free"
    plan = get_plan(plan_name)

    if plan.max_connections != -1:
        count_result = await db.execute(
            select(func.count()).select_from(CodatConnection).where(
                CodatConnection.company_id == current_user.company_id,
                CodatConnection.status.in_([ConnectionStatus.LINKED, ConnectionStatus.PENDING]),
            )
        )
        existing_count: int = count_result.scalar_one()
        if existing_count >= plan.max_connections:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Your {plan.display_name} plan allows up to "
                    f"{plan.max_connections} connection(s). "
                    "Upgrade your plan to add more accounting connections."
                ),
            )

    # Check for an existing Codat connection for this tenant
    conn_result = await db.execute(
        select(CodatConnection).where(
            CodatConnection.company_id == current_user.company_id
        )
    )
    existing_conn: CodatConnection | None = conn_result.scalar_one_or_none()

    try:
        if existing_conn:
            logger.info(
                "Returning existing Codat link | company_id=%s | codat_company_id=%s",
                current_user.company_id,
                existing_conn.codat_company_id,
            )
            link_url = await codat_client.get_codat_link(existing_conn.codat_company_id)
            return CodatLinkResponse(
                link_url=link_url,
                codat_company_id=existing_conn.codat_company_id,
                is_new=False,
            )

        # No existing connection — provision one in Codat
        logger.info(
            "Creating new Codat company | company_id=%s | name=%r",
            current_user.company_id,
            company_name,
        )
        codat_company = await codat_client.create_codat_company(company_name)

        new_conn = CodatConnection(
            company_id=current_user.company_id,
            codat_company_id=codat_company.id,
            status="pending",
        )
        db.add(new_conn)
        await db.flush()

        logger.info(
            "CodatConnection created | company_id=%s | codat_company_id=%s",
            current_user.company_id,
            codat_company.id,
        )
        return CodatLinkResponse(
            link_url=codat_company.redirect,
            codat_company_id=codat_company.id,
            is_new=True,
        )

    except CodatAPIError as exc:
        logger.error(
            "Codat API error during link flow | company_id=%s | status=%d | request_id=%s",
            current_user.company_id,
            exc.status_code,
            exc.request_id,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Codat service error: {exc.detail}",
        ) from exc


# ── Primary endpoint (GET — idempotent) ───────────────────────────────────────

@router.get(
    "/codat-link",
    response_model=CodatLinkResponse,
    summary="Get Codat Link URL",
    description=(
        "Returns the Codat Link URL for the authenticated user's company.  "
        "Creates a Codat company on the first call; subsequent calls return "
        "the existing link URL.  The frontend should redirect the user to "
        "`link_url` to authenticate QuickBooks."
    ),
)
async def get_codat_link(
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> CodatLinkResponse:
    return await _get_or_create_codat_link(current_user, db)


# ── Legacy POST alias (kept for backward compatibility) ───────────────────────

@router.post(
    "/initiate",
    response_model=CodatLinkResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Initiate Codat Link (deprecated — use GET /codat-link)",
    deprecated=True,
)
async def initiate_codat_link(
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> CodatLinkResponse:
    """Kept for backward compat.  Prefer GET /connections/codat-link."""
    return await _get_or_create_codat_link(current_user, db)


# ── List connections ──────────────────────────────────────────────────────────

@router.get(
    "",
    response_model=List[ConnectionStatusResponse],
    summary="List Codat connections for the current company",
)
async def list_connections(
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> List[ConnectionStatusResponse]:
    result = await db.execute(
        select(CodatConnection).where(
            CodatConnection.company_id == current_user.company_id
        )
    )
    connections = result.scalars().all()
    return [ConnectionStatusResponse.model_validate(c) for c in connections]


# ── Codat webhook receiver ────────────────────────────────────────────────────

def _verify_codat_signature(body: bytes, signature_header: str) -> bool:
    """
    Validate the Codat webhook HMAC-SHA256 signature.

    Codat signs the raw request body with the client's `CODAT_API_KEY` and
    sends the hex digest in the `Authorization` header.

    In development (APP_ENV != "production") signature verification is
    skipped so you can test locally without a valid signature.
    """
    if not settings.is_production:
        return True

    if not signature_header:
        return False

    expected = hmac.new(
        settings.CODAT_API_KEY.encode(),
        body,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected, signature_header)


@router.post("/webhook", include_in_schema=False)
async def codat_webhook(
    request: Request,
    db: DBSession,
    authorization: str = Header(default=""),
) -> dict:
    """
    Receives Codat webhook events and updates the local connection state.

    Supported event types
    ---------------------
    DataConnectionStatusChanged  — fired when a QuickBooks connection is
                                   linked, unlinked, or deauthorized.

    Authentication model
    --------------------
    This endpoint intentionally does NOT require a JWT Bearer token.
    Codat calls it server-to-server using an HMAC-SHA256 signature over the
    raw request body, keyed with `CODAT_API_KEY`.  That signature is verified
    by `_verify_codat_signature()` before any DB writes are performed.

    Multi-tenancy safety
    --------------------
    The webhook identifies the affected company via `companyId` (Codat's own
    ID), which is mapped to our internal `company_id` by looking up the
    `CodatConnection` row.  Because `codat_company_id` has a `unique=True`
    index, a given Codat company ID can only ever match one of our tenants —
    it is impossible for a webhook event to affect a different tenant's data.
    """
    body_bytes = await request.body()

    if not _verify_codat_signature(body_bytes, authorization):
        logger.warning("Codat webhook signature verification failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    body: dict = await request.json()
    event_type: str = body.get("type", "")
    codat_company_id: str = body.get("companyId", "")

    logger.info(
        "Codat webhook received | event_type=%s | codat_company_id=%s",
        event_type,
        codat_company_id,
    )

    if not codat_company_id:
        return {"ok": True}

    conn_result = await db.execute(
        select(CodatConnection).where(
            CodatConnection.codat_company_id == codat_company_id
        )
    )
    conn: CodatConnection | None = conn_result.scalar_one_or_none()

    if conn is None:
        logger.warning(
            "Webhook for unknown Codat company | codat_company_id=%s", codat_company_id
        )
        return {"ok": True}

    if event_type == "DataConnectionStatusChanged":
        data_conn = body.get("data", {})
        raw_status: str = data_conn.get("newStatus", "").lower()
        conn.codat_connection_id = data_conn.get("dataConnectionId")
        conn.platform_key = data_conn.get("platformKey")
        conn.platform_name = data_conn.get("platformName")
        conn.status = "linked" if raw_status == "linked" else raw_status
        db.add(conn)
        logger.info(
            "Connection status updated | codat_company_id=%s | new_status=%s | connection_id=%s",
            codat_company_id,
            conn.status,
            conn.codat_connection_id,
        )

    return {"ok": True}
