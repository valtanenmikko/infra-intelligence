-- Databricks notebook source
-- MAGIC %md
-- MAGIC # 03 · Gold: business-ready market tables
-- MAGIC Each table answers one business question for an infrastructure contractor's bid and strategy team.
-- MAGIC
-- MAGIC | Table | Question |
-- MAGIC |---|---|
-- MAGIC | `award_facts`, `award_winners` | Shared base: one row per contract award / per award × winner |
-- MAGIC | `market_share` | Who wins, how often and for how much, by year and category? |
-- MAGIC | `competition` | How many bids do tenders attract? Where is competition thin? |
-- MAGIC | `competition_by_region` | Same by region |
-- MAGIC | `buyer_profiles` | What does each buyer procure, and does one contractor dominate? |
-- MAGIC | `open_tenders` | Which tenders are open now, and what does history say about them? |
-- MAGIC | `price_spread` | How far apart are the lowest and highest bids? |
-- MAGIC | `monthly_activity` | Market activity over time |
-- MAGIC | `maintenance_retenders` | Which road maintenance contracts come up for tender next, and who holds them now? |
-- MAGIC
-- MAGIC **Rules**
-- MAGIC - Contract values are attributed to a company only for single-winner awards; framework values cannot be split.
-- MAGIC - Winners that are not registered companies (likely private persons) are grouped as *Muut toimijat*.
-- MAGIC - An award names at least one winner (`is_award`). About one result notice in seven ends without a winner
-- MAGIC   (cancelled, no bids); counting those as awards would make competition look thinner than it is.
-- MAGIC - Bid counts: `bids_received` = most contested lot. Single-bid / low-competition flags use it, so a
-- MAGIC   multi-lot tender only counts as low competition when no lot got more bids (lot-level counts are not
-- MAGIC   reliably linked to lots in the source).

-- COMMAND ----------

CREATE SCHEMA IF NOT EXISTS workspace.gold;

-- COMMAND ----------

-- Notices with the latest LLM extraction. effective_regions = TED NUTS regions, or the LLM-inferred region when
-- TED only says "Finland" (typical for state road maintenance contracts, where the place is only in the title).
CREATE OR REPLACE TABLE workspace.gold.notices_enriched
COMMENT 'Silver notices + latest LLM extraction; effective_regions falls back to the LLM region'
AS WITH llm AS (
  SELECT * FROM workspace.silver.llm_extractions
  QUALIFY row_number() OVER (PARTITION BY publication_number ORDER BY _extracted_at DESC) = 1
)
SELECT
  n.*,
  n.notice_category = 'award' AND size(n.winner_ids) > 0 AS is_award,
  CASE WHEN size(n.regions) > 0 THEN n.regions
       WHEN l.region IS NOT NULL THEN array(l.region)
       ELSE n.regions END                              AS effective_regions,
  size(n.regions) = 0 AND l.region IS NOT NULL        AS region_from_llm,
  l.municipalities,
  l.contract_start_year,
  l.contract_end_year,
  l.option_years,
  l.work_types,
  l.scope_summary,
  l.key_requirements,
  l.risks,
  l.has_price_index_clause,
  l.prompt_version                                    AS llm_prompt_version
FROM workspace.silver.notices n
LEFT JOIN llm l USING (publication_number);

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.award_facts
COMMENT 'One row per infrastructure contract award (result notice with at least one winner)'
AS SELECT
  n.publication_number,
  n.publication_date,
  year(n.publication_date)        AS year,
  n.infra_category,
  n.title,
  n.buyer_id,
  b.buyer_name,
  n.effective_regions             AS regions,
  n.is_framework,
  size(n.winner_ids)              AS winner_count,
  n.total_value_eur               AS contract_value_eur,
  nullif(n.tenders_received_max, 0) AS bids_received,  -- a winner with zero bids is a reporting error
  -- Contracts a bidder wins per bid in an even contest: winners / bids (1 / bids for a single winner).
  -- Averaging this per award is not the same as 1 / average bids, which underestimates it.
  least(greatest(size(n.winner_ids), 1), n.tenders_received_max) / nullif(n.tenders_received_max, 0) AS win_chance,
  n.price_share,
  nullif(n.tenders_received_max, 0) <= 1 AS is_single_bid,
  nullif(n.tenders_received_max, 0) <= 2 AS is_low_competition,
  n.lowest_tender_eur,
  n.highest_tender_eur
