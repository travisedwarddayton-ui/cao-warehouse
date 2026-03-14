"""Tenant Extractor -- pulls tenant data from Buildium.

Currently generates mock data. Replace with Buildium API integration
once API credentials are confirmed with Carlos.
"""

import os
from datetime import date

import pandas as pd


MOCK_TENANTS = [
    {"tenant_id": "T001", "property_id": "PROP-001", "name": "Maria Gonzalez", "phone": "+13055551001", "email": "mgonzalez@email.com", "lease_start": "2025-06-01", "lease_end": "2026-05-31"},
    {"tenant_id": "T002", "property_id": "PROP-002", "name": "James Chen", "phone": "+13055551002", "email": "jchen@email.com", "lease_start": "2025-09-01", "lease_end": "2026-08-31"},
    {"tenant_id": "T003", "property_id": "PROP-003", "name": "Lucia Fernandez", "phone": "+13055551003", "email": "lfernandez@email.com", "lease_start": "2025-03-01", "lease_end": "2026-02-28"},
    {"tenant_id": "T004", "property_id": "PROP-004", "name": "Robert Williams", "phone": "+13055551004", "email": "rwilliams@email.com", "lease_start": "2025-07-01", "lease_end": "2026-06-30"},
    {"tenant_id": "T005", "property_id": "PROP-005", "name": "Ana Reyes", "phone": "+13055551005", "email": "areyes@email.com", "lease_start": "2025-01-15", "lease_end": "2026-01-14"},
    {"tenant_id": "T006", "property_id": "PROP-005", "name": "David Morales", "phone": "+13055551006", "email": "dmorales@email.com", "lease_start": "2025-04-01", "lease_end": "2026-03-31"},
    {"tenant_id": "T007", "property_id": "PROP-006", "name": "Sarah Johnson", "phone": "+13055551007", "email": "sjohnson@email.com", "lease_start": "2025-08-01", "lease_end": "2026-07-31"},
    {"tenant_id": "T008", "property_id": "PROP-006", "name": "Miguel Torres", "phone": "+13055551008", "email": "mtorres@email.com", "lease_start": "2025-02-01", "lease_end": "2026-01-31"},
    {"tenant_id": "T009", "property_id": "PROP-007", "name": "Patricia Diaz", "phone": "+13055551009", "email": "pdiaz@email.com", "lease_start": "2025-11-01", "lease_end": "2026-10-31"},
    {"tenant_id": "T010", "property_id": "PROP-007", "name": "Kevin Park", "phone": "+13055551010", "email": "kpark@email.com", "lease_start": "2025-05-01", "lease_end": "2026-04-30"},
    {"tenant_id": "T011", "property_id": "PROP-008", "name": "Elena Vargas", "phone": "+13055551011", "email": "evargas@email.com", "lease_start": "2025-10-01", "lease_end": "2026-09-30"},
    {"tenant_id": "T012", "property_id": "PROP-008", "name": "Anthony Brown", "phone": "+13055551012", "email": "abrown@email.com", "lease_start": "2025-12-01", "lease_end": "2026-11-30"},
]


def extract_tenants(target_date: date, data_dir: str) -> int:
    """Extract current tenant roster from Buildium. Returns record count."""

    out_dir = os.path.join(data_dir, "tenants")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with Buildium API call
    df = pd.DataFrame(MOCK_TENANTS)
    df["snapshot_date"] = str(target_date)
    df.to_parquet(out_path, index=False)

    return len(MOCK_TENANTS)
