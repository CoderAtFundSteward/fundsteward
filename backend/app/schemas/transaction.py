import uuid
from datetime import date
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel


class TransactionResponse(BaseModel):
    id: uuid.UUID
    codat_transaction_id: str
    date: date
    description: Optional[str] = None
    # Decimal preserves precision for financial amounts (never float in API responses)
    amount: Decimal
    currency: str
    transaction_type: Optional[str] = None
    category: Optional[str] = None
    account_name: Optional[str] = None
    status: str

    model_config = {"from_attributes": True}


class PaginatedTransactions(BaseModel):
    items: List[TransactionResponse]
    total: int
    page: int
    page_size: int
    pages: int
