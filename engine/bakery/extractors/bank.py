"""Bank Deposit Extractor — writes :BankDeposit nodes directly to Neo4j.

Currently generates mock data. Replace with bank API (Plaid, etc.)
or manual CSV upload once access is available.
"""

import random
from datetime import date

from graph_db import run_write_batch

STORE_IDS = [f"store_{i:02d}" for i in range(1, 21)]


def extract_bank(target_date: date, data_dir: str = None) -> int:
    """Extract bank deposits for all stores and write to Neo4j. Returns record count."""

    # TODO: Replace with Plaid or bank CSV ingestion
    records = []
    for store_id in STORE_IDS:
        uber_net = round(random.uniform(150, 1200), 2)

        # 90% match Uber net, 10% discrepancy to test flagging
        if random.random() < 0.9:
            deposit = uber_net
        else:
            deposit = round(uber_net + random.uniform(-50, 50), 2)

        records.append({
            "store_id":      store_id,
            "date":          str(target_date),
            "deposit_amount": deposit,
            "source":        "uber_eats",
        })

    run_write_batch("""
        UNWIND $rows AS row
        MERGE (s:Store {store_id: row.store_id})
        MERGE (b:BankDeposit {store_id: row.store_id, date: row.date})
        SET b.deposit_amount = row.deposit_amount,
            b.source         = row.source,
            b.extracted_at   = datetime()
        MERGE (b)-[:FOR_STORE]->(s)
    """, records)

    return len(records)
