"""Email Triage — urgency scoring and daily briefing via Cypher.

Scores all :Email nodes using keyword pattern matching in Cypher CASE WHEN,
then writes urgency_score and action_required back to each node.
No DuckDB, no parquet, no SQL.

Urgency rules (from Carlos):
  High (8-9):   past due, overdue, emergency, urgent, broken, flagged,
                complaint, inspection, compliance, leak, suspended, cancelled,
                legal, lawsuit, deadline, expiring, critical, immediately, asap
  Medium (6-7): invoice, payment, revenue, p&l, budget, renewal, quote,
                bid, estimate, schedule, approval, confirm, review, report
  Low (3-4):    proposal, marketing, social media, promo, partnership,
                inquiry, idea, suggestion, newsletter, update, fyi
  Default (5):  everything else
  Executive boost: carlos@devarona.com emails get +1
"""

import json
import logging
import os
from datetime import date

import anthropic

from graph_db import run_query, run_write

logger = logging.getLogger(__name__)

# ── Keyword lists ─────────────────────────────────────────────────────────────

HIGH_KEYWORDS = [
    "past due", "overdue", "emergency", "urgent", "broken",
    "flagged", "complaint", "inspection", "compliance", "leak",
    "suspended", "cancelled", "legal", "lawsuit", "deadline",
    "expiring", "critical", "immediately", "asap",
]
MEDIUM_KEYWORDS = [
    "invoice", "payment", "revenue", "p&l", "budget",
    "renewal", "quote", "bid", "estimate", "schedule",
    "approval", "confirm", "review", "report",
]
LOW_KEYWORDS = [
    "proposal", "marketing", "social media", "promo",
    "partnership", "inquiry", "idea", "suggestion",
    "newsletter", "update", "fyi",
]
EXEC_ACCOUNT = "carlos@devarona.com"


def _contains_any(field: str, keywords: list[str]) -> str:
    """Build Cypher CONTAINS conditions for a list of keywords on a node property."""
    parts = [f"toLower({field}) CONTAINS '{kw}'" for kw in keywords]
    return "(" + " OR ".join(parts) + ")"


def classify_emails() -> dict:
    """Score all unclassified :Email nodes and write urgency_score + action_required.

    Returns summary stats.
    """
    high   = _contains_any("e.subject", HIGH_KEYWORDS)   + " OR " + _contains_any("e.body_preview", HIGH_KEYWORDS)
    medium = _contains_any("e.subject", MEDIUM_KEYWORDS) + " OR " + _contains_any("e.body_preview", MEDIUM_KEYWORDS)
    low    = _contains_any("e.subject", LOW_KEYWORDS)    + " OR " + _contains_any("e.body_preview", LOW_KEYWORDS)

    run_write(f"""
        MATCH (e:Email)
        WHERE e.urgency_score IS NULL OR e.urgency_score = 0
        WITH e,
          CASE
            WHEN {high}   THEN CASE WHEN e.account = '{EXEC_ACCOUNT}' THEN 9 ELSE 8 END
            WHEN {medium} THEN CASE WHEN e.account = '{EXEC_ACCOUNT}' THEN 7 ELSE 6 END
            WHEN {low}    THEN CASE WHEN e.account = '{EXEC_ACCOUNT}' THEN 4 ELSE 3 END
            ELSE               CASE WHEN e.account = '{EXEC_ACCOUNT}' THEN 6 ELSE 5 END
          END AS score
        SET e.urgency_score   = score,
            e.action_required = (score >= 6),
            e.status          = coalesce(e.status, 'unresolved')
    """)

    # Summary stats
    stats = run_query("""
        MATCH (e:Email)
        WHERE e.urgency_score IS NOT NULL
        RETURN
            e.business_line AS business_line,
            count(*) AS total,
            avg(e.urgency_score) AS avg_urgency,
            sum(CASE WHEN e.action_required THEN 1 ELSE 0 END) AS needs_action
        ORDER BY avg_urgency DESC
    """)

    urgency_dist = run_query("""
        MATCH (e:Email)
        WHERE e.urgency_score IS NOT NULL
        WITH
          CASE
            WHEN e.urgency_score >= 8 THEN 'critical'
            WHEN e.urgency_score >= 6 THEN 'high'
            WHEN e.urgency_score >= 4 THEN 'medium'
            ELSE 'low'
          END AS urgency_level,
          count(*) AS count
        RETURN urgency_level, count
        ORDER BY
          CASE urgency_level
            WHEN 'critical' THEN 1 WHEN 'high' THEN 2
            WHEN 'medium'   THEN 3 ELSE 4
          END
    """)

    total_action = run_query("""
        MATCH (e:Email) WHERE e.action_required = true RETURN count(*) AS n
    """)

    return {
        "by_business_line": stats,
        "by_urgency": urgency_dist,
        "action_required_count": total_action[0]["n"] if total_action else 0,
    }


def generate_briefing(target_date: date = None) -> dict:
    """Generate daily top-10 briefing from :Email nodes. Optionally narrate with LLM."""

    date_str = str(target_date) if target_date else None

    date_filter = f"AND toString(e.date) STARTS WITH '{date_str}'" if date_str else ""

    top_items = run_query(f"""
        MATCH (e:Email)
        WHERE e.action_required = true {date_filter}
        OPTIONAL MATCH (e)-[:IN_COMMUNITY]->(c:Community)
        RETURN
            e.email_id        AS email_id,
            e.subject         AS subject,
            e.sender          AS sender,
            e.date            AS date,
            e.business_line   AS business_line,
            e.urgency_score   AS urgency_score,
            e.body_preview    AS body_preview,
            c.name            AS community
        ORDER BY e.urgency_score DESC, e.date DESC
        LIMIT 10
    """)

    totals = run_query("""
        MATCH (e:Email) RETURN count(*) AS total_unread
    """)

    biz_summary = run_query("""
        MATCH (e:Email)
        WHERE e.urgency_score IS NOT NULL
        RETURN
            e.business_line AS business_line,
            count(*) AS total,
            avg(e.urgency_score) AS avg_urgency,
            sum(CASE WHEN e.action_required THEN 1 ELSE 0 END) AS needs_action
        ORDER BY avg_urgency DESC
    """)

    urgency_dist = run_query("""
        MATCH (e:Email)
        WHERE e.urgency_score IS NOT NULL
        WITH CASE
               WHEN e.urgency_score >= 8 THEN 'critical'
               WHEN e.urgency_score >= 6 THEN 'high'
               WHEN e.urgency_score >= 4 THEN 'medium'
               ELSE 'low' END AS urgency_level, count(*) AS count
        RETURN urgency_level, count
    """)

    briefing = {
        "date":              str(target_date or "today"),
        "total_unread":      totals[0]["total_unread"] if totals else 0,
        "by_business_line":  biz_summary,
        "by_urgency":        urgency_dist,
        "top_items":         top_items,
    }

    # Optionally narrate with Ollama
    if top_items:
        briefing["narrative"] = _narrate(top_items)

    return briefing


def _narrate(top_items: list[dict]) -> str:
    """Ask Ollama to narrate the daily briefing in plain English."""
    summary = "\n".join(
        f"- [{i['business_line']}] urgency {i['urgency_score']}: {i['subject']} (from {i['sender']})"
        for i in top_items
    )
    prompt = (
        "You are a business operations assistant for Carlos de Varona. "
        "Give a concise daily briefing (3-5 sentences) based on these top email action items:\n\n"
        f"{summary}\n\n"
        "Focus on what needs immediate attention and why."
    )
    try:
        client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip()
    except Exception as e:
        logger.warning(f"Narration failed: {e}")
        return ""
