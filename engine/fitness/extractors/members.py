"""Member Roster Extractor — pulls member data from gym management system.

Currently generates mock data. Replace with API integration
once system access is confirmed with Carlos.
"""

import os
import random
from datetime import date, timedelta

import pandas as pd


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
            "member_id": f"M{i+1:03d}",
            "name": f"{first} {last}",
            "email": f"{first.lower()}.{last.lower()}@email.com",
            "phone": f"+1305555{1000+i}",
            "plan_type": plan,
            "monthly_rate": PLAN_RATES[plan],
            "join_date": str(join_date),
            "status": status,
        })

    return members


MOCK_MEMBERS = _generate_mock_members()


def extract_members(target_date: date, data_dir: str) -> int:
    """Extract current member roster. Returns record count."""

    out_dir = os.path.join(data_dir, "members")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with gym management system API call
    df = pd.DataFrame(MOCK_MEMBERS)
    df["snapshot_date"] = str(target_date)
    df.to_parquet(out_path, index=False)

    return len(MOCK_MEMBERS)
