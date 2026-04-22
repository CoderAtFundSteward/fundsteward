"""
Application-wide exception classes.

Hierarchy
---------
Exception
├── CodatAPIError               base for all Codat HTTP errors
│   ├── CodatAuthError          401 / 403 from Codat (bad API key, revoked)
│   ├── CodatNotFoundError      404 from Codat (unknown company / connection)
│   ├── CodatRateLimitError     429 from Codat — caller should back off
│   ├── CodatDataNotReady       Codat dataset queued but not yet available
│   └── CodatServerError        5xx from Codat — transient, safe to retry
└── HTTPException (FastAPI)
    ├── NotFoundError
    ├── ForbiddenError
    └── ConflictError
"""
from fastapi import HTTPException, status


# ── Codat-specific exceptions ─────────────────────────────────────────────────

class CodatAPIError(Exception):
    """
    Base class for errors returned by the Codat REST API.

    Attributes
    ----------
    status_code : int   HTTP status code received from Codat
    detail      : str   Raw response body / error message
    request_id  : str   Codat X-Request-Id header (if present) for support tickets
    """

    def __init__(
        self,
        status_code: int,
        detail: str,
        request_id: str = "",
    ) -> None:
        self.status_code = status_code
        self.detail = detail
        self.request_id = request_id
        super().__init__(f"Codat API {status_code}: {detail}")

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"status_code={self.status_code}, "
            f"request_id={self.request_id!r})"
        )


class CodatAuthError(CodatAPIError):
    """401 / 403 from Codat.  Usually means a bad or revoked API key."""


class CodatNotFoundError(CodatAPIError):
    """404 from Codat.  The company or connection does not exist on Codat's side."""


class CodatRateLimitError(CodatAPIError):
    """
    429 Too Many Requests.

    The `retry_after` attribute contains the number of seconds the caller
    should wait before retrying (parsed from the Retry-After header).
    """

    def __init__(self, status_code: int, detail: str, retry_after: int = 60, **kwargs) -> None:
        super().__init__(status_code, detail, **kwargs)
        self.retry_after = retry_after


class CodatDataNotReady(CodatAPIError):
    """
    Codat acknowledged the data request but the dataset is still being built.
    The sync pipeline should poll again after a short delay.
    """


class CodatServerError(CodatAPIError):
    """5xx from Codat.  Transient — safe to retry with exponential backoff."""


def codat_error_from_response(
    status_code: int,
    body: str,
    request_id: str = "",
    retry_after: int = 60,
) -> CodatAPIError:
    """
    Factory: convert a raw HTTP error response into the most specific
    CodatAPIError subclass.
    """
    if status_code in (401, 403):
        return CodatAuthError(status_code, body, request_id=request_id)
    if status_code == 404:
        return CodatNotFoundError(status_code, body, request_id=request_id)
    if status_code == 429:
        return CodatRateLimitError(
            status_code, body, retry_after=retry_after, request_id=request_id
        )
    if status_code == 202:
        # Codat returns 202 when a dataset is queued but not ready
        return CodatDataNotReady(status_code, body, request_id=request_id)
    if status_code >= 500:
        return CodatServerError(status_code, body, request_id=request_id)
    return CodatAPIError(status_code, body, request_id=request_id)


# ── FastAPI HTTP exceptions ───────────────────────────────────────────────────

class NotFoundError(HTTPException):
    def __init__(self, resource: str = "Resource") -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{resource} not found",
        )


class ForbiddenError(HTTPException):
    def __init__(self, detail: str = "Access denied") -> None:
        super().__init__(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


class ConflictError(HTTPException):
    def __init__(self, detail: str = "Resource already exists") -> None:
        super().__init__(status_code=status.HTTP_409_CONFLICT, detail=detail)
