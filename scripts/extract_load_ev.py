"""Extract Washington EV records via Socrata, then load raw JSON to Snowflake.

Uses the existing local dbt profile for credentials; no credentials are saved
in this project. Run from any directory with --profile ev_dbt_project.
"""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import snowflake.connector
import yaml

ROOT = Path(__file__).resolve().parents[1]
API = "https://data.wa.gov/resource/f6w7-q2d2.json"
METADATA = "https://data.wa.gov/api/views/f6w7-q2d2.json"


def identifier(value):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Invalid Snowflake identifier: {value}")
    return value.upper()


def extract():
    started = datetime.now(timezone.utc)
    run_id = started.strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:8]
    folder = ROOT / "data" / "raw" / run_id
    folder.mkdir(parents=True)
    path = folder / "ev_records.jsonl.gz"
    session = requests.Session()
    session.headers["User-Agent"] = "MLDS430-EV-FinalProject/1.0"
    session.mount("https://", HTTPAdapter(max_retries=Retry(
        total=4, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504]
    )))

    def get(url, **params):
        response = session.get(url, params=params, timeout=(15, 120))
        response.raise_for_status()
        return response.json()

    with session:
        before = get(METADATA).get("rowsUpdatedAt")
        expected = int(get(API, **{"$select": "count(*)"})[0]["count"])
        count = 0
        with gzip.open(path, "wt", encoding="utf-8") as output:
            # Explicit ordering makes pagination deterministic within a snapshot.
            while True:
                page = get(API, **{
                    "$limit": 10000, "$offset": count,
                    "$order": "dol_vehicle_id ASC, :id ASC",
                })
                if not page:
                    break
                for record in page:
                    output.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += len(page)
                print(f"Extracted {count:,} / {expected:,} records", flush=True)
        after = get(METADATA).get("rowsUpdatedAt")
    if before != after or count != expected or count == 0:
        raise RuntimeError("Source changed or extraction was incomplete; rerun before loading.")
    manifest = {
        "run_id": run_id, "api_url": API, "dataset_id": "f6w7-q2d2",
        "extracted_at_utc": started.isoformat(), "source_rows_updated_at": before,
        "source_row_count": expected, "extracted_row_count": count,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return path, manifest


def load(path, manifest, args):
    profiles = yaml.safe_load(args.profiles_file.expanduser().read_text())
    profile = profiles[args.profile]
    settings = profile["outputs"][profile["target"]]
    credentials = {key: settings[key] for key in ["account", "user", "warehouse", "role"]}
    if settings.get("private_key_path"):
        credentials["private_key_file"] = str(Path(settings["private_key_path"]).expanduser())
        if settings.get("private_key_passphrase"):
            credentials["private_key_file_pwd"] = settings["private_key_passphrase"]
    else:
        raise ValueError("A local key-pair dbt profile is required by this script.")
    database = identifier(args.database)
    schema = identifier(args.schema)
    table = f"{database}.{schema}.RAW_EV_REGISTRATIONS"
    with snowflake.connector.connect(**credentials) as connection:
        with connection.cursor() as cursor:
            cursor.execute(f"USE DATABASE {database}")
            cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            cursor.execute(f"USE SCHEMA {schema}")
            cursor.execute("CREATE TEMPORARY STAGE EV_LOAD_STAGE")
            file_uri = path.resolve().as_uri().replace("'", "''")
            cursor.execute(f"PUT '{file_uri}' @EV_LOAD_STAGE AUTO_COMPRESS=FALSE OVERWRITE=TRUE")
            cursor.execute("CREATE TEMPORARY TABLE EV_LOAD_BUFFER (RAW_RECORD VARIANT)")
            cursor.execute("""
                COPY INTO EV_LOAD_BUFFER FROM @EV_LOAD_STAGE
                FILE_FORMAT=(TYPE=JSON COMPRESSION=GZIP)
                ON_ERROR='ABORT_STATEMENT'
            """)
            cursor.execute("SELECT COUNT(*) FROM EV_LOAD_BUFFER")
            loaded = cursor.fetchone()[0]
            if loaded != manifest["extracted_row_count"]:
                raise RuntimeError(f"Row mismatch: extracted {manifest['extracted_row_count']}, loaded {loaded}")
            # Replace the project snapshot only after a complete load is verified.
            cursor.execute(f"""
                CREATE OR REPLACE TABLE {table} AS
                SELECT RAW_RECORD,
                       %s::VARCHAR AS SOURCE_DATASET_ID,
                       %s::VARCHAR AS EXTRACT_RUN_ID,
                       %s::TIMESTAMP_TZ AS EXTRACTED_AT,
                       CURRENT_TIMESTAMP() AS LOADED_AT
                FROM EV_LOAD_BUFFER
            """, (manifest["dataset_id"], manifest["run_id"], manifest["extracted_at_utc"]))
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            if cursor.fetchone()[0] != loaded:
                raise RuntimeError("Final table count does not match the extracted count.")
            manifest["snowflake_table"] = table
            manifest["loaded_row_count"] = loaded
            print(f"Verified {loaded:,} rows in {table}", flush=True)
    (path.parent / "manifest.json").write_text(json.dumps(manifest, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="ev_dbt_project")
    parser.add_argument("--profiles-file", type=Path, default=Path(os.environ.get("DBT_PROFILES_DIR", str(Path.home() / ".dbt"))) / "profiles.yml")
    parser.add_argument("--database", default=os.environ.get("EV_DATABASE", "DBT_DB"))
    parser.add_argument("--schema", default=os.environ.get("EV_RAW_SCHEMA", "RAW_EV"))
    parser.add_argument("--extract-only", action="store_true")
    args = parser.parse_args()
    path, manifest = extract()
    print(f"Raw snapshot: {path}", flush=True)
    if not args.extract_only:
        load(path, manifest, args)


if __name__ == "__main__":
    main()
