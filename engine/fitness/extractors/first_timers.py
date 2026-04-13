"""First-Timer Visitor Extractor — writes :Visitor nodes directly to Neo4j.

Currently generates mock data. Replace with front-desk system
integration once access is confirmed with Carlos.

Tracks: who walked in, where they heard about us, did they sign up?
"""

import random
from datetime import date, datetime

from graph_db import run_write_batch


SOURCES = ["instagram", "google", "referral", "walk_by", "yelp", "facebook", "flyer"]

VISITOR_NAMES = [
    "Tomas Vega", "Rosa Mendez", "Victor Salazar", "Julia Paredes",
    "Martin Aguirre", "Cecilia Ramos", "Oscar Delgado", "Patricia Navarro",
    "Eduardo Soto", "Monica Castillo", "Sergio Pena", "Adriana Fuentes",
    "Hector Ibarra", "Leticia Rojas", "Roberto Medina",
]


def extract_first_timers(target_date: date, data_dir: str = None) -> int:
    """Extract first-timer walk-ins and write to Neo4j. Returns record count."""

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

        converted = random.random() < 0.4
        conversion_date = str(target_date) if converted else None

        records.append({
            "visitor_id":      f"V-{target_date.strftime('%Y%m%d')}-{i+1:03d}",
            "name":            random.choice(VISITOR_NAMES),
            "date":            str(target_date),
            "visit_time":      visit_time.isoformat(),
            "source":          random.choice(SOURCES),
            "converted":       converted,
            "conversion_date": conversion_date,
        })

    run_write_batch("""
        UNWIND $rows AS row
        MERGE (v:Visitor {visitor_id: row.visitor_id})
        SET v.name            = row.name,
            v.date            = row.date,
            v.visit_time      = row.visit_time,
            v.source          = row.source,
            v.converted       = row.converted,
            v.conversion_date = row.conversion_date,
            v.extracted_at    = datetime()
    """, records)

    return len(records)
