"""
Synchronous Codat API client — for use inside Celery workers.

Why a separate sync client?
----------------------------
Celery task functions are regular Python functions running in standard
(non-async) worker processes.  Calling `asyncio.run()` from inside a Celery
task adds unnecessary overhead (creates and tears down an event loop per call).

This module uses the `requests` library — the standard synchronous HTTP
client — which is both simpler and more efficient for the Celery context.

The public interface mirrors `AsyncCodatClient` exactly, so the two clients
can be used interchangeably in tests and future refactors.

Environment variables
---------------------
CODAT_API_KEY   : base64-encoded API key (same as used by the async client)
CODAT_BASE_URL  : defaults to https://api.codat.io
"""
import logging
import time
from typing import Dict, List, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.core.config import settings
from app.core.exceptions import (
    codat_error_from_response,
)
from app.schemas.connection import (
    _CodatCompany,
    _CodatDataConnection,
    _CodatTransaction,
    _CodatTransactionPage,
)

logger = logging.getLogger(__name__)

_PAGE_SIZE = 500


def _build_session() -> requests.Session:
    """
    Build a `requests.Session` pre-configured with:
      - Auth header
      - Automatic retry on connection errors and 5xx (up to 3 attempts)
      - 30-second read timeout
    """
    session = requests.Session()
    session.headers.update(
        {
            "Authorization": f"Basic {settings.CODAT_API_KEY}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
    )

    # urllib3 retry: connection-level only (no 4xx retry at this layer —
    # that is handled by the caller's tenacity decorator in sync_tasks.py).
    retry_policy = Retry(
        total=3,
        backoff_factor=1,          # wait 1s, 2s, 4s between attempts
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
        raise_on_status=False,     # we raise our own typed exceptions below
    )
    adapter = HTTPAdapter(max_retries=retry_policy)
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    return session


def _raise_for_codat_status(response: requests.Response) -> None:
    if response.ok:
        return

    request_id = response.headers.get("X-Request-Id", "")
    retry_after = int(response.headers.get("Retry-After", "60"))
    body = response.text

    logger.warning(
        "Codat API error | status=%d | request_id=%s | body=%s",
        response.status_code,
        request_id,
        body[:500],
    )

    raise codat_error_from_response(
        status_code=response.status_code,
        body=body,
        request_id=request_id,
        retry_after=retry_after,
    )


class SyncCodatClient:
    """
    Synchronous Codat REST API client backed by `requests`.

    Intended for use in Celery tasks.  Not safe to use inside async FastAPI
    handlers (blocks the event loop) — use `AsyncCodatClient` there instead.

    Usage
    -----
        client = SyncCodatClient()
        company = client.create_codat_company("Acme Corp")
        txns    = client.fetch_all_transactions(company.id, connection_id)
    """

    def __init__(self) -> None:
        self._base = settings.CODAT_BASE_URL.rstrip("/")
        self._session = _build_session()
        self._timeout = (10, 30)  # (connect, read) in seconds

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _url(self, path: str) -> str:
        return f"{self._base}{path}"

    def _get(self, path: str, params: Optional[Dict] = None) -> dict:
        t0 = time.monotonic()
        logger.debug("GET %s params=%s", path, params)
        resp = self._session.get(self._url(path), params=params, timeout=self._timeout)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _raise_for_codat_status(resp)
        logger.debug("GET %s → %d (%dms)", path, resp.status_code, elapsed_ms)
        return resp.json()

    def _post(self, path: str, payload: Optional[Dict] = None) -> dict:
        t0 = time.monotonic()
        logger.debug("POST %s body=%s", path, payload)
        resp = self._session.post(self._url(path), json=payload or {}, timeout=self._timeout)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _raise_for_codat_status(resp)
        logger.debug("POST %s → %d (%dms)", path, resp.status_code, elapsed_ms)
        return resp.json()

    # ── Company management ────────────────────────────────────────────────────

    def create_codat_company(self, company_name: str) -> _CodatCompany:
        """
        Register a new company in Codat.

        Parameters
        ----------
        company_name : str
            Human-readable name — use the tenant's actual company name so the
            Codat developer portal is legible.
        """
        logger.info("Creating Codat company | name=%r", company_name)
        data = self._post("/companies", {"name": company_name})
        company = _CodatCompany.model_validate(data)
        logger.info(
            "Codat company created | codat_company_id=%s | name=%r",
            company.id,
            company.name,
        )
        return company

    def get_codat_company(self, codat_company_id: str) -> _CodatCompany:
        data = self._get(f"/companies/{codat_company_id}")
        return _CodatCompany.model_validate(data)

    # ── Link URL ──────────────────────────────────────────────────────────────

    def get_codat_link(self, codat_company_id: str) -> str:
        """
        Return the Codat Link UI URL for the given Codat company ID.

        Reads from the company object's `redirect` field.
        """
        company = self.get_codat_company(codat_company_id)
        logger.info(
            "Retrieved Codat link | codat_company_id=%s | url_present=%s",
            codat_company_id,
            bool(company.redirect),
        )
        return company.redirect

    # ── Connection management ─────────────────────────────────────────────────

    def list_connections(self, codat_company_id: str) -> List[_CodatDataConnection]:
        data = self._get(f"/companies/{codat_company_id}/connections")
        return [_CodatDataConnection.model_validate(r) for r in data.get("results", [])]

    def get_connection(
        self, codat_company_id: str, connection_id: str
    ) -> _CodatDataConnection:
        data = self._get(f"/companies/{codat_company_id}/connections/{connection_id}")
        return _CodatDataConnection.model_validate(data)

    # ── Transactions ──────────────────────────────────────────────────────────

    def fetch_transactions(
        self,
        codat_company_id: str,
        connection_id: str,
        page: int = 1,
        page_size: int = _PAGE_SIZE,
    ) -> _CodatTransactionPage:
        """Fetch a single page of banking transactions."""
        params = {"page": page, "pageSize": page_size, "orderBy": "-date"}
        data = self._get(
            f"/companies/{codat_company_id}/connections/{connection_id}"
            "/data/banking-transactions",
            params=params,
        )
        return _CodatTransactionPage.model_validate(data)

    def fetch_all_transactions(
        self,
        codat_company_id: str,
        connection_id: str,
    ) -> List[_CodatTransaction]:
        """Iterate all pages and return a flat list of transactions."""
        all_transactions: List[_CodatTransaction] = []
        page = 1

        while True:
            page_data = self.fetch_transactions(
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
