# VOLT / Washington EV Explorer

An end-to-end data warehouse and interactive app for exploring Washington State's registered electric vehicle fleet.

**Mu He · MLDS 430 Data Warehousing Final Project**

## What does this project explore?

- Which brands and models are most common in the registered EV fleet?
- How does the mix of battery electric vehicles (BEVs) and plug-in hybrids (PHEVs) vary by county?
- How does the current fleet's composition differ across manufacturer model years?

The final application uses Streamlit. The initial project plan proposed Tableau and S3/Fivetran; the implementation instead uses the permitted direct Python API route and a Streamlit interface. No Fivetran subscription or S3 bucket is required.

![VOLT application preview](assets/app_preview.png)

## Architecture

```text
Washington State Socrata API
          |
          v
Python: paginated extraction + raw snapshot validation
          |
          v
Snowflake: DBT_DB.RAW_EV.RAW_EV_REGISTRATIONS
          |
          v
 dbt: stg_ev_registrations (view)
          |
          +--> dim_vehicle_models (table)
          +--> dim_locations (table)
          +--> fct_ev_registrations (table)
          |
          v
Streamlit: read-only queries + interactive filters and charts
```

Snowflake stores and executes the SQL. dbt manages model dependencies, builds the views/tables, and runs data tests. This is an ELT pipeline: raw records are loaded before analytical cleaning. Refreshes are manual; Airflow is not part of this implementation.

## Data and snapshot

