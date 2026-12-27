/* Road maintenance re-tender radar. Loaded before app.js; uses its helpers (el, table, options, daysLeft, fmt*). */
const fmtMonthYear = (d) => `${d.getMonth() + 1}/${d.getFullYear()}`;
const plural = (n, one, many) => `${fmtInt.format(n)} ${n === 1 ? one : many}`;

const isOpen = (r) => r.notice_kind === "competition" && r.deadline != null && daysLeft(r.deadline) >= 0;
// The expected month is an estimate; once it has fully passed without a notice, say so instead of showing it as upcoming
const isOverdue = (r) => {
  const d = new Date(r.expected_notice);
  return Date.now() >= new Date(d.getFullYear(), d.getMonth() + 1, 1).getTime();
};

// State of the next competition; open vs closed is decided here so the static page follows the calendar
function retenderStatus(r) {
  if (r.notice_kind === "award") return `Ratkaistu: ${r.winners}${r.bids ? ` (${plural(r.bids, "tarjous", "tarjousta")})` : ""}`;
  if (r.notice_kind === "cancelled") return `Keskeytetty ${fmtDate.format(new Date(r.notice_date))}`;
  if (r.notice_kind === "no_winner") return "Päättynyt, voittajaa ei ilmoitettu";
  if (r.notice_kind === "competition") return isOpen(r) ? `Auki ${fmtDate.format(new Date(r.deadline))} asti` : "Odottaa päätöstä";
  const month = fmtMonthYear(new Date(r.expected_notice));
  return isOverdue(r) ? `Ei ilmoitusta, arvio oli ${month}` : `Ilmoitus noin ${month}`;
}

function renderRetenders(data) {
  const rows = data.retenders || [];
  const section = document.getElementById("retenders");
  section.hidden = rows.length === 0;
  if (section.hidden) return;
  const lead = rows.find((r) => r.lead_months != null)?.lead_months;
  if (lead) document.getElementById("retender-lead").textContent = `noin ${fmtInt.format(Math.round(lead))} kuukautta`;

  const years = [...new Set(rows.map((r) => r.end_year))].sort();
  const open = rows.filter(isOpen).length;
  const upcoming = rows.filter((r) => r.notice_kind == null).length;
  const tile = (label, value) => el("div", { class: "tile" }, el("dt", { text: label }), el("dd", { text: value }));
  document.getElementById("retender-tiles").replaceChildren(
    ...years.map((y) => tile(`Kausi päättyy 30.9.${y}`, plural(rows.filter((r) => r.end_year === y).length, "urakka", "urakkaa"))),
    tile("Tarjousaika auki nyt", plural(open, "urakka", "urakkaa")),
    tile("Ilmoitus vielä tulossa", plural(upcoming, "urakka", "urakkaa")));

  const select = document.getElementById("retender-region");
  options(select, [...new Set(rows.map((r) => r.region).filter(Boolean))].sort((a, b) => a.localeCompare(b, "fi")));
  const draw = () => table(document.getElementById("retender-table"), "Hoitourakat, joiden kausi päättyy pian", [
    { title: "Urakka", cls: "sticky", get: (r) => [r.area, el("span", { class: "show-sm", text: `${r.start_year}–${r.end_year}` })] },
    { title: "Alue", cls: "hide-sm", get: (r) => r.region || "–" },
    { title: "Nykyinen urakoitsija", get: (r) => r.contractor || "–" },
    { title: "Kausi", cls: "num hide-sm", get: (r) => `${r.start_year}–${r.end_year}` },
    { title: "Uusi kausi", cls: "num hide-sm", get: (r) => (r.next_end_year ? `${r.end_year}–${r.next_end_year}` : "–") },
    { title: "Kilpailutus", get: retenderStatus },
  ], rows.filter((r) => !select.value || r.region === select.value));
  select.addEventListener("change", draw);
  draw();
}
