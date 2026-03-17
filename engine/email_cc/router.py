"""Email Command Center LOB Router — triage, briefing, and IMAP streaming."""

import json
import os
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from email_cc.extractors.email_ingest import extract_emails
from email_cc.extractors.attachments import extract_attachments
from email_cc.extractors.imap_stream import EmailStreamer
from email_cc.classification.triage import classify_emails, generate_briefing
from email_cc.embeddings import embed_emails, semantic_search, train_classifier, save_classifier, classify_single
from email_cc.attachments_graph import process_attachment, search_attachments
from email_cc.graph import (
    bulk_build_graph, add_email_to_graph, detect_communities,
    label_communities_via_llm, apply_community_labels,
    classify_email_from_graph, get_graph_stats, init_constraints,
    compute_community_priorities, check_community_drift,
    relabel_drifted_communities, semantic_search_graph,
)

router = APIRouter(prefix="/email", tags=["email"])

DATA_DIR = os.environ.get("EMAIL_DATA_DIR", "/app/data/email")

# IMAP streaming — configured via IMAP_ACCOUNTS_JSON env var
# Format: [{"email": "...", "host": "...", "port": 993, "password": "..."}]
_streamer: EmailStreamer | None = None


class ExtractRequest(BaseModel):
    target_date: date | None = None


class ClassifyRequest(BaseModel):
    target_date: date | None = None


class SearchRequest(BaseModel):
    query: str
    limit: int = 10
    business_line: str | None = None
    status: str | None = None
    action_required: bool | None = None


class ClusterLabelRequest(BaseModel):
    label_map: dict  # {cluster_id: {"business_line": "...", "urgency": N, "name": "..."}}


class LabelClustersRequest(BaseModel):
    clusters: dict  # from /train-classifier response


@router.get("/health")
def health():
    stream_status = _streamer.status() if _streamer else []
    return {
        "status": "ok",
        "lob": "email",
        "timestamp": datetime.utcnow().isoformat(),
        "streaming": len(stream_status) > 0,
        "streams": stream_status,
    }


@router.post("/stream/start")
def start_stream():
    """Start IMAP IDLE streaming for all configured accounts."""
    global _streamer

    if _streamer:
        return {"status": "already_running", "streams": _streamer.status()}

    accounts_json = os.environ.get("IMAP_ACCOUNTS_JSON", "[]")
    accounts = json.loads(accounts_json)

    if not accounts:
        raise HTTPException(
            status_code=400,
            detail="No IMAP accounts configured. Set IMAP_ACCOUNTS_JSON env var.",
        )

    _streamer = EmailStreamer(accounts, DATA_DIR)
    _streamer.start()

    return {"status": "started", "streams": _streamer.status()}


@router.post("/stream/stop")
def stop_stream():
    """Stop all IMAP IDLE streams."""
    global _streamer

    if not _streamer:
        return {"status": "not_running"}

    _streamer.stop()
    _streamer = None

    return {"status": "stopped"}


@router.get("/stream/status")
def stream_status():
    """Get status of all IMAP IDLE streams."""
    if not _streamer:
        return {"streaming": False, "streams": []}

    return {"streaming": True, "streams": _streamer.status()}


@router.post("/extract")
def extract(req: ExtractRequest):
    target = req.target_date or date.today()

    email_count = extract_emails(target, DATA_DIR)
    attachment_count = extract_attachments(target, DATA_DIR)

    return {
        "lob": "email",
        "target_date": str(target),
        "extracted": {
            "emails": email_count,
            "attachments": attachment_count,
        },
    }


@router.post("/classify")
def classify(req: ClassifyRequest):
    target = req.target_date or date.today()

    results = classify_emails(target, DATA_DIR)
    briefing = generate_briefing(target, DATA_DIR)

    return {
        "lob": "email",
        "target_date": str(target),
        "classified": results["total"],
        "by_urgency": results["by_urgency"],
        "by_business_line": results["by_business_line"],
        "action_required_count": results["action_required_count"],
        "briefing": briefing,
    }


@router.get("/briefing/{target_date}")
def get_briefing(target_date: date):
    import duckdb

    briefing_path = os.path.join(DATA_DIR, "briefings", f"{target_date}.parquet")
    if not os.path.exists(briefing_path):
        raise HTTPException(status_code=404, detail=f"No briefing for {target_date}")

    con = duckdb.connect()
    df = con.execute(f"SELECT * FROM '{briefing_path}'").fetchdf()
    con.close()

    records = df.to_dict(orient="records")
    for r in records:
        for k, v in r.items():
            if isinstance(v, float) and (v != v):  # NaN check
                r[k] = None
    return records


@router.get("/results/{target_date}")
def get_results(target_date: date):
    import duckdb

    results_path = os.path.join(DATA_DIR, "classified", f"{target_date}.parquet")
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


