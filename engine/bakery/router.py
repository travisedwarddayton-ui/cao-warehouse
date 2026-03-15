"""Bakery LOB Router — discrete extraction, reconciliation, and approval endpoints."""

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


class DateRequest(BaseModel):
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


# --- Discrete extraction endpoints (called in parallel by N8N) ---

@router.post("/extract/pos")
def extract_pos_data(req: DateRequest):
    """Extract POS daily sales for all stores → DuckDB."""
    target = req.target_date or date.today()
    count = extract_pos(target, DATA_DIR)
    return {"source": "pos", "target_date": str(target), "records": count}


@router.post("/extract/uber")
def extract_uber_data(req: DateRequest):
    """Extract Uber Eats commission/ads/marketing breakdown → DuckDB."""
    target = req.target_date or date.today()
    count = extract_uber_eats(target, DATA_DIR)
    return {"source": "uber_eats", "target_date": str(target), "records": count}


@router.post("/extract/bank")
def extract_bank_data(req: DateRequest):
    """Extract bank deposit amounts for reconciliation → DuckDB."""
    target = req.target_date or date.today()
    count = extract_bank(target, DATA_DIR)
    return {"source": "bank", "target_date": str(target), "records": count}


# --- Reconciliation (runs after all extractions land) ---

@router.post("/reconcile", response_model=ReconcileResponse)
def reconcile(req: ReconcileRequest):
    """Compare POS + Uber + Bank in DuckDB. Flag mismatches."""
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


# --- Approval (push matched entries to R365) ---

@router.post("/approve")
def approve_to_r365(req: DateRequest):
    """Push auto-approved reconciliation results to Restaurant 365.

    TODO: Wire to R365 API once credentials available.
    Currently returns what would be approved.
    """
    import duckdb

    target = req.target_date or date.today()
    results_path = os.path.join(DATA_DIR, "reconciliation", f"{target}.parquet")

    if not os.path.exists(results_path):
        raise HTTPException(status_code=404, detail=f"No reconciliation results for {target}")

    con = duckdb.connect()
    approved = con.execute(f"""
        SELECT store_id, target_date, pos_gross, uber_net, bank_deposit
        FROM '{results_path}'
        WHERE pos_r365_match = true
          AND (uber_bank_match IS NULL OR uber_bank_match = true)
    """).fetchdf()
    con.close()

    records = approved.to_dict(orient="records")

    return {
        "target_date": str(target),
        "approved_count": len(records),
        "r365_status": "pending_integration",  # TODO: replace with actual R365 API call
        "entries": records,
    }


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
            if isinstance(v, float) and (v != v):
                r[k] = None
    return records
