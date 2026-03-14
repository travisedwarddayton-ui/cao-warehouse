"""Launch DuckDB UI with per-LOB schemas. Auto-refreshes views every 30s."""

import duckdb
import os
import glob
import time

DATA_DIR = "./data"
DB_PATH = "./data/warehouse.duckdb"
REFRESH_INTERVAL = 30  # seconds

con = duckdb.connect(DB_PATH)
con.install_extension("ui")
con.load_extension("ui")


def refresh_views():
    """Scan data directory, create/update schemas and views for each LOB."""
    # Drop stale top-level views from previous runs
    for row in con.sql("SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'").fetchall():
        con.sql(f"DROP VIEW IF EXISTS {row[0]}")

    active_views = set()

    for lob in sorted(os.listdir(DATA_DIR)):
        lob_path = os.path.join(DATA_DIR, lob)
        if not os.path.isdir(lob_path) or lob.startswith("."):
            continue

        con.sql(f"CREATE SCHEMA IF NOT EXISTS {lob}")

        for source in sorted(os.listdir(lob_path)):
            source_path = os.path.join(lob_path, source)
            if not os.path.isdir(source_path):
                continue
            parquet_files = glob.glob(os.path.join(source_path, "*.parquet"))
            if not parquet_files:
                continue

            active_views.add((lob, source))
            try:
                con.sql(f"CREATE OR REPLACE VIEW {lob}.{source} AS SELECT * FROM '{source_path}/*.parquet'")
            except Exception:
                pass

    return active_views


# Initial scan
views = refresh_views()
for lob, source in sorted(views):
    print(f"  {lob}.{source}")

print("\nStarting DuckDB UI (auto-refreshes every 30s)...")
con.sql("CALL start_ui()")

try:
    while True:
        time.sleep(REFRESH_INTERVAL)
        new_views = refresh_views()
        added = new_views - views
        if added:
            for lob, source in sorted(added):
                print(f"  + {lob}.{source}")
            views = new_views
except KeyboardInterrupt:
    print("\nShutting down.")
