"""Client for the Finnish Patent and Registration Office (PRH) YTJ open data API v3 (no API key required)."""

import re
import time
from typing import Any

from infra_intelligence.ingest.fetch import ApiError, fetch_json

PRH_COMPANIES_URL = "https://avoindata.prh.fi/opendata-ytj-api/v3/companies"

_BUSINESS_ID_RE = re.compile(r"^\d{7}-\d$")
_FI_VAT_RE = re.compile(r"^FI(\d{7})(\d)$")


def normalize_business_id(value: str) -> str:
    """Convert a Finnish VAT number to the Y-tunnus it contains ("FI21630263" -> "2163026-3").

    Buyers report winners with either format; other values are returned trimmed but unchanged.
    """
    value = value.strip()
    m = _FI_VAT_RE.match(value.replace(" ", ""))
    return f"{m.group(1)}-{m.group(2)}" if m else value


def is_business_id(value: str | None) -> bool:
    """True for a Finnish business ID (Y-tunnus), e.g. "1007822-3". Foreign VAT numbers are excluded."""
    return bool(value and _BUSINESS_ID_RE.match(value))


class PrhClient:
    def __init__(
        self,
        session: Any,
        pause_s: float = 0.2,
        timeout_s: float = 30,
        sleep=time.sleep,
    ) -> None:
        self._session = session
        self._pause_s = pause_s
        self._timeout_s = timeout_s
        self._sleep = sleep

    def get_company(self, business_id: str) -> dict[str, Any] | None:
        """Return the raw company record, or None if the ID is not in the open data.

        Sole traders (private persons) are typically not published as open data, so None is expected for them.
        """
        if not is_business_id(business_id):
            raise ValueError(f"Invalid business ID: {business_id!r}")
        params = {"businessId": business_id}
        try:
            body = fetch_json("PRH API", lambda: self._session.get(PRH_COMPANIES_URL, params=params, timeout=self._timeout_s),
                              self._sleep)
        except ApiError as e:
            if e.status == 404:
                return None
            raise
        self._sleep(self._pause_s)
        companies = body.get("companies") or []
        return companies[0] if companies else None
