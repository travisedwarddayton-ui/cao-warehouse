"""Rent payment checker -- identifies late/unpaid tenants and escalation level.

Rules (from Carlos):
- Rent is due on the 1st of each month
- Day 3+: Send payment reminder to tenant
- Day 5+: Notify Carlos, Amy, and Joon
- Day 7+: Issue 3-day notice warning
- Day 14+: Escalate to eviction process

Uses DuckDB in-memory to query parquet files.
"""

import os
from datetime import date

import duckdb
import pandas as pd


RENT_CHECK_SQL = """
SELECT
    rp.tenant_id,
    rp.property_id,
    rp.month,
    rp.amount_due,
    rp.amount_paid,
    rp.date_paid,
    rp.days_late,
    t.name as tenant_name,
    t.phone as tenant_phone,
    t.email as tenant_email,
    p.address,
    p.unit_number,
    p.owner,
    rp.amount_due - rp.amount_paid as balance_owed,
    -- Escalation level
    CASE
        WHEN rp.amount_paid >= rp.amount_due THEN 'paid'
        WHEN rp.days_late >= 14 THEN 'eviction'
        WHEN rp.days_late >= 7 THEN '3_day_notice'
        WHEN rp.days_late >= 5 THEN 'notify_team'
        WHEN rp.days_late >= 3 THEN 'reminder'
        ELSE 'grace_period'
    END as alert_type,
    -- Channel
    CASE
        WHEN rp.days_late >= 7 THEN 'email+sms+call'
        WHEN rp.days_late >= 5 THEN 'email+sms'
        WHEN rp.days_late >= 3 THEN 'email'
        ELSE 'none'
    END as channel
FROM rent_payments rp
JOIN tenants t ON rp.tenant_id = t.tenant_id
JOIN properties p ON rp.property_id = p.property_id
WHERE rp.amount_paid < rp.amount_due
ORDER BY rp.days_late DESC, rp.amount_due - rp.amount_paid DESC
"""


def check_rent_payments(
    target_date: date,
    data_dir: str,
) -> list[dict]:
    """Check rent payments and generate alerts for late/unpaid. Returns list of alert dicts."""

    payments_path = os.path.join(data_dir, "rent_payments", f"{target_date}.parquet")
    tenants_path = os.path.join(data_dir, "tenants", f"{target_date}.parquet")
    properties_path = os.path.join(data_dir, "properties", f"{target_date}.parquet")

    if not os.path.exists(payments_path):
        raise FileNotFoundError(f"No rent payment data for {target_date}")
    if not os.path.exists(tenants_path):
        raise FileNotFoundError(f"No tenant data for {target_date}")
    if not os.path.exists(properties_path):
        raise FileNotFoundError(f"No property data for {target_date}")

    con = duckdb.connect()
    con.execute(f"CREATE VIEW rent_payments AS SELECT * FROM '{payments_path}'")
    con.execute(f"CREATE VIEW tenants AS SELECT * FROM '{tenants_path}'")
    con.execute(f"CREATE VIEW properties AS SELECT * FROM '{properties_path}'")

    results = con.execute(RENT_CHECK_SQL).fetchdf()

    # Write results to parquet
    alerts_dir = os.path.join(data_dir, "payment_alerts")
    os.makedirs(alerts_dir, exist_ok=True)
    alerts_path = os.path.join(alerts_dir, f"{target_date}.parquet")
    results.to_parquet(alerts_path, index=False)

    con.close()

    return results.to_dict(orient="records")
