"""Email Embedding Service — vectorize emails for semantic search and classification.

Uses sentence-transformers (all-MiniLM-L6-v2) to embed subject + body_preview.
Embeddings stored in DuckDB email.embeddings with HNSW index for cosine similarity.

Bulk pipeline:
  1. embed_emails() — embed all unembedded emails in DuckDB
  2. cluster_and_label() — KMeans cluster + LLM labels clusters
  3. train_classifier() — train sklearn classifier on labeled data

Per-email pipeline (called from IMAP stream):
  1. embed_single() — embed one email, return vector
  2. classify_single() — classify using trained model, fallback to LLM
"""

import os
import logging
import pickle

import numpy as np
from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

# Lazy-loaded model
_model: SentenceTransformer | None = None
_classifier = None
_classifier_path = "/app/data/db/email_classifier.pkl"


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        logger.info("Loading sentence-transformer model (all-MiniLM-L6-v2)...")
        _model = SentenceTransformer("all-MiniLM-L6-v2")
        logger.info("Model loaded")
    return _model


def _get_classifier():
    global _classifier
    if _classifier is None and os.path.exists(_classifier_path):
        with open(_classifier_path, "rb") as f:
            _classifier = pickle.load(f)
        logger.info("Trained classifier loaded from disk")
    return _classifier


def embed_text(text: str) -> list[float]:
    """Embed a single text string. Returns 384-dim vector."""
    model = _get_model()
    return model.encode(text, normalize_embeddings=True).tolist()


def embed_batch(texts: list[str]) -> np.ndarray:
    """Embed a batch of texts. Returns (N, 384) array."""
    model = _get_model()
    return model.encode(texts, batch_size=256, normalize_embeddings=True, show_progress_bar=True)


def embed_emails(db_connection) -> int:
    """Embed all emails in DuckDB that don't have embeddings yet. Returns count embedded."""
    con = db_connection

    # Find unembedded emails
    unembedded = con.execute("""
        SELECT e.email_id, e.subject, e.body_preview
        FROM email.emails e
        LEFT JOIN email.embeddings emb ON e.email_id = emb.email_id
        WHERE emb.email_id IS NULL
    """).fetchdf()

    if unembedded.empty:
        logger.info("No new emails to embed")
        return 0

    # Combine subject + body for embedding
    texts = (unembedded["subject"].fillna("") + " " + unembedded["body_preview"].fillna("")).tolist()
    email_ids = unembedded["email_id"].tolist()

    logger.info(f"Embedding {len(texts)} emails...")
    vectors = embed_batch(texts)

    # Insert into DuckDB
    for i, (eid, vec) in enumerate(zip(email_ids, vectors)):
        con.execute(
            "INSERT OR IGNORE INTO email.embeddings (email_id, embedding) VALUES (?, ?)",
            [eid, vec.tolist()],
        )

    logger.info(f"Embedded {len(email_ids)} emails")
    return len(email_ids)


def semantic_search(db_connection, query: str, limit: int = 10, filters: dict = None) -> list[dict]:
    """Search emails by semantic similarity. Returns ranked results with scores."""
    query_vec = embed_text(query)

    where_clauses = []
    if filters:
        if filters.get("business_line"):
            where_clauses.append(f"e.business_line = '{filters['business_line']}'")
        if filters.get("status"):
            where_clauses.append(f"e.status = '{filters['status']}'")
        if filters.get("action_required"):
            where_clauses.append("e.action_required = true")

    where_sql = ""
    if where_clauses:
        where_sql = "WHERE " + " AND ".join(where_clauses)

    con = db_connection
    try:
        con.execute("LOAD vss;")
    except Exception:
        pass

    results = con.execute(f"""
        SELECT
            e.email_id, e.subject, e.sender, e.date,
            e.business_line, e.urgency_score, e.action_required, e.status,
            e.body_preview,
            array_cosine_distance(emb.embedding, ?::FLOAT[384]) as distance
        FROM email.embeddings emb
        JOIN email.emails e ON emb.email_id = e.email_id
        {where_sql}
        ORDER BY distance ASC
        LIMIT ?
    """, [query_vec, limit]).fetchdf()

    return results.to_dict(orient="records")


def classify_single(email_id: str, subject: str, body_preview: str) -> dict:
    """Classify a single email using trained model. Falls back to keyword if no model."""
    clf = _get_classifier()
    if clf is None:
        # No trained model yet — return None so caller falls back to keyword or LLM
        return None

    text = (subject or "") + " " + (body_preview or "")
    vec = embed_text(text)
    vec_2d = np.array(vec).reshape(1, -1)

    prediction = clf["model"].predict(vec_2d)[0]
    probas = clf["model"].predict_proba(vec_2d)[0]
    confidence = float(max(probas))

    label_map = clf.get("label_map", {})

    return {
        "email_id": email_id,
        "predicted_label": prediction,
        "confidence": confidence,
        "business_line": label_map.get(prediction, {}).get("business_line", ""),
        "urgency": label_map.get(prediction, {}).get("urgency", 5),
    }


