"""Uber Eats Extractor — pulls commission, ads, marketing, and net settlement.

Currently generates mock data. Replace with Uber Eats Merchant API
or email-based CSV extraction once access is available.
"""

import os
import random
from datetime import date

import duckdb
import pandas as pd


STORE_IDS = [f"store_{i:02d}" for i in range(1, 21)]

COMMISSION_RATE = 0.15
ADS_RATE_RANGE = (0.02, 0.08)
MARKETING_RATE_RANGE = (0.01, 0.05)


def extract_uber_eats(target_date: date, data_dir: str) -> int:
    """Extract Uber Eats transaction breakdown for all stores. Returns record count."""

    pos_path = os.path.join(data_dir, "pos", f"{target_date}.parquet")

    out_dir = os.path.join(data_dir, "uber")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    if os.path.exists(pos_path):
        con = duckdb.connect()
        pos_data = con.execute(
            f"SELECT store_id, uber_gross_sales FROM '{pos_path}'"
        ).fetchall()
        con.close()
    else:
        pos_data = [(sid, round(random.uniform(200, 1500), 2)) for sid in STORE_IDS]

    records = []
    for store_id, gross in pos_data:
        commission = round(gross * COMMISSION_RATE, 2)
        ads = round(gross * random.uniform(*ADS_RATE_RANGE), 2)
        marketing = round(gross * random.uniform(*MARKETING_RATE_RANGE), 2)
        net = round(gross - commission - ads - marketing, 2)
        records.append({
            "store_id": store_id,
            "date": str(target_date),
            "gross": round(gross, 2),
            "commission": commission,
            "ads": ads,
            "marketing": marketing,
            "net": net,
        })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
