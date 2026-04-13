"""Email Embedding Service — vectors stored on :Email nodes in Neo4j.

sentence-transformer (all-MiniLM-L6-v2) generates 384-dim embeddings.
Vectors are SET directly on the (:Email) node — no separate table.
Neo4j native vector index handles cosine similarity search.

Community detection (Louvain via GDS) runs on SIMILAR_TO edges,
which are built automatically from vector index queries.
"""

import logging
import numpy as np
from sentence_transformers import SentenceTransformer

from graph_db import get_driver, run_query, run_write_batch

logger = logging.getLogger(__name__)

_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        logger.info("Loading sentence-transformer model (all-MiniLM-L6-v2)...")
        _model = SentenceTransformer("all-MiniLM-L6-v2")
        logger.info("Model loaded")
    return _model


def embed_text(text: str) -> list[float]:
    """Embed a single string. Returns 384-dim vector."""
    return _get_model().encode(text, normalize_embeddings=True).tolist()


def embed_batch(texts: list[str]) -> np.ndarray:
    """Embed a list of strings. Returns (N, 384) array."""
    return _get_model().encode(
        texts, batch_size=256, normalize_embeddings=True, show_progress_bar=True
    )


def embed_emails() -> int:
    """Embed all :Email nodes that don't have an embedding yet.

    Fetches unembedded emails from Neo4j, runs sentence-transformer,
    writes embedding back to each node. Returns count embedded.
    """
    unembedded = run_query("""
        MATCH (e:Email)
        WHERE e.embedding IS NULL
        RETURN e.email_id AS email_id,
               coalesce(e.subject, '') AS subject,
               coalesce(e.body_preview, '') AS body_preview
    """)

    if not unembedded:
        logger.info("No new emails to embed")
        return 0

    email_ids = [r["email_id"] for r in unembedded]
    texts     = [r["subject"] + " " + r["body_preview"] for r in unembedded]

    logger.info(f"Embedding {len(texts)} emails...")
    vectors = embed_batch(texts)

    rows = [
        {"email_id": eid, "embedding": vec.tolist()}
        for eid, vec in zip(email_ids, vectors)
    ]

    run_write_batch("""
        UNWIND $rows AS row
        MATCH (e:Email {email_id: row.email_id})
        SET e.embedding = row.embedding
    """, rows)

    logger.info(f"Embedded {len(rows)} emails")
    return len(rows)


def semantic_search(query: str, limit: int = 10, filters: dict = None) -> list[dict]:
    """Semantic search via Neo4j vector index.

    Single Cypher query: vector similarity + community context + entity links.
    """
    query_vec = embed_text(query)

    filter_clause = ""
    if filters:
        parts = []
        if filters.get("business_line"):
            parts.append(f"e.business_line = '{filters['business_line']}'")
        if filters.get("status"):
            parts.append(f"e.status = '{filters['status']}'")
        if filters.get("action_required"):
            parts.append("e.action_required = true")
        if parts:
            filter_clause = "WHERE " + " AND ".join(parts)

    results = run_query(f"""
        CALL db.index.vector.queryNodes('email_embedding', $limit, $query_vec)
        YIELD node AS e, score
        {filter_clause}
        OPTIONAL MATCH (e)-[:IN_COMMUNITY]->(c:Community)
        OPTIONAL MATCH (e)-[:SENT_BY]->(contact:Contact)
        OPTIONAL MATCH (e)-[:ABOUT]->(entity)
        RETURN
            e.email_id        AS email_id,
            e.subject         AS subject,
            e.sender          AS sender,
            e.date            AS date,
            e.business_line   AS business_line,
            e.urgency_score   AS urgency_score,
            e.action_required AS action_required,
            e.status          AS status,
            score,
            c.name            AS community,
            collect(DISTINCT labels(entity)[0]) AS entity_types
        ORDER BY score DESC
    """, {"limit": limit, "query_vec": query_vec})

    return results


def classify_single(email_id: str, subject: str, body_preview: str) -> dict | None:
    """Classify a single email via graph community lookup (no sklearn, no pkl).

    Embeds the text, queries Neo4j vector index for nearest neighbors,
    returns majority-vote community label. Returns None if no community found.
    """
    text = (subject or "") + " " + (body_preview or "")
    vec  = embed_text(text)

    neighbors = run_query("""
        CALL db.index.vector.queryNodes('email_embedding', 10, $vec)
        YIELD node AS e, score
        WHERE score > 0.5 AND e.email_id <> $email_id
        MATCH (e)-[:IN_COMMUNITY]->(c:Community)
        RETURN c.name AS community,
               c.business_line AS business_line,
               c.urgency AS urgency,
               count(*) AS votes
        ORDER BY votes DESC
        LIMIT 1
    """, {"vec": vec, "email_id": email_id})

    if not neighbors:
        return None

    top = neighbors[0]
    return {
        "email_id":      email_id,
        "community":     top["community"],
        "business_line": top["business_line"],
        "urgency":       top.get("urgency", 5),
        "confidence":    top["votes"] / 10.0,
    }
