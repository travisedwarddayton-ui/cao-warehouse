"""Player Account Extractor — pulls player data from IGT.

Currently generates mock data. Replace with IGT API integration
once endpoint access is confirmed with Carlos.
"""

import os
from datetime import date

import pandas as pd


MOCK_PLAYERS = [
    {"player_id": "P001", "name": "Carlos Rivera", "phone": "+17875551001", "email": "crivera@email.com", "balance": 450.00, "status": "active"},
    {"player_id": "P002", "name": "Maria Santos", "phone": "+17875551002", "email": "msantos@email.com", "balance": 120.50, "status": "active"},
    {"player_id": "P003", "name": "Jose Martinez", "phone": "+17875551003", "email": "jmartinez@email.com", "balance": 0.00, "status": "active"},
    {"player_id": "P004", "name": "Ana Lopez", "phone": "+17875551004", "email": "alopez@email.com", "balance": 75.25, "status": "active"},
    {"player_id": "P005", "name": "Luis Garcia", "phone": "+17875551005", "email": "lgarcia@email.com", "balance": 1200.00, "status": "active"},
    {"player_id": "P006", "name": "Carmen Diaz", "phone": "+17875551006", "email": "cdiaz@email.com", "balance": 30.00, "status": "active"},
    {"player_id": "P007", "name": "Pedro Ruiz", "phone": "+17875551007", "email": "pruiz@email.com", "balance": 580.00, "status": "active"},
    {"player_id": "P008", "name": "Sofia Torres", "phone": "+17875551008", "email": "storres@email.com", "balance": 95.00, "status": "suspended"},
    {"player_id": "P009", "name": "Diego Morales", "phone": "+17875551009", "email": "dmorales@email.com", "balance": 0.00, "status": "active"},
    {"player_id": "P010", "name": "Isabel Reyes", "phone": "+17875551010", "email": "ireyes@email.com", "balance": 315.75, "status": "active"},
]


def extract_players(target_date: date, data_dir: str) -> int:
    """Extract current player roster from IGT. Returns record count."""

    out_dir = os.path.join(data_dir, "players")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with IGT API call
    df = pd.DataFrame(MOCK_PLAYERS)
    df["snapshot_date"] = str(target_date)
    df.to_parquet(out_path, index=False)

    return len(MOCK_PLAYERS)
