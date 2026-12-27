# infra-intelligence

**Tender and market intelligence for Finnish infrastructure contractors, built on public data with a lakehouse
pipeline and an LLM layer that is measured, not just demoed.**

A bid team has three recurring questions: *which open tenders are worth our effort, who are we up against, and
where is competition thin?* This project answers them from EU procurement data (TED), the Finnish company
register (PRH) and the Finnish Transport Infrastructure Agency's open road data (Väylävirasto), and adds a go/no-go
assessment for every open tender.

> Status: the full pipeline runs on Databricks (Bronze → Silver → LLM → Gold → evaluation and go/no-go).
> The [demo site](https://valtanenmikko.github.io/infra-intelligence/) reads exported Gold data.

## What it shows

| Question | Answer in the data |
|---|---|
| Who wins? | Wins and single-winner contract value per company, by year and category |
| Where is competition thin? | Share of awards with ≤ 2 bids, per category and region |
| Who buys, and who usually wins? | Buyer profiles with the most frequent winners and their share |
| Which open tenders fit us? | Each open tender with history (same buyer, same region) and a go/no-go score |
| How far apart are bids? | Lowest vs highest bid where both are reported |
| Which road maintenance contracts are tendered next? | State maintenance contracts ending within two years, with the current contractor, period and the status of the next tender, or its expected notice month |
| Do the forecasts hold? | The expected number of bids is locked at each deadline and compared with the published result, misses included |
| Which tenders should we bid, given limited equipment and staff? | A bid portfolio that maximises expected value while keeping the chance of winning more contracts than capacity below a set limit |

Findings from 854 notices and 257 awards (1/2024–12/2026):

- **Competition is uneven.** In rail 60 % and in road and street construction 46 % of awards drew at most two bids,
  versus 6 % in road maintenance.
- **State road maintenance is concentrated.** One contractor won 45 % of the ELY centres' awards.
- **Bids spread widely.** Where both are reported, the highest bid is typically ~28 % above the lowest.
- **Price-only tenders are thinner.** 24 % of lowest-price awards drew at most two bids, versus 3 % where price
  weighs 50–69 % (mostly state road maintenance, so category is a confounder).

## Architecture

```mermaid
flowchart LR
  TED[EU TED Search API] --> B1[(bronze.ted_notices)]
  B1 -- winner Y-tunnus --> PRH[PRH YTJ API] --> B2[(bronze.prh_companies)]
  VAYLA[Väylävirasto WFS] --> B3[(bronze.maintenance_areas)] --> G
  B1 --> S[(silver.notices<br/>notice_winners<br/>companies · buyers)]
  B2 --> S
  S -- title + description --> LLM[Gemini<br/>JSON schema] --> E[(silver.llm_extractions)]
  S --> G[(gold.*)]
  E --> G
  G -- open tenders --> BID[Go/no-go] --> G
  E --> EV[Evaluation vs<br/>withheld TED fields]
  G -- SQL Statement API --> SITE[site.json → static site]
```

An **ELT pipeline following the medallion architecture**: raw data lands unchanged in Bronze, Silver cleans and
conforms it, and Gold holds business-ready tables. Because raw data is kept, data quality fixes only require
re-running the transform layers, not re-fetching from the sources.

All compute runs on **Databricks Free Edition** (serverless, Unity Catalog, Delta). Notebooks import a tested Python
package from `src/`, so business logic is unit tested locally and the notebooks stay thin.

| Layer | Tables | Notes |
|---|---|---|
| Bronze (raw) | `ted_notices`, `prh_companies`, `maintenance_areas` | Raw JSON, incremental and idempotent `MERGE`; PRH lookups cached and refreshed every 90 days; maintenance areas replaced on every run |
| Silver (cleaned, conformed) | `notices`, `notice_winners`, `companies`, `buyers`, `llm_extractions` | Typed records, infra scope by main CPV, entity resolution by business ID |
| Gold (business-ready) | `market_share`, `competition`, `competition_by_region`, `competition_by_criteria`, `buyer_profiles`, `open_tenders`, `maintenance_retenders`, `price_spread`, `bid_assessments`, `bid_factor_backtest`, `open_tender_forecasts`, `bid_forecasts`, `bid_forecast_outcomes`, `bid_forecast_test`, `llm_eval_metrics` | SQL with `GROUPING SETS` rollups and in-notebook quality assertions |

## Design decisions

The terms used here are defined in [GLOSSARY.md](GLOSSARY.md); the decisions that shaped the project are recorded in
[docs/adr](docs/adr).

**The LLM is used where text is the only source, and nowhere else.**
Company names are resolved by business ID (Y-tunnus) through the PRH register, not by a model. The LLM reads tender
descriptions to extract what has no structured field: location, contract period, work types, requirements, risks and
price-index terms. Example: state road maintenance contracts are tagged "Finland" in TED; the place appears only in
the title ("Maanteiden hoitourakka Viinijärvi"), and the model maps Viinijärvi → Liperi → Pohjois-Karjala.

**Extraction is evaluated against labels the model never sees.**
TED has structured region (NUTS) and value fields for many notices. They are withheld from the prompt and used as
ground truth, giving accuracy, coverage and a hallucination signal for euro amounts without manual labelling.
Results are stored per prompt version, so prompt changes can be compared.

| Metric (extract-v1, Gemini 3.5 Flash Lite) | Result | n |
|---|---|---|
| Region given for single-region notices (coverage) | 98 % | 557 |
| Given regions that match TED (precision) | 96 % | 546 |
| Correct region over all single-region notices | 94 % | 557 |
| Euro value within ±5 % of TED, where both exist | 68 % | 22 |

Most region errors are neighbouring regions (e.g. Satakunta vs Varsinais-Suomi for contracts on their border).
Euro values are the weak spot: few notices state one in the text, so the field is not used in scoring.

**The go/no-go score is computed, not generated.**
The model rates *fit* to a bidder profile and three risk factors with reasons: *scope clarity*, *contract terms* and *operational demands* (risk = their mean). *Competition* comes from
historical bid counts. A fixed weighted formula (fit 40 %, competition 30 %, risk 30 %) produces the 0–100 score and
the recommendation, so results are reproducible and the model does no arithmetic.

**The history factors are backtested, and the data overruled two intuitions.**
Each past award is predicted using only awards published before it (`gold.bid_forecast_test` and `gold.bid_factor_backtest`,
rebuilt on every run). The forecast is defined once, in `forecast.py`, so the test always measures the formula in use:

| Bid-count estimate | Mean absolute error (bids) | n |
|---|---|---|
| Most specific history first (region → buyer → category) | 1.95 | 194 |
| Category average | 1.92 | 194 |
| Buyer average shrunk toward the category average, *(n·buyer + 3·category) / (n + 3)* | **1.83** | 194 |

Regional history looked most relevant but did not beat the plain category average: a region rarely has more than a handful of comparable
awards. The score now uses the shrunk estimate. Nesting regional history inside the buyer did not help either,
so similar state maintenance contracts honestly end up with equal scores; the site breaks ties by
deadline instead of inventing precision. A bonus for the previous winner was also considered, but the winner of the previous
comparable award (same buyer, category and region) won the next one in only 22 % of cases (n = 78), below the 33 %
expected for a random bidder. Past winners are shown to the bid team as context, not scored.

**Forecasts are followed in public.**
A backtest can be tuned until it looks good, so the site also keeps a record of real forecasts. Each open tender gets a
range that about 80 % of past outcomes would have fallen within, based on how far they landed from their forecasts
(tested on past awards with earlier data only: 76 %, n = 164). The last forecast before the deadline is locked in
`gold.bid_forecasts` and later compared with the result and with the plain category average. A notice published after the
deadline does not reopen it. The git history of
`site.json` shows that nothing was changed afterwards. Limits: results take about three months, and maintenance
contracts from the same buyer share one forecast, so they test the level rather than the ranking.

**Recommendations are per tender; capacity is shared.**
Most bids are lost, so a contractor with capacity for two contracts should bid on more than two. The site's bid
portfolio planner treats each bid as an independent win and computes the distribution of wins (Poisson binomial).
Tenders are added by expected value (score × win chance) as long as the chance of winning more contracts than
capacity stays below the chosen limit. With capacity for two, it suggests four bids: 1.1 expected wins and a 7 %
chance of overcommitting. The win chance is the historical share of winners per bidder for the buyer and category
(shrunk like the bid estimate). A first version used 1 / expected bids, which the backtest showed to be biased:
by Jensen's inequality the average of 1 / bids is larger than 1 / average bids (mean error 0.24 when it was replaced,
vs 0.19 now; actual mean 0.46). Real win rates depend on price competitiveness, which public data does not show, and tenders are
assumed independent although the competitors overlap. The math was checked against brute-force enumeration.

