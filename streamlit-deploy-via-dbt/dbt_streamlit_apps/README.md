# dbt_streamlit_apps

Streamlit apps as first-class dbt models. One `dbt build` runs every layer of a small
semi-synthetic service desk, then deploys the Streamlit app that reads it. The same
project and the same app source run on five hosts:

| Host | dbt adapter | Where the app runs | How it is deployed |
|---|---|---|---|
| DuckDB | dbt-duckdb | Streamlit, locally (`scripts/preview_local.py`) | A DuckDB table macro stands in for the procedure |
| Snowflake | dbt-snowflake | Streamlit in Snowflake, warehouse runtime | dbt calls `SP_DEPLOY_STREAMLIT` |
| Databricks | dbt-databricks | Databricks Apps | dbt queues the app; `scripts/deploy_databricks_app.py` publishes it |
| BigQuery | dbt-bigquery | A private Cloud Run service | dbt queues the app; `scripts/deploy_cloud_run_app.py` builds the container and runs `gcloud run deploy` |
| Microsoft Fabric | dbt-fabric | In the browser (stlite, Streamlit on WebAssembly) as a protected Fabric App | dbt queues the app; `scripts/build_stlite_bundle.py` builds a static bundle with a snapshot of the marts; the Rayfin CLI publishes it |

```
seeds/raw/*.csv           RAW         landed as text, a little dirty, as sources are
   │
models/staging            stg_*       typed, trimmed, deduplicated: one model per source
   │
models/intermediate       int_*       status intervals, milestones, the business-hours clock
   │
models/marts              dim_*, fct_ticket, mart_*
   │
models/apps               app_service_desk.py   a Streamlit app, materialized='streamlit'
```

![The Service Desk app in Snowsight](docs/screenshots/snowflake/01_sla.jpg)

## The data: what is real and what is not

**Kōwhai Cloud is a fictional software company. Its customers, agents, tickets, ticket events
and satisfaction answers are synthetic.** No record represents a real person, organisation or
call. Categories and subjects are codes; there is no free text.

**One thing is real: New Zealand's national public holidays** (1 Jul 2025 to 31 Dec 2026, with
Mondayisation, as published by Employment New Zealand). They shape the whole flow. Demand falls
on the day (about 7 tickets against 35 on a normal weekday) and catches up the day after. The
business-hours SLA clock does not run on them.

`scripts/generate_raw.py` writes the RAW layer. It uses only the standard library and a fixed
seed, so two runs give byte-identical CSVs and the RAW layer can be committed and rebuilt
anywhere.

| RAW seed | Rows | What it is |
|---|---|---|
| `raw_tickets` | 13,456 | One per ticket raised, 1 Jul 2025 to 30 Nov 2026 |
| `raw_ticket_events` | 78,216 | Created, assigned, responded, and every status change |
| `raw_csat_responses` | 3,921 | Satisfaction survey answers, 1 to 5 |
| `raw_customers` | 120 | Customers in three segments across 13 regions |
| `raw_agents` | 32 | Agents in three teams, including leavers and joiners |
| `raw_sla_policies` | 4 | Targets by priority |
| `raw_public_holidays` | 14 | **Real** New Zealand public holidays |
| `raw_ticket_locations` | 13,456 | The Wellington site each ticket was raised from, with H3 cells at resolutions 8 to 12 |

**Locations are synthetic but valid.** Each ticket's site is drawn around the centre of one of
20 Wellington suburbs, weighted towards the CBD and Te Aro, with a jitter of at most about
220 m, so points fall on land; none is a real address. They come from their own random stream,
so adding them left every other seed byte-identical. H3 cells are pre-computed with `h3-py`, so
no warehouse needs an H3 function.

The RAW layer is deliberately dirty, so the staging layer has real work to do:

- `channel` arrives in mixed case with stray spaces (`'Email '`, `'PORTAL'`), in 2,774 tickets.
- `priority` arrives as `P2`, `p2` or `2`, in 2,467 tickets.
- 209 events are delivered twice with the same `event_id`.
- Auto-routed assignments have an empty `agent_id`.
- Some customer names carry stray spaces.

