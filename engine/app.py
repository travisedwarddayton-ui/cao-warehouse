"""CAO Warehouse — Consolidated multi-LOB engine.

Serves all 5 Lines of Business on a single FastAPI instance (port 8100):
  /bakery     — POS reconciliation
  /sportsbook — ATH Movil deposit validation
  /property   — Rent payment monitoring
  /fitness    — Member churn analysis
  /email      — Email triage, embedding, semantic search & briefing

Stack:
  DuckDB    — structured data + vector embeddings (source of truth)
  Neo4j     — live cross-LOB entity graph
  Ollama    — LLM for classification edge cases + briefing narration
  n8n       — orchestration (all operational flows)
"""

import logging
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI

from bakery.router import router as bakery_router
from sportsbook.router import router as sportsbook_router
from property.router import router as property_router
from fitness.router import router as fitness_router
from email_cc.router import router as email_router
from db import init_schema, init_vector_table

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

LOBS = ["bakery", "sportsbook", "property", "fitness", "email"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: init DuckDB schema + vector tables."""
    logger.info("Initializing warehouse schema...")
    init_schema()
    init_vector_table()
    logger.info("Warehouse ready")
    yield
    logger.info("Shutting down")


app = FastAPI(title="CAO Warehouse Engine", version="2.0.0", lifespan=lifespan)

# Mount all LOB routers
app.include_router(bakery_router)
app.include_router(sportsbook_router)
app.include_router(property_router)
app.include_router(fitness_router)
app.include_router(email_router)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "cao-warehouse",
        "version": "2.0.0",
        "timestamp": datetime.utcnow().isoformat(),
        "lobs": LOBS,
        "stack": ["duckdb", "neo4j", "ollama", "n8n"],
    }
