"""Email Command Center LOB Router — triage & briefing endpoints."""

import os
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from email_cc.extractors.email_ingest import extract_emails
from email_cc.extractors.attachments import extract_attachments
from email_cc.classification.triage import classify_emails, generate_briefing

router = APIRouter(prefix="/email", tags=["email"])

DATA_DIR = os.environ.get("EMAIL_DATA_DIR", "/app/data/email")


class ExtractRequest(BaseModel):
    target_date: date | None = None


class ClassifyRequest(BaseModel):
    target_date: date | None = None


@router.get("/health")
def health():
    return {"status": "ok", "lob": "email", "timestamp": datetime.utcnow().isoformat()}


@router.post("/extract")
def extract(req: ExtractRequest):
    target = req.target_date or date.today()

    email_count = extract_emails(target, DATA_DIR)
    attachment_count = extract_attachments(target, DATA_DIR)

    return {
        "lob": "email",
        "target_date": str(target),
        "extracted": {
            "emails": email_count,
            "attachments": attachment_count,
        },
    }


@router.post("/classify")
def classify(req: ClassifyRequest):
    target = req.target_date or date.today()

    results = classify_emails(target, DATA_DIR)
    briefing = generate_briefing(target, DATA_DIR)

    return {
        "lob": "email",
        "target_date": str(target),
        "classified": results["total"],
        "by_urgency": results["by_urgency"],
        "by_business_line": results["by_business_line"],
        "action_required_count": results["action_required_count"],
        "briefing": briefing,
    }


@router.get("/briefing/{target_date}")
def get_briefing(target_date: date):
    import duckdb

    briefing_path = os.path.join(DATA_DIR, "briefings", f"{target_date}.parquet")
    if not os.path.exists(briefing_path):
        raise HTTPException(status_code=404, detail=f"No briefing for {target_date}")

    con = duckdb.connect()
    df = con.execute(f"SELECT * FROM '{briefing_path}'").fetchdf()
    con.close()

    records = df.to_dict(orient="records")
    for r in records:
        for k, v in r.items():
            if isinstance(v, float) and (v != v):  # NaN check
                r[k] = None
    return records


@router.get("/results/{target_date}")
def get_results(target_date: date):
    import duckdb

    results_path = os.path.join(DATA_DIR, "classified", f"{target_date}.parquet")
    if not os.path.exists(results_path):
        raise HTTPException(status_code=404, detail=f"No results for {target_date}")

    con = duckdb.connect()
    df = con.execute(f"SELECT * FROM '{results_path}'").fetchdf()
    con.close()

    records = df.to_dict(orient="records")
    for r in records:
        for k, v in r.items():
            if isinstance(v, float) and (v != v):  # NaN check
                r[k] = None
    return records