# --- Embedding & Semantic Search Endpoints ---


@router.post("/classify-smart")
def classify_smart(req: ClassifyRequest):
    """Smart classification: uses trained sklearn classifier if available, falls back to keyword triage."""
    from db import get_connection
    import os

    target = req.target_date or date.today()
    classifier_path = "/app/data/db/email_classifier.pkl"

    if os.path.exists(classifier_path):
        # Trained classifier exists — use embedding-based classification
        con = get_connection()
        unclassified = con.execute(f"""
            SELECT e.email_id, e.subject, e.body_preview
            FROM email.emails e
            WHERE e.urgency_score = 0 OR e.business_line = '' OR e.business_line IS NULL
        """).fetchdf()

        classified_count = 0
        action_count = 0

        for _, row in unclassified.iterrows():
            result = classify_single(row["email_id"], row["subject"], row["body_preview"])
            if result and result["confidence"] > 0.5:
                con.execute("""
                    UPDATE email.emails
                    SET business_line = ?, urgency_score = ?,
                        action_required = CASE WHEN ? >= 6 THEN true ELSE false END
                    WHERE email_id = ?
                """, [result["business_line"], result["urgency"], result["urgency"], row["email_id"]])
                classified_count += 1
                if result["urgency"] >= 6:
                    action_count += 1

        con.close()

        return {
            "lob": "email",
            "target_date": str(target),
            "method": "trained_classifier",
            "classified": classified_count,
            "action_required_count": action_count,
        }
    else:
        # No classifier yet — fall back to keyword triage
        results = classify_emails(target, DATA_DIR)
        briefing = generate_briefing(target, DATA_DIR)

        return {
            "lob": "email",
            "target_date": str(target),
            "method": "keyword_triage",
            "classified": results["total"],
            "action_required_count": results["action_required_count"],
            "by_urgency": results["by_urgency"],
            "by_business_line": results["by_business_line"],
        }


@router.post("/embed")
def embed():
    """Embed all unembedded emails in the warehouse. Run after extract."""
    from db import get_connection

    con = get_connection()
    count = embed_emails(con)
    con.close()

    return {"embedded": count}


@router.post("/search")
def search(req: SearchRequest):
    """Semantic search via Neo4j vector index with full graph context.

    Single Cypher query returns: similar emails + community + sender + entity links.
    This is the RAG context builder — gives the LLM everything in one call.
    """
    from email_cc.embeddings import embed_text

    query_vec = embed_text(req.query)

    filters = {}
    if req.business_line:
        filters["business_line"] = req.business_line
    if req.status:
        filters["status"] = req.status
    if req.action_required is not None:
        filters["action_required"] = req.action_required

    results = semantic_search_graph(query_vec, req.limit, filters or None)

    return {"query": req.query, "count": len(results), "results": results}


@router.post("/train-classifier")
def train():
    """Cluster embeddings and return samples for LLM labeling."""
    from db import get_connection

    con = get_connection()
    result = train_classifier(con)
    con.close()

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    # Store the cluster result in memory for save_classifier
    global _cluster_result
    _cluster_result = result

    # Return cluster samples (without numpy arrays)
    return {
        "n_clusters": result["n_clusters"],
        "total_emails": result["total_emails"],
        "k_selection": result.get("k_selection"),
        "clusters": result["clusters"],
    }


@router.post("/save-classifier")
def save_labels(req: ClusterLabelRequest):
    """Save classifier after LLM labels the clusters from /train-classifier."""
    global _cluster_result

    if not _cluster_result:
        raise HTTPException(
            status_code=400,
            detail="No cluster result in memory. Run /train-classifier first.",
        )

    save_classifier(_cluster_result, req.label_map)
    _cluster_result = None

    return {"status": "classifier_saved"}


