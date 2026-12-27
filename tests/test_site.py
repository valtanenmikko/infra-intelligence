"""Browser tests for the static site: page behaviour, accessibility and the bid portfolio maths.

They need Playwright with Chromium (`pip install playwright && python -m playwright install chromium`) and are
skipped without it. The page runs on the committed `site/data/site.json`, so the checks are invariants that hold
for any day's data; the maths tests use fixed inputs and compare against brute force.
"""

import functools
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    raise unittest.SkipTest("Playwright is not installed")

SITE_DIR = Path(__file__).resolve().parents[1] / "site"
AXE_URL = "https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.9.1/axe.min.js"

# Every subset of `cands` checked against the risk limit; returns the best total expected value.
BRUTE_FORCE_JS = """
([cands, unitName, capacity, riskLimit]) => {
  const unit = PLAN_UNITS[unitName];
  const value = (t) => t.score * winChance(t);
  const fits = (set) => overRisk(sizeDistribution(set, unit.size), capacity / unit.step) <= riskLimit;
  let best = 0;
  for (let mask = 0; mask < 1 << cands.length; mask++) {
    const set = cands.filter((_, i) => mask & (1 << i));
    const total = set.reduce((s, t) => s + value(t), 0);
    if (total > best && fits(set)) best = total;
  }
  const { chosen } = planPortfolio(cands, unitName, capacity, riskLimit);
  return { best, planned: chosen.reduce((s, t) => s + value(t), 0), plannedFits: fits(chosen) };
}
"""

