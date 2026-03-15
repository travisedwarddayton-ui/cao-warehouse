"""DuckDB-based bakery reconciliation.

All data lives in parquet. Reconciliation is pure SQL over parquet files.

Task 1: POS vs R365 — compare POS net sales parquet against R365 import parquet.
Task 2: Uber Eats journal entries — read Uber parquet, calculate net, write journal entries.
"""

import os
from datetime import date

import duckdb
import pandas as pd


POS_R365_SQL = """
SELECT
    p.store_id,
    p.date as target_date,
    p.gross_sales as pos_net_sales,
    r.imported_net_sales as r365_imported,
    ROUND(p.gross_sales - r.imported_net_sales, 2) as delta,
    CASE
        WHEN ABS(p.gross_sales - r.imported_net_sales) <= {threshold}
        THEN 'approved'
        ELSE 'flagged'
    END as status
FROM pos_sales p
JOIN r365_imports r ON p.store_id = r.store_id
ORDER BY p.store_id
"""

UBER_JOURNAL_SQL = """
SELECT
    u.store_id,
    u.date as target_date,
    u.gross as uber_gross,
    u.commission,
    u.ads,
    u.marketing,
    u.net as uber_net,
    u.gross as debit_uber_receivable,
    u.commission as credit_commission_expense,
    u.ads as credit_ads_expense,
    u.marketing as credit_marketing_expense,
    u.net as credit_cash
FROM uber_transactions u
ORDER BY u.store_id
"""


def reconcile_pos_r365(
    target_date: date,
    data_dir: str,
    threshold: float = 0.0,
) -> list[dict]:
    """Read POS + R365 parquet files, compare in DuckDB, write results to parquet."""

    pos_path = os.path.join(data_dir, "pos", f"{target_date}.parquet")
    r365_path = os.path.join(data_dir, "r365", f"{target_date}.parquet")

    if not os.path.exists(pos_path):
        raise FileNotFoundError(f"POS data not found for {target_date}")
    if not os.path.exists(r365_path):
        raise FileNotFoundError(f"R365 data not found for {target_date}")

    con = duckdb.connect()
    con.execute(f"CREATE VIEW pos_sales AS SELECT * FROM '{pos_path}'")
    con.execute(f"CREATE VIEW r365_imports AS SELECT * FROM '{r365_path}'")

    sql = POS_R365_SQL.format(threshold=threshold)
    results = con.execute(sql).fetchdf()

    out_dir = os.path.join(data_dir, "pos_r365_reconciliation")
    os.makedirs(out_dir, exist_ok=True)
    results.to_parquet(os.path.join(out_dir, f"{target_date}.parquet"), index=False)

    con.close()
    return results.to_dict(orient="records")


def generate_uber_journal_entries(
    target_date: date,
    data_dir: str,
) -> list[dict]:
    """Read Uber parquet, calculate net, write journal entries to parquet."""

    uber_path = os.path.join(data_dir, "uber", f"{target_date}.parquet")

    if not os.path.exists(uber_path):
        raise FileNotFoundError(f"Uber Eats data not found for {target_date}")

    con = duckdb.connect()
    con.execute(f"CREATE VIEW uber_transactions AS SELECT * FROM '{uber_path}'")

    results = con.execute(UBER_JOURNAL_SQL).fetchdf()

    out_dir = os.path.join(data_dir, "uber_journal_entries")
    os.makedirs(out_dir, exist_ok=True)
    results.to_parquet(os.path.join(out_dir, f"{target_date}.parquet"), index=False)

    con.close()
    return results.to_dict(orient="records")