def find_optimal_k(vectors: np.ndarray, k_min: int = 5, k_max: int = 50) -> dict:
    """Find optimal k for KMeans using silhouette score.

    Tests k_min through k_max, returns the k with the highest silhouette score.
    Also returns elbow data (inertia per k) for visualization.
    """
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score

    k_max = min(k_max, len(vectors) - 1)
    k_min = max(k_min, 2)

    results = []
    best_k = k_min
    best_score = -1

    logger.info(f"Finding optimal k ({k_min}-{k_max}) for {len(vectors)} embeddings...")

    for k in range(k_min, k_max + 1, 2):  # step by 2 for speed
        km = KMeans(n_clusters=k, random_state=42, n_init=5, max_iter=100)
        labels = km.fit_predict(vectors)
        score = silhouette_score(vectors, labels, sample_size=min(5000, len(vectors)))
        inertia = km.inertia_

        results.append({"k": k, "silhouette": round(score, 4), "inertia": round(inertia, 2)})
        logger.info(f"  k={k}: silhouette={score:.4f}, inertia={inertia:.0f}")

        if score > best_score:
            best_score = score
            best_k = k

    logger.info(f"Optimal k={best_k} (silhouette={best_score:.4f})")

    return {
        "optimal_k": best_k,
        "best_silhouette": round(best_score, 4),
        "results": results,
    }


def train_classifier(db_connection, n_clusters: int = None) -> dict:
    """Train email classifier from clustered embeddings. Call after bulk embed.

    If n_clusters is None, automatically finds optimal k using silhouette score.

    1. Find optimal k (or use provided)
    2. KMeans cluster all embeddings
    3. Returns cluster samples for LLM labeling (caller sends to LLM)
    4. After LLM labels, call save_classifier() with the label map
    """
    from sklearn.cluster import KMeans

    con = db_connection

    # Get all embeddings
    df = con.execute("""
        SELECT emb.email_id, emb.embedding, e.subject, e.body_preview, e.account
        FROM email.embeddings emb
        JOIN email.emails e ON emb.email_id = e.email_id
    """).fetchdf()

    if df.empty:
        return {"error": "No embeddings to cluster"}

    vectors = np.array(df["embedding"].tolist())

    # Find optimal k if not specified
    if n_clusters is None:
        k_result = find_optimal_k(vectors)
        n_clusters = k_result["optimal_k"]
    else:
        k_result = None

    n_clusters = min(n_clusters, len(vectors))

    logger.info(f"Clustering {len(vectors)} embeddings into {n_clusters} clusters...")
    kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    labels = kmeans.fit_predict(vectors)

    # Build cluster samples for LLM labeling
    clusters = {}
    for i in range(n_clusters):
        mask = labels == i
        cluster_df = df[mask]
        clusters[i] = {
            "count": int(mask.sum()),
            "sample_subjects": cluster_df["subject"].head(5).tolist(),
            "sample_bodies": cluster_df["body_preview"].head(3).tolist(),
            "sample_accounts": cluster_df["account"].value_counts().head(3).to_dict(),
        }

    return {
        "n_clusters": n_clusters,
        "total_emails": len(vectors),
        "clusters": clusters,
        "k_selection": k_result,  # None if k was manually specified
        "kmeans_model": kmeans,
        "vectors": vectors,
        "labels": labels,
        "email_ids": df["email_id"].tolist(),
    }


def save_classifier(cluster_result: dict, label_map: dict):
    """Save trained classifier after LLM labels clusters.

    label_map: {cluster_id: {"business_line": "bakery", "urgency": 7, "name": "POS anomaly alerts"}}
    """
    from sklearn.linear_model import LogisticRegression

    vectors = cluster_result["vectors"]
    cluster_labels = cluster_result["labels"]

    # Map cluster IDs to business_line labels
    y = [label_map.get(str(cl), {}).get("business_line", "unknown") for cl in cluster_labels]

    clf = LogisticRegression(max_iter=1000, random_state=42)
    clf.fit(vectors, y)

    classifier_data = {
        "model": clf,
        "label_map": label_map,
    }

    with open(_classifier_path, "wb") as f:
        pickle.dump(classifier_data, f)

    global _classifier
    _classifier = classifier_data

    logger.info(f"Classifier saved with {len(set(y))} classes")
