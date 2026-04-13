"""Bakery reconciliation — pure Cypher, no DuckDB.

Reads :PosRecord and :R365Record nodes from Neo4j,
computes POS-vs-R365 delta, creates :Reconciliation nodes.

Also computes :JournalEntry nodes for Uber Eats settlements.
"""

from datetime import date
import logging

from graph_db import run_query, run_write_batch

logger = logging.getLogger(__name__)


def reconcile_pos_r365(target_date: date, threshold: float = 0.0) -> list[dict]:
    """Compare POS gross sales vs R365 imported net sales for every store on target_date.

    Creates :Reconciliation nodes with status='approved' or 'flagged'.
    Returns list of result dicts.
    """
    results = run_query("""
        MATCH (p:PosRecord {date: $date})-[:FOR_STORE]->(s:Store)
        MATCH (r:R365Record {date: $date})-[:FOR_STORE]->(s)
        WITH s, p, r,
             round(p.gross_sales - r.imported_net_sales, 2) AS delta
        MERGE (rec:Reconciliation {store_id: s.store_id, date: $date})
        SET rec.pos_net_sales   = p.gross_sales,
            rec.r365_imported   = r.imported_net_sales,
            rec.delta           = delta,
            rec.threshold       = $threshold,
            rec.status          = CASE WHEN abs(delta) <= $threshold THEN 'approved' ELSE 'flagged' END,
            rec.reconciled_at   = datetime()
        MERGE (rec)-[:FOR_STORE]->(s)
        RETURN
            s.store_id          AS store_id,
            $date               AS target_date,
            p.gross_sales       AS pos_net_sales,
            r.imported_net_sales AS r365_imported,
            delta,
            rec.status          AS status
        ORDER BY s.store_id
    """, {"date": str(target_date), "threshold": threshold})

    logger.info(f"Reconciled {len(results)} stores for {target_date}: "
                f"{sum(1 for r in results if r['status']=='approved')} approved, "
                f"{sum(1 for r in results if r['status']=='flagged')} flagged")
    return results


def generate_uber_journal_entries(target_date: date) -> list[dict]:
    """Compute Uber Eats journal entries from :UberRecord nodes.

    Creates :JournalEntry nodes. Returns list of entry dicts.
    """
    results = run_query("""
        MATCH (u:UberRecord {date: $date})-[:FOR_STORE]->(s:Store)
        MERGE (je:JournalEntry {store_id: s.store_id, date: $date})
        SET je.uber_gross                  = u.gross,
            je.commission                  = u.commission,
            je.ads                         = u.ads,
            je.marketing                   = u.marketing,
            je.uber_net                    = u.net,
            je.debit_uber_receivable       = u.gross,
            je.credit_commission_expense   = u.commission,
            je.credit_ads_expense          = u.ads,
            je.credit_marketing_expense    = u.marketing,
            je.credit_cash                 = u.net,
            je.generated_at                = datetime()
        MERGE (je)-[:FOR_STORE]->(s)
        RETURN
            s.store_id                     AS store_id,
            $date                          AS target_date,
            u.gross                        AS uber_gross,
            u.commission, u.ads, u.marketing,
            u.net                          AS uber_net,
            u.gross                        AS debit_uber_receivable,
            u.commission                   AS credit_commission_expense,
            u.ads                          AS credit_ads_expense,
            u.marketing                    AS credit_marketing_expense,
            u.net                          AS credit_cash
        ORDER BY s.store_id
    """, {"date": str(target_date)})

    logger.info(f"Generated {len(results)} Uber journal entries for {target_date}")
    return results
