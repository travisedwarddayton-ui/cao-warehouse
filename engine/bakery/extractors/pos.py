"""POS Extractor — writes :PosRecord nodes directly to Neo4j.

Generates mock data until real POS API credentials are available.
Each record: (:PosRecord {store_id, date, gross_sales, uber_gross_sales, transaction_count})
             -[:FOR_STORE]->(:Store)
"""

import random
from datetime import date

from graph_db import run_write_batch

STORE_IDS = [f"store_{i:02d}" for i in range(1, 21)]


def extract_pos(target_date: date, data_dir: str = None) -> int:
    """Extract POS daily sales for all stores and write to Neo4j. Returns record count."""

    # TODO: Replace with actual POS API call
    records = []
    for store_id in STORE_IDS:
        records.append({
            "store_id":          store_id,
            "date":              str(target_date),
            "gross_sales":       round(random.uniform(2000, 8000), 2),
            "uber_gross_sales":  round(random.uniform(200, 1500), 2),
            "transaction_count": random.randint(80, 300),
        })

    run_write_batch("""
        UNWIND $rows AS row
        MERGE (s:Store {store_id: row.store_id})
        MERGE (p:PosRecord {store_id: row.store_id, date: row.date})
        SET p.gross_sales       = row.gross_sales,
            p.uber_gross_sales  = row.uber_gross_sales,
            p.transaction_count = row.transaction_count,
            p.extracted_at      = datetime()
        MERGE (p)-[:FOR_STORE]->(s)
    """, records)

    return len(records)
