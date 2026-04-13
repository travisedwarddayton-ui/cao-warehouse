"""Bakery LOB Router — POS approval, Uber journal entries, R365 integration."""

import os
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from bakery.extractors.pos import extract_pos
from bakery.extractors.uber_eats import extract_uber_eats
from bakery.extractors.r365 import extract_r365
from bakery.reconciliation.reconcile import reconcile_pos_r365, generate_uber_journal_entries

router = APIRouter(prefix="/bakery", tags=["bakery"])

DATA_DIR = os.environ.get("BAKERY_DATA_DIR", "/app/data/bakery")


class DateRequest(BaseModel):
    target_date: date | None = None


class ReconcileRequest(BaseModel):
    target_date: date | None = None
    auto_approve_threshold: float = 0.0


@router.get("/health")
def health():
    return {"status": "ok", "lob": "bakery", "timestamp": datetime.utcnow().isoformat()}


# --- Extraction: each source independently → Neo4j ---

@router.post("/extract/pos")
def extract_pos_data(req: DateRequest):
    """Extract POS daily sales for all ~20 stores → Neo4j."""
    target = req.target_date or date.today()
    count = extract_pos(target)
    return {"source": "pos", "target_date": str(target), "records": count}


@router.post("/extract/r365")
def extract_r365_data(req: DateRequest):
    """Extract R365 imported daily sales → Neo4j."""
    target = req.target_date or date.today()
    count = extract_r365(target)
    return {"source": "r365", "target_date": str(target), "records": count}


@router.post("/extract/uber")
def extract_uber_data(req: DateRequest):
    """Extract Uber Eats gross, commission, ads, marketing → Neo4j."""
    target = req.target_date or date.today()
    count = extract_uber_eats(target)
    return {"source": "uber_eats", "target_date": str(target), "records": count}


# --- Task 1: POS vs R365 import approval ---

@router.post("/reconcile/pos-r365")
def reconcile_pos(req: ReconcileRequest):
    """Compare POS net sales vs R365 imported amount.
    Match → auto-approve. Delta → flag for Amy."""
    target = req.target_date or date.today()

    results = reconcile_pos_r365(target, req.auto_approve_threshold)

    approved = [r for r in results if r["status"] == "approved"]
    flagged  = [r for r in results if r["status"] == "flagged"]

    return {
        "task":          "pos_r365_approval",
        "target_date":   str(target),
        "total_stores":  len(results),
        "auto_approved": len(approved),
        "flagged":       len(flagged),
        "results":       results,
    }


# --- Task 2: Uber Eats journal entry generation ---

@router.post("/uber/journal-entries")
def uber_journal(req: DateRequest):
    """Calculate Uber net (gross - commission - ads - marketing).
    Generate journal entries for R365."""
    target = req.target_date or date.today()

    entries = generate_uber_journal_entries(target)

    total_gross      = round(sum(e["uber_gross"] for e in entries), 2)
    total_net        = round(sum(e["uber_net"] for e in entries), 2)
    total_deductions = round(total_gross - total_net, 2)

    return {
        "task":             "uber_journal_entries",
        "target_date":      str(target),
        "stores":           len(entries),
        "total_gross":      total_gross,
        "total_deductions": total_deductions,
        "total_net":        total_net,
        "entries":          entries,
    }


# --- Approve to R365 ---

@router.post("/approve/pos-r365")
def approve_pos_to_r365(req: DateRequest):
    """Push auto-approved POS reconciliation results to R365.
    TODO: Wire to R365 API once credentials available."""
    from graph_db import run_query

    target = req.target_date or date.today()

    records = run_query("""
        MATCH (rec:Reconciliation {date: $date, status: 'approved'})-[:FOR_STORE]->(s:Store)
        RETURN s.store_id AS store_id, rec.date AS target_date,
               rec.pos_net_sales AS pos_net_sales, rec.r365_imported AS r365_imported,
               rec.delta AS delta
        ORDER BY s.store_id
    """, {"date": str(target)})

    if not records:
        raise HTTPException(status_code=404, detail=f"No approved reconciliation for {target}")

    return {
        "target_date":    str(target),
        "approved_count": len(records),
        "r365_status":    "pending_integration",
        "entries":        records,
    }


@router.post("/approve/uber-journal")
def approve_uber_to_r365(req: DateRequest):
    """Push Uber journal entries to R365.
    TODO: Wire to R365 API once credentials available."""
    from graph_db import run_query

    target = req.target_date or date.today()

    records = run_query("""
        MATCH (je:JournalEntry {date: $date})-[:FOR_STORE]->(s:Store)
        RETURN s.store_id AS store_id, je.date AS target_date,
               je.uber_gross AS uber_gross, je.commission AS commission,
               je.ads AS ads, je.marketing AS marketing, je.uber_net AS uber_net
        ORDER BY s.store_id
    """, {"date": str(target)})

    if not records:
        raise HTTPException(status_code=404, detail=f"No journal entries for {target}")

    return {
        "target_date":        str(target),
        "journal_entry_count": len(records),
        "r365_status":        "pending_integration",
        "entries":            records,
    }


@router.get("/results/{target_date}")
def get_results(target_date: date):
    """Get all bakery results for a date from Neo4j."""
    from graph_db import run_query

    reconciliations = run_query("""
        MATCH (rec:Reconciliation {date: $date})-[:FOR_STORE]->(s:Store)
        RETURN s.store_id AS store_id, rec.pos_net_sales AS pos_net_sales,
               rec.r365_imported AS r365_imported, rec.delta AS delta,
               rec.status AS status
        ORDER BY s.store_id
    """, {"date": str(target_date)})

    journal_entries = run_query("""
        MATCH (je:JournalEntry {date: $date})-[:FOR_STORE]->(s:Store)
        RETURN s.store_id AS store_id, je.uber_gross AS uber_gross,
               je.commission AS commission, je.ads AS ads,
               je.marketing AS marketing, je.uber_net AS uber_net
        ORDER BY s.store_id
    """, {"date": str(target_date)})

    if not reconciliations and not journal_entries:
        raise HTTPException(status_code=404, detail=f"No results for {target_date}")

    return {
        "pos_r365":      reconciliations,
        "uber_journals": journal_entries,
    }
