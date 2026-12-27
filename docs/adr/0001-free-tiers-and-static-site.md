# Free tiers only, with a static site as the public face

The project must cost nothing, with no exceptions for small amounts. The pipeline therefore runs on Databricks Free
Edition and the Gemini free tier, and the public site reads one exported JSON file from GitHub Pages instead of
querying the warehouse.

**Considered options:** a live dashboard or API on the warehouse. Rejected because visitors would consume the daily
compute quota and the site would go down with it.

**Consequences:** the site is only as fresh as the last export, and language model calls have to be batched, resumable
and able to fall back to another free model.