FROM workspace.gold.notices_enriched n
LEFT JOIN workspace.silver.buyers b USING (buyer_id)
WHERE n.is_award;

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.award_winners
COMMENT 'Award x winner; names of likely private persons replaced with Muut toimijat'
AS SELECT
  w.publication_number,
  CASE WHEN w.is_registered_company THEN w.winner_name ELSE 'Muut toimijat' END AS company,
  w.is_registered_company,
  w.is_single_winner,
  CASE WHEN w.is_registered_company THEN c.industry END AS company_industry
FROM workspace.silver.notice_winners w
LEFT JOIN workspace.silver.companies c ON c.business_id = w.winner_id;

-- COMMAND ----------

-- share_of_awards = awards won / all awards in the slice (the figure a reader expects; can sum above 1 because a
-- framework has several winners). share_of_wins = share of winner rows (sums to exactly 1; used for the check).
CREATE OR REPLACE TABLE workspace.gold.market_share
COMMENT 'Wins and single-winner contract value per company; year_label/category_label = Kaikki for totals'
AS WITH awards_in_slice AS (
  SELECT
    coalesce(CAST(year AS STRING), 'Kaikki') AS year_label,
    coalesce(infra_category, 'Kaikki')       AS category_label,
    count(*)                                 AS slice_awards
  FROM workspace.gold.award_facts
  GROUP BY GROUPING SETS ((year, infra_category), (year), (infra_category), ())
),
wins AS (
  SELECT a.year, a.infra_category, w.company, a.publication_number,
         CASE WHEN w.is_single_winner THEN a.contract_value_eur END AS won_value_eur
  FROM workspace.gold.award_facts a
  JOIN workspace.gold.award_winners w USING (publication_number)
),
agg AS (
  SELECT
    coalesce(CAST(year AS STRING), 'Kaikki') AS year_label,
    coalesce(infra_category, 'Kaikki')       AS category_label,
    company,
    count(DISTINCT publication_number)       AS wins,
    sum(won_value_eur)                       AS won_value_eur
  FROM wins
  GROUP BY GROUPING SETS ((year, infra_category, company), (year, company), (infra_category, company), (company))
)
SELECT
  agg.*,
  s.slice_awards,
  agg.wins / s.slice_awards                   AS share_of_awards,
  agg.wins / sum(agg.wins) OVER w             AS share_of_wins,
  agg.won_value_eur / sum(agg.won_value_eur) OVER w AS share_of_value,
  rank() OVER (PARTITION BY agg.year_label, agg.category_label ORDER BY agg.wins DESC, agg.won_value_eur DESC NULLS LAST) AS rank
FROM agg
JOIN awards_in_slice s USING (year_label, category_label)
WINDOW w AS (PARTITION BY agg.year_label, agg.category_label);

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.competition
COMMENT 'Bid counts per category and year; Kaikki = total'
AS SELECT
  coalesce(infra_category, 'Kaikki')                    AS category_label,
  coalesce(CAST(year AS STRING), 'Kaikki')              AS year_label,
  count(*)                                              AS awards,
  count(bids_received)                                  AS awards_with_bid_data,
  round(avg(bids_received), 1)                          AS avg_bids,
  median(bids_received)                                 AS median_bids,
  avg(CAST(is_single_bid AS INT))                       AS share_single_bid,
  avg(CAST(is_low_competition AS INT))                  AS share_low_competition
FROM workspace.gold.award_facts
GROUP BY GROUPING SETS ((infra_category, year), (infra_category), (year), ());

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.competition_by_region
COMMENT 'Awards, bids and contract value per region (an award can cover several regions)'
AS SELECT
  coalesce(region, 'Ei aluetietoa')                     AS region,
  count(*)                                              AS awards,
  round(avg(bids_received), 1)                          AS avg_bids,
  avg(CAST(is_low_competition AS INT))                  AS share_low_competition,
  sum(CASE WHEN winner_count = 1 THEN contract_value_eur END) AS single_winner_value_eur
