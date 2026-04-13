"""Fitness Studios LOB Router — churn analysis endpoints."""

import os
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fitness.extractors.members import extract_members
from fitness.extractors.first_timers import extract_first_timers
from fitness.extractors.attendance import extract_attendance
from fitness.analysis.churn import analyze_churn

router = APIRouter(prefix="/fitness", tags=["fitness"])

DATA_DIR = os.environ.get("FITNESS_DATA_DIR", "/app/data/fitness")


class ExtractRequest(BaseModel):
    target_date: date | None = None


class ChurnRequest(BaseModel):
    week_end_date: date | None = None


class ChurnResult(BaseModel):
    member_id: str
    visits_this_week: int
    visits_prior_week: int
    trend: str
    risk_score: float
    week_ending: str


class ChurnResponse(BaseModel):
    week_ending: str
    total_members_analyzed: int
    at_risk: int
    declining: int
    stable: int
    improving: int
    results: list[ChurnResult]


@router.get("/health")
def health():
    return {"status": "ok", "lob": "fitness", "timestamp": datetime.utcnow().isoformat()}


@router.post("/extract")
def extract(req: ExtractRequest):
    target = req.target_date or date.today()

    member_count     = extract_members(target)
    first_timer_count = extract_first_timers(target)
    attendance_count = extract_attendance(target)

    return {
        "lob":          "fitness",
        "target_date":  str(target),
        "extracted": {
            "members":      member_count,
            "first_timers": first_timer_count,
            "attendance":   attendance_count,
        },
    }


@router.post("/analyze-churn", response_model=ChurnResponse)
def churn(req: ChurnRequest):
    week_end = req.week_end_date or date.today()

    results   = analyze_churn(week_end)
    at_risk   = [r for r in results if r["risk_score"] >= 0.5]
    declining = [r for r in results if r["trend"] == "declining"]
    stable    = [r for r in results if r["trend"] == "stable"]
    improving = [r for r in results if r["trend"] == "improving"]

    return ChurnResponse(
        week_ending=str(week_end),
        total_members_analyzed=len(results),
        at_risk=len(at_risk),
        declining=len(declining),
        stable=len(stable),
        improving=len(improving),
        results=[ChurnResult(**{k: v for k, v in r.items() if k in ChurnResult.model_fields}) for r in results],
    )


@router.get("/results/{target_date}")
def get_results(target_date: date):
    """Get churn risk analysis for a week from Neo4j."""
    from graph_db import run_query

    records = run_query("""
        MATCH (cr:ChurnRisk {week_ending: $week_end})-[:FOR_MEMBER]->(m:Member)
        RETURN m.member_id AS member_id, m.name AS name, m.plan_type AS plan_type,
               cr.visits_this_week AS visits_this_week,
               cr.visits_prior_week AS visits_prior_week,
               cr.trend AS trend, cr.risk_score AS risk_score,
               cr.week_ending AS week_ending
        ORDER BY cr.risk_score DESC
    """, {"week_end": str(target_date)})

    if not records:
        raise HTTPException(status_code=404, detail=f"No churn analysis for {target_date}")

    return records