Capacity can be set as a number of contracts or as road kilometres, since road length drives equipment and staff
in maintenance contracts (510–1 285 km here). With sizes the choice becomes a knapsack-type problem where the greedy
order fails: by value it reached 69.9 of an optimal 83.3 at 2 000 km when first tested. The planner starts from the better of value
order and value-per-km order and improves it by dropping and refilling one tender at a time; on the published data
this matched brute-force optima at 1 000–2 000 km and was within 1 % at 3 000 km.

**The next tenders are predicted from the contract calendar.**
TED only goes back to 2024, but every state road maintenance area has a known contractor and a fixed period
(1 October to 30 September) in Väylävirasto's open data. `gold.maintenance_retenders` joins each area to its TED
notices by the standard title (*Maanteiden hoitourakka &lt;area&gt; &lt;start&gt;–&lt;end&gt;*) and shows, for contracts ending
within two years, whether the next tender is open, awaiting a decision, cancelled, closed without a winner or decided. Where no notice
exists yet, the expected month is the period start minus the median lead time measured from past tenders
(about 12 months), so contractors can plan for a tender before it is published.

**Privacy by default.** Sole traders often trade under a personal name. A winner's name is published only if PRH
open data knows the ID as a company that is not a sole trader; others are grouped as *Muut toimijat*. Väylävirasto
gives current road maintenance contractors by name only, so those names are matched to the same register. A Gold
assertion fails the run if a hidden name leaks, and tender descriptions are not exported to the site.