Source: Washington State Department of Licensing, [Electric Vehicle Population Data](https://data.wa.gov/Transportation/Electric-Vehicle-Population-Data/f6w7-q2d2).

API endpoint: `https://data.wa.gov/resource/f6w7-q2d2.json`.

The verified extraction on **December 5, 2026 (UTC)** contained:

| Item | Count |
| --- | ---: |
| Raw API records | 304,258 |
| Records with location state `WA` | 303,470 |
| Records excluded from analytics because location is outside WA | 788 |
| Vehicle-model dimension rows | 807 |
| Location dimension rows | 919 |

These counts describe this extraction, not guaranteed counts for future runs. The API dataset can change.

The Python script requests 10,000 records per page with explicit ordering. It retries transient API failures, checks the source update timestamp before and after extraction, and compares the extracted count with the API count. If the source changes during extraction or the counts differ, loading stops.

Raw records are saved as compressed newline-delimited JSON in `data/raw/<run_id>/`, with a manifest recording counts, extraction time, source update time, and a SHA-256 checksum. These local snapshots are excluded from Git. The original November CSV is also excluded; the pipeline uses the API, not that CSV.

For loading, the script uploads the snapshot to a temporary Snowflake stage, copies it into a temporary buffer, and verifies the count before replacing the project's raw snapshot table. `RAW_RECORD` preserves the API record as a VARIANT object, with extraction and load metadata in separate columns. Re-running replaces the current project snapshot; it does not maintain a warehouse history of all snapshots.

## dbt models

All analytical models are written to `DBT_DB.ANALYTICS_EV`.

| Model | Materialization | Grain / purpose |
| --- | --- | --- |
| `stg_ev_registrations` | View | One WA-located vehicle record; parse JSON, cast types, normalize text, and add dimension keys. |
| `dim_vehicle_models` | Table | One make + model + model year + powertrain combination. |
| `dim_locations` | Table | One state + county + city + postal-code combination. |
| `fct_ev_registrations` | Table | One registered vehicle per source DOL vehicle ID in the current snapshot. |

The fact table links to both dimensions through stable hashes of their attribute combinations. `VEHICLE_COUNT` is 1 on each fact row. Missing geographic text is labeled `Unknown`; records are not silently deduplicated. All 304,258 source vehicle IDs were non-null and unique in the verified extraction.

### Quality checks

`dbt build` completed with **4 models and 15 tests passing**. Tests cover vehicle/dimension key uniqueness and non-null values, valid powertrain/state values, fact-to-dimension relationships, and `VEHICLE_COUNT = 1`.

Descriptions and tests are defined in `ev_dbt_project/models/schema.yml`. Sources are defined separately in `models/sources.yml`. Additional inspection queries are in `sql/check_raw_ev.sql` and `sql/validate_marts.sql`.

## Application

The interface uses a dark automotive theme with lime highlights and a car silhouette.

- **Market overview:** fleet count, BEV share, leading brand, represented counties, county map, brand ranking, and model-year distribution.
- **Filters:** county, brand, powertrain, and manufacturer model-year range. Filters apply to all views.
- **Model garage:** compare up to three models by model-year composition; inspect and download a model-level summary.
- **About the data:** definitions, lineage, refresh behavior, and limitations.

Queries read the three dbt marts and aggregate in Snowflake. Results are cached in Streamlit for ten minutes. The app does not run API extraction or dbt when opened. County geometry is bundled locally; source details are in `assets/SOURCES.md`.

### Initial observations

In the verified full WA selection, BEVs represent approximately **80.7%** of registered EVs. Tesla is the largest brand, with approximately **40.7%** of the selected fleet. All 39 Washington counties are represented; 17 vehicles have an unknown county, remain in totals, and cannot be assigned to a county boundary.

These are descriptive findings from the snapshot, not causal conclusions or future forecasts.

## Run locally

### 1. Environment

Use Python 3.12 or a compatible supported Python version. From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 2. Snowflake configuration

Use your own Snowflake account and an authorized role with access to a warehouse, the source and analytical schemas, and permission to create the required objects in `DBT_DB`. The database must already exist. The extraction script creates `RAW_EV`, and dbt creates its analytical schema when permitted.

Copy the `ev_dbt_project` profile from `config/profiles.example.yml` into `~/.dbt/profiles.yml`, replacing placeholders. If that file already contains profiles, merge the new profile rather than overwriting the file. Keep the private key outside this repository. The example assumes an unencrypted private key; encrypted keys also require the corresponding passphrase configuration locally.

The extraction script and app default to the local `ev_dbt_project` profile. The app also supports a `[snowflake]` section in Streamlit secrets for a separately configured deployment. Do not commit credentials or `.streamlit/secrets.toml`.

### 3. Extract and load

```bash
python scripts/extract_load_ev.py --profile ev_dbt_project
```

To retrieve and validate a local snapshot without loading:

```bash
python scripts/extract_load_ev.py --extract-only
```

The default raw destination is `DBT_DB.RAW_EV.RAW_EV_REGISTRATIONS`. For another destination, set `EV_DATABASE` and `EV_RAW_SCHEMA` consistently for extraction and dbt. The SQL inspection files show the default paths.

### 4. Build and test

```bash
cd ev_dbt_project
dbt debug
dbt build
dbt docs generate
cd ..
```

`dbt build` runs models and tests in dependency order. `dbt test` can also be run independently to recheck existing models. To view generated documentation, run `dbt docs serve --port 8081` inside the dbt project directory.

### 5. Start the application

```bash
python -m streamlit run app.py --server.port 8503
```

Open `http://localhost:8503`. Keep the terminal running. To refresh the pipeline later, repeat extraction/loading and `dbt build`; the app cache expires after ten minutes, or its cache can be cleared from Streamlit's menu.

### Optional: run in isolated schemas

For a separate test run, copy the profile into a private folder outside the repository and set its output schema to `ANALYTICS_EV_TEST`. Then export these variables before running the same extraction, dbt, and application commands:

```bash
export DBT_PROFILES_DIR="/absolute/path/to/private/test-profile-folder"
export EV_DATABASE="DBT_DB"
export EV_RAW_SCHEMA="RAW_EV_TEST"
export EV_ANALYTICS_SCHEMA="ANALYTICS_EV_TEST"
```

`DBT_PROFILES_DIR` is used by all three tools. `EV_RAW_SCHEMA` controls the ingestion target and dbt raw source; the profile output schema controls dbt's destination; `EV_ANALYTICS_SCHEMA` tells the app where those marts are. Keep the latter two aligned. Without these overrides, the default schemas remain `RAW_EV` and `ANALYTICS_EV`.

## Repository layout

```text
app.py                         Streamlit application
requirements.txt               Python and dbt dependencies
.streamlit/config.toml         Application theme and local server settings
config/profiles.example.yml    Credential-free connection template
scripts/extract_load_ev.py     API extraction and Snowflake loading
sql/                           Raw and marts validation queries
assets/                        County boundaries, attribution, preview image
ev_dbt_project/
  dbt_project.yml              dbt project settings
  models/sources.yml           Snowflake raw source
  models/staging/              JSON parsing and cleaning
  models/marts/                Fact and dimension models
  models/schema.yml           Model descriptions and tests
```

## Interpretation and limitations

- This is a registration inventory snapshot, **not sales data**. Model year is **not** purchase or registration year.
- Data covers BEVs and PHEVs, not every vehicle in Washington. County totals are **not adoption rates** without an all-vehicle denominator.
- This project restricts location state to WA. It does not describe the national vehicle market.
- Range values can be missing or zero-coded; they are not used to recommend vehicles or calculate average real-world range.
- Empty county/brand filters mean all; an empty powertrain selection means none. All charts use the same selection.
- The app's date is the API extraction date, not a claim that every source record was updated that day.
- This is a local application. Public hosting and scheduled refreshes are not configured.

## Reproduction check

A separate GitHub clone and fresh Python environment successfully ran the full API → Snowflake → dbt → Streamlit workflow in isolated schemas on December 5, 2026. See [the reproduction report](docs/reproducibility.md) for the setup, checks, and limits.

## Submission

The GitHub repository contains the source code and documentation. Submit its link and a separate 2–3 minute demonstration video through Canvas. Give the instructor `adashofdata` and TA `Hibb-bb` access if the repository is private.
