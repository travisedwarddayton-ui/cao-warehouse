"""Uber Eats Extractor — writes :UberRecord nodes directly to Neo4j.

Currently generates mock data. Replace with Uber Eats Merchant API
or email-based CSV extraction once access is available.
"""

import random
from datetime import date

from graph_db import run_write_batch

STORE_IDS = [f"store_{i:02d}" for i in range(1, 21)]

COMMISSION_RATE = 0.15
ADS_RATE_RANGE = (0.02, 0.08)
MARKETING_RATE_RANGE = (0.01, 0.05)


def extract_uber_eats(target_date: date, data_dir: str = None) -> int:
    """Extract Uber Eats transaction breakdown for all stores and write to Neo4j. Returns record count."""

    # TODO: Replace with Uber Eats Merchant API call or email CSV parsing
    records = []
    for store_id in STORE_IDS:
        gross = round(random.uniform(200, 1500), 2)
        commission = round(gross * COMMISSION_RATE, 2)
        ads = round(gross * random.uniform(*ADS_RATE_RANGE), 2)
        marketing = round(gross * random.uniform(*MARKETING_RATE_RANGE), 2)
        net = round(gross - commission - ads - marketing, 2)

        records.append({
            "store_id":   store_id,
            "date":       str(target_date),
            "gross":      gross,
            "commission": commission,
            "ads":        ads,
            "marketing":  marketing,
            "net":        net,
        })

    run_write_batch("""
        UNWIND $rows AS row
        MERGE (s:Store {store_id: row.store_id})
        MERGE (u:UberRecord {store_id: row.store_id, date: row.date})
        SET u.gross      = row.gross,
            u.commission = row.commission,
            u.ads        = row.ads,
            u.marketing  = row.marketing,
            u.net        = row.net,
            u.extracted_at = datetime()
        MERGE (u)-[:FOR_STORE]->(s)
    """, records)

    return len(records)
