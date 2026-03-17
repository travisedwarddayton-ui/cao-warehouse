"""DuckDB persistent warehouse — schema init, connection management, vector search.

On startup, initializes the warehouse schema from schema.sql with all PKs, FKs,
and column annotations. The Neo4j agent reads information_schema to discover
relationships. DuckDB vss extension provides vector similarity search.
"""

import os
import logging

import duckdb

logger = logging.getLogger(__name__)

WAREHOUSE_DB = os.environ.get("WAREHOUSE_DB", "/app/data/db/warehouse.duckdb")
# schema.sql is copied into /app/ during Docker build
SCHEMA_SQL = os.path.join(os.path.dirname(__file__), "schema.sql")


def get_connection() -> duckdb.DuckDBPyConnection:
    """Get a connection to the persistent warehouse database."""
    return duckdb.connect(WAREHOUSE_DB)


def init_schema():
    """Initialize warehouse schema from schema.sql. Safe to run multiple times (IF NOT EXISTS)."""
    schema_path = SCHEMA_SQL
    if not os.path.exists(schema_path):
        # Try relative to engine dir
        schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")

    if not os.path.exists(schema_path):
        logger.warning("schema.sql not found — skipping schema init")
        return

    con = get_connection()

    with open(schema_path) as f:
        sql = f.read()

    # Execute each statement separately (DuckDB doesn't support multi-statement execute)
    statements = []
    current = []
    for line in sql.split("\n"):
        stripped = line.strip()
        if stripped.startswith("--") or not stripped:
            continue
        current.append(line)
        if stripped.endswith(";"):
            statements.append("\n".join(current))
            current = []

    success = 0
    errors = 0
    for stmt in statements:
        try:
            con.execute(stmt)
            success += 1
        except Exception as e:
            # Log but don't fail — table may already exist
            errors += 1
            logger.debug(f"Schema statement skipped: {e}")

    # Initialize vss extension for vector search
    try:
        con.execute("INSTALL vss; LOAD vss;")
        logger.info("DuckDB vss extension loaded")
    except Exception as e:
        logger.warning(f"vss extension not available: {e}")

    con.close()
    logger.info(f"Schema init complete: {success} statements executed, {errors} skipped")


def init_vector_table():
    """Vectors now live in Neo4j (native vector index on Email.embedding).
    DuckDB no longer stores embeddings. This function is kept for backward
    compatibility but is a no-op.
    """
    logger.info("Vectors stored in Neo4j (native vector index). DuckDB vss not needed.")
