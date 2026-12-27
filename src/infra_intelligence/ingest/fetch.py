"""Calls to the open data APIs, with the retry rules they share."""

import time
from collections.abc import Callable
from typing import Any

ATTEMPTS = 3
BACKOFF_S = 2.0
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class ApiError(RuntimeError):
    """The API refused the request or stayed unavailable. `status` is None when no usable response arrived."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def fetch_json(api: str, send: Callable[[], Any], sleep: Callable[[float], None] = time.sleep) -> Any:
    """Return the JSON body of the response from `send`, which makes one request and must be safe to repeat.

    Rate limits, server errors, dropped connections, timeouts and unreadable bodies are retried with a growing pause.
    Other statuses raise ApiError at once. `api` names the source in error messages.
    """
    for attempt in range(1, ATTEMPTS + 1):
        try:
            resp = send()
            if resp.status_code == 200:
                return resp.json()
        except (OSError, ValueError) as e:  # requests' connection errors and timeouts subclass OSError
            error, cause = ApiError(f"{api} request failed: {e}"), e
        else:
            error, cause = ApiError(f"{api} returned {resp.status_code}: {resp.text[:500]}", resp.status_code), None
            if resp.status_code not in RETRYABLE_STATUS:
                raise error
        if attempt == ATTEMPTS:
            raise error from cause
        sleep(BACKOFF_S * 2 ** (attempt - 1))
    raise AssertionError("unreachable")