FROM workspace.gold.award_facts
LATERAL VIEW OUTER explode(regions) r AS region
GROUP BY 1;

-- COMMAND ----------

-- Does the weight of price in the award criteria change how many bids a tender attracts?
CREATE OR REPLACE TABLE workspace.gold.competition_by_criteria
COMMENT 'Bids and low-competition share by the price share of the award criteria'
AS SELECT
  CASE WHEN price_share >= 1   THEN 'Pelkkä hinta'
       WHEN price_share >= 0.7 THEN 'Hinta 70–99 %'
       WHEN price_share >= 0.5 THEN 'Hinta 50–69 %'
       ELSE 'Hinta alle 50 %' END                         AS criteria_band,
  CASE WHEN price_share >= 1 THEN 1 WHEN price_share >= 0.7 THEN 2 WHEN price_share >= 0.5 THEN 3 ELSE 4 END AS band_order,
  count(*)                                              AS awards,
  round(avg(bids_received), 1)                          AS avg_bids,
  avg(CAST(is_low_competition AS INT))                  AS share_low_competition
FROM workspace.gold.award_facts
WHERE price_share IS NOT NULL AND bids_received IS NOT NULL
GROUP BY 1, 2;

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.buyer_profiles
COMMENT 'Per buyer: procurement volume, main category, competition and the most frequent winners'
AS WITH notices AS (
  SELECT b.buyer_name, n.*
  FROM workspace.gold.notices_enriched n JOIN workspace.silver.buyers b USING (buyer_id)
),
stats AS (
  SELECT
    buyer_name,
    count(*)                                            AS notices,
    count_if(notice_category = 'competition')           AS competitions,
    count_if(is_award)                                  AS awards,
    sum(CASE WHEN is_award THEN total_value_eur END) AS awarded_value_eur,
    mode(infra_category)                                AS main_category,
    round(avg(CASE WHEN is_award THEN nullif(tenders_received_max, 0) END), 1) AS avg_bids
  FROM notices GROUP BY buyer_name
),
winner_counts AS (
  SELECT a.buyer_name, w.company, count(*) AS wins
  FROM workspace.gold.award_facts a JOIN workspace.gold.award_winners w USING (publication_number)
  WHERE w.is_registered_company
  GROUP BY ALL
),
top_winners AS (
  SELECT
    buyer_name,
    slice(transform(array_sort(collect_list(struct(-wins AS neg, company, wins))), x -> named_struct('company', x.company, 'wins', x.wins)), 1, 3) AS top_winners,
    max(wins) AS top_winner_wins
  FROM winner_counts GROUP BY buyer_name
)
SELECT s.*, t.top_winners, round(t.top_winner_wins / nullif(s.awards, 0), 2) AS top_winner_share
FROM stats s LEFT JOIN top_winners t USING (buyer_name);

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.open_tenders
COMMENT 'Competitions open today with history: same buyer + category, and same category + region'
AS WITH open AS (
  SELECT n.* EXCEPT (regions), n.effective_regions AS regions, b.buyer_name
  FROM workspace.gold.notices_enriched n LEFT JOIN workspace.silver.buyers b USING (buyer_id)
  WHERE n.notice_category = 'competition' AND n.tender_deadline >= current_date()
    -- A result notice for the same procedure means it was awarded or cancelled, even if the deadline is ahead
    AND NOT EXISTS (SELECT 1 FROM workspace.gold.notices_enriched r
                    WHERE r.procedure_id = n.procedure_id AND r.notice_category = 'award'
                      AND r.publication_date >= n.publication_date)
  -- Buyers sometimes republish the same competition as a new notice; keep only the latest one per procedure
  QUALIFY row_number() OVER (PARTITION BY coalesce(n.procedure_id, concat_ws('|', n.buyer_id, n.title, n.tender_deadline))
                             ORDER BY n.publication_date DESC, n.publication_number DESC) = 1
),
-- Past awards comparable to each open tender, tagged by how they match. Regional history matters for
-- state road maintenance: all ELY centres share one buyer ID, so buyer history alone is nationwide.
comparable AS (
  SELECT o.publication_number AS open_id, 'buyer' AS scope, a.publication_number, a.bids_received, a.win_chance
  FROM open o JOIN workspace.gold.award_facts a ON a.buyer_id = o.buyer_id AND a.infra_category = o.infra_category
  UNION ALL
  SELECT o.publication_number, 'region', a.publication_number, a.bids_received, a.win_chance
  FROM open o JOIN workspace.gold.award_facts a ON a.infra_category = o.infra_category AND arrays_overlap(a.regions, o.regions)
),
history AS (
  SELECT open_id, scope, count(*) AS past_awards, count(bids_received) AS past_bid_awards,
         round(avg(bids_received), 1) AS past_avg_bids, avg(win_chance) AS past_win_chance
  FROM comparable GROUP BY ALL
),
past_winners AS (
  SELECT open_id, scope,
         slice(transform(array_sort(collect_list(struct(-wins AS neg, company, wins))), x -> named_struct('company', x.company, 'wins', x.wins)), 1, 3) AS top_winners
  FROM (
    SELECT c.open_id, c.scope, w.company, count(*) AS wins
    FROM comparable c JOIN workspace.gold.award_winners w ON w.publication_number = c.publication_number
    WHERE w.is_registered_company
    GROUP BY ALL
  )
  GROUP BY ALL
),
category_bids AS (
  SELECT category_label AS infra_category, avg_bids AS category_avg_bids
  FROM workspace.gold.competition WHERE year_label = 'Kaikki'
),
category_chance AS (
  SELECT infra_category, avg(win_chance) AS category_win_chance FROM workspace.gold.award_facts GROUP BY 1
)
SELECT
  o.publication_number,
  o.title,
  o.buyer_name,
  o.infra_category,
  o.regions,
  o.region_from_llm,
  o.municipalities,
  o.procedure_type,
  o.lot_count,
  o.tender_deadline,
  datediff(o.tender_deadline, current_date())            AS days_left,
  coalesce(o.total_value_eur, o.estimated_lot_value_eur) AS estimated_value_eur,
  o.contract_start_year,
  o.contract_end_year,
  o.option_years,
  o.work_types,
  o.scope_summary,
  o.key_requirements,
  o.risks,
  o.has_price_index_clause,
  o.price_share,
  o.award_criteria,
  o.description,
  coalesce(hb.past_awards, 0)                            AS buyer_past_awards,
  hb.past_avg_bids                                       AS buyer_past_avg_bids,
  coalesce(hb.past_bid_awards, 0)                        AS buyer_past_bid_awards,
  wb.top_winners                                         AS buyer_past_top_winners,
  coalesce(hr.past_awards, 0)                            AS region_past_awards,
  hr.past_avg_bids                                       AS region_past_avg_bids,
  wr.top_winners                                         AS region_past_top_winners,
  c.category_avg_bids,
  -- Buyer history shrunk toward the category with the same weight as the bid estimate (k = 3)
  round((coalesce(hb.past_win_chance * hb.past_bid_awards, 0) + 3 * cc.category_win_chance)
        / (coalesce(hb.past_bid_awards, 0) + 3), 3)    AS win_chance,
  concat('https://ted.europa.eu/fi/notice/-/detail/', o.publication_number) AS ted_url
