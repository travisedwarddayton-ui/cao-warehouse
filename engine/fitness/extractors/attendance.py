"""Attendance Extractor — pulls daily check-in records.

Currently generates mock data. Replace with access-control system
integration once confirmed with Carlos.

Some members show declining attendance to simulate churn risk.
"""

import os
import random
from datetime import date, datetime

import pandas as pd

from fitness.extractors.members import MOCK_MEMBERS


CLASS_TYPES = ["yoga", "spinning", "crossfit", "pilates", "boxing", "open_gym", "hiit", "strength"]

# Members who will show declining attendance (simulate churn risk)
DECLINING_MEMBER_IDS = {"M003", "M008", "M015", "M022", "M027"}


def extract_attendance(target_date: date, data_dir: str) -> int:
    """Extract daily attendance/check-in records. Returns record count."""

    out_dir = os.path.join(data_dir, "attendance")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with access-control system integration
    records = []

    for member in MOCK_MEMBERS:
        if member["status"] == "churned":
            continue

        member_id = member["member_id"]

        # Declining members: lower probability of showing up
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
                "member_id": member_id,
                "date": str(target_date),
                "check_in_time": check_in.isoformat(),
                "class_type": random.choice(CLASS_TYPES),
            })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
