"""Bank Deposit Extractor — pulls actual deposit amounts for reconciliation.

Currently generates mock data. Replace with bank API (Plaid, etc.)
or manual CSV upload once access is available.
"""

import os
import random
from datetime import date

import duckdb
import pandas as pd


STORE_IDS = [f"store_{i:02d}" for i in range(1, 21)]


def extract_bank(target_date: date, data_dir: str) -> int:
    """Extract bank deposits for all stores. Returns record count."""

    uber_path = os.path.join(data_dir, "uber", f"{target_date}.parquet")

    out_dir = os.path.join(data_dir, "bank")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    records = []
    if os.path.exists(uber_path):
        con = duckdb.connect()
        uber_data = con.execute(
            f"SELECT store_id, net FROM '{uber_path}'"
        ).fetchall()
        con.close()

        for store_id, uber_net in uber_data:
            # 90% match, 10% discrepancy to test flagging
            if random.random() < 0.9:
                deposit = uber_net
            else:
                deposit = round(uber_net + random.uniform(-50, 50), 2)

            records.append({
                "store_id": store_id,
                "date": str(target_date),
                "deposit_amount": deposit,
                "source": "uber_eats",
            })
    else:
        for store_id in STORE_IDS:
            records.append({
                "store_id": store_id,
                "date": str(target_date),
                "deposit_amount": round(random.uniform(150, 1200), 2),
                "source": "uber_eats",
            })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
