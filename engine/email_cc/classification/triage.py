"""Email Triage Classification — scores urgency and generates daily briefing.

Uses DuckDB in-memory to query parquet files and classify emails by:
- Business line (already tagged during extraction)
- Urgency score (1-10) based on keywords and patterns
- Action required (boolean)
- Top 10 daily briefing

Rules (from Carlos):
- Anything with "past due", "complaint", "emergency", "broken", "flagged" = high urgency
- Financial docs (invoices, P&L, revenue reports) = medium-high urgency
- Compliance / legal / inspection = high urgency
- Marketing / social media / proposals = lower urgency
- Primary account (carlos@devarona.com) emails get +1 urgency boost
"""

import os
import json
from datetime import date

import duckdb
import pandas as pd


URGENCY_KEYWORDS_HIGH = [
    "past due", "overdue", "emergency", "urgent", "broken",
    "flagged", "complaint", "inspection", "compliance", "leak",
    "suspended", "cancelled", "legal", "lawsuit", "deadline",
    "expiring", "critical", "immediately", "asap",
]

URGENCY_KEYWORDS_MEDIUM = [
    "invoice", "payment", "revenue", "p&l", "budget",
    "renewal", "quote", "bid", "estimate", "schedule",
    "approval", "confirm", "review", "report",
]

URGENCY_KEYWORDS_LOW = [
    "proposal", "marketing", "social media", "promo",
    "partnership", "inquiry", "idea", "suggestion",
    "newsletter", "update", "fyi",
]


CLASSIFICATION_SQL = """
SELECT
    e.email_id,
    e.account,
    e.sender,
    e.subject,
    e.body_preview,
    e.date,
    e.business_line,
    e.status,
    -- Urgency scoring
    CASE
        WHEN {high_condition} THEN
            CASE WHEN e.account = 'carlos@devarona.com' THEN 9 ELSE 8 END
        WHEN {medium_condition} THEN
            CASE WHEN e.account = 'carlos@devarona.com' THEN 7 ELSE 6 END
        WHEN {low_condition} THEN
            CASE WHEN e.account = 'carlos@devarona.com' THEN 4 ELSE 3 END
        ELSE
            CASE WHEN e.account = 'carlos@devarona.com' THEN 6 ELSE 5 END
    END as urgency_score,
    -- Action required
    CASE
        WHEN {high_condition} THEN true
        WHEN {medium_condition} THEN true
        ELSE false
    END as action_required
FROM emails e
ORDER BY urgency_score DESC, e.date DESC
"""

BRIEFING_SQL = """
SELECT *
FROM classified
WHERE action_required = true
ORDER BY urgency_score DESC, date DESC
LIMIT 10
"""

SUMMARY_SQL = """
SELECT
    business_line,
    COUNT(*) as total,
    AVG(urgency_score) as avg_urgency,
    SUM(CASE WHEN action_required THEN 1 ELSE 0 END) as needs_action
FROM classified
GROUP BY business_line
ORDER BY avg_urgency DESC
"""

URGENCY_DIST_SQL = """
SELECT
    CASE
        WHEN urgency_score >= 8 THEN 'critical'
        WHEN urgency_score >= 6 THEN 'high'
        WHEN urgency_score >= 4 THEN 'medium'
        ELSE 'low'
    END as urgency_level,
    COUNT(*) as count
FROM classified
GROUP BY urgency_level
ORDER BY
    CASE urgency_level
        WHEN 'critical' THEN 1
        WHEN 'high' THEN 2
        WHEN 'medium' THEN 3
        ELSE 4
    END
"""


def _build_like_condition(keywords: list[str], columns: list[str] = None) -> str:
    """Build a SQL LIKE condition for keyword matching."""
    if columns is None:
        columns = ["LOWER(e.subject)", "LOWER(e.body_preview)"]
    conditions = []
    for kw in keywords:
        for col in columns:
            conditions.append(f"{col} LIKE '%{kw}%'")
    return "(" + " OR ".join(conditions) + ")"


def classify_emails(target_date: date, data_dir: str) -> dict:
    """Classify emails by urgency and action required. Returns summary dict."""

    emails_path = os.path.join(data_dir, "emails", f"{target_date}.parquet")
    if not os.path.exists(emails_path):
        raise FileNotFoundError(f"No email data for {target_date}")

    high_cond = _build_like_condition(URGENCY_KEYWORDS_HIGH)
    medium_cond = _build_like_condition(URGENCY_KEYWORDS_MEDIUM)
    low_cond = _build_like_condition(URGENCY_KEYWORDS_LOW)

    sql = CLASSIFICATION_SQL.format(
        high_condition=high_cond,
        medium_condition=medium_cond,
        low_condition=low_cond,
    )

    con = duckdb.connect()
    con.execute(f"CREATE VIEW emails AS SELECT * FROM '{emails_path}'")

    classified = con.execute(sql).fetchdf()

    # Write classified results to parquet
    out_dir = os.path.join(data_dir, "classified")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")
    classified.to_parquet(out_path, index=False)

    # Generate summary stats
    con.execute(f"CREATE VIEW classified AS SELECT * FROM '{out_path}'")

    urgency_dist = con.execute(URGENCY_DIST_SQL).fetchdf()
    biz_summary = con.execute(SUMMARY_SQL).fetchdf()

    con.close()

    return {
        "total": len(classified),
        "by_urgency": urgency_dist.to_dict(orient="records"),
        "by_business_line": biz_summary.to_dict(orient="records"),
        "action_required_count": int(classified["action_required"].sum()),
    }


def generate_briefing(target_date: date, data_dir: str) -> dict:
    """Generate the Top 10 daily briefing. Returns briefing dict."""

    classified_path = os.path.join(data_dir, "classified", f"{target_date}.parquet")
    if not os.path.exists(classified_path):
        raise FileNotFoundError(f"No classified data for {target_date}. Run /classify first.")

    con = duckdb.connect()
    con.execute(f"CREATE VIEW classified AS SELECT * FROM '{classified_path}'")

    # Top 10 items
    top_items = con.execute(BRIEFING_SQL).fetchdf()

    # Summary stats
    total_df = con.execute("SELECT COUNT(*) as total FROM classified").fetchdf()
    total_unread = int(total_df["total"].iloc[0])

    biz_summary = con.execute(SUMMARY_SQL).fetchdf()
    urgency_dist = con.execute(URGENCY_DIST_SQL).fetchdf()

    con.close()

    # Build briefing
    briefing = {
        "date": str(target_date),
        "total_unread": total_unread,
        "by_business_line": biz_summary.to_dict(orient="records"),
        "by_urgency": urgency_dist.to_dict(orient="records"),
        "top_items": top_items.to_dict(orient="records"),
    }

    # Write briefing to parquet (top items only for DuckDB UI)
    briefing_dir = os.path.join(data_dir, "briefings")
    os.makedirs(briefing_dir, exist_ok=True)
    briefing_path = os.path.join(briefing_dir, f"{target_date}.parquet")
    top_items.to_parquet(briefing_path, index=False)

    # Also write full briefing as JSON for N8N consumption
    json_path = os.path.join(briefing_dir, f"{target_date}.json")
    with open(json_path, "w") as f:
        json.dump(briefing, f, indent=2, default=str)

    return briefing
