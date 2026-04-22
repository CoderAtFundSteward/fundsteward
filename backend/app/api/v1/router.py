from fastapi import APIRouter

from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.billing import router as billing_router
from app.api.v1.endpoints.companies import router as companies_router
from app.api.v1.endpoints.connections import router as connections_router
from app.api.v1.endpoints.transactions import router as transactions_router

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth_router)
api_router.include_router(companies_router)
api_router.include_router(connections_router)
api_router.include_router(transactions_router)
api_router.include_router(billing_router)