FROM open o
LEFT JOIN history hb      ON hb.open_id = o.publication_number AND hb.scope = 'buyer'
LEFT JOIN past_winners wb ON wb.open_id = o.publication_number AND wb.scope = 'buyer'
LEFT JOIN history hr      ON hr.open_id = o.publication_number AND hr.scope = 'region'
LEFT JOIN past_winners wr ON wr.open_id = o.publication_number AND wr.scope = 'region'
LEFT JOIN category_bids c ON c.infra_category = o.infra_category
LEFT JOIN category_chance cc ON cc.infra_category = o.infra_category;

-- COMMAND ----------

-- Backtest of the go/no-go history factors: each past award is predicted from awards published before it only.
-- bids_mae_*: mean absolute error of the expected bid count. "shrunk" is the method used for open tenders
-- (buyer average pulled toward the category average with weight k = 3, bid_assessment.SHRINKAGE_K).
-- incumbent_rewin_rate: how often a winner of the previous comparable award (same buyer, category and region)
-- wins again, vs the win rate of a random bidder (1 / bids).
CREATE OR REPLACE TABLE workspace.gold.bid_factor_backtest
COMMENT 'Out-of-time accuracy of the bid-count forecast and the incumbent re-win rate'
AS WITH a AS (SELECT * FROM workspace.gold.award_facts WHERE bids_received IS NOT NULL),
pred AS (
  SELECT t.bids_received AS actual, t.win_chance AS actual_chance,
    (SELECT avg(h.win_chance) FROM a h WHERE h.publication_date < t.publication_date
       AND h.infra_category = t.infra_category) AS cat_chance,
    (SELECT avg(h.win_chance) FROM a h WHERE h.publication_date < t.publication_date
       AND h.infra_category = t.infra_category AND h.buyer_id = t.buyer_id) AS buy_chance,
    (SELECT avg(h.bids_received) FROM a h WHERE h.publication_date < t.publication_date
       AND h.infra_category = t.infra_category) AS cat,
    (SELECT avg(h.bids_received) FROM a h WHERE h.publication_date < t.publication_date
       AND h.infra_category = t.infra_category AND h.buyer_id = t.buyer_id) AS buy,
    (SELECT count(*) FROM a h WHERE h.publication_date < t.publication_date
       AND h.infra_category = t.infra_category AND h.buyer_id = t.buyer_id) AS buy_n,
    (SELECT avg(h.bids_received) FROM a h WHERE h.publication_date < t.publication_date
       AND h.infra_category = t.infra_category AND arrays_overlap(h.regions, t.regions)) AS reg
  FROM a t
),
awards AS (
  SELECT f.publication_number, f.publication_date, f.buyer_id, f.infra_category, f.regions, f.bids_received,
         collect_set(w.winner_id) AS winners
  FROM workspace.gold.award_facts f JOIN workspace.silver.notice_winners w USING (publication_number)
  WHERE NOT f.is_framework AND w.winner_id IS NOT NULL
  GROUP BY ALL
),
incumbent AS (
  SELECT t.winners, t.bids_received,
    (SELECT max_by(h.winners, h.publication_date) FROM awards h WHERE h.publication_date < t.publication_date
       AND h.buyer_id = t.buyer_id AND h.infra_category = t.infra_category
       AND arrays_overlap(h.regions, t.regions)) AS previous_winners
  FROM awards t
)
SELECT 'bids_mae_shrunk' AS metric, round(avg(abs((coalesce(buy * buy_n, 0) + 3 * cat) / (buy_n + 3) - actual)), 2) AS value,
       count(*) AS n FROM pred WHERE cat IS NOT NULL
