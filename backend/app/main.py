from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import CodatAPIError, CodatAuthError, CodatRateLimitError


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: nothing special needed; Alembic handles migrations externally
    yield
    # Shutdown: close the async DB engine pool
    from app.db.session import engine
    await engine.dispose()


def create_application() -> FastAPI:
    limiter = Limiter(key_func=get_remote_address)

    application = FastAPI(
        title=settings.APP_NAME,
        version="1.0.0",
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        lifespan=lifespan,
    )

    application.state.limiter = limiter
    application.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(api_router)

    # ── Codat exception handlers ──────────────────────────────────────────────

    @application.exception_handler(CodatAuthError)
    async def codat_auth_handler(request: Request, exc: CodatAuthError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"detail": "Codat authentication failed — check CODAT_API_KEY"},
        )

    @application.exception_handler(CodatRateLimitError)
    async def codat_rate_limit_handler(
        request: Request, exc: CodatRateLimitError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(exc.retry_after)},
            content={"detail": "Codat rate limit reached. Please retry later."},
        )

    @application.exception_handler(CodatAPIError)
    async def codat_error_handler(request: Request, exc: CodatAPIError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"detail": f"Codat service error: {exc.detail}"},
        )

    # ── Health endpoint ───────────────────────────────────────────────────────

    @application.get("/health", tags=["health"])
    async def health() -> dict[str, Any]:
        """
        Deep health check — verifies connectivity to PostgreSQL and Redis.

        Returns HTTP 200 with `{"status": "ok"}` when all checks pass.
        Returns HTTP 503 with per-service error details when any check fails.

        Use this endpoint in container readiness probes and load-balancer
        health checks so unhealthy instances are removed from rotation.
        """
        checks: dict[str, Any] = {}
        healthy = True

        # ── Database ──────────────────────────────────────────────────────────
        try:
            from sqlalchemy import text
            from app.db.session import engine
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:
            checks["database"] = str(exc)
            healthy = False

        # ── Redis ─────────────────────────────────────────────────────────────
        try:
            import redis.asyncio as aioredis
            redis_client = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=2)
            await redis_client.ping()
            await redis_client.aclose()
            checks["redis"] = "ok"
        except Exception as exc:
            checks["redis"] = str(exc)
            healthy = False

        response_status = status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(
            status_code=response_status,
            content={
                "status": "ok" if healthy else "degraded",
                "app": settings.APP_NAME,
                **checks,
            },
        )

    return application


app = create_application()
