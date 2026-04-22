"""
Async Codat API client — for use inside FastAPI request handlers.

Why httpx instead of requests?
-------------------------------
`requests` is a *synchronous* library.  Calling it from an async FastAPI
handler blocks the entire event loop, preventing the server from handling
any other requests while the Codat call is in flight.  `httpx.AsyncClient`
provides an identical API surface to `requests` but is truly non-blocking.

A separate *synchronous* Codat client (`codat_client_sync.py`) uses the
`requests` library and is imported by Celery tasks, which run in normal
(non-async) worker processes where blocking I/O is perfectly acceptable.

Retry strategy
--------------
We use `tenacity` for retry logic:
  - Retry on transient network errors and 5xx responses
  - Exponential back-off: 1 s → 2 s → 4 s (max 3 attempts)
  - Do NOT retry on 4xx (except 429 Rate Limit)
  - 429 respects the Retry-After header

Logging
-------
Every outgoing request and every error is logged with:
  - HTTP method + URL
  - HTTP status code + Codat X-Request-Id (for support)
  - Elapsed time in milliseconds
"""
import logging
from typing import Dict, List, Optional

import httpx
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.core.exceptions import (
    CodatAPIError,
    CodatDataNotReady,
    CodatRateLimitError,
    CodatServerError,
    codat_error_from_response,
)
from app.schemas.connection import (
    _CodatCompany,
    _CodatDataConnection,
    _CodatTransaction,
    _CodatTransactionPage,
)

logger = logging.getLogger(__name__)

# Exceptions that are safe to retry
_RETRYABLE = (CodatServerError, CodatRateLimitError, httpx.TransportError)

# Default pagination page size
_PAGE_SIZE = 500


