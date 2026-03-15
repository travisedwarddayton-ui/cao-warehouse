"""DuckDB-based bakery reconciliation.

Two distinct operations per Amy's description:
1. POS → R365 approval: compare POS net sales vs R365 imported amount.
   Match → auto-approve. Delta → flag for Amy.
2. Uber Eats → R365 journal entry: calculate net from Uber's gross minus
   commission, ads, marketing. Generate the journal entry for R365.
"""

import os
from datetime import date

import duckdb
import pandas as pd


# Task 1: POS vs R365 import comparison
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

# Task 2: Uber Eats net calculation for R365 journal entry
UBER_JOURNAL_SQL = """
SELECT
    u.store_id,
    u.date as target_date,
    u.gross as uber_gross,
    u.commission,
    u.ads,
    u.marketing,
    u.net as uber_net,
    -- Journal entry line items for R365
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
    """Compare POS net sales vs R365 imported. Returns approval/flag per store."""

    pos_path = os.path.join(data_dir, "pos", f"{target_date}.parquet")
    # R365 import data — currently simulated from POS with occasional mismatches
    r365_path = os.path.join(data_dir, "r365", f"{target_date}.parquet")

    if not os.path.exists(pos_path):
        raise FileNotFoundError(f"POS data not found for {target_date}")

    con = duckdb.connect()
    con.execute(f"CREATE VIEW pos_sales AS SELECT * FROM '{pos_path}'")

    # If R365 data exists, use it. Otherwise simulate from POS.
    if os.path.exists(r365_path):
        con.execute(f"CREATE VIEW r365_imports AS SELECT * FROM '{r365_path}'")
    else:
        # Simulate R365 imports — 90% match POS exactly, 10% have small variances
        con.execute(f"""
            CREATE VIEW r365_imports AS
            SELECT
                store_id,
                date,
                CASE
                    WHEN random() < 0.9 THEN gross_sales
                    ELSE ROUND(gross_sales + (random() * 100 - 50), 2)
                END as imported_net_sales
            FROM '{pos_path}'
        """)

    sql = POS_R365_SQL.format(threshold=threshold)
    results = con.execute(sql).fetchdf()

    # Write results
    out_dir = os.path.join(data_dir, "pos_r365_reconciliation")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")
    results.to_parquet(out_path, index=False)

    con.close()
    return results.to_dict(orient="records")


def generate_uber_journal_entries(
    target_date: date,
    data_dir: str,
) -> list[dict]:
    """Calculate Uber Eats net and generate R365 journal entries."""

    uber_path = os.path.join(data_dir, "uber", f"{target_date}.parquet")

    if not os.path.exists(uber_path):
        raise FileNotFoundError(f"Uber Eats data not found for {target_date}")

    con = duckdb.connect()
    con.execute(f"CREATE VIEW uber_transactions AS SELECT * FROM '{uber_path}'")

    results = con.execute(UBER_JOURNAL_SQL).fetchdf()

    # Write journal entries
    out_dir = os.path.join(data_dir, "uber_journal_entries")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")
    results.to_parquet(out_path, index=False)

    con.close()
    return results.to_dict(orient="records")
