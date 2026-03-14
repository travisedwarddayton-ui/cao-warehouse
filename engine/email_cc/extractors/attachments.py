"""Attachment Extractor — extracts and catalogs email attachments.

Currently generates mock attachment metadata. Replace with actual
attachment download once IMAP extraction is live.
"""

import os
import random
from datetime import date

import pandas as pd


ATTACHMENT_TYPES = [
    {"ext": "pdf", "type": "application/pdf", "size_range": (50_000, 5_000_000)},
    {"ext": "xlsx", "type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "size_range": (20_000, 2_000_000)},
    {"ext": "docx", "type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "size_range": (30_000, 3_000_000)},
    {"ext": "png", "type": "image/png", "size_range": (10_000, 8_000_000)},
    {"ext": "jpg", "type": "image/jpeg", "size_range": (15_000, 6_000_000)},
    {"ext": "csv", "type": "text/csv", "size_range": (1_000, 500_000)},
]

FILENAMES = {
    "bakery": [
        "flour_order_invoice_4521.pdf",
        "health_inspection_checklist.pdf",
        "wholesale_pricing_Q2_2026.xlsx",
        "catering_order_form.docx",
        "cooler_repair_quote.pdf",
        "monthly_pnl_february.xlsx",
        "new_location_lease_draft.pdf",
        "instagram_promo_mockup.png",
    ],
    "sportsbook": [
        "player_activity_report_w10.xlsx",
        "compliance_update_march2026.pdf",
        "revenue_report_weekly.xlsx",
        "mlb_promo_odds_sheet.csv",
        "licensing_renewal_docs.pdf",
        "partnership_proposal_espn.pdf",
    ],
    "property": [
        "property_tax_assessment_2026.pdf",
        "lease_agreement_draft_v2.docx",
        "insurance_renewal_quotes.pdf",
        "lobby_renovation_bid.pdf",
        "rent_collection_march.xlsx",
        "hoa_meeting_minutes.pdf",
        "isla_verde_appraisal.pdf",
        "plumbing_repair_photos.jpg",
    ],
    "fitness": [
        "membership_revenue_feb.xlsx",
        "class_schedule_proposal_Q2.xlsx",
        "gatorade_sponsorship_terms.pdf",
        "fire_safety_certificate.pdf",
        "equipment_repair_estimate.pdf",
        "social_media_report_feb.pdf",
    ],
    "duel": [
        "app_v23_release_notes.pdf",
        "bug_report_crash_log.csv",
        "marketing_budget_april.xlsx",
        "combate_pr_partnership.pdf",
        "user_metrics_february.xlsx",
        "aws_cost_breakdown.csv",
        "app_store_reviews_export.csv",
    ],
}


def extract_attachments(target_date: date, data_dir: str) -> int:
    """Extract attachment metadata for emails on a given date. Returns record count."""

    out_dir = os.path.join(data_dir, "attachments")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # Read emails to get IDs and business lines
    emails_path = os.path.join(data_dir, "emails", f"{target_date}.parquet")
    if not os.path.exists(emails_path):
        return 0

    emails_df = pd.read_parquet(emails_path)

    # ~30% of emails have attachments
    records = []
    att_id = 0
    for _, email in emails_df.iterrows():
        if random.random() < 0.30:
            biz = email["business_line"]
            filename = random.choice(FILENAMES.get(biz, FILENAMES["bakery"]))
            ext = filename.rsplit(".", 1)[-1]
            type_info = next((t for t in ATTACHMENT_TYPES if t["ext"] == ext), ATTACHMENT_TYPES[0])

            att_id += 1
            records.append({
                "attachment_id": f"ATT-{target_date.strftime('%Y%m%d')}-{att_id:04d}",
                "email_id": email["email_id"],
                "filename": filename,
                "file_type": type_info["type"],
                "size_bytes": random.randint(*type_info["size_range"]),
                "extracted_path": f"/app/data/email/attachments/files/{target_date}/{filename}",
            })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
