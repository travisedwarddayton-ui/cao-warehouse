"""Rent Payment Extractor — writes :RentPayment nodes directly to Neo4j.

Currently generates mock data. Replace with Buildium API integration
once API credentials are confirmed with Carlos.

Simulates ~15% of tenants being late or unpaid each month.
"""

import random
from datetime import date

from graph_db import run_write_batch


# Monthly rent amounts by property_id
RENT_AMOUNTS = {
    "PROP-001": 1800.00,
    "PROP-002": 1850.00,
    "PROP-003": 2100.00,
    "PROP-004": 2100.00,
    "PROP-005": 1500.00,
    "PROP-006": 1600.00,
    "PROP-007": 2400.00,
    "PROP-008": 1950.00,
}

TENANT_PROPERTIES = [
    ("T001", "PROP-001"), ("T002", "PROP-002"), ("T003", "PROP-003"),
    ("T004", "PROP-004"), ("T005", "PROP-005"), ("T006", "PROP-005"),
    ("T007", "PROP-006"), ("T008", "PROP-006"), ("T009", "PROP-007"),
    ("T010", "PROP-007"), ("T011", "PROP-008"), ("T012", "PROP-008"),
]


def extract_rent_payments(target_date: date, data_dir: str = None) -> int:
    """Extract rent payments for the current month and write to Neo4j. Returns record count."""

    # TODO: Replace with Buildium API call
    month_str = target_date.strftime("%Y-%m")
    first_of_month = target_date.replace(day=1)
    day_of_month = target_date.day

    random.seed(f"{month_str}-rent")  # Deterministic per month

    ALWAYS_LATE = {"T003", "T010"}
    PARTIAL_PAYER = {"T008"}

    records = []
    for tenant_id, property_id in TENANT_PROPERTIES:
        amount_due = RENT_AMOUNTS[property_id]

        if tenant_id in ALWAYS_LATE:
            amount_paid = 0.00
            date_paid = None
            days_late = max(0, day_of_month - 1)
        elif tenant_id in PARTIAL_PAYER:
            amount_paid = round(amount_due * 0.5, 2)
            paid_day = min(5, day_of_month)
            date_paid = first_of_month.replace(day=paid_day).isoformat()
            days_late = max(0, paid_day - 1)
        else:
            roll = random.random()
            if roll < 0.08:
                amount_paid = 0.00
                date_paid = None
                days_late = max(0, day_of_month - 1)
            elif roll < 0.15:
                paid_day = random.randint(4, min(day_of_month, 28))
                date_paid = first_of_month.replace(day=paid_day).isoformat()
                amount_paid = amount_due
                days_late = paid_day - 1
            else:
                date_paid = first_of_month.isoformat()
                amount_paid = amount_due
                days_late = 0

        records.append({
            "tenant_id":   tenant_id,
            "property_id": property_id,
            "month":       month_str,
            "amount_due":  amount_due,
            "amount_paid": amount_paid,
            "date_paid":   date_paid,
            "days_late":   days_late,
        })

    run_write_batch("""
        UNWIND $rows AS row
        MERGE (rp:RentPayment {tenant_id: row.tenant_id, month: row.month})
        SET rp.amount_due  = row.amount_due,
            rp.amount_paid = row.amount_paid,
            rp.date_paid   = row.date_paid,
            rp.days_late   = row.days_late,
            rp.extracted_at = datetime()
        WITH rp, row
        MERGE (t:Tenant {tenant_id: row.tenant_id})
        MERGE (p:Property {property_id: row.property_id})
        MERGE (rp)-[:BY_TENANT]->(t)
        MERGE (rp)-[:FOR_PROPERTY]->(p)
    """, records)

    return len(records)
