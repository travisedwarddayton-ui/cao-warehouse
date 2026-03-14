"""Deposit validation — matches ATH Movil deposits against player accounts.

Rules (from Carlos):
- Phone number on deposit MUST match phone number on player account
- If mismatch (e.g. Amy depositing for Travis) -> hold and flag for manual review
- If player account is suspended -> flag
- If match -> auto-credit
"""

import os
from datetime import date

import duckdb
import pandas as pd


VALIDATION_SQL = """
SELECT
    d.deposit_id,
    d.timestamp,
    d.depositor_name,
    d.depositor_phone,
    d.amount,
    p.player_id,
    p.name as account_name,
    p.phone as account_phone,
    p.status as account_status,
    p.balance as current_balance,
    -- Validation
    CASE WHEN p.player_id IS NOT NULL THEN true ELSE false END as phone_match,
    CASE WHEN p.status = 'suspended' THEN true ELSE false END as account_suspended,
    -- Decision
    CASE
        WHEN p.player_id IS NULL THEN 'flagged_no_match'
        WHEN p.status = 'suspended' THEN 'flagged_suspended'
        ELSE 'auto_credit'
    END as decision,
    -- New balance after credit (only for auto_credit)
    CASE
        WHEN p.player_id IS NOT NULL AND p.status = 'active'
        THEN p.balance + d.amount
        ELSE NULL
    END as new_balance
FROM deposits d
LEFT JOIN players p ON d.depositor_phone = p.phone
ORDER BY d.timestamp
"""


def validate_deposits(
    target_date: date,
    data_dir: str,
) -> list[dict]:
    """Validate deposits against player accounts. Returns list of result dicts."""

    deposits_path = os.path.join(data_dir, "deposits", f"{target_date}.parquet")
    players_path = os.path.join(data_dir, "players", f"{target_date}.parquet")

    if not os.path.exists(deposits_path):
        raise FileNotFoundError(f"No deposit data for {target_date}")
    if not os.path.exists(players_path):
        raise FileNotFoundError(f"No player data for {target_date}")

    con = duckdb.connect()
    con.execute(f"CREATE VIEW deposits AS SELECT * FROM '{deposits_path}'")
    con.execute(f"CREATE VIEW players AS SELECT * FROM '{players_path}'")

    results = con.execute(VALIDATION_SQL).fetchdf()

    # Write results to parquet
    results_dir = os.path.join(data_dir, "validations")
    os.makedirs(results_dir, exist_ok=True)
    results_path = os.path.join(results_dir, f"{target_date}.parquet")
    results.to_parquet(results_path, index=False)

    con.close()

    return results.to_dict(orient="records")
