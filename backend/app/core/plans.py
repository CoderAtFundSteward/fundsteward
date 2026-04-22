"""
Plan definitions — single source of truth for FundSteward subscription tiers.

Every part of the system that needs plan-specific behaviour (API endpoints,
Celery tasks, feature gates) imports from here.  Changing a plan's
`sync_interval_minutes` automatically affects both the Celery gate and the
frontend response — no value is duplicated.

Plans
-----
free        24-hour sync, 1 connection   — no Stripe involvement
pro         1-hour  sync, 5 connections  — monthly/annual billing via Stripe
enterprise  15-min  sync, unlimited      — monthly/annual billing via Stripe
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Plan:
    name: str
    display_name: str
    sync_interval_minutes: int    # minimum minutes between Celery syncs for this plan
    max_connections: int          # -1 = unlimited
    monthly_price_usd: Optional[float]
    features: List[str] = field(default_factory=list)


PLANS: Dict[str, Plan] = {
    "free": Plan(
        name="free",
        display_name="Free",
        sync_interval_minutes=24 * 60,   # once per day
        max_connections=1,
        monthly_price_usd=None,
        features=[
            "1 accounting connection",
            "Daily sync",
            "Full transaction history",
            "Basic dashboard",
        ],
    ),
    "pro": Plan(
        name="pro",
        display_name="Pro",
        sync_interval_minutes=60,        # once per hour
        max_connections=5,
        monthly_price_usd=49.0,
        features=[
            "Up to 5 connections",
            "Hourly sync",
            "Advanced filters & sorting",
            "Transaction summary API",
            "Sync audit history",
            "Priority email support",
        ],
    ),
    "enterprise": Plan(
        name="enterprise",
        display_name="Enterprise",
        sync_interval_minutes=15,        # every 15 minutes
        max_connections=-1,
        monthly_price_usd=199.0,
        features=[
            "Unlimited connections",
            "15-minute sync",
            "Transaction summary API",
            "Sync audit history",
            "Dedicated Slack support",
            "Custom integrations",
        ],
    ),
}


def get_plan(name: str) -> Plan:
    """Return the Plan for *name*, defaulting to the free plan for unknowns."""
    return PLANS.get(name, PLANS["free"])


# Minimum beat interval: run sync_all_companies often enough for the fastest plan
BEAT_INTERVAL_MINUTES: int = 15
