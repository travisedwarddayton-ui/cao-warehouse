"""POS Extractor — pulls daily sales data from the POS system.

Currently generates mock data. Replace with actual POS API integration
once credentials and endpoint details are available from Amy.
"""

import os
import random
from datetime import date

import pandas as pd


STORE_IDS = [f"store_{i:02d}" for i in range(1, 21)]


def extract_pos(target_date: date, data_dir: str) -> int:
    """Extract POS daily sales for all stores. Returns record count."""

    out_dir = os.path.join(data_dir, "pos")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with actual POS API call
    records = []
    for store_id in STORE_IDS:
        base_sales = random.uniform(2000, 8000)
        uber_gross = random.uniform(200, 1500)
        records.append({
            "store_id": store_id,
            "date": str(target_date),
            "gross_sales": round(base_sales, 2),
            "uber_gross_sales": round(uber_gross, 2),
            "transaction_count": random.randint(80, 300),
        })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
