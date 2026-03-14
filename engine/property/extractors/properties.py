"""Property Extractor -- pulls property data from Buildium.

Currently generates mock data. Replace with Buildium API integration
once API credentials are confirmed with Carlos.
"""

import os
from datetime import date

import pandas as pd


MOCK_PROPERTIES = [
    {"property_id": "PROP-001", "address": "1420 NW 3rd Ave, Miami, FL 33136", "owner": "Carlos de Varona", "unit_number": "101"},
    {"property_id": "PROP-002", "address": "1420 NW 3rd Ave, Miami, FL 33136", "owner": "Carlos de Varona", "unit_number": "102"},
    {"property_id": "PROP-003", "address": "1420 NW 3rd Ave, Miami, FL 33136", "owner": "Carlos de Varona", "unit_number": "201"},
    {"property_id": "PROP-004", "address": "1420 NW 3rd Ave, Miami, FL 33136", "owner": "Carlos de Varona", "unit_number": "202"},
    {"property_id": "PROP-005", "address": "850 S Miami Ave, Miami, FL 33130", "owner": "Carlos de Varona", "unit_number": "A"},
    {"property_id": "PROP-006", "address": "850 S Miami Ave, Miami, FL 33130", "owner": "Carlos de Varona", "unit_number": "B"},
    {"property_id": "PROP-007", "address": "2200 Biscayne Blvd, Miami, FL 33137", "owner": "Carlos de Varona", "unit_number": "1"},
    {"property_id": "PROP-008", "address": "3100 Coral Way, Miami, FL 33145", "owner": "Carlos de Varona", "unit_number": "1"},
]


def extract_properties(target_date: date, data_dir: str) -> int:
    """Extract current property roster from Buildium. Returns record count."""

    out_dir = os.path.join(data_dir, "properties")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with Buildium API call
    df = pd.DataFrame(MOCK_PROPERTIES)
    df["snapshot_date"] = str(target_date)
    df.to_parquet(out_path, index=False)

    return len(MOCK_PROPERTIES)
