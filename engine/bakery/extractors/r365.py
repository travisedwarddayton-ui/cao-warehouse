"""Restaurant 365 Extractor — writes :R365Record nodes directly to Neo4j.

Currently generates mock data. Replace with R365 API integration
once credentials are available from Amy.

R365 imports POS data daily. 90% of the time the imported net sales
match POS exactly. ~10% have variances from unrecognized entries,
post-import voids, or sync timing issues.
"""

import random
from datetime import date

from graph_db import run_write_batch

STORE_IDS = [f"store_{i:02d}" for i in range(1, 21)]


def extract_r365(target_date: date, data_dir: str = None) -> int:
    """Extract R365 imported sales for all stores and write to Neo4j. Returns record count."""

    # TODO: Replace with R365 API call
    # e.g. response = httpx.get(f"{R365_API_URL}/imports?date={target_date}")
    records = []
    for store_id in STORE_IDS:
        gross_sales = round(random.uniform(2000, 8000), 2)

        # 90% match POS exactly, 10% have variance (Amy's description)
        if random.random() < 0.9:
            imported = gross_sales
        else:
            imported = round(gross_sales + random.uniform(-50, 50), 2)

        records.append({
            "store_id":          store_id,
            "date":              str(target_date),
            "imported_net_sales": imported,
            "status":            "pending_approval",
        })

    run_write_batch("""
        UNWIND $rows AS row
        MERGE (s:Store {store_id: row.store_id})
        MERGE (r:R365Record {store_id: row.store_id, date: row.date})
        SET r.imported_net_sales = row.imported_net_sales,
            r.status             = row.status,
            r.extracted_at       = datetime()
        MERGE (r)-[:FOR_STORE]->(s)
    """, records)

    return len(records)