@router.post("/label-clusters")
def label_clusters(req: LabelClustersRequest):
    """Send cluster samples to LLM for automatic labeling. Returns label_map for /save-classifier."""
    import httpx

    ollama_url = os.environ.get("OLLAMA_URL", "http://ollama:11434")
    clusters = req.clusters

    prompt = "You are classifying email clusters for a business owner who runs a bakery chain (~20 stores), a sportsbook in Puerto Rico, rental properties, and fitness studios.\n\n"
    prompt += "For each cluster below, provide:\n- business_line: one of bakery, sportsbook, property, fitness, executive\n- urgency: 1-10 (10=most urgent)\n- name: short description of what these emails are about\n\n"

    for cid, info in clusters.items():
        prompt += f"Cluster {cid} ({info['count']} emails):\n"
        prompt += f"  Sample subjects: {info['sample_subjects'][:3]}\n"
        prompt += f"  Sample bodies: {info.get('sample_bodies', [])[:2]}\n"
        prompt += f"  Top accounts: {info.get('sample_accounts', {})}\n\n"

    prompt += "\nRespond with valid JSON only. Format:\n"
    prompt += '{"0": {"business_line": "bakery", "urgency": 6, "name": "POS daily reports"}, "1": {...}, ...}\n'

    try:
        resp = httpx.post(
            f"{ollama_url}/api/generate",
            json={
                "model": "smollm2:1.7b",
                "prompt": prompt,
                "stream": False,
                "format": "json",
            },
            timeout=120.0,
        )
        resp.raise_for_status()
        result = resp.json()
        label_text = result.get("response", "{}")

        import json as json_mod
        label_map = json_mod.loads(label_text)

        return {"label_map": label_map}

    except Exception as e:
        # Fallback: auto-label based on account distribution
        label_map = {}
        account_to_lob = {
            "carlos@lapanaderia.com": "bakery",
            "carlos@sportsbook-pr.com": "sportsbook",
            "carlos@devaronaproperty.com": "property",
            "carlos@duelfitness.com": "fitness",
            "admin@duelfitness.com": "fitness",
            "carlos@devarona.com": "executive",
            "carlos.devarona@gmail.com": "executive",
        }
        for cid, info in clusters.items():
            top_account = max(info.get("sample_accounts", {}), key=info.get("sample_accounts", {}).get, default="")
            biz_line = account_to_lob.get(top_account, "executive")
            label_map[str(cid)] = {
                "business_line": biz_line,
                "urgency": 5,
                "name": f"Cluster {cid}",
            }

        return {"label_map": label_map, "fallback": True, "error": str(e)}


# In-memory storage for cluster results between train and save calls
_cluster_result = None


# --- Neo4j Graph Endpoints ---


@router.post("/graph/build")
def build_graph():
    """One-time: build full email graph in Neo4j from DuckDB data."""
    from db import get_connection

    init_constraints()
    con = get_connection()
    result = bulk_build_graph(con)
    con.close()

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    return result


@router.post("/graph/detect-communities")
def communities():
    """Run community detection on the email graph. Returns community summaries."""
    result = detect_communities()
    return result


@router.post("/graph/label-communities")
def label_communities():
    """Auto-label communities via LLM and apply to graph."""
    # First detect communities
    community_result = detect_communities()

    if not community_result.get("communities"):
        raise HTTPException(status_code=400, detail="No communities found. Run /graph/build first.")

    # LLM labels them
    labels = label_communities_via_llm(community_result["communities"])

    # Apply to graph
    apply_community_labels(labels)

    return {
        "community_count": community_result["community_count"],
        "labels": labels,
    }


@router.post("/graph/classify/{email_id}")
def graph_classify(email_id: str):
    """Classify a single email using its graph neighborhood."""
    return classify_email_from_graph(email_id)


@router.get("/graph/stats")
def graph_stats():
    """Return email graph statistics."""
    return get_graph_stats()


@router.get("/graph/priorities")
def graph_priorities():
    """Compute priority scores for all communities using structural graph signals.

    Signals: velocity (48h), entity density, cross-LOB reach, sender concentration, acceleration.
    Returns communities ranked by priority score (highest = needs attention first).
    """
    return compute_community_priorities()


@router.get("/graph/drift")
def graph_drift():
    """Check which communities need re-labeling due to composition change.

    Triggers: >20% new emails since last label, unlabeled, or label older than 7 days.
    """
    return check_community_drift()


@router.post("/graph/process-attachment")
def graph_process_attachment(attachment_id: str, email_id: str, file_path: str,
                              file_type: str, filename: str):
    """Extract text from attachment, chunk, embed, and add to Neo4j graph.

    Creates (:Attachment) node with (:Chunk) children, each with embedding on node.
    Chunks are linked with NEXT_CHUNK edges (reading order) and ABOUT edges (entities).
    """
    result = process_attachment(attachment_id, email_id, file_path, file_type, filename)
    return result


@router.post("/graph/search-attachments")
def graph_search_attachments(req: SearchRequest):
    """Semantic search over document chunks via Neo4j vector index.

    Finds the specific paragraph/page that matches, not just the document.
    Returns chunk text, page number, filename, source email, and linked entities.
    """
    from email_cc.embeddings import embed_text

    query_vec = embed_text(req.query)
    results = search_attachments(query_vec, req.limit)
    return {"query": req.query, "count": len(results), "results": results}


@router.post("/graph/relabel")
def graph_relabel():
    """Re-label drifted communities via LLM. Called by daily neo4j-refresh flow.

    Detects communities whose composition has changed significantly,
    samples fresh emails, sends to LLM for new label, updates graph.
    """
    return relabel_drifted_communities()
