"""Member Roster Extractor — writes :Member nodes directly to Neo4j.

Currently generates mock data. Replace with gym management system
integration once access is confirmed with Carlos.
"""

import random
from datetime import date, timedelta

from graph_db import run_write_batch


FIRST_NAMES = [
    "Carlos", "Maria", "Jose", "Ana", "Luis", "Carmen", "Pedro", "Sofia",
    "Diego", "Isabel", "Miguel", "Laura", "Ricardo", "Elena", "Fernando",
    "Valentina", "Andres", "Camila", "Pablo", "Lucia", "Gabriel", "Daniela",
    "Rafael", "Natalia", "Alejandro", "Paula", "Jorge", "Andrea", "Marco", "Diana",
]

LAST_NAMES = [
    "Garcia", "Martinez", "Lopez", "Rivera", "Santos", "Torres", "Diaz",
    "Morales", "Reyes", "Cruz", "Ortiz", "Ramirez", "Flores", "Hernandez",
    "Vargas",
]

PLAN_TYPES = ["basic", "premium", "unlimited", "class_pack"]
PLAN_RATES = {"basic": 29.99, "premium": 59.99, "unlimited": 89.99, "class_pack": 49.99}
STATUSES = ["active", "active", "active", "active", "at_risk", "churned"]


def _generate_mock_members() -> list[dict]:
    """Generate 30 mock members across plans."""
    random.seed(42)
    members = []
    for i in range(30):
        first = FIRST_NAMES[i]
        last = random.choice(LAST_NAMES)
        plan = random.choice(PLAN_TYPES)
        status = random.choice(STATUSES)
        join_date = date.today() - timedelta(days=random.randint(30, 730))

        members.append({
            "member_id":    f"M{i+1:03d}",
            "name":         f"{first} {last}",
            "email":        f"{first.lower()}.{last.lower()}@email.com",
            "phone":        f"+1305555{1000+i}",
            "plan_type":    plan,
            "monthly_rate": PLAN_RATES[plan],
            "join_date":    str(join_date),
            "status":       status,
        })

    return members


MOCK_MEMBERS = _generate_mock_members()


def extract_members(target_date: date, data_dir: str = None) -> int:
    """Extract current member roster and write to Neo4j. Returns record count."""

    # TODO: Replace with gym management system API call
    run_write_batch("""
        UNWIND $rows AS row
        MERGE (m:Member {member_id: row.member_id})
        SET m.name         = row.name,
            m.email        = row.email,
            m.phone        = row.phone,
            m.plan_type    = row.plan_type,
            m.monthly_rate = row.monthly_rate,
            m.join_date    = row.join_date,
            m.status       = row.status,
            m.extracted_at = datetime()
    """, MOCK_MEMBERS)

    return len(MOCK_MEMBERS)
