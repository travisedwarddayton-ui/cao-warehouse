"""Churn analysis — Cypher, no DuckDB.

Compares this-week vs prior-week :Attendance counts per :Member.
Writes :ChurnRisk nodes with risk_score, trend, and visit counts.

Risk rules:
  0.9 — zero visits both weeks (ghost)
  0.85 — zero this week, had visits prior (just stopped)
  0.3-0.8 — declining proportional to drop rate
  0.2 — stable (same visits)
  0.1 — improving
"""

from datetime import date, timedelta
import logging

from graph_db import run_query, run_write

logger = logging.getLogger(__name__)


def analyze_churn(week_end_date: date = None) -> list[dict]:
    """Compute churn risk scores for all members.

    Compares attendance in the 7 days up to week_end_date
    against the 7 days before that.
    Creates/updates :ChurnRisk nodes.
    Returns list of risk dicts ordered by risk_score desc.
    """
    if week_end_date is None:
        week_end_date = date.today()

    this_week_start  = week_end_date - timedelta(days=6)
    prior_week_start = this_week_start - timedelta(days=7)
    prior_week_end   = this_week_start - timedelta(days=1)

    results = run_query("""
        MATCH (m:Member)
        OPTIONAL MATCH (m)<-[:BY_MEMBER]-(att_this:Attendance)
          WHERE att_this.date >= $this_start AND att_this.date <= $this_end
        OPTIONAL MATCH (m)<-[:BY_MEMBER]-(att_prior:Attendance)
          WHERE att_prior.date >= $prior_start AND att_prior.date <= $prior_end
        WITH m,
             count(DISTINCT att_this)  AS visits_this_week,
             count(DISTINCT att_prior) AS visits_prior_week
        WITH m, visits_this_week, visits_prior_week,
             CASE
               WHEN visits_this_week < visits_prior_week THEN 'declining'
               WHEN visits_this_week = visits_prior_week THEN 'stable'
               ELSE                                           'improving'
             END AS trend,
             CASE
               WHEN visits_this_week = 0 AND visits_prior_week = 0 THEN 0.9
               WHEN visits_this_week = 0 AND visits_prior_week > 0 THEN 0.85
               WHEN visits_this_week < visits_prior_week
                 THEN round(0.3 + 0.5 * (1.0 - toFloat(visits_this_week) / visits_prior_week), 2)
               WHEN visits_this_week = visits_prior_week           THEN 0.2
               ELSE                                                     0.1
             END AS risk_score
        // Persist :ChurnRisk node
        MERGE (cr:ChurnRisk {member_id: m.member_id, week_ending: $week_end})
        SET cr.visits_this_week  = visits_this_week,
            cr.visits_prior_week = visits_prior_week,
            cr.trend             = trend,
            cr.risk_score        = risk_score,
            cr.analyzed_at       = datetime()
        MERGE (cr)-[:FOR_MEMBER]->(m)
        RETURN
            m.member_id      AS member_id,
            m.name           AS name,
            m.plan_type      AS plan_type,
            visits_this_week,
            visits_prior_week,
            trend,
            risk_score
        ORDER BY risk_score DESC
    """, {
        "this_start":  str(this_week_start),
        "this_end":    str(week_end_date),
        "prior_start": str(prior_week_start),
        "prior_end":   str(prior_week_end),
        "week_end":    str(week_end_date),
    })

    high_risk = sum(1 for r in results if r["risk_score"] >= 0.7)
    logger.info(f"Churn analysis {week_end_date}: {len(results)} members, "
                f"{high_risk} high-risk (>= 0.7)")
    return results