def _build_headers() -> Dict[str, str]:
    return {
        "Authorization": f"Basic {settings.CODAT_API_KEY}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _extract_request_id(response: httpx.Response) -> str:
    return response.headers.get("X-Request-Id", "")


def _raise_for_codat_status(response: httpx.Response) -> None:
    """
    Convert a non-2xx Codat response into the most specific exception subclass.
    Logs a warning with the request ID so it can be cross-referenced in Codat's
    developer portal.
    """
    if response.is_success:
        return

    request_id = _extract_request_id(response)
    retry_after = int(response.headers.get("Retry-After", "60"))
    body = response.text

    logger.warning(
        "Codat API error | status=%d | request_id=%s | body=%s",
        response.status_code,
        request_id,
        body[:500],  # truncate to avoid flooding logs
    )

    raise codat_error_from_response(
        status_code=response.status_code,
        body=body,
        request_id=request_id,
        retry_after=retry_after,
    )


class AsyncCodatClient:
    """
    Async HTTP client wrapping the Codat REST API.

    Instantiate once per request or share as a singleton — httpx handles
    connection pooling internally.

    Usage
    -----
        client = AsyncCodatClient()
        company = await client.create_codat_company("Acme Corp")
        link    = await client.get_codat_link(company.id)
    """

    def __init__(self) -> None:
        self._base_url = settings.CODAT_BASE_URL
        self._headers = _build_headers()
        self._timeout = httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=5.0)

    # ── Transport helpers ─────────────────────────────────────────────────────

    def _http_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            headers=self._headers,
            timeout=self._timeout,
        )

    @retry(
        retry=retry_if_exception_type(_RETRYABLE),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    async def _get(self, path: str, params: Optional[Dict] = None) -> dict:
        async with self._http_client() as client:
            logger.debug("GET %s params=%s", path, params)
            resp = await client.get(path, params=params)
            _raise_for_codat_status(resp)
            logger.debug("GET %s → %d (%dms)", path, resp.status_code, resp.elapsed.microseconds // 1000)
            return resp.json()

    @retry(
        retry=retry_if_exception_type(_RETRYABLE),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    async def _post(self, path: str, payload: Optional[Dict] = None) -> dict:
        async with self._http_client() as client:
            logger.debug("POST %s body=%s", path, payload)
            resp = await client.post(path, json=payload or {})
            _raise_for_codat_status(resp)
            logger.debug("POST %s → %d (%dms)", path, resp.status_code, resp.elapsed.microseconds // 1000)
            return resp.json()

    # ── Company management ────────────────────────────────────────────────────

    async def create_codat_company(self, company_name: str) -> _CodatCompany:
        """
        Register a new company in Codat.

        Parameters
        ----------
        company_name : str
            Human-readable name shown in the Codat portal.  Use the tenant's
            actual company name (not a UUID) so the Codat dashboard is legible.

        Returns
        -------
        _CodatCompany
            Parsed response including `.id` (Codat company ID) and `.redirect`
            (the Codat Link UI URL for the QuickBooks connection flow).
        """
        logger.info("Creating Codat company | name=%r", company_name)
        data = await self._post("/companies", {"name": company_name})
        company = _CodatCompany.model_validate(data)
        logger.info(
            "Codat company created | codat_company_id=%s | name=%r",
            company.id,
            company.name,
        )
        return company

    async def get_codat_company(self, codat_company_id: str) -> _CodatCompany:
        logger.debug("Fetching Codat company | codat_company_id=%s", codat_company_id)
        data = await self._get(f"/companies/{codat_company_id}")
        return _CodatCompany.model_validate(data)

    # ── Link URL ──────────────────────────────────────────────────────────────

    async def get_codat_link(self, codat_company_id: str) -> str:
        """
        Return the Codat Link UI URL for the given Codat company.

        This URL should be returned to the frontend, which redirects the user
        there to authenticate with QuickBooks (or other platforms).

        The URL is embedded in the company object's `redirect` field.
        """
        company = await self.get_codat_company(codat_company_id)
        link_url = company.redirect
        logger.info(
            "Retrieved Codat link | codat_company_id=%s | url_present=%s",
            codat_company_id,
            bool(link_url),
        )
        return link_url

    # ── Connection management ─────────────────────────────────────────────────

    async def list_connections(self, codat_company_id: str) -> List[_CodatDataConnection]:
        data = await self._get(f"/companies/{codat_company_id}/connections")
        results = data.get("results", [])
        return [_CodatDataConnection.model_validate(r) for r in results]

    async def get_connection(
        self, codat_company_id: str, connection_id: str
    ) -> _CodatDataConnection:
        data = await self._get(
            f"/companies/{codat_company_id}/connections/{connection_id}"
        )
        return _CodatDataConnection.model_validate(data)

    # ── Transactions ──────────────────────────────────────────────────────────

    async def fetch_transactions(
        self,
        codat_company_id: str,
        connection_id: str,
        page: int = 1,
        page_size: int = _PAGE_SIZE,
    ) -> _CodatTransactionPage:
        """
        Fetch a single page of banking transactions from Codat.

        Raises `CodatDataNotReady` if Codat returns 202 (dataset still building).
        """
        params = {
            "page": page,
            "pageSize": page_size,
            "orderBy": "-date",
        }
        logger.debug(
            "Fetching Codat transactions | codat_company_id=%s page=%d",
            codat_company_id,
            page,
        )
        data = await self._get(
            f"/companies/{codat_company_id}/connections/{connection_id}"
            "/data/banking-transactions",
            params=params,
        )
        return _CodatTransactionPage.model_validate(data)

    async def fetch_all_transactions(
        self,
        codat_company_id: str,
        connection_id: str,
    ) -> List[_CodatTransaction]:
        """
        Iterate all pages and return a flat list of transactions.

        Handles Codat's 1-based pagination transparently.
        """
        all_transactions: List[_CodatTransaction] = []
        page = 1

        while True:
            page_data = await self.fetch_transactions(
                codat_company_id, connection_id, page=page, page_size=_PAGE_SIZE
            )
            all_transactions.extend(page_data.results)
            logger.debug(
                "Fetched page %d | got=%d | total=%d | codat_company_id=%s",
                page,
                len(page_data.results),
                page_data.total_results,
                codat_company_id,
            )

            fetched_so_far = page * _PAGE_SIZE
            if fetched_so_far >= page_data.total_results or not page_data.results:
                break
            page += 1

        logger.info(
            "Fetched all transactions | codat_company_id=%s | total=%d",
            codat_company_id,
            len(all_transactions),
        )
        return all_transactions


# Module-level singleton — reuse across requests for connection pooling
codat_client = AsyncCodatClient()
