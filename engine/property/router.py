"""Property Management LOB Router — rent monitoring endpoints."""

import os
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from property.extractors.properties import extract_properties
from property.extractors.tenants import extract_tenants
from property.extractors.rent_payments import extract_rent_payments
from property.alerting.rent_check import check_rent_payments

router = APIRouter(prefix="/property", tags=["property"])

DATA_DIR = os.environ.get("PROPERTY_DATA_DIR", "/app/data/property")


class ExtractRequest(BaseModel):
    target_date: date | None = None


class CheckPaymentsRequest(BaseModel):
    target_date: date | None = None


class PaymentAlert(BaseModel):
    tenant_id: str
    property_id: str
    month: str
    amount_due: float
    amount_paid: float
    date_paid: str | None
    days_late: int
    tenant_name: str
    tenant_phone: str
    tenant_email: str
    address: str
    unit_number: str
    owner: str
    balance_owed: float
    alert_type: str
    channel: str


class CheckPaymentsResponse(BaseModel):
    target_date: str
    total_delinquent: int
    reminders: int
    notify_team: int
    three_day_notices: int
    evictions: int
    total_owed: float
    results: list[PaymentAlert]


@router.get("/health")
def health():
    return {"status": "ok", "lob": "property", "timestamp": datetime.utcnow().isoformat()}


@router.post("/extract")
def extract(req: ExtractRequest):
    target = req.target_date or date.today()

    property_count = extract_properties(target)
    tenant_count   = extract_tenants(target)
    payment_count  = extract_rent_payments(target)

    return {
        "lob":          "property",
        "target_date":  str(target),
        "extracted": {
            "properties":    property_count,
            "tenants":       tenant_count,
            "rent_payments": payment_count,
        },
    }


@router.post("/check-payments", response_model=CheckPaymentsResponse)
def check_payments(req: CheckPaymentsRequest):
    target = req.target_date or date.today()
    month  = target.strftime("%Y-%m")

    results      = check_rent_payments(month)
    reminders    = [r for r in results if r["alert_type"] == "reminder"]
    notify_team  = [r for r in results if r["alert_type"] == "notify_team"]
    three_day    = [r for r in results if r["alert_type"] == "3_day_notice"]
    evictions    = [r for r in results if r["alert_type"] == "eviction"]

    return CheckPaymentsResponse(
        target_date=str(target),
        total_delinquent=len(results),
        reminders=len(reminders),
        notify_team=len(notify_team),
        three_day_notices=len(three_day),
        evictions=len(evictions),
        total_owed=round(sum(r["balance_owed"] for r in results), 2),
        results=[PaymentAlert(**{k: v for k, v in r.items() if k in PaymentAlert.model_fields}) for r in results],
    )


@router.get("/results/{target_date}")
def get_results(target_date: date):
    """Get rent payment alerts for a month from Neo4j."""
    from graph_db import run_query

    month = target_date.strftime("%Y-%m")

    records = run_query("""
        MATCH (a:Alert {month: $month})-[:FOR_TENANT]->(t:Tenant)-[:LEASES]->(p:Property)
        RETURN t.tenant_id AS tenant_id, p.property_id AS property_id,
               a.month AS month, a.balance_owed AS balance_owed,
               a.days_late AS days_late, a.alert_type AS alert_type,
               a.channel AS channel, t.name AS tenant_name,
               t.phone AS tenant_phone, t.email AS tenant_email,
               p.address AS address, p.unit_number AS unit_number, p.owner AS owner
        ORDER BY a.days_late DESC
    """, {"month": month})

    if not records:
        raise HTTPException(status_code=404, detail=f"No alerts for {month}")

    return records