UNION ALL
SELECT 'bids_mae_category', round(avg(abs(cat - actual)), 2), count(*) FROM pred WHERE cat IS NOT NULL
UNION ALL
SELECT 'bids_mae_region_buyer_category', round(avg(abs(coalesce(reg, buy, cat) - actual)), 2), count(*)
FROM pred WHERE cat IS NOT NULL
UNION ALL
SELECT 'incumbent_rewin_rate', round(avg(CASE WHEN arrays_overlap(winners, previous_winners) THEN 1.0 ELSE 0 END), 2),
       count(*) FROM incumbent WHERE previous_winners IS NOT NULL
UNION ALL
SELECT 'random_bidder_win_rate', round(avg(1.0 / greatest(bids_received, 1)), 2), count(*)
FROM incumbent WHERE previous_winners IS NOT NULL AND bids_received IS NOT NULL
UNION ALL
-- Win chance used by the bid portfolio planner: direct estimate vs 1 / expected bids
SELECT 'win_chance_actual_mean', round(avg(actual_chance), 3), count(*) FROM pred WHERE cat IS NOT NULL AND actual_chance IS NOT NULL
UNION ALL
SELECT 'win_chance_mae_direct', round(avg(abs((coalesce(buy_chance * buy_n, 0) + 3 * cat_chance) / (buy_n + 3) - actual_chance)), 3), count(*)
FROM pred WHERE cat IS NOT NULL AND actual_chance IS NOT NULL
UNION ALL
SELECT 'win_chance_mae_inverse_bids', round(avg(abs(1 / ((coalesce(buy * buy_n, 0) + 3 * cat) / (buy_n + 3)) - actual_chance)), 3), count(*)
FROM pred WHERE cat IS NOT NULL AND actual_chance IS NOT NULL;

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.price_spread
COMMENT 'Lowest vs highest bid for non-framework awards that report both; implausible ratios excluded'
AS SELECT
  publication_number, title, infra_category, buyer_name, bids_received,
  lowest_tender_eur, highest_tender_eur, contract_value_eur,
  round((highest_tender_eur - lowest_tender_eur) / lowest_tender_eur, 3) AS spread_ratio
