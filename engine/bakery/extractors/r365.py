"""Restaurant 365 Extractor — pulls imported daily sales from R365.

Currently generates mock data. Replace with R365 API integration
once credentials are available from Amy.

R365 imports POS data daily. 90% of the time the imported net sales
match POS exactly. ~10% have variances from unrecognized entries,
post-import voids, or sync timing issues.
"""

import os
import random
from datetime import date

import duckdb
import pandas as pd


def extract_r365(target_date: date, data_dir: str) -> int:
    """Extract R365 imported sales for all stores. Returns record count."""

    pos_path = os.path.join(data_dir, "pos", f"{target_date}.parquet")
    out_dir = os.path.join(data_dir, "r365")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    if not os.path.exists(pos_path):
        raise FileNotFoundError(f"POS data must be extracted first for {target_date}")

    # TODO: Replace with R365 API call
    # e.g. response = httpx.get(f"{R365_API_URL}/imports?date={target_date}")
    con = duckdb.connect()
    pos_data = con.execute(
        f"SELECT store_id, date, gross_sales FROM '{pos_path}'"
    ).fetchall()
    con.close()

    records = []
    for store_id, dt, gross_sales in pos_data:
        # 90% match POS exactly, 10% have variance (Amy's description)
        if random.random() < 0.9:
            imported = gross_sales
        else:
            imported = round(gross_sales + random.uniform(-50, 50), 2)

        records.append({
            "store_id": store_id,
            "date": dt,
            "imported_net_sales": imported,
            "import_status": "pending_approval",
        })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
