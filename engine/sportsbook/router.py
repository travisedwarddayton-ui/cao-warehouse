"""Sportsbook LOB Router — ATH Movil deposit validation endpoints."""

import os
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from sportsbook.extractors.ath_movil import extract_deposits
from sportsbook.extractors.players import extract_players
from sportsbook.validation.deposits import validate_deposits

router = APIRouter(prefix="/sportsbook", tags=["sportsbook"])

DATA_DIR = os.environ.get("SPORTSBOOK_DATA_DIR", "/app/data/sportsbook")


class ExtractRequest(BaseModel):
    target_date: date | None = None


class ValidateRequest(BaseModel):
    target_date: date | None = None


class ValidationResult(BaseModel):
    deposit_id: str
    timestamp: str
    depositor_name: str
    depositor_phone: str
    amount: float
    player_id: str | None
    account_name: str | None
    phone_match: bool
    account_suspended: bool
    decision: str
    new_balance: float | None


class ValidateResponse(BaseModel):
    target_date: str
    total_deposits: int
    auto_credited: int
    flagged: int
    total_amount: float
    auto_credited_amount: float
    flagged_amount: float
    results: list[ValidationResult]


@router.get("/health")
def health():
    return {"status": "ok", "lob": "sportsbook", "timestamp": datetime.utcnow().isoformat()}


@router.post("/extract")
def extract(req: ExtractRequest):
    target = req.target_date or date.today()

    deposit_count = extract_deposits(target, DATA_DIR)
    player_count = extract_players(target, DATA_DIR)

    return {
        "lob": "sportsbook",
        "target_date": str(target),
        "extracted": {
            "deposits": deposit_count,
            "players": player_count,
        },
    }


@router.post("/validate", response_model=ValidateResponse)
def validate(req: ValidateRequest):
    target = req.target_date or date.today()

    results = validate_deposits(target, DATA_DIR)

    auto_credited = [r for r in results if r["decision"] == "auto_credit"]
    flagged = [r for r in results if r["decision"] != "auto_credit"]

    return ValidateResponse(
        target_date=str(target),
        total_deposits=len(results),
        auto_credited=len(auto_credited),
        flagged=len(flagged),
        total_amount=round(sum(r["amount"] for r in results), 2),
        auto_credited_amount=round(sum(r["amount"] for r in auto_credited), 2),
        flagged_amount=round(sum(r["amount"] for r in flagged), 2),
        results=[ValidationResult(**{k: v for k, v in r.items() if k in ValidationResult.model_fields}) for r in results],
    )


@router.get("/results/{target_date}")
def get_results(target_date: date):
    import duckdb

    results_path = os.path.join(DATA_DIR, "validations", f"{target_date}.parquet")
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
