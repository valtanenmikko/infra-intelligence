# Databricks notebook source
# MAGIC %md
# MAGIC # 01c · Bronze: state road maintenance contract areas
# MAGIC Snapshot of the road maintenance areas (maanteiden hoitourakat) from Väylävirasto's open WFS API (CC BY 4.0):
# MAGIC area name, current contract period and contractor, and the Elinvoimakeskus area. About 80 areas, one request.
# MAGIC
# MAGIC Gold joins them to TED notices to show which contracts are up for re-tender and whether the next
# MAGIC competition has started. Each run replaces the snapshot.

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath("../src"))

# COMMAND ----------

from dataclasses import asdict

import requests

from infra_intelligence.config import BRONZE_MAINTENANCE_AREAS_TABLE
from infra_intelligence.ingest.vayla_client import VaylaClient

# An empty or partial response must not wipe the snapshot
MIN_AREAS = 50

# COMMAND ----------

spark.sql(f"""
    CREATE TABLE IF NOT EXISTS {BRONZE_MAINTENANCE_AREAS_TABLE} (
        name          STRING NOT NULL,
        start_year    INT,
        end_year      INT,
        contractor    STRING,
        contract_code STRING,
        region        STRING,
        _fetched_at   TIMESTAMP
    )
    COMMENT 'Väylävirasto road maintenance contract areas: current period and contractor (snapshot)'
""")

# COMMAND ----------

areas = VaylaClient(requests.Session()).get_maintenance_areas()
if len(areas) < MIN_AREAS:
    raise RuntimeError(f"Only {len(areas)} maintenance areas returned; keeping the previous snapshot")
if len({a.name for a in areas}) != len(areas):
    raise RuntimeError("Duplicate maintenance area names; Gold joins TED notices on the name")
print(f"Maintenance areas: {len(areas)} | contracts ending by year: "
      f"{dict(sorted((y, sum(a.end_year == y for a in areas)) for y in {a.end_year for a in areas}))}")

# COMMAND ----------

from pyspark.sql import functions as F

(
    spark.createDataFrame(
        [asdict(a) for a in areas],
        "name STRING, start_year INT, end_year INT, contractor STRING, contract_code STRING, region STRING",
    )
    .withColumn("_fetched_at", F.current_timestamp())
    .createOrReplaceTempView("areas_batch")
)
spark.sql(f"INSERT OVERWRITE {BRONZE_MAINTENANCE_AREAS_TABLE} SELECT * FROM areas_batch")
display(spark.table(BRONZE_MAINTENANCE_AREAS_TABLE).orderBy("end_year", "name"))
