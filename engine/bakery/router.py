"""Bakery LOB Router — POS reconciliation endpoints."""

import os
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from bakery.extractors.pos import extract_pos
from bakery.extractors.uber_eats import extract_uber_eats
from bakery.extractors.bank import extract_bank
from bakery.reconciliation.reconcile import run_reconciliation

router = APIRouter(prefix="/bakery", tags=["bakery"])

DATA_DIR = os.environ.get("BAKERY_DATA_DIR", "/app/data/bakery")


class ExtractRequest(BaseModel):
    target_date: date | None = None


class ReconcileRequest(BaseModel):
    target_date: date | None = None
    auto_approve_threshold: float = 0.0


class ReconcileResult(BaseModel):
    store_id: str
    target_date: str
    pos_gross: float
    r365_imported: float
    uber_gross: float | None
    uber_deductions: float | None
    uber_net: float | None
    bank_deposit: float | None
    pos_r365_match: bool
    uber_bank_match: bool | None
    pos_r365_delta: float
    uber_bank_delta: float | None


class ReconcileResponse(BaseModel):
    target_date: str
    total_stores: int
    auto_approved: int
    flagged: int
    results: list[ReconcileResult]


@router.get("/health")
def health():
    return {"status": "ok", "lob": "bakery", "timestamp": datetime.utcnow().isoformat()}


@router.post("/extract")
def extract(req: ExtractRequest):
    target = req.target_date or date.today()

    pos_count = extract_pos(target, DATA_DIR)
    uber_count = extract_uber_eats(target, DATA_DIR)
    bank_count = extract_bank(target, DATA_DIR)

    return {
        "lob": "bakery",
        "target_date": str(target),
        "extracted": {
            "pos_records": pos_count,
            "uber_records": uber_count,
            "bank_records": bank_count,
        },
    }


@router.post("/reconcile", response_model=ReconcileResponse)
def reconcile(req: ReconcileRequest):
    target = req.target_date or date.today()

    results = run_reconciliation(target, DATA_DIR, req.auto_approve_threshold)

    auto_approved = [r for r in results if r["pos_r365_match"] and (r["uber_bank_match"] is None or r["uber_bank_match"])]
    flagged = [r for r in results if not r["pos_r365_match"] or (r["uber_bank_match"] is not None and not r["uber_bank_match"])]

    return ReconcileResponse(
        target_date=str(target),
        total_stores=len(results),
        auto_approved=len(auto_approved),
        flagged=len(flagged),
        results=[ReconcileResult(**r) for r in results],
    )


@router.get("/results/{target_date}")
def get_results(target_date: date):
    import duckdb

    results_path = os.path.join(DATA_DIR, "reconciliation", f"{target_date}.parquet")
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