# Deterministic candidates: scores 30-90, win chances 0.15-0.65, road lengths 300-1 300 km.
CANDIDATES = [
    {"score": 30 + (i * 37) % 61, "win_chance": 0.15 + ((i * 7) % 11) / 20, "road_km": 300 + (i * 433) % 1001,
     "days_left": i}
    for i in range(11)
]


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(_QuietHandler, directory=str(SITE_DIR))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/"
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()

    def open(self, width=1280, height=900):
        page = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(self.url)
        page.wait_for_selector("#tender-list li")
        return page, errors

    def test_loads_without_errors(self):
        page, errors = self.open()
        self.assertEqual(errors, [])
        self.assertEqual(page.locator("[role=alert]").count(), 0)
        self.assertIn("Päivitetty", page.locator(".hero-period").inner_text())

    def test_recommendation_filter_shows_only_matching_cards(self):
        page, _ = self.open()
        recs = page.eval_on_selector_all("#tender-rec option", "os => os.map(o => o.value).filter(Boolean)")
        self.assertTrue(recs)
        for rec in recs:
            page.select_option("#tender-rec", rec)
            badges = page.eval_on_selector_all("#tender-list .badge", "bs => bs.map(b => b.dataset.rec)")
            self.assertTrue(set(badges) <= {rec}, rec)

    def test_note_explains_missing_bid_recommendations(self):
        page, _ = self.open()
        note = "(t) => noBidNote(t, 65)"
        weak = {"recommendation": "Harkitse", "score": 62, "expected_bids": 3.9, "competition": 2, "fit": 5, "risk": 3}
        text = page.evaluate(note, [weak])
        self.assertIn("vaatii 65 pistettä. Paras saa 62.", text)
        self.assertIn("odotetaan 3,9 tarjousta", text)
        self.assertNotIn("kova kilpailu", page.evaluate(note, [{**weak, "competition": 4}]))
        self.assertEqual(page.evaluate(note, [weak, {**weak, "recommendation": "Tarjoa"}]), "")

    def test_show_all_lists_every_card(self):
        page, _ = self.open()
        more = page.locator(".show-more")
        if more.is_hidden():
            self.skipTest("too few open tenders to collapse")
        total = int(more.inner_text().split()[-1])
        more.click()
        self.assertEqual(page.locator("#tender-list > li").count(), total)
        self.assertEqual(more.get_attribute("aria-expanded"), "true")

    def test_planner_stays_within_risk_limit(self):
        page, _ = self.open()
        if page.locator("#planner").is_hidden():
            self.skipTest("no year with enough candidates")
        for unit in ("count", "km"):
            page.select_option("#plan-unit", unit)
            tiles = page.locator("#plan-stats dd").all_inner_texts()
            self.assertEqual(len(tiles), 4, unit)
            over = int(tiles[3].replace("\xa0", "").rstrip("%"))
            limit = round(float(page.eval_on_selector("#plan-risk", "s => s.value")) * 100)
            self.assertLessEqual(over, limit, unit)
            self.assertEqual(page.locator("#plan-list li").count(), int(tiles[0]), unit)

    def test_forecast_results_and_summary(self):
        page, _ = self.open()
        base = {"current_method": True, "expected_bids": 3.9, "category_avg_bids": 5.0, "range_low": 3, "range_high": 6,
                "deadline": "2020-02-16", "lock_deadline": "2020-02-16"}
        hit = {**base, "status": "resolved", "actual_bids": 4}
        miss = {**base, "status": "resolved", "actual_bids": 9}
        old = {**base, "current_method": False, "range_low": None, "range_high": None, "status": "resolved", "actual_bids": 2}
        waiting = {**base, "status": "pending"}
        cancelled = {**base, "status": "cancelled"}
        for row, text in [(hit, "4 tarjousta, osui väliin"), (miss, "9 tarjousta, meni ohi"), (old, "2 tarjousta"),
                          (waiting, "Odottaa tulosta"), ({**waiting, "deadline": "2099-02-16"}, "Auki"),
                          (cancelled, "Päättyi ilman voittajaa")]:
            self.assertEqual(page.evaluate("(f) => forecastResult(f)", row), text)

        def summary(rows):
            return page.evaluate("(rows) => forecastSummary(rows)", rows).replace("\xa0", " ")

        self.assertIn("ei ole vielä julkaistu", summary([waiting, cancelled]))
        text = summary([hit, miss, old, waiting, cancelled])
        self.assertIn("5 ennustetta: 0 kilpailutusta on vielä auki ja 1 odottaa tulosta", text)
        self.assertIn("2 ennustetta: 1 kilpailutus on vielä auki ja 1 odottaa", summary([waiting, {**waiting, "deadline": "2099-02-16"}]))
        self.assertIn("Väliin osui 1/2.", text)
        self.assertIn("Vanhalla laskutavalla tehdyistä ennusteista 1 on saanut tuloksen.", text)
        self.assertNotIn("keskimäärin", text)
        text = summary([hit] * 9 + [miss] + [old] * 10)
        self.assertIn("Väliin osui 90 % (9/10).", text)
        self.assertIn("keskimäärin 0,6 tarjousta, pelkkä luokan keskiarvo 1,3", text)
        self.assertIn("Vanhalla laskutavalla tehdyt ennusteet (10) erehtyivät keskimäärin 1,9", text)

        # Open again after the lock, an earlier method, and open with the deadline ahead
        future = {**waiting, "deadline": "2099-02-16"}
        locked = [page.evaluate("(f) => isLocked(f)", f) for f in
                  (future, {**future, "lock_deadline": "2099-02-16", "current_method": False}, {**future, "lock_deadline": "2099-02-16"})]
        self.assertEqual(locked, [True, True, False])

    def test_retender_region_filter(self):
        page, _ = self.open()
        if page.locator("#retenders").is_hidden():
            self.skipTest("no maintenance areas in the data")
        rows = page.locator("#retender-table tbody tr")
        total = rows.count()
        self.assertGreater(total, 0)
        regions = page.eval_on_selector_all("#retender-region option", "os => os.map(o => o.value).filter(Boolean)")
        self.assertTrue(regions)
        page.select_option("#retender-region", regions[0])
        self.assertTrue(0 < rows.count() <= total)
        page.select_option("#retender-region", "")
        self.assertEqual(rows.count(), total)

    def test_retender_status_texts(self):
        page, _ = self.open()
        cases = [
            ({"notice_kind": "competition", "deadline": "2099-02-16"}, "Auki 16.2.2099 asti"),
            ({"notice_kind": "competition", "deadline": "2020-02-16"}, "Odottaa päätöstä"),
            ({"notice_kind": "competition", "deadline": None}, "Odottaa päätöstä"),
            ({"notice_kind": "award", "winners": "A Oy", "bids": 3}, "Ratkaistu: A Oy (3 tarjousta)"),
            ({"notice_kind": "cancelled", "notice_date": "2026-10-23"}, "Keskeytetty 23.10.2026"),
            ({"notice_kind": "no_winner"}, "Päättynyt, voittajaa ei ilmoitettu"),
            ({"notice_kind": None, "expected_notice": "2099-10-01"}, "Ilmoitus noin 10/2099"),
            ({"notice_kind": None, "expected_notice": "2020-10-01"}, "Ei ilmoitusta, arvio oli 10/2020"),
        ]
        for row, text in cases:
            self.assertEqual(page.evaluate("(r) => retenderStatus(r)", row), text)

    def test_retender_period_is_visible_on_phone(self):
        page, _ = self.open(width=375, height=800)
        if page.locator("#retenders").is_hidden():
            self.skipTest("no maintenance areas in the data")
        self.assertRegex(page.locator("#retender-table tbody tr").first.inner_text(), r"\d{4}–\d{4}")

    def test_forecast_results_are_visible_on_a_phone(self):
        page, _ = self.open(width=375)
        if not page.locator("#forecast-card").is_visible():
            self.skipTest("no forecasts in the data")
        page.locator("#forecast-card summary").click()
        self.assertEqual(page.locator("#forecast-table th").all_inner_texts()[2].lower(), "tulos")
        self.assertTrue(page.evaluate("(t => t.scrollWidth <= t.clientWidth)(document.querySelector('#forecast-table'))"))

    def test_table_views_open(self):
        page, _ = self.open()
        for details in page.locator("details.table-view").all():
            if not details.is_visible():
                continue  # its section has no data yet
            details.locator("summary").click()
            self.assertGreater(details.locator("table tr").count(), 1)

    def test_no_horizontal_scroll_on_phone(self):
        page, _ = self.open(width=375, height=800)
        overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        self.assertLessEqual(overflow, 0)

    def test_no_accessibility_violations(self):
        page, _ = self.open()
        # Cards fade in; half-transparent text mid-animation would read as low contrast
        page.evaluate("Promise.all(document.getAnimations().map((a) => a.finished))")
        page.add_script_tag(url=AXE_URL)
        violations = page.evaluate(
            "async () => (await axe.run(document, {runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice']}))"
            ".violations.map(v => `${v.id}: ${v.nodes.length}`)")
        self.assertEqual(violations, [])

    def test_size_distribution_matches_enumeration(self):
        page, _ = self.open()
        diff = page.evaluate("""() => {
          const bids = [{p: 0.3, size: 2}, {p: 0.55, size: 1}, {p: 0.1, size: 3}, {p: 0.8, size: 2}].map((b) => ({ ...b, win_chance: b.p }));
          const dist = sizeDistribution(bids, (b) => b.size);
          const brute = new Array(dist.length).fill(0);
          for (let mask = 0; mask < 1 << bids.length; mask++) {
            let prob = 1, size = 0;
            bids.forEach((b, i) => { if (mask & (1 << i)) { prob *= b.p; size += b.size; } else prob *= 1 - b.p; });
            brute[size] += prob;
          }
          return Math.max(...dist.map((v, i) => Math.abs(v - brute[i])), Math.abs(dist.reduce((a, b) => a + b) - 1));
        }""")
        self.assertLess(diff, 1e-12)

    def test_portfolio_describes_the_chosen_bids(self):
        page, _ = self.open()
        even = [{"score": 60, "win_chance": 0.5, "road_km": km, "days_left": 1} for km in (600, 600, None)]
        plan = page.evaluate("(t) => planPortfolio(t, 'count', 3, 0.1)", even)
        self.assertEqual((len(plan["chosen"]), plan["expectedWon"], plan["atLeastOne"], plan["overCapacity"]), (3, 1.5, 0.875, 0))
        self.assertEqual([b["share"] for b in plan["bins"]], [0.125, 0.375, 0.375, 0.125])
        # The tender without a road length is left out; winning both (1 200 km) would exceed 1 000 km
        plan = page.evaluate("(t) => planPortfolio(t, 'km', 1000, 0.3)", even)
        self.assertEqual((len(plan["candidates"]), len(plan["chosen"]), plan["expectedWon"], plan["overCapacity"]), (2, 2, 600, 0.25))
        self.assertEqual([(b["from"], b["share"], b["over"]) for b in plan["bins"]], [(0, 0.25, False), (500, 0.5, False), (1000, 0.25, True)])
        self.assertEqual(len(page.evaluate("(t) => planPortfolio(t, 'km', 1000, 0.1)", even)["chosen"]), 1)

    def test_portfolio_is_optimal_for_contract_counts(self):
        page, _ = self.open()
        for cap in (1, 2, 3):
            for risk in (0.05, 0.1, 0.2):
                r = page.evaluate(BRUTE_FORCE_JS, [CANDIDATES, "count", cap, risk])
                self.assertTrue(r["plannedFits"])
                self.assertAlmostEqual(r["planned"], r["best"], places=9, msg=f"cap {cap}, risk {risk}")

    def test_portfolio_is_near_optimal_for_road_km(self):
        page, _ = self.open()
        for cap_km in (1000, 2000, 3000):
            r = page.evaluate(BRUTE_FORCE_JS, [CANDIDATES, "km", cap_km, 0.1])
            self.assertTrue(r["plannedFits"])
            # Knapsack-type: the heuristic is checked to stay within 2 % of the optimum
            self.assertGreaterEqual(r["planned"], 0.98 * r["best"], f"{cap_km} km")


if __name__ == "__main__":
    unittest.main()