**Zero cost.** Databricks Free Edition, Gemini free tier, public APIs and GitHub. The pipeline is built for those
limits: LLM calls are batched, processed once per prompt version, resumable after a quota stop, and fall back to
another free model when one is overloaded or out of daily quota.

## Research basis

The scoring and indicators follow established work rather than ad-hoc rules:

| Part of the model | Basis |
|---|---|
| Go/no-go factors: fit (type of work, experience), scope clarity, contract terms, operational demands, competition | Bid/no-bid studies of contractors group the factors into project, contract, client, contractor and market; scope clarity, contract terms, type of work and current workload rank highest ([Aldossari 2024](https://www.mdpi.com/2075-5309/14/10/3114); [Leśniak & Plebankiewicz 2015](https://bohrium.dp.tech/paper/arxiv/814565370722516993); [Construction Innovation](https://www.emerald.com/ci/article/16/2/127/35800/Critical-factors-influencing-the-bid-no-bid)) |
| Win chance 1/k in a k-bidder contest, averaged over the bidder-count distribution | Equal-probability model and the Friedman/Gates bidding models; the number of bidders is itself random ([Friedman's model: errors and corrections](https://ascelibrary.com/doi/10.1061/%28ASCE%29CO.1943-7862.0001695); [Ballesteros-Pérez et al. 2015](https://centaur.reading.ac.uk/51067)) |
| Bid portfolio under limited capacity | Simultaneous multi-contract bidding as 0–1 selection with win probabilities ([Operations Research 1971](https://pubsonline.informs.org/doi/10.1287/opre.19.2.469)); sequential vs simultaneous bidding ([JORS 1978](https://informahealthcare.com/doi/abs/10.1057/jors.1978.208)) |
| Single-bidder share and price-only share | EU [Single Market Scoreboard](https://single-market-scoreboard.ec.europa.eu/) indicators; single bidding as a standard competition and integrity risk measure ([Public Organization Review 2023](https://link.springer.com/article/10.1007/s11115-023-00742-0)) |
| No bonus for previous winners | The advantage of an incumbent supplier is linked to concentration and low transparency, and falls with more bidders and open procedures ([Albalate et al.](https://digibug.ugr.es/rdf/handle/10481/85881); [Iossa & Waterson](https://ceistorvergata.it/ceis-research-papers/36-635/maintaining-competition-in-recurrent-procurement-contracts-a-case-study-on-the-london-bus-market)); consistent with the open, 3–4-bidder road maintenance market here |

**EU comparison.** Of the infrastructure awards here, 3 % had a single bid (Finland all sectors 15 %, EU 28 % in the
2024 Scoreboard; the Scoreboard rates ≤ 10 % as good) and 66 % were awarded on price alone (EU 54 %, threshold 80 %).
The single-bid share counts an award only when no lot got more than one bid, so it is a conservative estimate.

## Data quality issues found and handled

| Issue | Handling |
|---|---|
| ~30 % of CPV-matched notices were building projects with earthworks as a secondary CPV | Filter on the procedure's main CPV in Silver; Bronze keeps everything |
| Winner names and IDs are parallel arrays that are not aligned in multi-winner (framework) notices | Link names to IDs only from single-winner notices; official names from PRH |
| The same company reported as Y-tunnus or VAT number (`2163026-3` vs `FI21630263`) | Normalise to Y-tunnus before resolution |
| ELY centres renamed to Elinvoimakeskus in 2026, all under one buyer ID | Resolve buyers by ID with one display name |
| TED mixes NUTS 2021 and 2024 region codes (several regions renumbered) | Union code list; verified that no code changes meaning |
| Bid counts reported as several statistics per lot | Use total tenders, falling back to e-submissions (mandatory above EU thresholds) |
| Multi-lot tenders made "single-bid" rates look inflated | Count a tender as low-competition only if no lot got more bids |
| About one result notice in seven has no winner (cancelled or no bids); counted as awards they made road maintenance look three times as thin (17 % vs 6 % low competition) | An award must name a winner; a Gold assertion enforces it |
| Highest bid 500× the lowest | Exclude spreads above 5× as unit or lot mix-ups |
| The same tender republished as a new notice; a cancelled tender relaunched under a new procedure | Open tenders keep the latest notice per procedure and drop procedures that already have a result notice |

## Limitations

- Only tenders above EU thresholds (works ≈ €5.5M) are in TED; smaller national tenders are out of scope.
- The expected notice month for a maintenance area is an estimate from the median lead time; a buyer can
  publish earlier or later, merge areas or change the period.
- Framework agreement values cannot be attributed to individual winners.
- History starts in 2024. The winner ID and bid-count fields come from eForms (mandatory since late 2023); older
  notices use a different format and are not parsed.
- The go/no-go assessment uses a fictional example bidder profile. Contract scope and resource needs come from the
  notice text only; task quantities and equipment lists are in tender attachments that the open API does not serve.
- LLM ratings are sensitive to the prompt: adding award criteria (bid-v5) moved most road maintenance contracts from
  *Tarjoa* to *Harkitse*. Each version is stored, so changes can be compared.
- Independent portfolio project, not affiliated with any company or authority in the data.

## Repository layout

```
src/infra_intelligence/
  ingest/      TED, PRH and Väylävirasto API clients
  transform/   Silver parsing, name cleaning, company records
  llm/         Gemini client, extraction, evaluation, go/no-go
  export/      Databricks SQL client, site.json builder
  forecast.py  bid-count forecast, range, backtest, lock and outcome rules
notebooks/     01 Bronze · 01b PRH · 01c maintenance areas · 02 Silver · 03 Gold (SQL) · 04 extraction · 05 evaluation · 06 go/no-go · 07 export trigger · 08 forecasts
scripts/       export_site_data.py · renew-access.sh (guided renewal of logins and tokens)
site/          static demo (HTML/CSS/JS, no build step)
tests/         unit tests (stdlib unittest, mocks for all external APIs)
```

## Running

```bash
python -m unittest discover -s tests -t .      # 152 unit tests, no network
python -m unittest tests.test_site             # 17 browser tests (Playwright + Chromium; skipped without them)
```

The browser tests serve `site/` locally and check that the page loads without errors, filters and the portfolio
planner behave, chart tables open, phones get no horizontal scroll and axe-core finds no WCAG 2.1 AA violations.
They also check the planner maths against brute force: the win distribution against full enumeration, and the
chosen portfolio against the best subset (exact for contract counts, within 2 % for road km). The `site-tests`
workflow runs them on every site change.

On Databricks the pipeline runs as the job `infra-intelligence-daily`, started by hand (its daily schedule is
paused). It checks the notebooks out from this repo on every run:

```
bronze_ted → bronze_prh → silver → llm_extract ─┬→ gold → llm_eval ───────┐
bronze_vayla ───────────────────────────────────┘       └→ bid_assessment ┴→ site_export
```

`bid_forecasts` also runs after `gold` and before `site_export`; it needs no LLM.

Gold runs even if the LLM step fails (e.g. quota), so market tables stay fresh. The Gemini key is read from a
secret scope: `databricks secrets put-secret infra-intelligence gemini-api-key`.

The last task, `site_export`, starts the GitHub Actions workflow `export-site-data`, which exports Gold to
`site/data/site.json` and commits it if the data changed. The workflow can also be started by hand. The task reads a fine-grained GitHub token (this repo, Actions read/write) from the
secret `infra-intelligence/github-token`. The workflow reads the repository variables `DATABRICKS_HOST` and `DATABRICKS_WAREHOUSE_ID`
and the secret `DATABRICKS_TOKEN`. When a token expires, the export stops working.

Logins and tokens are renewed with a guided script. It asks before each step, tests every new credential and prints
none of them (Git Bash, macOS or Linux; needs the Databricks and GitHub CLIs, Python and curl):

```bash
bash scripts/renew-access.sh
```

Export manually (needs a Databricks token and SQL warehouse ID):

```bash
DATABRICKS_HOST=... DATABRICKS_TOKEN=... DATABRICKS_WAREHOUSE_ID=... python scripts/export_site_data.py
cd site && python -m http.server 8000
```

## Roadmap

- Job definition as code with Terraform (Databricks provider); the scheduled job currently exists via the CLI
- Construction cost index (Statistics Finland) for inflation risk on multi-year contracts
- Consistency eval for the go/no-go ratings (same tenders assessed repeatedly)
- Azure variant: Terraform module for ADLS Gen2, Key Vault and Data Factory orchestration

## Stack

Python 3 · Databricks (Delta Lake, Unity Catalog, serverless jobs, SQL warehouse) · Spark SQL · Gemini API ·
EU TED API · PRH YTJ API · Väylävirasto open WFS · HTML/CSS/JavaScript

Road maintenance areas: [Väylävirasto open data](https://vayla.fi/en/transport-network/data/open-data), licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
