"""Churn Analysis — DuckDB-based churn risk scoring.

Compares weekly attendance patterns to identify at-risk members.
Rule: if visits_this_week < visits_prior_week -> declining -> risk score rises.
"""

import os
from datetime import date, timedelta

import duckdb
import pandas as pd


CHURN_SQL = """
WITH this_week AS (
    SELECT
        member_id,
        COUNT(*) as visits_this_week
    FROM attendance_this
    GROUP BY member_id
),
prior_week AS (
    SELECT
        member_id,
        COUNT(*) as visits_prior_week
    FROM attendance_prior
    GROUP BY member_id
),
all_members AS (
    SELECT DISTINCT member_id FROM (
        SELECT member_id FROM this_week
        UNION
        SELECT member_id FROM prior_week
    )
)
SELECT
    a.member_id,
    COALESCE(t.visits_this_week, 0) as visits_this_week,
    COALESCE(p.visits_prior_week, 0) as visits_prior_week,
    CASE
        WHEN COALESCE(t.visits_this_week, 0) < COALESCE(p.visits_prior_week, 0) THEN 'declining'
        WHEN COALESCE(t.visits_this_week, 0) = COALESCE(p.visits_prior_week, 0) THEN 'stable'
        ELSE 'improving'
    END as trend,
    CASE
        WHEN COALESCE(t.visits_this_week, 0) = 0 AND COALESCE(p.visits_prior_week, 0) = 0 THEN 0.9
        WHEN COALESCE(t.visits_this_week, 0) = 0 AND COALESCE(p.visits_prior_week, 0) > 0 THEN 0.85
        WHEN COALESCE(t.visits_this_week, 0) < COALESCE(p.visits_prior_week, 0)
            THEN ROUND(0.3 + 0.5 * (1.0 - CAST(t.visits_this_week AS DOUBLE) / p.visits_prior_week), 2)
        WHEN COALESCE(t.visits_this_week, 0) = COALESCE(p.visits_prior_week, 0) THEN 0.2
        ELSE 0.1
    END as risk_score
FROM all_members a
LEFT JOIN this_week t ON a.member_id = t.member_id
LEFT JOIN prior_week p ON a.member_id = p.member_id
ORDER BY risk_score DESC
"""


def analyze_churn(
    week_end_date: date,
    data_dir: str,
) -> list[dict]:
    """Analyze churn risk by comparing this week vs prior week attendance.

    week_end_date: the last day of 'this week' (usually today).
    Returns list of churn risk dicts.
    """

    # This week = last 7 days, prior week = 7 days before that
    this_week_start = week_end_date - timedelta(days=6)
    prior_week_start = this_week_start - timedelta(days=7)
    prior_week_end = this_week_start - timedelta(days=1)

    attendance_dir = os.path.join(data_dir, "attendance")

    # Collect attendance parquet files for each period
    this_week_files = []
    prior_week_files = []

    for d in range(7):
        tw_date = this_week_start + timedelta(days=d)
        tw_path = os.path.join(attendance_dir, f"{tw_date}.parquet")
        if os.path.exists(tw_path):
            this_week_files.append(tw_path)

        pw_date = prior_week_start + timedelta(days=d)
        pw_path = os.path.join(attendance_dir, f"{pw_date}.parquet")
        if os.path.exists(pw_path):
            prior_week_files.append(pw_path)

    con = duckdb.connect()

    # Create views from available parquet files (or empty tables if none)
    if this_week_files:
        files_str = ", ".join(f"'{f}'" for f in this_week_files)
        con.execute(f"CREATE VIEW attendance_this AS SELECT * FROM read_parquet([{files_str}])")
    else:
        con.execute("CREATE VIEW attendance_this AS SELECT '' as member_id, '' as date, '' as check_in_time, '' as class_type WHERE false")

    if prior_week_files:
        files_str = ", ".join(f"'{f}'" for f in prior_week_files)
        con.execute(f"CREATE VIEW attendance_prior AS SELECT * FROM read_parquet([{files_str}])")
    else:
        con.execute("CREATE VIEW attendance_prior AS SELECT '' as member_id, '' as date, '' as check_in_time, '' as class_type WHERE false")

    results = con.execute(CHURN_SQL).fetchdf()
    results["week_ending"] = str(week_end_date)

    # Write results to parquet
    results_dir = os.path.join(data_dir, "churn_risk")
    os.makedirs(results_dir, exist_ok=True)
    results_path = os.path.join(results_dir, f"{week_end_date}.parquet")
    results.to_parquet(results_path, index=False)

    con.close()

    return results.to_dict(orient="records")
