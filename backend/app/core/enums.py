"""
Shared string enumerations.

Using `StrEnum` (Python 3.11+, or the `strenum` backport) means enum values
compare equal to plain strings — so existing code that checks
`status == "active"` continues to work while new code can import and use the
typed enum for IDE completion and grep-ability.

These are the single source of truth for every "magic string" used in the
ORM models, Celery tasks, services, and API endpoints.
"""
import sys

if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    from enum import Enum

    class StrEnum(str, Enum):  # type: ignore[no-redef]
        """Minimal StrEnum backport for Python < 3.11."""


class SubscriptionPlan(StrEnum):
    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class SubscriptionStatus(StrEnum):
    FREE = "free"
    ACTIVE = "active"
    TRIALING = "trialing"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    INCOMPLETE = "incomplete"
    INCOMPLETE_EXPIRED = "incomplete_expired"
    UNPAID = "unpaid"


class SyncTrigger(StrEnum):
    MANUAL = "manual"
    SCHEDULED = "scheduled"
    WEBHOOK = "webhook"


class SyncStatus(StrEnum):
    QUEUED = "queued"
    STARTED = "started"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    PARTIAL = "partial"


class ConnectionStatus(StrEnum):
    PENDING = "pending"
    LINKED = "linked"
    DEAUTHORIZED = "deauthorized"
    UNLINKED = "unlinked"
