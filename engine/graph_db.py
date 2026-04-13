"""Neo4j — sole database for CAO Holdings warehouse.

Neo4j is the single source of truth:
  - Structured LOB data as typed nodes with relationships
  - Vector embeddings stored ON :Email nodes (384-dim, cosine)
  - Community detection via GDS Louvain (automatic, no k selection)
  - All queries in Cypher — no DuckDB, no SQL, no parquet intermediaries

Node labels per LOB:
  Email:      :Email :Account :Contact :Community :Attachment :Chunk
  Bakery:     :Store :PosRecord :R365Record :UberRecord :BankDeposit :Lease :Reconciliation
  Property:   :Property :Tenant :RentPayment
  Sportsbook: :Player :SBDeposit :Validation
  Fitness:    :Member :Attendance :FirstTimer :ChurnRisk
"""

import os
import logging
from neo4j import GraphDatabase, Driver

logger = logging.getLogger(__name__)

_driver: Driver | None = None

NEO4J_URI      = os.environ.get("NEO4J_URI",      "bolt://neo4j:7687")
NEO4J_USER     = os.environ.get("NEO4J_USER",     "neo4j")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "cao_warehouse_2026")

VECTOR_DIM        = 384
VECTOR_SIMILARITY = "cosine"


def get_driver() -> Driver:
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
        logger.info(f"Neo4j driver connected: {NEO4J_URI}")
    return _driver


def run_query(cypher: str, params: dict = None) -> list[dict]:
    """Execute a read Cypher query. Returns list of dicts."""
    with get_driver().session() as s:
        result = s.run(cypher, params or {})
        return [dict(r) for r in result]


def run_write(cypher: str, params: dict = None) -> None:
    """Execute a write Cypher statement."""
    with get_driver().session() as s:
        s.execute_write(lambda tx: tx.run(cypher, params or {}))


def run_write_batch(cypher: str, rows: list[dict]) -> int:
    """Execute a batched UNWIND write. Returns row count."""
    if not rows:
        return 0
    with get_driver().session() as s:
        s.execute_write(lambda tx: tx.run(cypher, {"rows": rows}))
    return len(rows)


# ── Schema init ───────────────────────────────────────────────────────────────

def init_schema():
    """Create constraints, indexes, and vector indexes. Safe to run multiple times."""
    with get_driver().session() as s:
        _create_constraints(s)
        _create_vector_indexes(s)
        _create_lookup_indexes(s)
    _seed_accounts()
    logger.info("Neo4j schema ready")


def _create_constraints(s):
    constraints = [
        # Email LOB
        "CREATE CONSTRAINT email_id      IF NOT EXISTS FOR (e:Email)      REQUIRE e.email_id      IS UNIQUE",
        "CREATE CONSTRAINT account_email IF NOT EXISTS FOR (a:Account)    REQUIRE a.email          IS UNIQUE",
        "CREATE CONSTRAINT contact_email IF NOT EXISTS FOR (c:Contact)    REQUIRE c.email          IS UNIQUE",
        "CREATE CONSTRAINT community_id  IF NOT EXISTS FOR (c:Community)  REQUIRE c.community_id   IS UNIQUE",
        "CREATE CONSTRAINT attach_id     IF NOT EXISTS FOR (a:Attachment) REQUIRE a.attachment_id  IS UNIQUE",
        "CREATE CONSTRAINT chunk_id      IF NOT EXISTS FOR (c:Chunk)      REQUIRE c.chunk_id       IS UNIQUE",
        # Bakery
        "CREATE CONSTRAINT store_id      IF NOT EXISTS FOR (s:Store)      REQUIRE s.store_id       IS UNIQUE",
        # Property
        "CREATE CONSTRAINT property_id   IF NOT EXISTS FOR (p:Property)   REQUIRE p.property_id    IS UNIQUE",
        "CREATE CONSTRAINT tenant_id     IF NOT EXISTS FOR (t:Tenant)     REQUIRE t.tenant_id      IS UNIQUE",
        # Sportsbook
        "CREATE CONSTRAINT player_id     IF NOT EXISTS FOR (p:Player)     REQUIRE p.player_id      IS UNIQUE",
        "CREATE CONSTRAINT sbdeposit_id  IF NOT EXISTS FOR (d:SBDeposit)  REQUIRE d.deposit_id     IS UNIQUE",
        # Fitness
        "CREATE CONSTRAINT member_id     IF NOT EXISTS FOR (m:Member)     REQUIRE m.member_id      IS UNIQUE",
    ]
    for c in constraints:
        try:
            s.run(c)
        except Exception as e:
            logger.debug(f"Constraint: {e}")


