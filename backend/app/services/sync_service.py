"""
Orchestrates syncing transactions from Codat into the local database.
Called by both the manual sync endpoint and the Celery scheduled task.
"""
import logging
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.connection import CodatConnection
from app.models.transaction import Transaction
from app.services.codat_service import CodatService

logger = logging.getLogger(__name__)


class SyncService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.codat = CodatService()

    async def sync_company(self, company_id: UUID) -> int:
        """
        Syncs all transactions for every linked connection of a company.
        Returns the number of new records upserted.
        """
        connections = await self._get_linked_connections(company_id)
        if not connections:
            logger.info("No linked Codat connections for company %s", company_id)
            return 0

        total_upserted = 0
        for conn in connections:
            upserted = await self._sync_connection(company_id, conn)
            total_upserted += upserted
        return total_upserted

    async def _get_linked_connections(self, company_id: UUID):
        result = await self.db.execute(
            select(CodatConnection).where(
                CodatConnection.company_id == company_id,
                CodatConnection.status == "linked",
                CodatConnection.codat_connection_id.isnot(None),
            )
        )
        return result.scalars().all()

    async def _sync_connection(self, company_id: UUID, conn: CodatConnection) -> int:
        raw_txns = await self.codat.fetch_all_transactions(
            conn.codat_company_id,
            conn.codat_connection_id,
        )
        if not raw_txns:
            return 0

        rows = [self._map_transaction(company_id, t) for t in raw_txns]
        stmt = (
            insert(Transaction)
            .values(rows)
            .on_conflict_do_update(
                constraint="uq_company_codat_txn",
                set_={
                    "description": insert(Transaction).excluded.description,
                    "amount": insert(Transaction).excluded.amount,
                    "status": insert(Transaction).excluded.status,
                    "category": insert(Transaction).excluded.category,
                    "account_name": insert(Transaction).excluded.account_name,
                },
            )
        )
        result = await self.db.execute(stmt)
        await self.db.flush()
        logger.info(
            "Synced connection %s for company %s: %d rows",
            conn.codat_connection_id,
            company_id,
            len(rows),
        )
        return result.rowcount

    @staticmethod
    def _map_transaction(company_id: UUID, raw: dict) -> dict:
        return {
            "company_id": company_id,
            "codat_transaction_id": raw.get("id", ""),
            "codat_account_id": raw.get("accountId"),
            "date": raw.get("date", "1970-01-01")[:10],  # ISO date
            "description": raw.get("description"),
            "amount": float(raw.get("amount", 0)),
            "currency": raw.get("currency", "USD"),
            "transaction_type": raw.get("transactionType"),
            "category": raw.get("category"),
            "account_name": raw.get("accountName"),
            "status": "active",
        }
