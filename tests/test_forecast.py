import unittest
from datetime import date, timedelta

from infra_intelligence.forecast import (
    METHOD,
    PastForecast,
    backtest,
    bid_range,
    expected_bids,
    may_update,
    mean_error,
    outcome,
    range_coverage,
)

START = date(2025, 1, 1)


def award(day, bids, buyer="A", category="Rautatiet"):
    return {"publication_date": START + timedelta(days=day), "infra_category": category, "buyer_id": buyer, "bids": bids}


def past(actuals, forecast=4.0, category="Rautatiet"):
    return [PastForecast(category, START + timedelta(days=i), a, forecast, 5.0) for i, a in enumerate(actuals)]


class ExpectedBidsTest(unittest.TestCase):
    TENDER = {"category_avg_bids": 3.9, "buyer_past_avg_bids": 3.5, "buyer_past_bid_awards": 3}

    def test_shrinks_buyer_history_toward_category(self):
        self.assertEqual(expected_bids(self.TENDER), 3.7)  # (3 * 3.5 + 3 * 3.9) / 6
        self.assertEqual(expected_bids({**self.TENDER, "buyer_past_bid_awards": 30}), 3.5)

    def test_regional_history_is_not_used(self):
        self.assertEqual(expected_bids({**self.TENDER, "region_past_avg_bids": 1.0}), 3.7)

    def test_falls_back_to_available_history(self):
        self.assertEqual(expected_bids({**self.TENDER, "buyer_past_avg_bids": None}), 3.9)
        self.assertEqual(expected_bids({**self.TENDER, "buyer_past_bid_awards": 0}), 3.9)
        self.assertEqual(expected_bids({**self.TENDER, "category_avg_bids": None}), 3.5)
        self.assertIsNone(expected_bids({"publication_number": "x"}))


class BacktestTest(unittest.TestCase):
    def test_uses_earlier_awards_of_the_category_only(self):
        results = backtest([award(2, 9), award(0, 3), award(1, 5, category="Talvihoito"), award(0, 5, buyer="B")])
        self.assertEqual(len(results), 1)  # the first day has nothing earlier to learn from
        r = results[0]
        # category average 4.0, buyer A's average 3.0 from one award: (1 * 3 + 3 * 4) / 4 = 3.75
        self.assertEqual((r.actual, r.forecast, r.category_average), (9, 3.8, 4.0))

    def test_mean_error_of_forecast_and_baseline(self):
        history = past([4, 6])
        self.assertEqual(mean_error(history), 1.0)
        self.assertEqual(mean_error(history, "category_average"), 1.0)
        self.assertEqual(mean_error(past([4, 4]), "category_average"), 1.0)


class RangeTest(unittest.TestCase):
    def test_range_follows_past_ratios(self):
        # Outcomes from half to double the forecast
        history = past([2] * 10 + [4] * 20 + [8] * 10)
        self.assertEqual(bid_range(4.0, "Rautatiet", history), (2, 8))
        self.assertEqual(bid_range(2.0, "Rautatiet", history), (1, 4))

    def test_small_category_uses_all_categories(self):
        history = past([4] * 40, category="Talvihoito") + past([40] * 3)
        self.assertEqual(bid_range(4.0, "Rautatiet", history), (4, 4))

    def test_no_range_without_enough_history(self):
        self.assertIsNone(bid_range(4.0, "Rautatiet", past([4] * 29)))

    def test_range_starts_from_one_bid(self):
        self.assertEqual(bid_range(1.0, "Rautatiet", past([1] * 40, forecast=4.0)), (1, 1))

    def test_coverage_judges_each_outcome_by_earlier_ones(self):
        # 30 calm outcomes give the range 4-4; of the two that follow, one hits
        self.assertEqual(range_coverage(past([4] * 31 + [9])), (0.5, 2))
        self.assertIsNone(range_coverage(past([4] * 10)))


class LockTest(unittest.TestCase):
    KEPT = {"method": METHOD, "tender_deadline": date(2027, 1, 26)}

    def test_open_until_the_deadline(self):
        self.assertTrue(may_update(self.KEPT, date(2026, 10, 9)))

    def test_deadline_moved_in_time_keeps_it_open(self):
        self.assertTrue(may_update(self.KEPT, date(2027, 1, 26)))

    def test_notice_after_the_deadline_does_not_reopen_it(self):
        self.assertFalse(may_update(self.KEPT, date(2027, 1, 27)))

    def test_earlier_method_never_changes(self):
        self.assertFalse(may_update({**self.KEPT, "method": "v1"}, date(2026, 10, 9)))


class OutcomeTest(unittest.TestCase):
    @staticmethod
    def result(day, bids=None, is_award=True):
        return {"publication_date": START + timedelta(days=day), "is_award": is_award, "bids": bids}

    def status(self, results, latest=0):
        status, deciding = outcome(results, START, START + timedelta(days=latest))
        return status, deciding and deciding["bids"]

    def test_pending_without_results(self):
        self.assertEqual(self.status([]), ("pending", None))

    def test_award_with_and_without_bid_count(self):
        self.assertEqual(self.status([self.result(90, 4)]), ("resolved", 4))
        self.assertEqual(self.status([self.result(90)]), ("no_bid_count", None))

    def test_most_contested_award_counts(self):
        self.assertEqual(self.status([self.result(90, 8), self.result(120, 2), self.result(130)]), ("resolved", 8))

    def test_award_counts_before_a_cancelled_lot(self):
        self.assertEqual(self.status([self.result(90, 3), self.result(120, is_award=False)]), ("resolved", 3))

    def test_cancellation_is_undone_by_a_new_competition_notice(self):
        cancelled = [self.result(30, is_award=False)]
        self.assertEqual(self.status(cancelled), ("cancelled", None))
        self.assertEqual(self.status(cancelled, latest=40), ("pending", None))

    def test_results_older_than_the_forecast_notice_are_ignored(self):
        self.assertEqual(self.status([self.result(-5, 3), self.result(-5, is_award=False)]), ("pending", None))


if __name__ == "__main__":
    unittest.main()
