/*
 * Bid portfolio: which tenders to bid on when capacity does not cover them all. Calculation only, no page access.
 * Use planPortfolio(); PLAN_UNITS lists the capacities it can be asked for. Loaded before app.js.
 */

// Capacity as a number of contracts, or as road length (the main driver of equipment and staff in maintenance).
// The calculation runs in whole steps of `step`; bins of the result are one contract or 500 km.
const PLAN_UNITS = {
  count: { capacities: [1, 2, 3, 4, 5], initial: 2, step: 1, binSteps: 1, size: () => 1, known: () => true },
  km: {
    capacities: [1000, 1500, 2000, 2500, 3000, 4000], initial: 2000, step: 10, binSteps: 50,
    size: (t) => Math.round(t.road_km / 10), known: (t) => t.road_km > 0,
  },
};

/** Win chance in an even contest, from history (winners per bidder); 1 / expected bids only as a fallback. */
const winChance = (t) => t.win_chance ?? 1 / Math.max(t.expected_bids || 3, 1);

/**
 * The bids to make within a capacity (contracts or km of road) and an accepted risk of winning more than that, with
 * what to expect from them:
 *   candidates  tenders whose size is known in this unit
 *   chosen      tenders to bid on
 *   expectedWon mean size won, atLeastOne: chance of any win, overCapacity: chance of winning more than the capacity
 *   bins        chances by size won: { from, share, over: past the capacity, open: last bin that also holds the rest }
 */
function planPortfolio(tenders, unitName, capacity, riskLimit) {
  const unit = PLAN_UNITS[unitName];
  const capSteps = capacity / unit.step;
  const candidates = tenders.filter(unit.known);
  const chosen = chooseBids(candidates, unit.size, capSteps, riskLimit);
  const dist = sizeDistribution(chosen, unit.size);
  return {
    candidates,
    chosen,
    expectedWon: chosen.reduce((sum, t) => sum + winChance(t) * unit.size(t), 0) * unit.step,
    atLeastOne: 1 - chosen.reduce((prod, t) => prod * (1 - winChance(t)), 1),
    overCapacity: overRisk(dist, capSteps),
    bins: sizeBins(dist, unit, capSteps),
  };
}

/* ---------- Implementation ---------- */

const sum = (values) => values.reduce((a, b) => a + b, 0);

/**
 * Distribution of the total size won, in steps: dist[s] = P(won size = s). Each bid is an independent win
 * with its own probability (Poisson binomial when every size is 1).
 */
function sizeDistribution(bids, size) {
  let dist = [1];
  bids.forEach((t) => {
    const p = winChance(t), steps = size(t);
    const next = new Array(dist.length + steps).fill(0);
    dist.forEach((v, s) => { next[s] += v * (1 - p); next[s + steps] += v * p; });
    dist = next;
  });
  return dist;
}

const overRisk = (dist, capSteps) => sum(dist.slice(capSteps + 1));

/**
 * Choose the tenders with the highest total expected value (score x win chance) while the chance of
 * winning more than the capacity stays within the risk limit. Bidding beyond the capacity is the point: most bids
 * are lost. With sizes (km) this is a knapsack-type problem, so neither greedy order is always best: start from the
 * better of value order and value-per-size order, then try dropping each chosen tender and refilling. On the
 * published data this matched brute-force optima for 1 000-2 000 km and was within 1 % at 3 000 km.
 */
function chooseBids(candidates, size, capSteps, riskLimit) {
  const value = (t) => t.score * winChance(t);
  const total = (set) => sum(set.map(value));
  const fits = (set) => overRisk(sizeDistribution(set, size), capSteps) <= riskLimit;
  const orders = [
    [...candidates].sort((a, b) => value(b) - value(a) || a.days_left - b.days_left),
    [...candidates].sort((a, b) => value(b) / size(b) - value(a) / size(a) || a.days_left - b.days_left),
  ];
  const fill = (start, order, skip) => order.reduce((set, t) =>
    (t === skip || set.includes(t) || !fits([...set, t]) ? set : [...set, t]), start);
  let best = orders.map((order) => fill([], order)).sort((a, b) => total(b) - total(a))[0];
  for (let improved = true; improved;) {
    improved = false;
    for (const out of best) {
      for (const order of orders) {
        const candidate = fill(best.filter((t) => t !== out), order, out);
        if (total(candidate) > total(best) + 1e-9) { best = candidate; improved = true; break; }
      }
      if (improved) break;
    }
  }
  return best;
}

// Bins from three past the capacity on are merged into one open bin. Capacities are whole bins. A bin of
// contracts is over when its count exceeds the capacity; a 500 km bin when it starts at the capacity, since all of it
// but the first step lies past it.
function sizeBins(dist, { step, binSteps }, capSteps) {
  const shares = Array.from({ length: Math.ceil(dist.length / binSteps) },
    (_, i) => sum(dist.slice(i * binSteps, (i + 1) * binSteps)));
  const last = Math.min(shares.length - 1, Math.floor(capSteps / binSteps) + 3);
  return [...shares.slice(0, last), sum(shares.slice(last))].map((share, i) => ({
    from: i * binSteps * step,
    share,
    over: binSteps === 1 ? i > capSteps : i * binSteps >= capSteps,
    open: i === last && last < shares.length - 1,
  }));
}
