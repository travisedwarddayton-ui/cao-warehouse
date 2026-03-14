"""First-Timer Visitor Extractor — tracks walk-ins and conversions.

Currently generates mock data. Replace with front-desk system
integration once access is confirmed with Carlos.

Tracks: who walked in, where they heard about us, did they sign up?
"""

import os
import random
from datetime import date, datetime

import pandas as pd


SOURCES = ["instagram", "google", "referral", "walk_by", "yelp", "facebook", "flyer"]

VISITOR_NAMES = [
    "Tomas Vega", "Rosa Mendez", "Victor Salazar", "Julia Paredes",
    "Martin Aguirre", "Cecilia Ramos", "Oscar Delgado", "Patricia Navarro",
    "Eduardo Soto", "Monica Castillo", "Sergio Pena", "Adriana Fuentes",
    "Hector Ibarra", "Leticia Rojas", "Roberto Medina",
]


def extract_first_timers(target_date: date, data_dir: str) -> int:
    """Extract first-timer walk-ins for a given date. Returns record count."""

    out_dir = os.path.join(data_dir, "first_timers")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with front-desk system integration
    records = []
    num_visitors = random.randint(5, 10)

    for i in range(num_visitors):
        hour = random.randint(6, 20)
        minute = random.randint(0, 59)
        visit_time = datetime(
            target_date.year, target_date.month, target_date.day,
            hour, minute, random.randint(0, 59)
        )

        # ~40% conversion rate
        converted = random.random() < 0.4
        conversion_date = str(target_date) if converted else None

        records.append({
            "visitor_id": f"V-{target_date.strftime('%Y%m%d')}-{i+1:03d}",
            "name": random.choice(VISITOR_NAMES),
            "date": str(target_date),
            "visit_time": visit_time.isoformat(),
            "source": random.choice(SOURCES),
            "converted": converted,
            "conversion_date": conversion_date,
        })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
