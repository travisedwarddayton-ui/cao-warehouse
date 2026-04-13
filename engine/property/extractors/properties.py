"""Property Extractor — writes :Property nodes directly to Neo4j.

Currently generates mock data. Replace with Buildium API integration
once API credentials are confirmed with Carlos.
"""

from datetime import date

from graph_db import run_write_batch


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


def extract_properties(target_date: date, data_dir: str = None) -> int:
    """Extract current property roster and write to Neo4j. Returns record count."""

    # TODO: Replace with Buildium API call
    rows = [{**p, "snapshot_date": str(target_date)} for p in MOCK_PROPERTIES]

    run_write_batch("""
        UNWIND $rows AS row
        MERGE (p:Property {property_id: row.property_id})
        SET p.address      = row.address,
            p.owner        = row.owner,
            p.unit_number  = row.unit_number,
            p.snapshot_date = row.snapshot_date,
            p.extracted_at = datetime()
    """, rows)

    return len(rows)
