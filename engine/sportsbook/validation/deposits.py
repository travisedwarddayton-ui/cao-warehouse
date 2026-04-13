"""Deposit validation — Cypher, no DuckDB.

Matches :SBDeposit nodes against :Player nodes by phone number.
Creates :Validation nodes with decision: auto_credit | flagged_no_match | flagged_suspended.

Rules (from Carlos):
  - Phone on deposit MUST match phone on player account
  - Suspended player → flagged_suspended
  - No match found  → flagged_no_match
  - Match + active  → auto_credit (balance updated)
"""

from datetime import date
import logging

from graph_db import run_query, run_write

logger = logging.getLogger(__name__)


def validate_deposits(target_date: date) -> list[dict]:
    """Validate all SBDeposit nodes for target_date against Player accounts.

    Creates :Validation nodes and creates :MATCHED_TO edges where phone matches.
    Returns list of validation result dicts.
    """
    results = run_query("""
        MATCH (d:SBDeposit {date: $date})
        OPTIONAL MATCH (p:Player {phone: d.depositor_phone})
        WITH d, p,
             p IS NOT NULL                                 AS phone_match,
             p.status = 'suspended'                        AS account_suspended,
             CASE
               WHEN p IS NULL              THEN 'flagged_no_match'
               WHEN p.status = 'suspended' THEN 'flagged_suspended'
               ELSE                             'auto_credit'
             END AS decision,
             CASE
               WHEN p IS NOT NULL AND p.status = 'active'
               THEN p.balance + d.amount
               ELSE null
             END AS new_balance
        // Persist validation result
        MERGE (v:Validation {deposit_id: d.deposit_id})
        SET v.decision           = decision,
            v.phone_match        = phone_match,
            v.account_suspended  = account_suspended,
            v.new_balance        = new_balance,
            v.validated_at       = datetime()
        MERGE (v)-[:FOR_DEPOSIT]->(d)
        WITH d, p, decision, new_balance, phone_match, account_suspended, v
        // Auto-credit: update player balance + create MATCHED_TO edge
        FOREACH (_ IN CASE WHEN decision = 'auto_credit' THEN [1] ELSE [] END |
            SET p.balance = new_balance
            MERGE (d)-[:MATCHED_TO]->(p)
        )
        RETURN
            d.deposit_id         AS deposit_id,
            toString(d.timestamp) AS timestamp,
            d.depositor_name     AS depositor_name,
            d.depositor_phone    AS depositor_phone,
            d.amount             AS amount,
            p.player_id          AS player_id,
            p.name               AS account_name,
            p.phone              AS account_phone,
            p.status             AS account_status,
            p.balance            AS current_balance,
            phone_match, account_suspended, decision, new_balance
        ORDER BY d.timestamp
    """, {"date": str(target_date)})

    auto = sum(1 for r in results if r["decision"] == "auto_credit")
    flagged = len(results) - auto
    logger.info(f"Validated {len(results)} deposits for {target_date}: "
                f"{auto} auto_credit, {flagged} flagged")
    return results
