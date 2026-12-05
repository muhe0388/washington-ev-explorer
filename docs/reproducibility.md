# Independent reproduction check

Date: December 5, 2026. Environment: macOS, Python 3.12, a new virtual environment without system site packages.

## Method

The repository was cloned from GitHub into a separate directory. Dependencies were installed from its requirements file. The README workflow was then executed using a separate private dbt profile and empty test schemas in the same Snowflake account. No original CSV, raw snapshot, dbt build artifacts, or application cache was copied into the clone.

The test used the documented environment overrides:

- Raw target: `DBT_DB.RAW_EV_TEST_20261205`
- Analytical target: `DBT_DB.ANALYTICS_EV_TEST_20261205`
- App port: `8504`, separate from the original app on `8503`

Snowflake credentials and an existing private key were supplied as prerequisites, not included in the repository. This verifies a fresh code/environment/schema setup, not account provisioning or a newly created Snowflake account.

## Results

| Check | Result |
| --- | --- |
| Dependency installation and `pip check` | Passed; no broken requirements |
| Fresh API extraction | 304,258 records |
| Raw Snowflake load | 304,258 records; count verified |
| `dbt debug` | All checks passed |
| `dbt build` | 4 models + 15 tests passed; no errors |
| `dbt docs generate` | Catalog generated |
| Streamlit page against test marts | Passed |
| County filter | Passed |
| Brand filter and model table | Passed |
| Two-model comparison | Passed |
| Empty powertrain selection | Correct empty-state message |
| Reset filters | Restored 303,470 WA registrations |
| Browser rendering | County map and brand/model-year charts rendered |

## Improvements made during the check

1. Pinned dbt Core 1.12.6 and dbt Snowflake 1.12.5. The earlier broad dependency range selected a prerelease dbt Core version in a fresh install.
2. Added optional database/schema environment variables and consistent `DBT_PROFILES_DIR` support. This allows testing without overwriting the primary snapshot and marts. Default production names are unchanged.

These code/configuration improvements were pushed to GitHub before running the successful pipeline from the updated clone. Additional changes after the run only document the results.

API data may change on later runs, so future row counts and dashboard percentages need not match this snapshot exactly. Runtime, Snowflake permissions, network access, and valid local credentials remain prerequisites.
