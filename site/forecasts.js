/* Bid-count forecasts and how they turned out. Loaded before app.js; uses its helpers (el, table, daysLeft, fmt*). */
const AVERAGES_FROM = 10; // below this many results only counts are shown, a percentage or an average would mislead

function bidsText(t) {
  if (t.range_low == null) return fmtDec.format(t.expected_bids);
  return t.range_low === t.range_high ? fmtInt.format(t.range_low) : `${t.range_low}–${t.range_high}`;
}

const isStillOpen = (f) => f.status === "pending" && daysLeft(f.deadline) >= 0;
// The deadline can be moved after the forecast was locked, so an open tender may already have a locked forecast
const isLocked = (f) => !isStillOpen(f) || !f.current_method || daysLeft(f.lock_deadline) < 0;
const inRange = (f) => f.actual_bids >= f.range_low && f.actual_bids <= f.range_high;
const meanError = (rows, key) => rows.reduce((sum, f) => sum + Math.abs(f[key] - f.actual_bids), 0) / rows.length;

function forecastResult(f) {
  if (f.status === "resolved") {
    const verdict = f.range_low == null ? "" : inRange(f) ? ", osui väliin" : ", meni ohi";
    return `${plural(f.actual_bids, "tarjous", "tarjousta")}${verdict}`;
  }
  if (f.status === "cancelled") return "Päättyi ilman voittajaa";
  if (f.status === "no_bid_count") return "Ratkaistu, tarjousmäärää ei ilmoitettu";
  return isStillOpen(f) ? "Auki" : "Odottaa tulosta";
}

function forecastSummary(forecasts) {
  const count = (status) => forecasts.filter((f) => f.status === status).length;
  const open = forecasts.filter(isStillOpen).length;
  const resolved = forecasts.filter((f) => f.status === "resolved");
  const current = resolved.filter((f) => f.current_method && f.range_low != null);
  const older = resolved.filter((f) => !f.current_method);
  const parts = [`Seurannassa on ${plural(forecasts.length, "ennuste", "ennustetta")}: ${plural(open, "kilpailutus", "kilpailutusta")} on vielä auki ja ${fmtInt.format(count("pending") - open)} odottaa tulosta.`];
  if (current.length) {
    const hits = current.filter(inRange).length;
    parts.push(current.length < AVERAGES_FROM
      ? `Väliin osui ${hits}/${current.length}.`
      : `Väliin osui ${fmtPct.format(hits / current.length)} (${hits}/${current.length}).`);
    const compared = current.filter((f) => f.category_avg_bids != null);
    if (compared.length >= AVERAGES_FROM) {
      parts.push(`Ennuste erehtyi keskimäärin ${fmtDec.format(meanError(compared, "expected_bids"))} tarjousta, pelkkä luokan keskiarvo ${fmtDec.format(meanError(compared, "category_avg_bids"))}.`);
    }
  }
  if (older.length) {
    parts.push(older.length < AVERAGES_FROM
      ? `Vanhalla laskutavalla tehdyistä ennusteista ${fmtInt.format(older.length)} on saanut tuloksen.`
      : `Vanhalla laskutavalla tehdyt ennusteet (${older.length}) erehtyivät keskimäärin ${fmtDec.format(meanError(older, "expected_bids"))} tarjousta.`);
  }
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
    { title: "Ennuste", get: (f) => (f.current_method ? bidsText(f) : `${bidsText(f)} (vanha laskutapa)`) },
    { title: "Tulos", get: forecastResult },
    { title: "Lukittu", cls: "num hide-sm", get: (f) => (isLocked(f) ? fmtDate.format(new Date(f.forecast_date)) : "takarajana") },
    { title: "Takaraja", cls: "num hide-sm", get: (f) => fmtDate.format(new Date(f.deadline)) },
  ], rows);
}
