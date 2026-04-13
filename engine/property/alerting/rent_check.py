"""Rent payment checker — Cypher, no DuckDB.

Traverses (:RentPayment)-[:FOR_TENANT]->(:Tenant)-[:RENTS]->(:Property)
and applies Carlos's escalation rules:

  Day 3+:  reminder (email)
  Day 5+:  notify_team (email + sms)
  Day 7+:  3_day_notice (email + sms + call)
  Day 14+: eviction
"""

from datetime import date
import logging

from graph_db import run_query, run_write

logger = logging.getLogger(__name__)


def check_rent_payments(target_month: str = None) -> list[dict]:
    """Find delinquent tenants and compute escalation level.

    target_month: 'YYYY-MM' string (defaults to current month).
    Creates :Alert nodes for each delinquent payment.
    Returns list of alert dicts ordered by severity.
    """
    if target_month is None:
        from datetime import datetime
        target_month = datetime.utcnow().strftime("%Y-%m")

    results = run_query("""
        MATCH (rp:RentPayment {month: $month})-[:FOR_TENANT]->(t:Tenant)-[:RENTS]->(p:Property)
        WHERE rp.amount_paid < rp.amount_due
        WITH rp, t, p,
             rp.amount_due - rp.amount_paid AS balance_owed,
             CASE
               WHEN rp.amount_paid >= rp.amount_due THEN 'paid'
               WHEN rp.days_late >= 14             THEN 'eviction'
               WHEN rp.days_late >= 7              THEN '3_day_notice'
               WHEN rp.days_late >= 5              THEN 'notify_team'
               WHEN rp.days_late >= 3              THEN 'reminder'
               ELSE                                     'grace_period'
             END AS alert_type,
             CASE
               WHEN rp.days_late >= 7 THEN 'email+sms+call'
               WHEN rp.days_late >= 5 THEN 'email+sms'
               WHEN rp.days_late >= 3 THEN 'email'
               ELSE                        'none'
             END AS channel
        // Persist alert node
        MERGE (a:Alert {tenant_id: t.tenant_id, month: $month})
        SET a.alert_type   = alert_type,
            a.channel      = channel,
            a.balance_owed = balance_owed,
            a.days_late    = rp.days_late,
            a.checked_at   = datetime()
        MERGE (a)-[:FOR_TENANT]->(t)
        MERGE (a)-[:FOR_PROPERTY]->(p)
        RETURN
            t.tenant_id    AS tenant_id,
            p.property_id  AS property_id,
            rp.month       AS month,
            rp.amount_due  AS amount_due,
            rp.amount_paid AS amount_paid,
            rp.date_paid   AS date_paid,
            rp.days_late   AS days_late,
            t.name         AS tenant_name,
            t.phone        AS tenant_phone,
            t.email        AS tenant_email,
            p.address, p.unit_number, p.owner,
            balance_owed, alert_type, channel
        ORDER BY rp.days_late DESC, balance_owed DESC
    """, {"month": target_month})

    eviction_count = sum(1 for r in results if r["alert_type"] == "eviction")
    logger.info(f"Rent check {target_month}: {len(results)} delinquent "
                f"({eviction_count} eviction-level)")
    return results