FROM workspace.gold.award_facts
WHERE lowest_tender_eur > 0
  AND highest_tender_eur >= lowest_tender_eur
  -- A highest bid over 5x the lowest is almost certainly a unit or lot mix-up in the source data
  AND highest_tender_eur <= 5 * lowest_tender_eur
  AND NOT is_framework;

-- COMMAND ----------

CREATE OR REPLACE TABLE workspace.gold.monthly_activity
COMMENT 'Competitions, awards and awarded value per month and category'
AS SELECT
  date_trunc('month', publication_date)                AS month,
  infra_category,
  count_if(notice_category = 'competition')            AS competitions,
  count_if(is_award)                                   AS awards,
  sum(CASE WHEN is_award THEN total_value_eur END)     AS awarded_value_eur
FROM workspace.gold.notices_enriched
GROUP BY ALL;

-- COMMAND ----------

-- Road maintenance areas whose contract ends within two years, with the next competition found in TED.
-- Contracts run 1.10.–30.9., so the follow-on contract starts on 1.10. of the end year, and TED titles name it
-- "Maanteiden hoitourakka <area> <start>-<end>". Matching on area + start year keeps "Ii" apart from "Iisalmi".
-- lead_months = median months from the first competition notice to contract start, measured on the current
-- contracts tendered within the TED window; it dates the notices not yet published.
CREATE OR REPLACE TABLE workspace.gold.maintenance_retenders
COMMENT 'Road maintenance areas up for re-tender: current contractor and status of the next competition'
AS WITH areas AS (
  SELECT *, lower(regexp_replace(name, ' *[-–] *', '-')) AS name_key
  FROM workspace.bronze.maintenance_areas
),
ted AS (
  SELECT publication_number, publication_date, notice_category, title, tender_deadline,
         tenders_received_max AS bids, lower(regexp_replace(title, ' *[-–] *', '-')) AS title_key
  FROM workspace.gold.notices_enriched
  -- Contract modifications say nothing about the next competition
  WHERE title ILIKE '%hoitourakka%' AND notice_category IN ('competition', 'award')
),
lead AS (
  SELECT median(months_between(make_date(a.start_year, 10, 1), first_notice)) AS lead_months
  FROM (
    SELECT a.name, a.start_year, min(t.publication_date) AS first_notice
    FROM areas a JOIN ted t ON t.title_key LIKE concat('%hoitourakka ', a.name_key, ' ', a.start_year, '%')
    WHERE t.notice_category = 'competition'
    GROUP BY ALL
  ) a
),
latest AS (
  SELECT a.name, t.*
  FROM areas a JOIN ted t ON t.title_key LIKE concat('%hoitourakka ', a.name_key, ' ', a.end_year, '%')
  -- An award notice on the same day as a competition notice is the newer event
  QUALIFY row_number() OVER (PARTITION BY a.name ORDER BY t.publication_date DESC, t.notice_category = 'award' DESC) = 1
),
winners AS (
  SELECT publication_number, array_join(array_sort(collect_set(company)), ', ') AS winners
  FROM workspace.gold.award_winners GROUP BY publication_number
),
-- Väylävirasto gives contractors by name only; publish a name only if PRH knows it as a company (see award_winners)
registered AS (
  SELECT DISTINCT lower(trim(name)) AS company_key
  FROM workspace.silver.companies WHERE NOT is_sole_trader
)
SELECT
  a.name                                   AS area,
  a.region,
  CASE WHEN r.company_key IS NOT NULL THEN trim(a.contractor)
       WHEN a.contractor IS NOT NULL THEN 'Muut toimijat' END AS contractor,
  a.start_year,
  a.end_year,
  -- A result notice without a winner is a cancellation if it says so or got no bids
  CASE WHEN l.notice_category = 'award' AND (l.title ILIKE '%keskeyt%' OR (w.winners IS NULL AND l.bids = 0)) THEN 'cancelled'
       WHEN l.notice_category = 'award' AND w.winners IS NULL THEN 'no_winner'
       ELSE l.notice_category END           AS notice_kind,
  l.publication_date                       AS notice_date,
  l.tender_deadline                        AS deadline,
  l.bids,
  CASE WHEN l.notice_category = 'award' THEN w.winners END AS winners,
  -- End year of the new contract, e.g. "Oulu 2027-2032" -> 2032
  CAST(nullif(regexp_extract(l.title_key, concat(a.end_year, '-(20[0-9]{2})'), 1), '') AS INT) AS next_end_year,
  add_months(make_date(a.end_year, 10, 1), -CAST(round(ld.lead_months) AS INT)) AS expected_notice,
  ld.lead_months,
  concat('https://ted.europa.eu/fi/notice/-/detail/', l.publication_number) AS ted_url
