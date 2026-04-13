"""Attendance Extractor — writes :Attendance nodes directly to Neo4j.

Currently generates mock data. Replace with access-control system
integration once confirmed with Carlos.

Some members show declining attendance to simulate churn risk.
"""

import random
from datetime import date, datetime

from graph_db import run_write_batch
from fitness.extractors.members import MOCK_MEMBERS


CLASS_TYPES = ["yoga", "spinning", "crossfit", "pilates", "boxing", "open_gym", "hiit", "strength"]

DECLINING_MEMBER_IDS = {"M003", "M008", "M015", "M022", "M027"}


def extract_attendance(target_date: date, data_dir: str = None) -> int:
    """Extract daily attendance/check-in records and write to Neo4j. Returns record count."""

    # TODO: Replace with access-control system integration
    records = []

    for member in MOCK_MEMBERS:
        if member["status"] == "churned":
            continue

        member_id = member["member_id"]

        if member_id in DECLINING_MEMBER_IDS:
            show_probability = 0.15
        elif member["status"] == "at_risk":
            show_probability = 0.30
        else:
            show_probability = 0.65

        if random.random() < show_probability:
            hour = random.randint(6, 21)
            minute = random.randint(0, 59)
            check_in = datetime(
                target_date.year, target_date.month, target_date.day,
                hour, minute, random.randint(0, 59)
            )

            records.append({
                "attendance_id": f"ATT-{target_date.strftime('%Y%m%d')}-{member_id}",
                "member_id":     member_id,
                "date":          str(target_date),
                "check_in_time": check_in.isoformat(),
                "class_type":    random.choice(CLASS_TYPES),
            })

    if records:
        run_write_batch("""
            UNWIND $rows AS row
            MERGE (a:Attendance {attendance_id: row.attendance_id})
            SET a.member_id     = row.member_id,
                a.date          = row.date,
                a.check_in_time = row.check_in_time,
                a.class_type    = row.class_type,
                a.extracted_at  = datetime()
            WITH a, row
            MATCH (m:Member {member_id: row.member_id})
            MERGE (a)-[:BY_MEMBER]->(m)
        """, records)

    return len(records)
