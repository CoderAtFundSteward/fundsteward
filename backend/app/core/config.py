from functools import lru_cache
from typing import List

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "Settings":
        """
        Fail fast if critical secrets are missing or obviously insecure in
        production.  This surfaces misconfiguration at startup rather than at
        the first user request that exercises the affected feature.
        """
        if self.APP_ENV != "production":
            return self

        errors: List[str] = []

        if not self.SECRET_KEY or len(self.SECRET_KEY) < 32:
            errors.append(
                "SECRET_KEY must be at least 32 characters in production. "
                "Generate one with: openssl rand -hex 32"
            )

        if not self.STRIPE_SECRET_KEY or not self.STRIPE_SECRET_KEY.startswith("sk_live_"):
            errors.append(
                "STRIPE_SECRET_KEY must be set to a live key (sk_live_...) in production."
            )

        if not self.STRIPE_WEBHOOK_SECRET or not self.STRIPE_WEBHOOK_SECRET.startswith("whsec_"):
            errors.append(
                "STRIPE_WEBHOOK_SECRET must be a valid Stripe signing secret (whsec_...) in production."
            )

        if not self.STRIPE_PRO_PRICE_ID:
            errors.append("STRIPE_PRO_PRICE_ID must be set in production.")

        if not self.STRIPE_ENTERPRISE_PRICE_ID:
            errors.append("STRIPE_ENTERPRISE_PRICE_ID must be set in production.")

        if errors:
            raise ValueError(
                "Production configuration errors:\n" + "\n".join(f"  - {e}" for e in errors)
            )

        return self

    # App
    APP_NAME: str = "FundSteward"
    APP_ENV: str = "development"
    DEBUG: bool = False
    SECRET_KEY: str
    # In production set this to your real frontend origin(s), e.g.:
    # ALLOWED_ORIGINS=["https://app.yourdomain.com"]
    ALLOWED_ORIGINS: List[str] = ["http://localhost:3000"]

    # Database
    DATABASE_URL: str

    # Redis / Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"

    # JWT
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ALGORITHM: str = "HS256"

    # Codat
    CODAT_API_KEY: str
    CODAT_BASE_URL: str = "https://api.codat.io"

    # Stripe
    # STRIPE_SECRET_KEY: use "sk_test_..." for development, "sk_live_..." for production
    STRIPE_SECRET_KEY: str = ""
    # Signing secret from Stripe Dashboard → Developers → Webhooks
    STRIPE_WEBHOOK_SECRET: str = ""
    # Price IDs from your Stripe product catalogue
    STRIPE_PRO_PRICE_ID: str = ""
    STRIPE_ENTERPRISE_PRICE_ID: str = ""

    # Celery worker tuning
    # Max tasks per worker child before it is recycled (prevents memory leaks)
    CELERY_WORKER_MAX_TASKS_PER_CHILD: int = 200
    # Concurrency (0 = auto-detect from CPU count)
    CELERY_WORKER_CONCURRENCY: int = 0
    # Per-task rate limit for company syncs (Codat has API rate limits)
    CELERY_SYNC_RATE_LIMIT: str = "20/m"
    # Soft time limit (SIGTERM) and hard time limit (SIGKILL) in seconds
    CELERY_TASK_SOFT_TIME_LIMIT: int = 300   # 5 minutes
    CELERY_TASK_TIME_LIMIT: int = 360        # 6 minutes

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
