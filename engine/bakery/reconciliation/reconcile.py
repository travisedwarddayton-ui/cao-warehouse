"""DuckDB-based reconciliation engine.

Reads POS, Uber Eats, and Bank parquet files for a given date.
Compares values, flags mismatches, writes results to parquet.
"""

import os
from datetime import date

import duckdb


RECONCILIATION_SQL = """
SELECT
    p.store_id,
    p.date as target_date,
    p.gross_sales as pos_gross,
    p.gross_sales as r365_imported,
    u.gross as uber_gross,
    (u.commission + u.ads + u.marketing) as uber_deductions,
    u.net as uber_net,
    b.deposit_amount as bank_deposit,
    -- POS to R365 match (simulated: POS always matches R365 import for now)
    CASE
        WHEN ABS(p.gross_sales - p.gross_sales) <= {threshold}
        THEN true ELSE false
    END as pos_r365_match,
    -- Uber net to bank deposit match
    CASE
        WHEN b.deposit_amount IS NULL THEN NULL
        WHEN ABS(u.net - b.deposit_amount) <= {threshold}
        THEN true ELSE false
    END as uber_bank_match,
    -- Deltas
    ROUND(p.gross_sales - p.gross_sales, 2) as pos_r365_delta,
    CASE
        WHEN b.deposit_amount IS NULL THEN NULL
        ELSE ROUND(u.net - b.deposit_amount, 2)
    END as uber_bank_delta
FROM pos_sales p
LEFT JOIN uber_transactions u ON p.store_id = u.store_id
LEFT JOIN bank_deposits b ON p.store_id = b.store_id
ORDER BY p.store_id
"""


def run_reconciliation(
    target_date: date,
    data_dir: str,
    threshold: float = 0.0,
) -> list[dict]:
    """Run reconciliation for a given date. Returns list of result dicts."""

    pos_path = os.path.join(data_dir, "pos", f"{target_date}.parquet")
    uber_path = os.path.join(data_dir, "uber", f"{target_date}.parquet")
    bank_path = os.path.join(data_dir, "bank", f"{target_date}.parquet")

    con = duckdb.connect()

    # Register parquet files as views
    if os.path.exists(pos_path):
        con.execute(f"CREATE VIEW pos_sales AS SELECT * FROM '{pos_path}'")
    else:
        raise FileNotFoundError(f"POS data not found for {target_date}")

    if os.path.exists(uber_path):
        con.execute(f"CREATE VIEW uber_transactions AS SELECT * FROM '{uber_path}'")
    else:
        con.execute("""
            CREATE VIEW uber_transactions AS
            SELECT NULL as store_id, NULL as date, NULL as gross,
                   NULL as commission, NULL as ads, NULL as marketing, NULL as net
            WHERE false
        """)

    if os.path.exists(bank_path):
        con.execute(f"CREATE VIEW bank_deposits AS SELECT * FROM '{bank_path}'")
    else:
        con.execute("""
            CREATE VIEW bank_deposits AS
            SELECT NULL as store_id, NULL as date, NULL as deposit_amount, NULL as source
            WHERE false
        """)

    # Run reconciliation
    sql = RECONCILIATION_SQL.format(threshold=threshold)
    results = con.execute(sql).fetchdf()

    # Write results to parquet
    results_dir = os.path.join(data_dir, "reconciliation")
    os.makedirs(results_dir, exist_ok=True)
    results_path = os.path.join(results_dir, f"{target_date}.parquet")
    con.execute(f"COPY results TO '{results_path}' (FORMAT PARQUET)")

    con.close()

    return results.to_dict(orient="records")