def _create_vector_indexes(s):
    indexes = [
        # Email semantic search — 384-dim cosine (all-MiniLM-L6-v2)
        (
            "CREATE VECTOR INDEX email_embedding IF NOT EXISTS "
            "FOR (e:Email) ON (e.embedding) "
            f"OPTIONS {{indexConfig: {{`vector.dimensions`: {VECTOR_DIM}, "
            f"`vector.similarity_function`: '{VECTOR_SIMILARITY}'}}}}"
        ),
        # Attachment chunk search — same model
        (
            "CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS "
            "FOR (c:Chunk) ON (c.embedding) "
            f"OPTIONS {{indexConfig: {{`vector.dimensions`: {VECTOR_DIM}, "
            f"`vector.similarity_function`: '{VECTOR_SIMILARITY}'}}}}"
        ),
    ]
    for idx in indexes:
        try:
            s.run(idx)
            logger.info("Vector index ready")
        except Exception as e:
            logger.debug(f"Vector index: {e}")


def _create_lookup_indexes(s):
    indexes = [
        "CREATE INDEX email_date      IF NOT EXISTS FOR (e:Email)      ON (e.date)",
        "CREATE INDEX email_account   IF NOT EXISTS FOR (e:Email)      ON (e.account)",
        "CREATE INDEX email_urgency   IF NOT EXISTS FOR (e:Email)      ON (e.urgency_score)",
        "CREATE INDEX email_lob       IF NOT EXISTS FOR (e:Email)      ON (e.business_line)",
        "CREATE INDEX pos_date        IF NOT EXISTS FOR (p:PosRecord)  ON (p.date)",
        "CREATE INDEX r365_date       IF NOT EXISTS FOR (r:R365Record) ON (r.date)",
        "CREATE INDEX deposit_date    IF NOT EXISTS FOR (d:SBDeposit)  ON (d.date)",
        "CREATE INDEX attend_date     IF NOT EXISTS FOR (a:Attendance) ON (a.date)",
        "CREATE INDEX rent_month      IF NOT EXISTS FOR (r:RentPayment) ON (r.month)",
    ]
    for idx in indexes:
        try:
            s.run(idx)
        except Exception as e:
            logger.debug(f"Index: {e}")


def _seed_accounts():
    """Seed Carlos's email accounts as :Account nodes. Idempotent via MERGE."""
    accounts = [
        {"email": "Cdevarona5@gmail.com",     "business_line": "executive",  "weight": 0.20},
        {"email": "Carlos@duorecovery.com",   "business_line": "fitness",    "weight": 0.10},
        {"email": "Carlos@rpmmiami.com",      "business_line": "property",   "weight": 0.12},
        {"email": "Cdevarona@wininpr.com",    "business_line": "sportsbook", "weight": 0.15},
        {"email": "Accounting@wininpr.com",   "business_line": "sportsbook", "weight": 0.08},
        {"email": "Carlos@caobakerycafe.com", "business_line": "bakery",     "weight": 0.35},
        {"email": "Yvette@caobakerycafe.com", "business_line": "bakery",     "weight": 0.15},
        {"email": "gsantana@wininpr.com",     "business_line": "sportsbook", "weight": 0.05},
    ]
    run_write_batch(
        """
        UNWIND $rows AS row
        MERGE (a:Account {email: row.email})
        SET a.business_line = row.business_line,
            a.weight        = row.weight,
            a.owner         = 'Carlos de Varona'
        """,
        accounts,
    )
    logger.info(f"Seeded {len(accounts)} Account nodes")
