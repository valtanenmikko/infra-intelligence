"""Client for the Finnish Transport Infrastructure Agency (Väylävirasto) open WFS API (no key, CC BY 4.0).

Reads the state road maintenance contract areas (maanteiden hoitourakat): one feature per area with the current
contract period and contractor. Geometry is not requested.
"""

import re
import time
from dataclasses import dataclass
from typing import Any

from infra_intelligence.ingest.ted_client import RETRYABLE_STATUS

VAYLA_WFS_URL = "https://avoinapi.vaylapilvi.fi/vaylatiedot/ows"
MAINTENANCE_AREAS_LAYER = "tiestotiedot:tie_hoitourakat"
MAINTENANCE_AREA_FIELDS = ["urakka_nimi", "kesto", "urakoitsija", "urakkakoodi", "elinvoimakeskus"]

_PERIOD_RE = re.compile(r"^\s*(\d{4})\s*[-–]\s*(\d{4})\s*$")


class VaylaApiError(RuntimeError):
    pass


@dataclass(frozen=True)
class MaintenanceArea:
    name: str
    start_year: int
    end_year: int
    contractor: str | None
    contract_code: str | None
    region: str | None  # Elinvoimakeskus area that manages the contract


def parse_period(value: str | None) -> tuple[int, int] | None:
    """ "2022-2027" -> (2022, 2027). Contracts run from 1.10. of the start year to 30.9. of the end year."""
    m = _PERIOD_RE.match(value or "")
    if not m:
        return None
    start, end = int(m.group(1)), int(m.group(2))
    return (start, end) if start <= end else None


def _text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def parse_areas(payload: dict[str, Any]) -> list[MaintenanceArea]:
    """Areas from a WFS GeoJSON response; features without a name or a valid period are skipped."""
    areas = []
    for feature in payload.get("features") or []:
        p = feature.get("properties") or {}
        name, period = _text(p.get("urakka_nimi")), parse_period(p.get("kesto"))
        if not name or not period:
            continue
        areas.append(MaintenanceArea(
            name=name,
            start_year=period[0],
            end_year=period[1],
            contractor=_text(p.get("urakoitsija")),
            contract_code=_text(p.get("urakkakoodi")),
            region=_text(p.get("elinvoimakeskus")),
        ))
    return areas


class VaylaClient:
    def __init__(self, session: Any, max_retries: int = 3, backoff_s: float = 2.0, timeout_s: float = 60,
                 sleep=time.sleep) -> None:
        self._session = session
        self._max_retries = max_retries
        self._backoff_s = backoff_s
        self._timeout_s = timeout_s
        self._sleep = sleep

    def get_maintenance_areas(self) -> list[MaintenanceArea]:
        params = {
            "service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": MAINTENANCE_AREAS_LAYER,
            "outputFormat": "application/json", "propertyName": ",".join(MAINTENANCE_AREA_FIELDS),
        }
        for attempt in range(1, self._max_retries + 1):
            resp = self._session.get(VAYLA_WFS_URL, params=params, timeout=self._timeout_s)
            if resp.status_code == 200:
                return parse_areas(resp.json())
            if resp.status_code not in RETRYABLE_STATUS or attempt == self._max_retries:
                raise VaylaApiError(f"Väylävirasto WFS returned {resp.status_code}: {resp.text[:500]}")
            self._sleep(self._backoff_s * 2 ** (attempt - 1))
        raise AssertionError("unreachable")
