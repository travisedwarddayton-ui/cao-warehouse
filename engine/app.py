"""CAO Warehouse — Consolidated multi-LOB engine.

Serves all 5 Lines of Business on a single FastAPI instance (port 8100):
  /bakery     — POS reconciliation
  /sportsbook — ATH Movil deposit validation
  /property   — Rent payment monitoring
  /fitness    — Member churn analysis
  /email      — Email triage & briefing
"""

from datetime import datetime

from fastapi import FastAPI

from bakery.router import router as bakery_router
from sportsbook.router import router as sportsbook_router
from property.router import router as property_router
from fitness.router import router as fitness_router
from email_cc.router import router as email_router

app = FastAPI(title="CAO Warehouse Engine", version="1.0.0")

# Mount all LOB routers
app.include_router(bakery_router)
app.include_router(sportsbook_router)
app.include_router(property_router)
app.include_router(fitness_router)
app.include_router(email_router)

LOBS = ["bakery", "sportsbook", "property", "fitness", "email"]


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "cao-warehouse",
        "timestamp": datetime.utcnow().isoformat(),
        "lobs": LOBS,
    }
