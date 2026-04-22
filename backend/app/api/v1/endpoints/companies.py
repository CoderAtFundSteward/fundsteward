from fastapi import APIRouter, status

from app.core.dependencies import CurrentUser, DBSession
from app.core.exceptions import ConflictError, NotFoundError
from app.schemas.company import CompanyCreate, CompanyResponse, CompanyUpdate
from app.services.company_service import CompanyService
from app.services.subscription_service import SubscriptionService
from app.services.user_service import UserService

router = APIRouter(prefix="/companies", tags=["companies"])


@router.post("", response_model=CompanyResponse, status_code=status.HTTP_201_CREATED)
async def create_company(
    payload: CompanyCreate,
    current_user: CurrentUser,
    db: DBSession,
) -> CompanyResponse:
    """
    Create a new company and assign the authenticated user to it.

    Multi-tenancy guard: a user may only belong to one company at a time.
    Allowing re-assignment would orphan all existing transactions, connections,
    and sync logs that belong to the original company, and could be exploited
    to escape subscription tiers.
    """
    if current_user.company_id is not None:
        raise ConflictError(
            "You already belong to a company. "
            "A user cannot be assigned to more than one company."
        )

    company = await CompanyService(db).create(payload)
    await UserService(db).assign_company(current_user, company.id)

    # Create the initial free-plan Subscription row immediately so that:
    #   1. sync_all_companies can always join Company ↔ Subscription without
    #      needing an OUTER JOIN + NULL check for brand-new companies.
    #   2. GET /billing/subscription returns a valid row on the first call.
    await SubscriptionService(db).get_or_create_free(
        company_id=company.id,
        user_id=current_user.id,
    )

    return CompanyResponse.model_validate(company)


@router.get("/me", response_model=CompanyResponse)
async def get_my_company(current_user: CurrentUser, db: DBSession) -> CompanyResponse:
    if not current_user.company_id:
        raise NotFoundError("Company")
    company = await CompanyService(db).get_by_id(current_user.company_id)
    if not company:
        raise NotFoundError("Company")
    return CompanyResponse.model_validate(company)


@router.patch("/me", response_model=CompanyResponse)
async def update_my_company(
    payload: CompanyUpdate,
    current_user: CurrentUser,
    db: DBSession,
) -> CompanyResponse:
    """
    Update the current user's own company.

    Uses `current_user.company_id` — never a user-supplied ID — so a user
    can only ever mutate their own tenant's data.
    """
    if not current_user.company_id:
        raise NotFoundError("Company")
    service = CompanyService(db)
    company = await service.get_by_id(current_user.company_id)
    if not company:
        raise NotFoundError("Company")
    updated = await service.update(company, payload)
    return CompanyResponse.model_validate(updated)
