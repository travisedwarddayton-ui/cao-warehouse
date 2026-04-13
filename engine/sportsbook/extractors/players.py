"""Player Account Extractor — writes :Player nodes directly to Neo4j.

Currently generates mock data. Replace with IGT API integration
once endpoint access is confirmed with Carlos.
"""

from datetime import date

from graph_db import run_write_batch

MOCK_PLAYERS = [
    {"player_id": "P001", "name": "Carlos Rivera", "phone": "+17875551001", "balance": 450.00,  "status": "active"},
    {"player_id": "P002", "name": "Maria Santos",  "phone": "+17875551002", "balance": 120.50,  "status": "active"},
    {"player_id": "P003", "name": "Jose Martinez", "phone": "+17875551003", "balance": 0.00,    "status": "active"},
    {"player_id": "P004", "name": "Ana Lopez",     "phone": "+17875551004", "balance": 75.25,   "status": "active"},
    {"player_id": "P005", "name": "Luis Garcia",   "phone": "+17875551005", "balance": 1200.00, "status": "active"},
    {"player_id": "P006", "name": "Carmen Diaz",   "phone": "+17875551006", "balance": 30.00,   "status": "active"},
    {"player_id": "P007", "name": "Pedro Ruiz",    "phone": "+17875551007", "balance": 580.00,  "status": "active"},
    {"player_id": "P008", "name": "Sofia Torres",  "phone": "+17875551008", "balance": 95.00,   "status": "suspended"},
    {"player_id": "P009", "name": "Diego Morales", "phone": "+17875551009", "balance": 0.00,    "status": "active"},
    {"player_id": "P010", "name": "Isabel Reyes",  "phone": "+17875551010", "balance": 315.75,  "status": "active"},
]


def extract_players(target_date: date, data_dir: str = None) -> int:
    """Extract current player roster from IGT and write to Neo4j. Returns record count."""

    # TODO: Replace with IGT API call
    run_write_batch("""
        UNWIND $rows AS row
        MERGE (p:Player {player_id: row.player_id})
        SET p.name         = row.name,
            p.phone        = row.phone,
            p.balance      = row.balance,
            p.status       = row.status,
            p.extracted_at = datetime()
    """, MOCK_PLAYERS)

    return len(MOCK_PLAYERS)
