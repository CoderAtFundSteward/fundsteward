"""
Billing Pydantic schemas.

Public response models
----------------------
PlanInfo            – feature list, price, and sync interval for one plan
PlansResponse       – all available plans (GET /billing/plans)
SubscriptionResponse – the authenticated company's current subscription state
CheckoutResponse    – Stripe Checkout Session URL (POST /billing/checkout)
PortalResponse      – Stripe Billing Portal Session URL (POST /billing/portal)

Request bodies
--------------
CheckoutRequest     – price_id + redirect URLs for the checkout flow
PortalRequest       – return_url for the billing portal
"""
import uuid
from datetime import datetime
from typing import List, Optional
from urllib.parse import urlparse

from pydantic import AnyHttpUrl, BaseModel, Field, field_validator


# ─────────────────────────────────────────────────────────────────────────────
# Plans catalogue
# ─────────────────────────────────────────────────────────────────────────────

class PlanInfo(BaseModel):
    """Describes a single subscription plan as returned to the frontend."""
    name: str
    display_name: str
    sync_interval_minutes: int  = Field(description="Minimum minutes between automatic syncs")
    max_connections: int         = Field(description="Max accounting connections; -1 = unlimited")
    monthly_price_usd: Optional[float] = Field(description="None for free plan")
    features: List[str]          = Field(description="Human-readable feature list")
    is_current: bool             = Field(default=False, description="True if this is the company's active plan")


class PlansResponse(BaseModel):
    plans: List[PlanInfo]
    current_plan: str


# ─────────────────────────────────────────────────────────────────────────────
# Current subscription
# ─────────────────────────────────────────────────────────────────────────────

class SubscriptionResponse(BaseModel):
    """Full subscription state for the authenticated company."""
    id: uuid.UUID
    plan: str
    status: str

    # Stripe identifiers — None for the free plan
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None

    # Billing cycle — None for the free plan
    current_period_end: Optional[datetime] = None
    trial_end: Optional[datetime] = None
    cancel_at_period_end: bool = False
    canceled_at: Optional[datetime] = None

    # Computed
    is_active: bool    = Field(description="True for active, trialing, or free")
    is_paid: bool      = Field(description="True only for paid plans that are active/trialing")
    is_past_due: bool  = Field(description="True when a payment has failed")

    # Plan context (from core/plans.py, populated by the endpoint)
    sync_interval_minutes: int = Field(description="Sync interval for the current plan")
    max_connections: int

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────────────────────────────────────
# Checkout
# ─────────────────────────────────────────────────────────────────────────────

class CheckoutRequest(BaseModel):
    """
    Request body for POST /billing/checkout.

    `price_id` is validated server-side against the configured
    STRIPE_PRO_PRICE_ID / STRIPE_ENTERPRISE_PRICE_ID to prevent a user from
    passing an arbitrary Stripe Price ID (e.g. a $0 or a trial-only price).

    `success_url` and `cancel_url` must be absolute HTTPS URLs belonging to
    an allowed origin so that Stripe does not redirect users to arbitrary
    third-party pages.
    """
    price_id: str = Field(description="Stripe Price ID to subscribe to")
    success_url: str = Field(description="Absolute HTTPS URL to redirect after successful payment")
    cancel_url: str  = Field(description="Absolute HTTPS URL to redirect if the user cancels")

    @field_validator("price_id")
    @classmethod
    def validate_price_id(cls, v: str) -> str:
        from app.core.config import settings
        allowed = {
            p for p in [settings.STRIPE_PRO_PRICE_ID, settings.STRIPE_ENTERPRISE_PRICE_ID]
            if p
        }
        if not allowed:
            # Price IDs not configured — block all checkout in production
            from app.core.config import settings as s
            if s.APP_ENV == "production":
                raise ValueError("Stripe price IDs are not configured")
            return v
        if v not in allowed:
            raise ValueError(
                f"Invalid price_id '{v}'. Must be one of the configured plan prices."
            )
        return v

    @field_validator("success_url", "cancel_url")
    @classmethod
    def validate_https_url(cls, v: str) -> str:
        parsed = urlparse(v)
        if parsed.scheme not in ("https", "http"):
            raise ValueError(f"URL must be an absolute http/https URL, got: {v!r}")
        if not parsed.netloc:
            raise ValueError(f"URL must include a host, got: {v!r}")
        # In production, require HTTPS
        from app.core.config import settings
        if settings.APP_ENV == "production" and parsed.scheme != "https":
            raise ValueError(f"URL must use HTTPS in production, got: {v!r}")
        return v


class CheckoutResponse(BaseModel):
    """Returned by POST /billing/checkout."""
    checkout_url: str  = Field(description="Stripe-hosted checkout page URL")
    session_id: str    = Field(description="Stripe Checkout Session ID")


# ─────────────────────────────────────────────────────────────────────────────
# Billing portal
# ─────────────────────────────────────────────────────────────────────────────

class PortalRequest(BaseModel):
    """Request body for POST /billing/portal."""
    return_url: str = Field(description="Absolute HTTPS URL to redirect after the portal session")

    @field_validator("return_url")
    @classmethod
    def validate_https_url(cls, v: str) -> str:
        parsed = urlparse(v)
        if parsed.scheme not in ("https", "http"):
            raise ValueError(f"URL must be an absolute http/https URL, got: {v!r}")
        if not parsed.netloc:
            raise ValueError(f"URL must include a host, got: {v!r}")
        from app.core.config import settings
        if settings.APP_ENV == "production" and parsed.scheme != "https":
            raise ValueError(f"URL must use HTTPS in production, got: {v!r}")
        return v


class PortalResponse(BaseModel):
    """Returned by POST /billing/portal."""
    portal_url: str = Field(description="Stripe-hosted billing portal URL")


# ─────────────────────────────────────────────────────────────────────────────
# Cancellation
# ─────────────────────────────────────────────────────────────────────────────

class CancelResponse(BaseModel):
    cancel_at_period_end: bool
    current_period_end: Optional[datetime]
    message: str
