"""Bid-count forecasts that can be checked against outcomes.

The only place where the number of bids is forecast: the go/no-go score, the locked forecasts and the accuracy figures
on the site all use `expected_bids`. The range around it is sized so that about 80 % of past outcomes would have landed
inside, and the backtest forecasts each award from earlier ones only.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

# Name of the forecasting method. Change it whenever expected_bids or the range changes: locked forecasts keep the
# method they were made with and are never recomputed.
METHOD = "v2"
# Weight of the category average against a buyer's own history. Chosen by backtest: small buyer samples are noisy, and
# regional history was worse than the category average (gold.bid_factor_backtest), so it is not used.
SHRINKAGE_K = 3
RANGE_QUANTILES = (0.1, 0.9)
# A category gets a range from its own history only with this many past forecasts; otherwise all categories are pooled
MIN_CATEGORY_HISTORY = 30


def expected_bids(tender: dict[str, Any]) -> float | None:
    """Buyer's average bid count shrunk toward the category average: (n * buyer + k * category) / (n + k)."""
    category, buyer = tender.get("category_avg_bids"), tender.get("buyer_past_avg_bids")
    n = tender.get("buyer_past_bid_awards") or 0
    if category is None:
        return float(buyer) if buyer is not None else None
    if buyer is None or n == 0:
        return round(float(category), 1)
    return round((n * float(buyer) + SHRINKAGE_K * float(category)) / (n + SHRINKAGE_K), 1)


@dataclass(frozen=True)
class PastForecast:
    category: str
    published: date
    actual: int
    forecast: float
    category_average: float


def backtest(awards: list[dict[str, Any]]) -> list[PastForecast]:
    """Forecast each award from the awards published before it. Rows: publication_date, infra_category, buyer_id, bids."""
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in sorted(awards, key=lambda a: a["publication_date"]):
        by_category[a["infra_category"]].append(a)
    results = []
    for category, rows in by_category.items():
        for row in rows:
            earlier = [r for r in rows if r["publication_date"] < row["publication_date"]]
            if not earlier:
                continue
            buyer = [r["bids"] for r in earlier if r["buyer_id"] == row["buyer_id"]]
            average = sum(r["bids"] for r in earlier) / len(earlier)
            forecast = expected_bids({
                "category_avg_bids": average,
                "buyer_past_avg_bids": sum(buyer) / len(buyer) if buyer else None,
                "buyer_past_bid_awards": len(buyer),
            })
            results.append(PastForecast(category, row["publication_date"], row["bids"], forecast, average))
    return sorted(results, key=lambda r: r.published)


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    position = q * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def bid_range(forecast: float, category: str, history: list[PastForecast]) -> tuple[int, int] | None:
    """Whole-number range around the forecast, from how far past outcomes fell from theirs (as a ratio)."""
    own = [h for h in history if h.category == category]
    used = own if len(own) >= MIN_CATEGORY_HISTORY else history
    if len(used) < MIN_CATEGORY_HISTORY:
        return None
    ratios = [h.actual / h.forecast for h in used]
    low, high = (forecast * _quantile(ratios, q) for q in RANGE_QUANTILES)
    return max(1, round(low)), max(1, round(high))


def range_coverage(history: list[PastForecast]) -> tuple[float, int] | None:
    """Share of past outcomes inside the range that earlier forecasts alone would have given, and their number."""
    hits = []
    for h in history:
        r = bid_range(h.forecast, h.category, [e for e in history if e.published < h.published])
        if r:
            hits.append(r[0] <= h.actual <= r[1])
    return (sum(hits) / len(hits), len(hits)) if hits else None


def mean_error(history: list[PastForecast], attribute: str = "forecast") -> float:
    return sum(abs(getattr(h, attribute) - h.actual) for h in history) / len(history)


def may_update(kept: dict[str, Any], notice_date: date) -> bool:
    """Whether a kept forecast may still be replaced by today's, for a tender that is open.

    A deadline moved in time keeps the forecast open until the new deadline. A notice published after the kept deadline
    comes too late: the forecast is already locked. Forecasts made with an earlier method never change.
    """
    return kept["method"] == METHOD and notice_date <= kept["tender_deadline"]


def outcome(results: list[dict[str, Any]], forecast_notice: date, latest_notice: date) -> tuple[str, dict[str, Any] | None]:
    """Status of a tender and the result notice that decides it.

    results: publication_date, is_award and bids of the tender's result notices. Lots can be concluded in several
    notices: an award counts before a cancellation, and the most contested one before the others. A cancellation older
    than the latest competition notice is ignored, because the tender was opened again after it.
    """
    awards = [r for r in results if r["is_award"] and r["publication_date"] >= forecast_notice]
    if awards:
        best = max(awards, key=lambda r: (r["bids"] or 0, r["publication_date"]))
        return ("resolved" if best["bids"] else "no_bid_count"), best
    closed = [r for r in results if not r["is_award"] and r["publication_date"] >= latest_notice]
    if closed:
        return "cancelled", max(closed, key=lambda r: r["publication_date"])
    return "pending", None
