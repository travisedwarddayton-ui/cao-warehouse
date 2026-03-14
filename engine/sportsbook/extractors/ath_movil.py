"""ATH Movil Deposit Extractor — parses deposit notification emails.

Currently generates mock data. Replace with IMAP email parsing
once the email account details are confirmed with Carlos.

ATH Movil emails contain: depositor name, phone number, amount.
"""

import os
import random
from datetime import date, datetime

import pandas as pd


MOCK_PLAYERS = [
    {"name": "Carlos Rivera", "phone": "+17875551001", "player_id": "P001"},
    {"name": "Maria Santos", "phone": "+17875551002", "player_id": "P002"},
    {"name": "Jose Martinez", "phone": "+17875551003", "player_id": "P003"},
    {"name": "Ana Lopez", "phone": "+17875551004", "player_id": "P004"},
    {"name": "Luis Garcia", "phone": "+17875551005", "player_id": "P005"},
    {"name": "Carmen Diaz", "phone": "+17875551006", "player_id": "P006"},
    {"name": "Pedro Ruiz", "phone": "+17875551007", "player_id": "P007"},
    {"name": "Sofia Torres", "phone": "+17875551008", "player_id": "P008"},
    {"name": "Diego Morales", "phone": "+17875551009", "player_id": "P009"},
    {"name": "Isabel Reyes", "phone": "+17875551010", "player_id": "P010"},
]

# Phones that don't belong to any player (simulate mismatch)
UNKNOWN_PHONES = ["+17875559901", "+17875559902"]


def extract_deposits(target_date: date, data_dir: str) -> int:
    """Extract ATH Movil deposit emails for a given date. Returns record count."""

    out_dir = os.path.join(data_dir, "deposits")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with IMAP email parsing
    # 1. Connect to email account
    # 2. Search for ATH Movil deposit emails on target_date
    # 3. Parse: depositor name, phone, amount, timestamp
    records = []
    num_deposits = random.randint(8, 25)

    for i in range(num_deposits):
        hour = random.randint(8, 23)
        minute = random.randint(0, 59)
        timestamp = datetime(
            target_date.year, target_date.month, target_date.day,
            hour, minute, random.randint(0, 59)
        )

        # 90% from known players, 10% from unknown phones (mismatch)
        if random.random() < 0.9:
            player = random.choice(MOCK_PLAYERS)
            phone = player["phone"]
            name = player["name"]
        else:
            phone = random.choice(UNKNOWN_PHONES)
            name = f"Unknown Depositor {i}"

        records.append({
            "deposit_id": f"ATH-{target_date.strftime('%Y%m%d')}-{i+1:04d}",
            "timestamp": timestamp.isoformat(),
            "depositor_name": name,
            "depositor_phone": phone,
            "amount": round(random.uniform(10, 500), 2),
            "email_subject": f"ATH Movil - Deposito de {name}",
            "raw_parsed": True,
        })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
