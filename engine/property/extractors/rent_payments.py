"""Rent Payment Extractor -- pulls rent payment data from Buildium.

Currently generates mock data. Replace with Buildium API integration
once API credentials are confirmed with Carlos.

Simulates ~15% of tenants being late or unpaid each month.
"""

import os
import random
from datetime import date, timedelta

import pandas as pd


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

# Tenant-property mappings
TENANT_PROPERTIES = [
    ("T001", "PROP-001"),
    ("T002", "PROP-002"),
    ("T003", "PROP-003"),
    ("T004", "PROP-004"),
    ("T005", "PROP-005"),
    ("T006", "PROP-005"),
    ("T007", "PROP-006"),
    ("T008", "PROP-006"),
    ("T009", "PROP-007"),
    ("T010", "PROP-007"),
    ("T011", "PROP-008"),
    ("T012", "PROP-008"),
]


def extract_rent_payments(target_date: date, data_dir: str) -> int:
    """Extract rent payments for the current month. Returns record count."""

    out_dir = os.path.join(data_dir, "rent_payments")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with Buildium API call
    month_str = target_date.strftime("%Y-%m")
    first_of_month = target_date.replace(day=1)
    day_of_month = target_date.day

    random.seed(f"{month_str}-rent")  # Deterministic per month

    # Hardcode chronic late payers for realistic demo data
    ALWAYS_LATE = {"T003", "T010"}  # ~15% of 12 tenants
    PARTIAL_PAYER = {"T008"}

    records = []
    for tenant_id, property_id in TENANT_PROPERTIES:
        amount_due = RENT_AMOUNTS[property_id]

        if tenant_id in ALWAYS_LATE:
            # Unpaid -- no payment yet
            amount_paid = 0.00
            date_paid = None
            days_late = max(0, day_of_month - 1)  # Due on 1st
        elif tenant_id in PARTIAL_PAYER:
            # Partial payment
            amount_paid = round(amount_due * 0.5, 2)
            paid_day = min(5, day_of_month)
            date_paid = first_of_month.replace(day=paid_day).isoformat()
            days_late = max(0, paid_day - 1)
        else:
            # Decide payment status from random roll
            roll = random.random()
            if roll < 0.08:
                # Unpaid -- no payment yet
                amount_paid = 0.00
                date_paid = None
                days_late = max(0, day_of_month - 1)  # Due on 1st
            elif roll < 0.15:
                # Late but paid
                paid_day = random.randint(4, min(day_of_month, 28))
                date_paid = first_of_month.replace(day=paid_day).isoformat()
                amount_paid = amount_due
                days_late = paid_day - 1
            else:
                # On time
                paid_day = 1
                date_paid = first_of_month.replace(day=paid_day).isoformat()
                amount_paid = amount_due
                days_late = 0

        records.append({
            "tenant_id": tenant_id,
            "property_id": property_id,
            "month": month_str,
            "amount_due": amount_due,
            "amount_paid": amount_paid,
            "date_paid": date_paid,
            "days_late": days_late,
        })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
