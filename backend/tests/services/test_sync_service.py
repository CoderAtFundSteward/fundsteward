from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_sync_company_no_connections(db: AsyncSession):
    from app.services.sync_service import SyncService

    service = SyncService(db)
    count = await service.sync_company(uuid4())
    assert count == 0


@pytest.mark.asyncio
async def test_sync_maps_transaction_correctly():
    from app.services.sync_service import SyncService

    raw = {
        "id": "txn-001",
        "accountId": "acc-1",
        "date": "2024-01-15T00:00:00",
        "description": "Office supplies",
        "amount": -45.99,
        "currency": "USD",
        "transactionType": "debit",
        "category": "Expenses",
        "accountName": "Checking",
    }
    company_id = uuid4()
    mapped = SyncService._map_transaction(company_id, raw)
    assert mapped["codat_transaction_id"] == "txn-001"
    assert mapped["amount"] == -45.99
    assert mapped["date"] == "2024-01-15"
    assert mapped["company_id"] == company_id