The landing snapshot is taken at **30 Nov 2026 18:00** (`var('extract_at')`). Anything later
has not happened yet, so 177 tickets are still open at that moment.

### Service levels

| Priority | Clock | First response | Resolution |
|---|---|---|---|
| P1 | 24x7 | 30 minutes | 4 hours |
| P2 | Business hours | 2 hours | 2 business days |
| P3 | Business hours | 8 hours | 5 business days |
| P4 | Business hours | 20 hours | 10 business days |

Business hours are 08:00 to 18:00 on weekdays that are not public holidays. Time waiting on the
customer does not count towards resolution.

## The models

| Layer | Model | Grain and purpose |
|---|---|---|
| staging | `stg_tickets`, `stg_ticket_events`, `stg_customers`, `stg_agents`, `stg_sla_policies`, `stg_public_holidays`, `stg_csat_responses` | One per source: typed and cleaned |
| intermediate | `int_calendar_days` | One row per day, with the business window |
| | `int_ticket_status_intervals` | One row per stretch a ticket spent in one status |
| | `int_ticket_milestones` | One row per ticket: milestones, current status, agents |
| | `int_ticket_clock_minutes` | Minutes per ticket on both SLA clocks. Each interval is cut into the days it touches |
| marts | `dim_date`, `dim_customer`, `dim_agent` | Dimensions |
| | `fct_ticket` | One row per ticket, with SLA outcomes: true, false, or null if not yet due |
| | `mart_sla_daily` | SLA counts by day raised, priority and segment |
| | `mart_backlog_daily` | Raised, resolved and open at the end of each day |
| | `mart_agent_monthly` | Resolution work by agent and month |
| | `mart_ticket_location_monthly` | Tickets by H3 cell (resolutions 8 to 10), month, priority and segment: the map |
| apps | `app_service_desk` | The Streamlit app: SLA, Backlog, Agents, Open tickets, Map, About the data |

There are 51 tests: keys, accepted values and relationships, plus four singular tests:

- business minutes never exceed calendar minutes;
- every ticket has exactly one created event;
- no business minutes accrue on a public holiday;
- every ticket location lies inside Wellington.

## How an app becomes a dbt model

`app_service_desk.py` starts with an inert `model()` stub. dbt reads two things from it:

- its `dbt.ref()` calls, for lineage, so the marts are built before the app;
- `dbt.config(materialized="streamlit", meta={...})`, for the app's settings.

Streamlit never calls `model()`. The rest of the file is an ordinary Streamlit app using
`st.connection("snowflake")`.

The `streamlit` materialisation (`macros/streamlit/`) then:

1. Takes `model.raw_code`, the file exactly as written, and generates the app's manifests:
   - `.streamlit/config.toml`, `requirements.txt` and `pyproject.toml`;
   - `environment.yml`, which uses conda's `=` and has no `python` line.

   All three dependency files come from the one `meta.app_packages` list.
2. Hashes the bundle. If the hash matches the last deploy, it stops: a no-op.
3. Writes the source, the manifests and the settings as one row in `DBT_STREAMLIT_DEPLOY`, and
   commits.
4. Calls `SP_DEPLOY_STREAMLIT`. The procedure writes the stage folder, creates the app and adds
   its live version.
5. Records the result.

Use exact pins in `app_packages`. On the warehouse runtime, packages come from Snowflake's own
Anaconda channel, which rejects version ranges at app load. The materialisation catches a range
at `dbt run` instead.

## Run it

