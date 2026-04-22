"""
SyncService — orchestrates syncing Codat transactions into the local database.

Called by both:
  - The manual POST /transactions/sync endpoint (async FastAPI context)
  - The Celery scheduled task sync_all_companies (via sync_tasks.py)

The service uses the *async* Codat client because it is always invoked from
an async context (FastAPI or asyncio.run inside a Celery task).
"""
import logging
from decimal import Decimal, InvalidOperation
from typing import List
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.connection import CodatConnection
from app.models.transaction import Transaction
from app.schemas.connection import _CodatTransaction
from app.services.codat_service import codat_client

logger = logging.getLogger(__name__)


class SyncService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ── Public interface ──────────────────────────────────────────────────────

    async def sync_company(self, company_id: UUID) -> int:
        """
        Sync all transactions for every *linked* Codat connection of a company.

        Returns the total number of rows inserted or updated.
        """
        connections = await self._get_linked_connections(company_id)
        if not connections:
            logger.info("No linked Codat connections | company_id=%s", company_id)
            return 0

        total = 0
        for conn in connections:
            try:
                upserted = await self._sync_connection(company_id, conn)
                total += upserted
            except Exception:
                # Log and continue — one bad connection should not abort others
                logger.exception(
                    "Sync failed for connection | codat_connection_id=%s | company_id=%s",
                    conn.codat_connection_id,
                    company_id,
                )

        return total

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _get_linked_connections(self, company_id: UUID) -> List[CodatConnection]:
        result = await self.db.execute(
            select(CodatConnection).where(
                CodatConnection.company_id == company_id,
                CodatConnection.status == "linked",
                CodatConnection.codat_connection_id.isnot(None),
            )
        )
        return result.scalars().all()

    async def _sync_connection(
        self, company_id: UUID, conn: CodatConnection
    ) -> int:
        raw_txns = await codat_client.fetch_all_transactions(
            conn.codat_company_id,
            conn.codat_connection_id,
        )
        if not raw_txns:
            logger.info(
                "No transactions returned | codat_connection_id=%s",
                conn.codat_connection_id,
            )
            return 0

        rows = [self._map_transaction(company_id, t) for t in raw_txns]

        # PostgreSQL UPSERT — update mutable fields, leave created_at untouched
        stmt = (
            insert(Transaction)
            .values(rows)
            .on_conflict_do_update(
                constraint="uq_company_codat_txn",
                set_={
                    "description": insert(Transaction).excluded.description,
                    "amount": insert(Transaction).excluded.amount,
                    "currency": insert(Transaction).excluded.currency,
                    "status": insert(Transaction).excluded.status,
                    "category": insert(Transaction).excluded.category,
                    "account_name": insert(Transaction).excluded.account_name,
                    "transaction_type": insert(Transaction).excluded.transaction_type,
                },
            )
        )

        result = await self.db.execute(stmt)
        await self.db.flush()

        # Update last_synced_at on the connection
        from datetime import datetime, timezone
        conn.last_synced_at = datetime.now(timezone.utc)
        self.db.add(conn)

        logger.info(
            "Sync complete | codat_connection_id=%s | company_id=%s | rows=%d",
            conn.codat_connection_id,
            company_id,
            len(rows),
        )
        return result.rowcount

    @staticmethod
    def _map_transaction(company_id: UUID, raw: _CodatTransaction) -> dict:
        """
        Map a typed Codat transaction object to a Transaction table row dict.

        Financial amounts are stored as `Decimal` to preserve precision.
        An `amount` that cannot be converted to Decimal is stored as 0
        rather than crashing the entire sync batch.
        """
        try:
            amount = Decimal(str(raw.amount))
        except (InvalidOperation, TypeError):
            logger.warning(
                "Could not parse amount=%r for codat_transaction_id=%s; defaulting to 0",
                raw.amount,
                raw.id,
            )
            amount = Decimal("0")

        return {
            "company_id": company_id,
            "codat_transaction_id": raw.id,
            "codat_account_id": raw.account_id or None,
            "date": raw.date[:10] if raw.date else "1970-01-01",
            "description": raw.description,
            "amount": amount,
            "currency": raw.currency or "USD",
            "transaction_type": raw.transaction_type,
            "category": raw.category,
            "account_name": raw.account_name,
            "status": "active",
        }
