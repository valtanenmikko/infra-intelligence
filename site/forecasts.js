/* Bid-count forecasts and how they turned out. Loaded before app.js; uses its helpers (el, table, daysLeft, fmt*). */
const PERCENT_FROM = 10; // below this many results only counts are shown, a percentage would mislead
const CURRENT_METHOD = "v2";

function bidsText(t) {
  if (t.range_low == null) return fmtDec.format(t.expected_bids);
  return t.range_low === t.range_high ? fmtInt.format(t.range_low) : `${t.range_low}–${t.range_high}`;
}

const inRange = (f) => f.actual_bids >= f.range_low && f.actual_bids <= f.range_high;
const meanError = (rows, key) => rows.reduce((sum, f) => sum + Math.abs(f[key] - f.actual_bids), 0) / rows.length;

function forecastResult(f) {
  if (f.status === "resolved") {
    const verdict = f.range_low == null ? "" : inRange(f) ? ", osui väliin" : ", meni ohi";
    return `${plural(f.actual_bids, "tarjous", "tarjousta")}${verdict}`;
  }
  if (f.status === "cancelled") return "Päättyi ilman voittajaa";
  if (f.status === "no_bid_count") return "Ratkaistu, tarjousmäärää ei ilmoitettu";
  return daysLeft(f.deadline) >= 0 ? "Auki" : "Odottaa tulosta";
}

function forecastSummary(forecasts) {
  const count = (status) => forecasts.filter((f) => f.status === status).length;
  const resolved = forecasts.filter((f) => f.status === "resolved");
  const current = resolved.filter((f) => f.method === CURRENT_METHOD && f.range_low != null);
  const older = resolved.filter((f) => f.method !== CURRENT_METHOD);
  const parts = [`Seurannassa on ${plural(forecasts.length, "ennuste", "ennustetta")}, joista ${fmtInt.format(count("pending"))} odottaa tulosta.`];
  if (current.length) {
    const hits = current.filter(inRange).length;
    parts.push(current.length < PERCENT_FROM
      ? `Väliin osui ${hits}/${current.length}.`
      : `Väliin osui ${fmtPct.format(hits / current.length)} (${hits}/${current.length}).`);
    const compared = current.filter((f) => f.category_avg_bids != null);
    if (compared.length) {
      parts.push(`Ennuste erehtyi keskimäärin ${fmtDec.format(meanError(compared, "expected_bids"))} tarjousta, pelkkä luokan keskiarvo ${fmtDec.format(meanError(compared, "category_avg_bids"))}.`);
    }
  }
  if (older.length) parts.push(`Vanhalla laskutavalla tehdyt ennusteet (${older.length}) erehtyivät keskimäärin ${fmtDec.format(meanError(older, "expected_bids"))} tarjousta.`);
  if (!resolved.length) parts.push("Yhtään tarjousmäärää ei ole vielä julkaistu; tulos tulee yleensä noin kolme kuukautta takarajan jälkeen.");
  if (count("cancelled")) parts.push(`${plural(count("cancelled"), "kilpailutus", "kilpailutusta")} päättyi ilman voittajaa, eikä niitä lasketa osumiin.`);
  return parts.join(" ");
}

function renderForecasts(data) {
  const forecasts = data.forecasts || [];
  const card = document.getElementById("forecast-card");
  card.hidden = forecasts.length === 0;
  if (card.hidden) return;
  document.getElementById("forecast-summary").textContent = forecastSummary(forecasts);

  const test = data.forecast_test || {};
  const coverage = test.range_coverage;
  document.getElementById("forecast-test").textContent = coverage
    ? `Testi vanhalla datalla: väliin osui ${fmtPct.format(coverage.value)} hankinnoista (n = ${fmtInt.format(coverage.n)}), kun tavoite on 80 %. Jokainen arvioitiin vain sitä aiempien hankintojen perusteella.`
    : "";

  const rank = (f) => (f.status === "pending" ? 1 : 0);
  const rows = [...forecasts].sort((a, b) => rank(a) - rank(b) || a.deadline.localeCompare(b.deadline));
  table(document.getElementById("forecast-table"), "Tarjousmäärän ennusteet ja tulokset", [
    { title: "Kilpailutus", get: (f) => el("a", { href: f.url, text: f.title }) },
    { title: "Ennuste", get: (f) => (f.method === CURRENT_METHOD ? bidsText(f) : `${bidsText(f)} (vanha laskutapa)`) },
    { title: "Lukittu", cls: "num hide-sm", get: (f) => (f.status === "pending" && daysLeft(f.deadline) >= 0 ? "takarajana" : fmtDate.format(new Date(f.forecast_date))) },
    { title: "Takaraja", cls: "num hide-sm", get: (f) => fmtDate.format(new Date(f.deadline)) },
    { title: "Tulos", get: forecastResult },
  ], rows);
}