### Local, DuckDB

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -I scripts\generate_raw.py
.venv\Scripts\dbt build --profiles-dir . --target duckdb
.venv\Scripts\streamlit run scripts\preview_local.py
```

On DuckDB the deploy routine is a table macro standing in for the Snowflake procedure.
`scripts/preview_local.py` reads the app source back out of `DBT_STREAMLIT_DEPLOY` and runs it,
answering `st.connection("snowflake")` from the DuckDB file. It is a preview, not a deployment.
`requirements-dev.txt` pins Streamlit, pandas and Plotly to the versions the Snowflake warehouse
runtime serves.

### Snowflake

Authentication is key-pair only. Set these environment variables:

| Variable | Example |
|---|---|
| `SNOWFLAKE_ACCOUNT` | `ORGNAME-ACCOUNTNAME` |
| `SNOWFLAKE_USER` | your user |
| `SNOWFLAKE_ROLE` | defaults to `SYSADMIN` |
| `SNOWFLAKE_PRIVATE_KEY_PATH` | a `.p8` key **outside** this repo |
| `SNOWFLAKE_DATABASE` | defaults to `DBT_STREAMLIT_APPS` |
| `SNOWFLAKE_SCHEMA` | defaults to `DEV` |
| `SNOWFLAKE_WAREHOUSE` | defaults to `COMPUTE_WH` |

```powershell
.venv\Scripts\python -I snowflake\run_bootstrap.py
.venv\Scripts\dbt build --profiles-dir . --target snowflake
.venv\Scripts\python -I scripts\compare_targets.py
```

The bootstrap creates the database, schema, stage `DBT_REPO`, the deploy table and the procedure.
Add `--container` to also create a compute pool and PyPI egress for the container runtime.
`compare_targets.py` checks that DuckDB and Snowflake give the same numbers.

The app runs on the **warehouse runtime** by default (`vars` in `dbt_project.yml`). For the
container runtime, set these vars:

- `app_runtime: container`
- `app_compute_pool`
- `app_external_access`, outside a trial account.

### Databricks (Free Edition works)

Authentication is OAuth in the browser, for the CLI and for dbt alike: no token is stored or
set anywhere. Set the warehouse's host and HTTP path (not secrets, but per workspace):

```powershell
$env:DBX_HOST = "dbc-xxxxxxxx-xxxx.cloud.databricks.com"
$env:DBX_HTTP_PATH = "/sql/1.0/warehouses/<warehouse_id>"
databricks auth login --host https://$env:DBX_HOST --profile poc     # once, in the browser
.venv\Scripts\dbt build --profiles-dir . --target databricks         # first run opens the browser once
.venv\Scripts\python -I scripts\deploy_databricks_app.py
.venv\Scripts\python -I scripts\compare_targets.py databricks
```

- RAW seeds land in `workspace.poc_raw`, staging views in `workspace.poc_staging`, and the
  intermediate layer, marts and deploy table in `workspace.poc` (`macros/generate_schema_name.sql`;
  the other targets keep every layer in one schema).
- A Databricks App is a workspace object, not a Unity Catalog one, so it cannot be created
  from SQL. dbt writes the deploy row and leaves it `QUEUED`; the deployer uploads the app
  folder, creates the App with the SQL warehouse as a `CAN_USE` resource, grants the App's
  service principal `USE CATALOG`, `USE SCHEMA` and `SELECT` on the marts schema, deploys, and
  marks the row `DEPLOYED`. Until then a rerun of dbt re-queues rather than no-ops.
- The app finds out where it runs from `DATABRICKS_APP_NAME`: on Databricks it queries the
  SQL warehouse as its service principal; on Snowflake it uses its own Snowpark session.
- A target `databricks_token` reads a personal access token from `DBX_TOKEN` instead, if you
  prefer one. Set it yourself; it never belongs in a file.
- In Git Bash, set `MSYS2_ENV_CONV_EXCL=DBX_HTTP_PATH`: otherwise Bash rewrites
  `/sql/1.0/...` into `C:/Program Files/Git/sql/1.0/...` and the warehouse answers 404.
  PowerShell does not do this.

### BigQuery and Cloud Run (Google Cloud)

Authentication is your own Google login through Application Default Credentials, for dbt and
the deployer alike; no service account key is created or used. Cloud Run runs the app as an
attached runtime service account that can read the marts dataset only.

```powershell
gcloud auth application-default login                               # once
$env:PROJECT_ID = "<project-id>"
py -3.12 -m venv .venv312; .venv312\Scripts\python -m pip install dbt-core==1.12.7 dbt-bigquery google-cloud-bigquery db-dtypes pyarrow streamlit==1.52.2 pandas==2.3.3 plotly==7.1.0 pydeck==0.9.3 h3
.venv312\Scripts\dbt build --profiles-dir . --target bigquery
.venv312\Scripts\python -I scripts\deploy_cloud_run_app.py --out <work-dir>\build
gcloud run services proxy dbt-visual-layer --region us-central1 --port 8501   # then open localhost:8501
.venv312\Scripts\python -I scripts\compare_targets.py bigquery
```

- Seeds land in dataset `raw`, staging views in `dp_staging`, and everything else in `dp`
  (`macros/generate_schema_name.sql`). Every dbt job carries a 1 GB `maximum_bytes_billed` cap.
- The deployer builds a folder from the deploy row (the stored main file, a pinned
  `requirements.txt`, a `python:3.12-slim` Dockerfile), runs `gcloud run deploy --source`
  with `--no-allow-unauthenticated --min-instances 0 --max-instances 1`, and marks the row
  `DEPLOYED`. `--build-only` writes the folder without deploying; run it locally with
  `PROJECT_ID` and `BQ_DATASET` set.
- The app finds BigQuery from `BQ_DATASET`. Each query carries the same byte cap
  (`BQ_MAX_BYTES_BILLED`, default 1 GB). A cached result bills nothing, so the cap does not
  apply to it; `BQ_USE_QUERY_CACHE=false` forces fresh jobs, for testing the cap.

### Microsoft Fabric Warehouse and a Fabric App

Authentication is your own Entra sign-in through the Azure CLI, for dbt and the scripts; no
secret or service principal. The endpoint comes from `FABRIC_SQL_ENDPOINT`. dbt-fabric 1.11
needs dbt-core 1.11 (the Fabric dbt job runtime), hence its own venv.

```powershell
az login --tenant <tenant-id> --allow-no-subscriptions                # once, as the Fabric user
$env:FABRIC_SQL_ENDPOINT = "<warehouse>.datawarehouse.fabric.microsoft.com"
py -3.12 -m venv .venv_fabric; .venv_fabric\Scripts\python -m pip install "dbt-core~=1.11.0" dbt-fabric==1.11.1 pyodbc azure-identity duckdb pyarrow streamlit==1.52.2 pandas==2.3.3 plotly==7.1.0 pydeck==0.9.3
.venv_fabric\Scripts\dbt build --profiles-dir . --target fabric
.venv_fabric\Scripts\python -I scripts\compare_targets.py fabric
.venv_fabric\Scripts\python -I scripts\build_stlite_bundle.py --source fabric --out <work-dir>\stlite\dist
npx rayfin up --workspace-id <workspace-id>                           # from the Rayfin project; static hosting only
```

- Needs Microsoft ODBC Driver 18 for SQL Server. Seeds land in schema `raw`, staging views in
  `dp_staging`, everything else in `dp`. `threads: 2` for an F2 capacity.
- Fabric has no Streamlit runtime. The app runs in the browser with stlite, reading parquet
  snapshots of the five marts it uses (`APP_SNAPSHOT_DIR`, or automatically under WebAssembly).
  Locally against the Warehouse it queries over ODBC when `FABRIC_SQL_ENDPOINT` is set.
- The bundle is static files: `index.html`, the stored main file and `data/`. `--assets self`
  also copies stlite into the bundle; Pyodide and the plotly and pydeck wheels still come from
  a CDN and PyPI.

### The patched dbt v2 engine

Stock dbt Core 1.12.7 runs this project with no change. The v2 engine (the Fusion lineage) needs
a patch to let a Python model use a custom materialisation. With that patch built in WSL:

```powershell
wsl -d Ubuntu-24.04 -u root --exec bash /mnt/c/claude_hot/Claude_desktop/dbt_streamlit_apps/wsl/run_v2.sh
```

Add `snowflake` as an argument to also build the Snowflake target.

## Verified, 3 December 2026

All of these were executed. Logs are in `evidence/`.

| Check | Result |
|---|---|
| Generator run twice | Byte-identical CSVs |
| `dbt build`, DuckDB, dbt 1.12.7 | 67 of 67: 7 seeds, 18 models, 41 tests, 1 app |
| App run headless (Streamlit `AppTest`) from the stored source | All five tabs render, no exceptions; filters work |
| `dbt build`, Snowflake trial, dbt 1.12.7 | 67 of 67 in 64 s (`sf_02`) |
| DuckDB against Snowflake, ten checks | All identical, including 34,400,975 resolution minutes (`sf_03`) |
| App in Snowsight | Runs on the warehouse runtime (screenshots in `docs/screenshots/`) |
| Edit the app, `dbt build` | New hash `073f2154…`, redeployed; rerun is a no-op (`sf_06`) |
| Patched v2 engine, DuckDB and Snowflake | 67 of 67 on each; same app hash; no-op when unchanged (`v2_01`) |
| `dbt build`, Databricks Free Edition, dbt 1.12.7 + dbt-databricks 1.13.1 | 67 of 67 in 94 s, first run (`dbx_03`) |
| DuckDB against Databricks, ten checks | All identical (`dbx_04`) |
| App source stored on Databricks | Byte-identical to the file, quotes intact (`dbx_05`) |
| Databricks App | Created, granted and deployed by the deployer; all tabs render (`dbx_06` to `dbx_08`, `docs/screenshots/databricks/`) |
| All three hosts after the Databricks fixes | Same app hash `a9fed971…`; Snowflake 67 of 67 and app loads (`sf_07`) |

**Snowflake default runtime.** The first Snowflake deploy found one new behaviour. A new app
created with no `RUNTIME_NAME` now lands on the **container** runtime and the account's
`DEFAULT_STREAMLIT_COMPUTE_POOL`. That runtime installs packages from PyPI, so on an account
without PyPI egress the app fails at load. The procedure and the native method now always name
the runtime, using `SYSTEM$WAREHOUSE_RUNTIME` for the warehouse runtime (`sf_04`, `sf_05`).

**Databricks findings, 3 December 2026.**

- *Spark string literals.* Spark SQL reads backslash escapes, and `''` is not an escaped
  quote there: adjacent literals are joined, so `'it''s'` arrives as `its`. The app source is
  therefore written with backslash-escaped quotes on Databricks (`streamlit__sql_literal`).
- *Timestamps.* Databricks returns timestamps to pandas as UTC-aware, Snowflake and DuckDB as
  naive. The app's first Databricks run failed comparing them; it now drops the zone on read.
- *Streamlit version.* A Databricks App keeps its preinstalled Streamlit (1.38.0) when
  `requirements.txt` names `streamlit` without a version, and 1.38 predates `width="stretch"`.
  `app_packages` now pins `streamlit==1.52.2`, the newest on Snowflake's warehouse channel, so
  every host runs the same version.
- *Column types.* A bare `varchar` is not a Delta column type; RAW seeds are typed `string`,
  which all three adapters accept, and the deploy table has a Databricks DDL.

## Verified, 7 December 2026: BigQuery, Cloud Run and the map

| Check | Result |
|---|---|
| `dbt build`, DuckDB, dbt 1.12.7 | 80 of 80: 8 seeds, 20 models, 51 tests, 1 app |
| `dbt build`, BigQuery, dbt-bigquery 1.12.5 | 80 of 80 in 79 s; rerun 80 of 80, app deploy a no-op |
| BigQuery against DuckDB | RAW counts, 27 mart checks and 12 `compare_targets` checks identical; stored source byte-identical |
| Cloud Run | Private (HTTP 403 with no identity token), runs as the runtime service account, 0 to 1 instances; every tab matches local |
| Snowflake and Databricks, with the map | 80 of 80 on each; 12 checks identical; Snowflake live version and Databricks App deployed with the same hash `096f3780…` |
| H3 | CARTO's BigQuery `H3_FROMGEOGPOINT` gives the same res 9 cell as `h3-py` for all 13,456 points |

**BigQuery findings.**

- *`dbt.dateadd` returns `DATETIME`* on BigQuery, which cannot meet the `TIMESTAMP` status
  intervals in `least`/`greatest`. The two business-window and end-of-day expressions are cast
  back to `timestamp`; the cast is a no-op elsewhere.
- *No `MEDIAN` aggregate.* BigQuery's exact median is the window function `percentile_cont`.
  `mart_agent_monthly` now takes a window median into its aggregate (`macros/median_over.sql`);
  on DuckDB the result is identical to the old aggregate for all 501 rows.
- *String literals.* BigQuery reads backslash escapes, has no `''` escape and allows no raw
  newline in a quoted string; `streamlit__sql_literal` escapes all four there.
- *Table names are case-sensitive.* The app now reads its marts in lower case.
- *Python files must stay LF.* A CRLF `.py` model fails `dbt parse` with "No jinja in python
  model code is allowed", because dbt's renderer turns `\r\n` into `\n`.

## Verified, 11 December 2026: Microsoft Fabric

| Check | Result |
|---|---|
| `dbt build`, Fabric Warehouse, dbt-core 1.11.17 + dbt-fabric 1.11.1 | 80 of 80: seeds 3 min (78,216 events in 170 s), models and tests 72 of 72 |
| Fabric against DuckDB | 12 `compare_targets` checks, 16 RAW and mart row counts and 7 column sums identical; stored source byte-identical |
| DuckDB after the port | 80 of 80, every number unchanged |
| Streamlit on Fabric data (local, ODBC) | Every tab renders, same figures as the other hosts |
| stlite bundle (local and as a Fabric App) | Every tab renders, map included; 0.9 MB zipped (stlite from the CDN) |
| Fabric App | HTTP 401 when signed out; renders behind Entra sign-in; App item in the workspace |

**Fabric findings.**

- *No boolean type.* T-SQL has no boolean column, no `true`/`false` and no bare predicate on a
  bit column. `macros/booleans.sql` (`bool_expr`, `is_true`, `is_false`, `bool_literal`) keeps
  one model for every engine; their default branches compile to the SQL the others ran before.
- *`cast(x as timestamp)` does not fail on Fabric:* `timestamp` is rowversion in T-SQL, so it
  silently returns bytes. `macros/type_ts.sql` gives `datetime2(6)` on Fabric.
- *Nested `WITH`.* dbt-fabric's `date_spine` opens with its own `WITH`, which T-SQL cannot nest
  inside a CTE; `macros/calendar_spine.sql` gives Fabric a flat numbers subquery.
- *Week starts.* dbt-fabric's `date_trunc('week')` breaks weeks at Sunday;
  `macros/week_start.sql` gives Monday starts. `day_of_week_iso` and `type_double` have Fabric
  branches.
- *Works as is on Fabric:* `GROUP BY ALL`, `QUALIFY`, `||`, `MEDIAN`, `GREATEST`/`LEAST`.
- *Seeds.* T-SQL has no `string` type; seeds take `varchar(256)` on Fabric only.

## Layout

```
dbt_project.yml, profiles.yml      project, vars, seed typing; two targets, no secrets
scripts/generate_raw.py            the RAW generator
scripts/preview_local.py           run a stored app locally against DuckDB
scripts/compare_targets.py         DuckDB against Snowflake, Databricks, BigQuery or Fabric
scripts/deploy_databricks_app.py   the Databricks Apps deployer for QUEUED rows
scripts/deploy_cloud_run_app.py    the Cloud Run deployer for QUEUED rows on BigQuery
scripts/build_stlite_bundle.py     the stlite bundle builder for QUEUED rows on Fabric
seeds/raw/                         the RAW layer (generated, committed)
models/{staging,intermediate,marts,apps}/
macros/streamlit/                  the streamlit materialisation and deploy routines per adapter
macros/generate_schema_name.sql    layer schemas on Databricks, BigQuery and Fabric
macros/booleans.sql, type_ts.sql, calendar_spine.sql, week_start.sql   T-SQL portability
macros/median_over.sql, type_double.sql   cross-database median and 64-bit float
macros/day_of_week_iso.sql         cross-database ISO weekday
snowflake/                         bootstrap, deploy table DDL, SP_DEPLOY_STREAMLIT
tests/                             singular tests
wsl/run_v2.sh                      the patched v2 engine, in WSL
docs/screenshots/{snowflake,databricks}/, evidence/   what the runs showed
```
