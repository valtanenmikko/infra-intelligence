# Databricks notebook source
# MAGIC %md
# MAGIC # 08 · Gold: bid-count forecasts and how they turned out
# MAGIC Keeps a public record of the forecasts shown on the site, so they can be checked against the results.
# MAGIC
# MAGIC | Table | Contents |
# MAGIC |---|---|
# MAGIC | `bid_forecasts` | One locked forecast per tender. Updated while the tender is open, never after its deadline |
# MAGIC | `bid_forecast_outcomes` | Each forecast with its result, rebuilt on every run |
# MAGIC | `bid_forecast_test` | Accuracy on past awards, forecast from earlier awards only |
# MAGIC
# MAGIC `bid_forecasts` is the only Gold table that cannot be rebuilt from Silver: do not drop it.

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

# COMMAND ----------

from infra_intelligence.forecast import METHOD, backtest, bid_range, mean_error, range_coverage
from infra_intelligence.llm.bid_assessment import expected_bids

TABLE = "workspace.gold.bid_forecasts"
SCHEMA = """tender_key STRING, publication_number STRING, method STRING, expected_bids DOUBLE, category_avg_bids DOUBLE,
            range_low INT, range_high INT, forecast_date DATE, tender_deadline DATE"""

spark.sql(f"""
    CREATE TABLE IF NOT EXISTS {TABLE} ({SCHEMA})
    COMMENT 'Locked bid-count forecasts, one per tender; not updated after the deadline. Cannot be rebuilt.'
""")
# One procedure is one tender even when its notice is republished
KEY = "coalesce(n.procedure_id, n.publication_number)"

# COMMAND ----------

# MAGIC %md ## Forecasts published before this table existed
# MAGIC Copied once, exactly as published. Method v1 counted results without a winner as awards, and it had no range.

# COMMAND ----------

if spark.table(TABLE).isEmpty():
    spark.sql(f"""
        INSERT INTO {TABLE}
        SELECT {KEY}, publication_number, 'v1', a.expected_bids, NULL, NULL, NULL, date(a._assessed_at), n.tender_deadline
        FROM workspace.gold.bid_assessments a JOIN workspace.silver.notices n USING (publication_number)
        WHERE a.expected_bids IS NOT NULL AND n.tender_deadline < current_date()
          AND date(a._assessed_at) <= n.tender_deadline
        QUALIFY row_number() OVER (PARTITION BY {KEY} ORDER BY n.publication_date DESC, a._assessed_at DESC) = 1
    """)
    print(f"Copied {spark.table(TABLE).count()} earlier forecasts")

# COMMAND ----------

# MAGIC %md ## Forecasts for open tenders

# COMMAND ----------

awards = [
    r.asDict()
    for r in spark.sql("""
        SELECT publication_date, infra_category, buyer_id, bids_received AS bids
        FROM workspace.gold.award_facts WHERE bids_received IS NOT NULL
    """).collect()
]
history = backtest(awards)

rows = []
for r in spark.sql(f"""
    SELECT {KEY} AS tender_key, o.* FROM workspace.gold.open_tenders o JOIN workspace.silver.notices n USING (publication_number)
""").collect():
    t = r.asDict(recursive=True)
    bids = expected_bids(t)
    if bids is None:
        continue
    low, high = bid_range(bids, t["infra_category"], history) or (None, None)
    average = t["category_avg_bids"]
    rows.append((t["tender_key"], t["publication_number"], METHOD, bids, float(average) if average is not None else None,
                 low, high, None, t["tender_deadline"]))
print(f"Open tenders with a forecast: {len(rows)}")

if rows:
    spark.createDataFrame(rows, SCHEMA).createOrReplaceTempView("forecast_batch")
    # A forecast made with an earlier method stays as it is, even while its tender is open
    spark.sql(f"""
        MERGE INTO {TABLE} t
        USING (SELECT * EXCEPT (forecast_date), current_date() AS forecast_date FROM forecast_batch) s
        ON t.tender_key = s.tender_key
        WHEN MATCHED AND t.method = s.method AND s.tender_deadline >= current_date() THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
    """)

# COMMAND ----------

# MAGIC %md ## Outcomes

# COMMAND ----------

spark.sql(f"""
    CREATE OR REPLACE TABLE workspace.gold.bid_forecast_outcomes
    COMMENT 'Locked forecasts with the result of each tender'
    AS WITH results AS (
      SELECT procedure_id, publication_number AS result_number, publication_date AS result_date, is_award,
             nullif(tenders_received_max, 0) AS actual_bids
      FROM workspace.gold.notices_enriched
      WHERE notice_category = 'award' AND procedure_id IS NOT NULL
    )
    SELECT f.*, n.title, n.infra_category, r.result_date, r.result_number,
           CASE WHEN r.is_award THEN r.actual_bids END AS actual_bids,
           CASE WHEN r.is_award AND r.actual_bids IS NOT NULL THEN 'resolved'
                WHEN r.is_award THEN 'no_bid_count'
                WHEN r.result_number IS NOT NULL THEN 'cancelled'
                ELSE 'pending' END AS status
    FROM {TABLE} f
    JOIN workspace.silver.notices n USING (publication_number)
    LEFT JOIN results r ON r.procedure_id = n.procedure_id AND r.result_date >= n.publication_date
    -- A tender can get a cancellation for one lot and an award for another; the award counts
    QUALIFY row_number() OVER (PARTITION BY f.tender_key ORDER BY r.is_award DESC NULLS LAST, r.result_date DESC) = 1
""")

# COMMAND ----------

# MAGIC %md ## Test on past awards

# COMMAND ----------

if history:
    metrics = [("mean_error", mean_error(history), len(history)),
               ("mean_error_category", mean_error(history, "category_average"), len(history))]
    if coverage := range_coverage(history):
        metrics.append(("range_coverage", *coverage))
    (
        spark.createDataFrame(metrics, "metric STRING, value DOUBLE, n INT")
        .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable("workspace.gold.bid_forecast_test")
    )
    display(spark.table("workspace.gold.bid_forecast_test"))

# COMMAND ----------

# MAGIC %md ## Quality checks

# COMMAND ----------

display(spark.sql(f"""
    SELECT assert_true(count(*) = count(DISTINCT tender_key), 'two forecasts for one tender') AS unique_tenders,
           assert_true(count_if(forecast_date > tender_deadline) = 0, 'forecast made after the deadline') AS made_in_time,
           assert_true(count_if(range_low > expected_bids + 0.5 OR range_high < expected_bids - 0.5) = 0,
                       'forecast outside its own range') AS range_holds_forecast,
           assert_true(count(*) = (SELECT count(*) FROM workspace.gold.bid_forecast_outcomes),
                       'forecast missing from outcomes') AS all_followed
    FROM {TABLE}
"""))
display(spark.sql("SELECT method, status, count(*) AS n FROM workspace.gold.bid_forecast_outcomes GROUP BY ALL ORDER BY ALL"))
