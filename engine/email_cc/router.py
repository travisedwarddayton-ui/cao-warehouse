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
from email_cc.embeddings import embed_emails, semantic_search, classify_single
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

    result = extract_emails(target, DATA_DIR)
    attachment_count = extract_attachments(target, DATA_DIR)

    return {
        "lob": "email",
        "target_date": str(target),
        "extracted": {
            "emails": result["total"],
            "attachments": attachment_count,
        },
        "accounts": result["accounts"],
    }


@router.post("/classify")
def classify(req: ClassifyRequest):
    target = req.target_date or date.today()

    results  = classify_emails()
    briefing = generate_briefing(target)

    return {
        "lob":                   "email",
        "target_date":           str(target),
        "by_urgency":            results["by_urgency"],
        "by_business_line":      results["by_business_line"],
        "action_required_count": results["action_required_count"],
        "briefing":              briefing,
    }


@router.get("/briefing/{target_date}")
def get_briefing(target_date: date):
    from email_cc.classification.triage import generate_briefing
    return generate_briefing(target_date)


@router.get("/results/{target_date}")
def get_results(target_date: date):
    from graph_db import run_query
    results = run_query("""
        MATCH (e:Email)
        WHERE toString(e.date) STARTS WITH $date
        RETURN e.email_id AS email_id, e.subject AS subject,
               e.sender AS sender, e.date AS date,
               e.business_line AS business_line, e.urgency_score AS urgency_score,
               e.action_required AS action_required, e.status AS status
        ORDER BY e.urgency_score DESC, e.date DESC
    """, {"date": str(target_date)})
    return results


# --- Embedding & Semantic Search Endpoints ---


@router.post("/classify-smart")
def classify_smart(req: ClassifyRequest):
    """Smart classify: graph community neighbor vote → keyword triage fallback."""
    from graph_db import run_query, run_write

    target = req.target_date or date.today()

    # Find unclassified emails
    unclassified = run_query("""
        MATCH (e:Email)
        WHERE e.urgency_score IS NULL OR e.urgency_score = 0
        RETURN e.email_id AS email_id, e.subject AS subject, e.body_preview AS body_preview
    """)

    classified_count = 0
    action_count = 0

    for row in unclassified:
        result = classify_single(row["email_id"], row["subject"] or "", row["body_preview"] or "")
        if result and result["confidence"] > 0.3:
            urgency = result["urgency"]
            run_write("""
                MATCH (e:Email {email_id: $email_id})
                SET e.business_line   = $business_line,
                    e.urgency_score   = $urgency,
                    e.action_required = ($urgency >= 6)
            """, {
                "email_id":      row["email_id"],
                "business_line": result["business_line"],
                "urgency":       urgency,
            })
            classified_count += 1
            if urgency >= 6:
                action_count += 1

    return {
        "lob":                   "email",
        "target_date":           str(target),
        "method":                "graph_community_vote",
        "classified":            classified_count,
        "action_required_count": action_count,
    }


@router.post("/embed")
def embed():
    """Embed all unembedded :Email nodes. Stores vectors directly on nodes."""
    count = embed_emails()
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
    """Trigger community detection — replaces KMeans clustering.

    Louvain runs on SIMILAR_TO edges and auto-discovers communities.
    No k to choose, no pickle, no retraining.
    """
    stats = detect_communities()
    return {"status": "communities_detected", "stats": stats}


@router.post("/save-classifier")
def save_labels(req: ClusterLabelRequest):
    """Save classifier after LLM labels the clusters from /train-classifier."""
    global _cluster_result

    apply_community_labels(req.label_map)
    return {"status": "labels_applied"}


@router.post("/label-clusters")
def label_clusters(req: LabelClustersRequest):
    """Send cluster samples to LLM for automatic labeling. Returns label_map for /save-classifier."""
    import anthropic
    import json as json_mod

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
        client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )
        label_map = json_mod.loads(msg.content[0].text)
        return {"label_map": label_map}

    except Exception as e:
        # Fallback: auto-label based on account distribution
        label_map = {}
        account_to_lob = {
            "Cdevarona5@gmail.com": "executive",
            "Carlos@duorecovery.com": "fitness",
            "Carlos@rpmmiami.com": "property",
            "Cdevarona@wininpr.com": "sportsbook",
            "Accounting@wininpr.com": "sportsbook",
            "Caorlos@caobakerycafe.com": "bakery",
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
    """Build/refresh email graph — embed unembedded nodes, wire SIMILAR_TO edges."""
    init_constraints()
    result = bulk_build_graph()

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
