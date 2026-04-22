"""
Codat API integration service.

Wraps Codat REST API calls: company creation, Link URL generation,
connection status polling, and transaction fetching.
"""
from typing import Any, Dict, List, Optional
from uuid import UUID

import httpx

from app.core.config import settings
from app.core.exceptions import CodatAPIError


class CodatService:
    def __init__(self) -> None:
        self._base = settings.CODAT_BASE_URL
        self._headers = {
            "Authorization": f"Basic {settings.CODAT_API_KEY}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self._base, headers=self._headers, timeout=30)

    async def _get(self, path: str, params: Optional[Dict] = None) -> Any:
        async with self._client() as client:
            resp = await client.get(path, params=params)
            self._raise_for_status(resp)
            return resp.json()

    async def _post(self, path: str, payload: Optional[Dict] = None) -> Any:
        async with self._client() as client:
            resp = await client.post(path, json=payload or {})
            self._raise_for_status(resp)
            return resp.json()

    @staticmethod
    def _raise_for_status(resp: httpx.Response) -> None:
        if resp.is_error:
            raise CodatAPIError(status_code=resp.status_code, detail=resp.text)

    # ------------------------------------------------------------------
    # Codat Company management
    # ------------------------------------------------------------------

    async def create_codat_company(self, name: str) -> Dict:
        """
        Creates a Codat company entry. Returns Codat's company object
        including `id` (codat_company_id) and `redirect` (link URL).
        """
        data = await self._post("/companies", {"name": name})
        return data

    async def get_codat_company(self, codat_company_id: str) -> Dict:
        return await self._get(f"/companies/{codat_company_id}")

    # ------------------------------------------------------------------
    # Link URL
    # ------------------------------------------------------------------

    async def get_link_url(self, codat_company_id: str) -> str:
        """Returns the Codat Link UI URL for the given company."""
        data = await self.get_codat_company(codat_company_id)
        return data.get("redirect", "")

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    async def list_connections(self, codat_company_id: str) -> List[Dict]:
        data = await self._get(f"/companies/{codat_company_id}/connections")
        return data.get("results", [])

    async def get_connection_status(self, codat_company_id: str, connection_id: str) -> str:
        """Returns the Codat connection status string."""
        data = await self._get(
            f"/companies/{codat_company_id}/connections/{connection_id}"
        )
        return data.get("status", "unknown")

    # ------------------------------------------------------------------
    # Transactions
    # ------------------------------------------------------------------

    async def fetch_transactions(
        self,
        codat_company_id: str,
        connection_id: str,
        page: int = 1,
        page_size: int = 500,
    ) -> Dict:
        """
        Fetches bank account transactions from Codat.
        Returns the full paginated response dict.
        """
        params = {
            "page": page,
            "pageSize": page_size,
            "orderBy": "-date",
        }
        data = await self._get(
            f"/companies/{codat_company_id}/connections/{connection_id}/data/banking-transactions",
            params=params,
        )
        return data

    async def fetch_all_transactions(
        self,
        codat_company_id: str,
        connection_id: str,
    ) -> List[Dict]:
        """Iterates all pages and returns a flat list of transaction dicts."""
        all_items: List[Dict] = []
        page = 1
        while True:
            resp = await self.fetch_transactions(codat_company_id, connection_id, page=page)
            results = resp.get("results", [])
            all_items.extend(results)
            total_results = resp.get("totalResults", 0)
            page_size = resp.get("pageSize", 500)
            if page * page_size >= total_results:
                break
            page += 1
        return all_items
