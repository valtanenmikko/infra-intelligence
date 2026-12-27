# Databricks notebook source
# MAGIC %md
# MAGIC # 08 · Gold: bid-count forecasts and how they turned out
# MAGIC Keeps a public record of the forecasts shown on the site, so they can be checked against the results.
# MAGIC
# MAGIC | Table | Contents |
# MAGIC |---|---|
# MAGIC | `open_tender_forecasts` | Today's forecast and range for each open tender, rebuilt on every run |
# MAGIC | `bid_forecasts` | One forecast per tender. Updated until the deadline, then locked |
# MAGIC | `bid_forecast_outcomes` | Each forecast with its result, rebuilt on every run |
# MAGIC | `bid_forecast_test` | Accuracy on past awards, forecast from earlier awards only |
# MAGIC
# MAGIC `bid_forecasts` is the only Gold table that cannot be rebuilt from Silver: do not drop it.

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

# COMMAND ----------

from infra_intelligence.forecast import METHOD, backtest, bid_range, expected_bids, may_update, mean_error, outcome, range_coverage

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

today = spark.sql("SELECT current_date() AS d").first().d
kept = {r.tender_key: r.asDict() for r in spark.table(TABLE).collect()}
rows, updates = [], []
for r in spark.sql(f"""
    SELECT {KEY} AS tender_key, n.publication_date AS notice_date, o.*
    FROM workspace.gold.open_tenders o JOIN workspace.silver.notices n USING (publication_number)
""").collect():
    t = r.asDict(recursive=True)
    bids = expected_bids(t)
    if bids is None:
        continue
    low, high = bid_range(bids, t["infra_category"], history) or (None, None)
    average = t["category_avg_bids"]
    row = (t["tender_key"], t["publication_number"], METHOD, bids, float(average) if average is not None else None,
           low, high, today, t["tender_deadline"])
    rows.append(row)
    earlier = kept.get(t["tender_key"])
    if earlier is None or may_update(earlier, t["notice_date"]):
        updates.append(row)
print(f"Open tenders with a forecast: {len(rows)} | new or updated: {len(updates)} | locked: {len(rows) - len(updates)}")

(
    spark.createDataFrame(rows, SCHEMA)
    .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable("workspace.gold.open_tender_forecasts")
)
if updates:
    spark.createDataFrame(updates, SCHEMA).createOrReplaceTempView("forecast_batch")
    spark.sql(f"""
        MERGE INTO {TABLE} t USING forecast_batch s ON t.tender_key = s.tender_key
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
    """)

# COMMAND ----------

# MAGIC %md ## Outcomes
# MAGIC Deadline, title and link come from the tender's latest competition notice; `lock_deadline` is the deadline the
# MAGIC forecast was made for. They differ when a deadline was moved after the forecast was locked.

# COMMAND ----------

results = {}
for r in spark.sql(f"""
    SELECT {KEY} AS tender_key, n.publication_number, n.publication_date, n.is_award, nullif(n.tenders_received_max, 0) AS bids
    FROM workspace.gold.notices_enriched n
    WHERE n.notice_category = 'award' AND {KEY} IN (SELECT tender_key FROM {TABLE})
""").collect():
    results.setdefault(r.tender_key, []).append(r.asDict())

rows = []
for r in spark.sql(f"""
    WITH latest AS (
      SELECT {KEY} AS tender_key, n.publication_number AS latest_number, n.publication_date AS latest_date,
             n.tender_deadline AS latest_deadline, n.title, n.infra_category
      FROM workspace.gold.notices_enriched n WHERE n.notice_category = 'competition'
      QUALIFY row_number() OVER (PARTITION BY {KEY} ORDER BY n.publication_date DESC, n.publication_number DESC) = 1
    )
    SELECT f.*, l.* EXCEPT (tender_key), n.publication_date AS forecast_notice_date
    FROM {TABLE} f JOIN latest l USING (tender_key) JOIN workspace.silver.notices n USING (publication_number)
""").collect():
    status, result = outcome(results.get(r.tender_key, []), r.forecast_notice_date, r.latest_date)
    rows.append((
        r.tender_key, r.latest_number, r.title, r.infra_category, r.method, r.expected_bids, r.category_avg_bids,
        r.range_low, r.range_high, r.forecast_date, r.tender_deadline, r.latest_deadline or r.tender_deadline, status,
        result["bids"] if status == "resolved" else None,
        result["publication_date"] if result else None, result["publication_number"] if result else None,
    ))
(
    spark.createDataFrame(rows, """tender_key STRING, publication_number STRING, title STRING, infra_category STRING,
        method STRING, expected_bids DOUBLE, category_avg_bids DOUBLE, range_low INT, range_high INT, forecast_date DATE,
        lock_deadline DATE, tender_deadline DATE, status STRING, actual_bids INT, result_date DATE, result_number STRING""")
    .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable("workspace.gold.bid_forecast_outcomes")
)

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