FROM areas a
CROSS JOIN lead ld
LEFT JOIN latest l USING (name)
LEFT JOIN winners w USING (publication_number)
LEFT JOIN registered r ON r.company_key = lower(trim(a.contractor))
WHERE make_date(a.end_year, 9, 30) BETWEEN current_date() AND add_months(current_date(), 24);

-- COMMAND ----------

-- MAGIC %md ## Quality checks

-- COMMAND ----------

SELECT
  assert_true(count_if(NOT is_registered_company AND company <> 'Muut toimijat') = 0,
              'name of a non-registered winner leaked into Gold')                                      AS no_name_leak
FROM workspace.gold.award_winners;

-- COMMAND ----------

SELECT assert_true(max(abs(total - 1)) < 1e-9, 'market shares do not sum to 1') AS shares_sum_to_one
FROM (SELECT sum(share_of_wins) AS total FROM workspace.gold.market_share GROUP BY year_label, category_label);

-- COMMAND ----------

SELECT assert_true(count(*) = count(DISTINCT publication_number), 'duplicate awards') AS unique_awards,
       assert_true(count_if(winner_count = 0 OR bids_received = 0) = 0, 'award without a winner or bids') AS real_awards
FROM workspace.gold.award_facts;

-- COMMAND ----------

SELECT assert_true(count(*) = count(DISTINCT area), 'duplicate maintenance areas') AS unique_areas,
       assert_true(count(*) = 0 OR max(lead_months) IS NOT NULL, 'no lead time measured from TED') AS lead_measured,
       assert_true(count_if(contractor <> 'Muut toimijat' AND lower(contractor) NOT IN (
                     SELECT lower(trim(name)) FROM workspace.silver.companies WHERE NOT is_sole_trader AND name IS NOT NULL)) = 0,
                   'name of a non-registered contractor leaked into Gold') AS no_contractor_leak
FROM workspace.gold.maintenance_retenders;

-- COMMAND ----------

SELECT * FROM workspace.gold.market_share WHERE year_label = 'Kaikki' AND category_label = 'Kaikki' ORDER BY rank LIMIT 15;
