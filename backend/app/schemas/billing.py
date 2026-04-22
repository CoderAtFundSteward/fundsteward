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
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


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

    `price_id` is the Stripe Price ID (e.g. "price_1Abc...").  The frontend
    reads available price IDs from GET /billing/plans or hardcodes them from
    environment variables.

    `success_url` and `cancel_url` must be absolute URLs.  Stripe appends
    `?session_id={CHECKOUT_SESSION_ID}` to success_url automatically when
    `{CHECKOUT_SESSION_ID}` is present in the URL.
    """
    price_id: str = Field(description="Stripe Price ID to subscribe to")
    success_url: str = Field(description="Absolute URL to redirect after successful payment")
    cancel_url: str  = Field(description="Absolute URL to redirect if the user cancels")


class CheckoutResponse(BaseModel):
    """Returned by POST /billing/checkout."""
    checkout_url: str  = Field(description="Stripe-hosted checkout page URL")
    session_id: str    = Field(description="Stripe Checkout Session ID")


# ─────────────────────────────────────────────────────────────────────────────
# Billing portal
# ─────────────────────────────────────────────────────────────────────────────

class PortalRequest(BaseModel):
    """Request body for POST /billing/portal."""
    return_url: str = Field(description="Absolute URL to redirect after the portal session")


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
