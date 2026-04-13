"""Attachment Extractor — extracts and catalogs email attachments.

Currently generates mock attachment metadata. Replace with actual
attachment download once IMAP extraction is live.

Writes :Attachment nodes to Neo4j, linked to :Email nodes.
"""

import random
from datetime import date

from graph_db import run_query, run_write_batch


ATTACHMENT_TYPES = [
    {"ext": "pdf",  "type": "application/pdf",                                                                  "size_range": (50_000, 5_000_000)},
    {"ext": "xlsx", "type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",               "size_range": (20_000, 2_000_000)},
    {"ext": "docx", "type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",         "size_range": (30_000, 3_000_000)},
    {"ext": "png",  "type": "image/png",                                                                        "size_range": (10_000, 8_000_000)},
    {"ext": "jpg",  "type": "image/jpeg",                                                                       "size_range": (15_000, 6_000_000)},
    {"ext": "csv",  "type": "text/csv",                                                                         "size_range": (1_000, 500_000)},
]

FILENAMES = {
    "bakery":     ["flour_order_invoice_4521.pdf", "health_inspection_checklist.pdf",
                   "wholesale_pricing_Q2_2026.xlsx", "catering_order_form.docx",
                   "monthly_pnl_february.xlsx", "new_location_lease_draft.pdf"],
    "sportsbook": ["player_activity_report_w10.xlsx", "compliance_update_march2026.pdf",
                   "revenue_report_weekly.xlsx", "mlb_promo_odds_sheet.csv",
                   "licensing_renewal_docs.pdf"],
    "property":   ["property_tax_assessment_2026.pdf", "lease_agreement_draft_v2.docx",
                   "insurance_renewal_quotes.pdf", "rent_collection_march.xlsx",
                   "plumbing_repair_photos.jpg"],
    "fitness":    ["membership_revenue_feb.xlsx", "class_schedule_proposal_Q2.xlsx",
                   "equipment_repair_estimate.pdf", "social_media_report_feb.pdf"],
    "executive":  ["board_meeting_agenda.pdf", "q1_financial_summary.xlsx",
                   "investor_update_march.pdf", "contract_draft_v3.docx"],
}


def extract_attachments(target_date: date, data_dir: str = None) -> int:
    """Generate mock attachment metadata for emails on a given date.

    Reads :Email nodes from Neo4j, creates :Attachment nodes for ~30% of emails.
    Returns record count.
    """

    # TODO: Replace with actual IMAP attachment download

    # Read emails for the target date from Neo4j
    emails = run_query("""
        MATCH (e:Email)
        WHERE toString(e.date) STARTS WITH $date
        RETURN e.email_id AS email_id, e.business_line AS business_line
    """, {"date": str(target_date)})

    if not emails:
        return 0

    records = []
    att_id = 0
    for email_row in emails:
        if random.random() < 0.30:
            biz = email_row.get("business_line") or "executive"
            filename = random.choice(FILENAMES.get(biz, FILENAMES["executive"]))
            ext = filename.rsplit(".", 1)[-1]
            type_info = next((t for t in ATTACHMENT_TYPES if t["ext"] == ext), ATTACHMENT_TYPES[0])

            att_id += 1
            records.append({
                "attachment_id":   f"ATT-{target_date.strftime('%Y%m%d')}-{att_id:04d}",
                "email_id":        email_row["email_id"],
                "filename":        filename,
                "file_type":       type_info["type"],
                "size_bytes":      random.randint(*type_info["size_range"]),
                "extracted_path":  f"/app/data/email/attachments/files/{target_date}/{filename}",
            })

    if records:
        run_write_batch("""
            UNWIND $rows AS row
            MERGE (att:Attachment {attachment_id: row.attachment_id})
            SET att.filename       = row.filename,
                att.file_type      = row.file_type,
                att.size_bytes     = row.size_bytes,
                att.extracted_path = row.extracted_path,
                att.extracted_at   = datetime()
            WITH att, row
            MATCH (e:Email {email_id: row.email_id})
            MERGE (e)-[:HAS_ATTACHMENT]->(att)
        """, records)

    return len(records)
