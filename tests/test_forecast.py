import unittest
from datetime import date, timedelta

from infra_intelligence.forecast import PastForecast, backtest, bid_range, mean_error, range_coverage

START = date(2025, 1, 1)


def award(day, bids, buyer="A", category="Rautatiet"):
    return {"publication_date": START + timedelta(days=day), "infra_category": category, "buyer_id": buyer, "bids": bids}


def past(actuals, forecast=4.0, category="Rautatiet"):
    return [PastForecast(category, START + timedelta(days=i), a, forecast, 5.0) for i, a in enumerate(actuals)]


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


if __name__ == "__main__":
    unittest.main()
