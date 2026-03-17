"""Email Graph — Neo4j community detection for email classification.

Each email becomes a node in Neo4j with edges for:
  - SIMILAR_TO: content similarity (from DuckDB vector search, top-5 neighbors)
  - SENT_BY: sender contact
  - RECEIVED_BY: which email account received it
  - ABOUT: extracted entity references (stores, tenants, players, etc.)
  - REPLY_TO: thread chain (via In-Reply-To / References headers)

Community detection (Louvain) replaces KMeans for clustering.
Communities are dynamic — new emails join existing communities automatically.

Pipeline:
  1. bulk_build_graph() — one-time: create all nodes + edges from DuckDB
  2. add_email_to_graph() — per-email: add single email, wire edges, update community
  3. detect_communities() — run Louvain, label communities via LLM
  4. classify_from_graph() — classify email by its community membership
"""

import os
import re
import logging
from datetime import datetime

import httpx
from neo4j import GraphDatabase

logger = logging.getLogger(__name__)

NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://neo4j:7687")
NEO4J_USER = os.environ.get("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "cao_warehouse_2026")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama:11434")

# Entity patterns for ABOUT edges
STORE_PATTERN = re.compile(r"store[_\s#]?(\d+)", re.IGNORECASE)
TENANT_PATTERN = re.compile(r"T(\d{3})", re.IGNORECASE)
PLAYER_PATTERN = re.compile(r"P(\d{3})", re.IGNORECASE)
PROPERTY_PATTERN = re.compile(r"PROP-(\d{3})", re.IGNORECASE)
MEMBER_PATTERN = re.compile(r"M(\d{3})", re.IGNORECASE)

# Account to LOB mapping
ACCOUNT_LOB = {
    "carlos@lapanaderia.com": "bakery",
    "carlos@sportsbook-pr.com": "sportsbook",
    "carlos@devaronaproperty.com": "property",
    "carlos@duelfitness.com": "fitness",
    "admin@duelfitness.com": "fitness",
    "carlos@devarona.com": "executive",
    "carlos.devarona@gmail.com": "executive",
}


def _get_driver():
    return GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))


def init_constraints():
    """Create Neo4j indexes and constraints for the email graph."""
    driver = _get_driver()
    with driver.session() as session:
        constraints = [
            "CREATE CONSTRAINT email_id IF NOT EXISTS FOR (e:Email) REQUIRE e.email_id IS UNIQUE",
            "CREATE CONSTRAINT contact_email IF NOT EXISTS FOR (c:Contact) REQUIRE c.email IS UNIQUE",
            "CREATE CONSTRAINT account_email IF NOT EXISTS FOR (a:Account) REQUIRE a.email IS UNIQUE",
            "CREATE CONSTRAINT community_id IF NOT EXISTS FOR (c:Community) REQUIRE c.id IS UNIQUE",
            "CREATE CONSTRAINT store_id IF NOT EXISTS FOR (s:Store) REQUIRE s.store_id IS UNIQUE",
            "CREATE CONSTRAINT tenant_id IF NOT EXISTS FOR (t:Tenant) REQUIRE t.tenant_id IS UNIQUE",
            "CREATE CONSTRAINT player_id IF NOT EXISTS FOR (p:Player) REQUIRE p.player_id IS UNIQUE",
            "CREATE CONSTRAINT property_id IF NOT EXISTS FOR (p:Property) REQUIRE p.property_id IS UNIQUE",
            "CREATE CONSTRAINT member_id IF NOT EXISTS FOR (m:Member) REQUIRE m.member_id IS UNIQUE",
            "CREATE INDEX email_date IF NOT EXISTS FOR (e:Email) ON (e.date)",
            "CREATE INDEX email_urgency IF NOT EXISTS FOR (e:Email) ON (e.urgency_score)",
            "CREATE INDEX email_business_line IF NOT EXISTS FOR (e:Email) ON (e.business_line)",
        ]
        for c in constraints:
            try:
                session.run(c)
            except Exception as e:
                logger.debug(f"Constraint skipped: {e}")

    driver.close()
    logger.info("Neo4j constraints initialized")


def extract_entities(text: str) -> list[dict]:
    """Extract entity references from email text. Returns list of {type, id}."""
    entities = []
    if not text:
        return entities

    for match in STORE_PATTERN.finditer(text):
        entities.append({"type": "Store", "id": f"store_{int(match.group(1)):02d}", "key": "store_id"})

    for match in PROPERTY_PATTERN.finditer(text):
        entities.append({"type": "Property", "id": f"PROP-{match.group(1)}", "key": "property_id"})

    for match in TENANT_PATTERN.finditer(text):
        entities.append({"type": "Tenant", "id": f"T{match.group(1)}", "key": "tenant_id"})

    for match in PLAYER_PATTERN.finditer(text):
        entities.append({"type": "Player", "id": f"P{match.group(1)}", "key": "player_id"})

    for match in MEMBER_PATTERN.finditer(text):
        entities.append({"type": "Member", "id": f"M{match.group(1)}", "key": "member_id"})

    return entities


def add_email_to_graph(email_data: dict, similar_emails: list[dict]) -> dict:
    """Add a single email to Neo4j with all relationships.

    Args:
        email_data: dict with email_id, account, sender, subject, body_preview, date, etc.
        similar_emails: list of {email_id, distance} from DuckDB vector search (top-5 neighbors)

    Returns:
        dict with node_id, edges_created, entities_linked, community
    """
    driver = _get_driver()
    edges_created = 0
    entities_linked = 0

    with driver.session() as session:
        # 1. Create Email node
        session.run("""
            MERGE (e:Email {email_id: $email_id})
            SET e.account = $account,
                e.sender = $sender,
                e.subject = $subject,
                e.body_preview = $body_preview,
                e.date = datetime($date),
                e.business_line = $business_line,
                e.urgency_score = $urgency_score,
                e.action_required = $action_required,
                e.status = $status
        """, **email_data)

        # 2. RECEIVED_BY edge → Account node
        account = email_data.get("account", "")
        if account:
            lob = ACCOUNT_LOB.get(account, "executive")
            session.run("""
                MERGE (a:Account {email: $account})
                SET a.business_line = $lob
                WITH a
                MATCH (e:Email {email_id: $email_id})
                MERGE (e)-[:RECEIVED_BY]->(a)
            """, account=account, lob=lob, email_id=email_data["email_id"])
            edges_created += 1

        # 3. SENT_BY edge → Contact node
        sender = email_data.get("sender", "")
        if sender:
            session.run("""
                MERGE (c:Contact {email: $sender})
                WITH c
                MATCH (e:Email {email_id: $email_id})
                MERGE (e)-[:SENT_BY]->(c)
            """, sender=sender, email_id=email_data["email_id"])
            edges_created += 1

        # 4. SIMILAR_TO edges → neighboring emails (from vector search)
        for neighbor in similar_emails:
            if neighbor.get("distance", 1.0) < 0.5:  # cosine distance threshold
                session.run("""
                    MATCH (e1:Email {email_id: $email_id})
                    MATCH (e2:Email {email_id: $neighbor_id})
                    MERGE (e1)-[r:SIMILAR_TO]->(e2)
                    SET r.score = $score
                """,
                    email_id=email_data["email_id"],
                    neighbor_id=neighbor["email_id"],
                    score=round(1.0 - neighbor["distance"], 4),
                )
                edges_created += 1

        # 5. ABOUT edges → entity nodes (extracted from subject + body)
        text = (email_data.get("subject", "") or "") + " " + (email_data.get("body_preview", "") or "")
        entities = extract_entities(text)
        for entity in entities:
            session.run(f"""
                MERGE (ent:{entity['type']} {{{entity['key']}: $entity_id}})
                WITH ent
                MATCH (e:Email {{email_id: $email_id}})
                MERGE (e)-[:ABOUT]->(ent)
            """, entity_id=entity["id"], email_id=email_data["email_id"])
            entities_linked += 1

    driver.close()

    return {
        "email_id": email_data["email_id"],
        "edges_created": edges_created,
        "entities_linked": entities_linked,
    }


def bulk_build_graph(db_connection) -> dict:
    """Build the full email graph from DuckDB using Arrow batch loading.

    Uses DuckDB's native Arrow output for zero-copy transfer, then batch
    UNWIND into Neo4j (1000 rows/batch) instead of row-by-row insertion.
    ~100x faster than individual Cypher calls.

    Pipeline:
      1. DuckDB → Arrow table (zero-copy)
      2. Arrow batches → Neo4j UNWIND (bulk create Email nodes)
      3. Batch create RECEIVED_BY + SENT_BY edges
      4. Batch extract entities + create ABOUT edges
      5. DuckDB vector search → batch create SIMILAR_TO edges
    """
    from email_cc.embeddings import embed_text
    import numpy as np

    con = db_connection
    BATCH_SIZE = 1000

    # Step 1: DuckDB → Arrow table (zero-copy, no pandas overhead)
    arrow_table = con.execute("""
        SELECT email_id, account, sender, subject, body_preview,
               date::VARCHAR as date, business_line,
               urgency_score, action_required, status
        FROM email.emails
    """).fetch_arrow_table()

    total_emails = arrow_table.num_rows
    if total_emails == 0:
        return {"error": "No emails in DuckDB"}

    logger.info(f"Building graph from {total_emails} emails (Arrow batch mode)...")

    # Initialize constraints
    init_constraints()

    driver = _get_driver()
    total_edges = 0
    total_entities = 0

    # Step 2: Batch create Email nodes via UNWIND
    with driver.session() as session:
        for i in range(0, total_emails, BATCH_SIZE):
            batch = arrow_table.slice(i, min(BATCH_SIZE, total_emails - i))
            rows = batch.to_pylist()

            # Clean None/NaN values
            for row in rows:
                for k, v in row.items():
                    if v is None or (isinstance(v, float) and v != v):
                        row[k] = None
                if not row.get("date"):
                    row["date"] = datetime.utcnow().isoformat()

            # Bulk create Email nodes
            session.run("""
                UNWIND $rows AS row
                MERGE (e:Email {email_id: row.email_id})
                SET e.account = row.account,
                    e.sender = row.sender,
                    e.subject = row.subject,
                    e.body_preview = row.body_preview,
                    e.date = datetime(row.date),
                    e.business_line = row.business_line,
                    e.urgency_score = row.urgency_score,
                    e.action_required = row.action_required,
                    e.status = row.status
            """, rows=rows)

            # Bulk create Account nodes + RECEIVED_BY edges
            session.run("""
                UNWIND $rows AS row
                WITH row WHERE row.account IS NOT NULL
                MERGE (a:Account {email: row.account})
                SET a.business_line = row.account
                WITH a, row
                MATCH (e:Email {email_id: row.email_id})
                MERGE (e)-[:RECEIVED_BY]->(a)
            """, rows=rows)

            # Bulk create Contact nodes + SENT_BY edges
            session.run("""
                UNWIND $rows AS row
                WITH row WHERE row.sender IS NOT NULL
                MERGE (c:Contact {email: row.sender})
                WITH c, row
                MATCH (e:Email {email_id: row.email_id})
                MERGE (e)-[:SENT_BY]->(c)
            """, rows=rows)

            # Extract entities and create ABOUT edges
            for row in rows:
                text = (row.get("subject") or "") + " " + (row.get("body_preview") or "")
                entities = extract_entities(text)
                for entity in entities:
                    try:
                        session.run(f"""
                            MERGE (ent:{entity['type']} {{{entity['key']}: $entity_id}})
                            WITH ent
                            MATCH (e:Email {{email_id: $email_id}})
                            MERGE (e)-[:ABOUT]->(ent)
                        """, entity_id=entity["id"], email_id=row["email_id"])
                        total_entities += 1
                    except Exception:
                        pass

            total_edges += len(rows) * 2  # RECEIVED_BY + SENT_BY per email
            logger.info(f"  Batch {i // BATCH_SIZE + 1}: {min(i + BATCH_SIZE, total_emails)}/{total_emails} nodes created")

    # Step 3: Build SIMILAR_TO edges using DuckDB vector search
    # Get all embeddings as Arrow for efficient batch processing
    logger.info("Building SIMILAR_TO edges from vector embeddings...")

    try:
        embeddings_arrow = con.execute("""
            SELECT emb.email_id, emb.embedding
            FROM email.embeddings emb
        """).fetch_arrow_table()

        if embeddings_arrow.num_rows > 0:
            email_ids = embeddings_arrow.column("email_id").to_pylist()
            vectors = np.array(embeddings_arrow.column("embedding").to_pylist())

            # Compute pairwise cosine similarity in batches and create edges
            # Use DuckDB for the vector search (HNSW index)
            similarity_edges = 0

            with driver.session() as session:
                for i in range(0, len(email_ids), BATCH_SIZE):
                    batch_ids = email_ids[i:i + BATCH_SIZE]
                    batch_vecs = vectors[i:i + BATCH_SIZE]

                    # For each email in batch, find top-5 neighbors via DuckDB
                    edge_batch = []
                    for j, (eid, vec) in enumerate(zip(batch_ids, batch_vecs)):
                        try:
                            neighbors = con.execute("""
                                SELECT emb.email_id,
                                       array_cosine_distance(emb.embedding, ?::FLOAT[384]) as distance
                                FROM email.embeddings emb
                                WHERE emb.email_id != ?
                                ORDER BY distance ASC
                                LIMIT 5
                            """, [vec.tolist(), eid]).fetchall()

                            for neighbor_id, distance in neighbors:
                                if distance < 0.5:
                                    edge_batch.append({
                                        "from_id": eid,
                                        "to_id": neighbor_id,
                                        "score": round(1.0 - distance, 4),
                                    })
                        except Exception:
                            pass

                    # Bulk create SIMILAR_TO edges
                    if edge_batch:
                        session.run("""
                            UNWIND $edges AS edge
                            MATCH (e1:Email {email_id: edge.from_id})
                            MATCH (e2:Email {email_id: edge.to_id})
                            MERGE (e1)-[r:SIMILAR_TO]->(e2)
                            SET r.score = edge.score
                        """, edges=edge_batch)
                        similarity_edges += len(edge_batch)

                    logger.info(f"  Similarity batch {i // BATCH_SIZE + 1}: {similarity_edges} edges so far")

            total_edges += similarity_edges
            logger.info(f"SIMILAR_TO edges created: {similarity_edges}")
    except Exception as e:
        logger.warning(f"Skipping SIMILAR_TO edges (embeddings may not exist): {e}")

    driver.close()
    logger.info(f"Graph build complete: {total_emails} nodes, {total_edges} edges, {total_entities} entity links")

    return {
        "nodes_created": total_emails,
        "edges_created": total_edges,
        "entities_linked": total_entities,
    }


def detect_communities() -> dict:
    """Run Louvain community detection on the email graph.

    Uses SIMILAR_TO edges for community structure.
    Labels each community with its dominant characteristics.
    """
    driver = _get_driver()

    with driver.session() as session:
        # Check if GDS (Graph Data Science) is available
        try:
            session.run("CALL gds.version()")
            has_gds = True
        except Exception:
            has_gds = False

        if has_gds:
            # Use GDS Louvain
            try:
                session.run("""
                    CALL gds.graph.project('email-graph', 'Email',
                        {SIMILAR_TO: {orientation: 'UNDIRECTED', properties: 'score'}})
                """)
            except Exception:
                # Graph already exists, drop and recreate
                try:
                    session.run("CALL gds.graph.drop('email-graph')")
                    session.run("""
                        CALL gds.graph.project('email-graph', 'Email',
                            {SIMILAR_TO: {orientation: 'UNDIRECTED', properties: 'score'}})
                    """)
                except Exception as e:
                    logger.warning(f"GDS graph projection failed: {e}")

            # Run Louvain
            result = session.run("""
                CALL gds.louvain.write('email-graph', {
                    writeProperty: 'community_id',
                    relationshipWeightProperty: 'score'
                })
                YIELD communityCount, modularity
                RETURN communityCount, modularity
            """).single()

            community_count = result["communityCount"]
            modularity = result["modularity"]

            # Cleanup projection
            session.run("CALL gds.graph.drop('email-graph')")

        else:
            # Fallback: use APOC community detection or simple label propagation
            logger.info("GDS not available, using connected components as communities")
            session.run("""
                CALL apoc.periodic.iterate(
                    'MATCH (e:Email) RETURN e',
                    'WITH e
                     OPTIONAL MATCH (e)-[:SIMILAR_TO]-(neighbor:Email)
                     WITH e, collect(DISTINCT neighbor) as neighbors
                     WITH e, neighbors,
                          CASE WHEN size(neighbors) > 0
                               THEN reduce(s = e.email_id, n IN neighbors |
                                    CASE WHEN n.email_id < s THEN n.email_id ELSE s END)
                               ELSE e.email_id END as component
                     SET e.community_id = component',
                    {batchSize: 100}
                )
            """)

            result = session.run("""
                MATCH (e:Email) WHERE e.community_id IS NOT NULL
                RETURN COUNT(DISTINCT e.community_id) as communityCount
            """).single()
            community_count = result["communityCount"]
            modularity = None

        # Create Community nodes and link emails
        session.run("""
            MATCH (e:Email) WHERE e.community_id IS NOT NULL
            WITH DISTINCT e.community_id as cid
            MERGE (c:Community {id: cid})
        """)

        session.run("""
            MATCH (e:Email) WHERE e.community_id IS NOT NULL
            MATCH (c:Community {id: e.community_id})
            MERGE (e)-[:IN_COMMUNITY]->(c)
        """)

        # Get community summaries
        communities = session.run("""
            MATCH (e:Email)-[:IN_COMMUNITY]->(c:Community)
            WITH c, collect(e) as emails
            RETURN c.id as community_id,
                   size(emails) as email_count,
                   [e IN emails | e.subject][0..5] as sample_subjects,
                   [e IN emails | e.body_preview][0..3] as sample_bodies,
                   apoc.coll.frequencies([e IN emails | e.account]) as account_dist,
                   apoc.coll.frequencies([e IN emails | e.business_line]) as lob_dist
            ORDER BY email_count DESC
        """).data()

    driver.close()

    return {
        "community_count": community_count,
        "modularity": modularity,
        "communities": communities,
    }


def label_communities_via_llm(communities: list[dict]) -> dict:
    """Send community summaries to LLM for labeling. Returns label per community."""

    prompt = "You are classifying email communities for a business owner with: bakery chain (~20 stores), sportsbook (Puerto Rico), rental properties, and fitness studios.\n\n"
    prompt += "For each community, provide: business_line (bakery/sportsbook/property/fitness/executive), urgency (1-10), and a short name.\n\n"

    for c in communities:
        cid = c["community_id"]
        count = c["email_count"]
        subjects = c.get("sample_subjects", [])[:3]
        prompt += f"Community {cid} ({count} emails): {subjects}\n"

    prompt += "\nRespond with valid JSON only: {\"community_id\": {\"business_line\": \"...\", \"urgency\": N, \"name\": \"...\"}}\n"

    try:
        resp = httpx.post(
            f"{OLLAMA_URL}/api/generate",
            json={"model": "smollm2:1.7b", "prompt": prompt, "stream": False, "format": "json"},
            timeout=120.0,
        )
        resp.raise_for_status()
        import json
        labels = json.loads(resp.json().get("response", "{}"))
        return labels
    except Exception as e:
        logger.warning(f"LLM labeling failed: {e}")
        # Fallback: label by dominant account
        labels = {}
        for c in communities:
            accounts = c.get("account_dist", [])
            top_account = accounts[0]["item"] if accounts else ""
            lob = ACCOUNT_LOB.get(top_account, "executive")
            labels[str(c["community_id"])] = {
                "business_line": lob,
                "urgency": 5,
                "name": f"Community {c['community_id']}",
            }
        return labels


def apply_community_labels(labels: dict):
    """Write community labels to Neo4j Community nodes and propagate to Email nodes."""
    driver = _get_driver()

    with driver.session() as session:
        for cid, label in labels.items():
            session.run("""
                MATCH (c:Community {id: $cid})
                SET c.business_line = $biz,
                    c.urgency = $urgency,
                    c.name = $name
            """, cid=cid, biz=label.get("business_line", ""), urgency=label.get("urgency", 5), name=label.get("name", ""))

        # Propagate to emails
        session.run("""
            MATCH (e:Email)-[:IN_COMMUNITY]->(c:Community)
            WHERE c.business_line IS NOT NULL
            SET e.business_line = c.business_line,
                e.urgency_score = CASE WHEN e.urgency_score < c.urgency THEN c.urgency ELSE e.urgency_score END,
                e.action_required = CASE WHEN c.urgency >= 6 THEN true ELSE e.action_required END
        """)

    driver.close()
    logger.info(f"Applied labels to {len(labels)} communities")


def classify_email_from_graph(email_id: str) -> dict:
    """Classify a single email based on its graph neighborhood.

    Finds the email's community (via SIMILAR_TO neighbors) and returns the community label.
    If no community yet, uses majority vote from neighbors.
    """
    driver = _get_driver()

    with driver.session() as session:
        # Check if email already has a community
        result = session.run("""
            MATCH (e:Email {email_id: $eid})-[:IN_COMMUNITY]->(c:Community)
            RETURN c.business_line as business_line, c.urgency as urgency, c.name as name
        """, eid=email_id).single()

        if result:
            driver.close()
            return {
                "email_id": email_id,
                "method": "community",
                "business_line": result["business_line"],
                "urgency": result["urgency"],
                "community_name": result["name"],
            }

        # No community — use neighbor majority vote
        result = session.run("""
            MATCH (e:Email {email_id: $eid})-[:SIMILAR_TO]-(neighbor:Email)
            WHERE neighbor.business_line IS NOT NULL
            RETURN neighbor.business_line as biz, COUNT(*) as votes,
                   AVG(neighbor.urgency_score) as avg_urgency
            ORDER BY votes DESC
            LIMIT 1
        """, eid=email_id).single()

        if result:
            driver.close()
            return {
                "email_id": email_id,
                "method": "neighbor_vote",
                "business_line": result["biz"],
                "urgency": int(result["avg_urgency"] or 5),
                "votes": result["votes"],
            }

    driver.close()

    return {
        "email_id": email_id,
        "method": "unclassified",
        "business_line": None,
        "urgency": 5,
    }


def compute_community_priorities() -> list[dict]:
    """Compute priority scores for all communities using graph structural signals.

    Signals:
      - Velocity: emails in last 48h (weight: 3x)
      - Entity density: distinct business entities linked (weight: 2x)
      - Cross-LOB reach: distinct business lines (weight: 2x)
      - Sender concentration: fewer unique senders = more urgent (weight: 5/n)
      - Acceleration: recent_count / week_count ratio (weight: 5x)
    """
    driver = _get_driver()

    with driver.session() as session:
        results = session.run("""
            MATCH (c:Community)<-[:IN_COMMUNITY]-(e:Email)
            WITH c, collect(e) as emails

            WITH c, emails,
                 size([e IN emails WHERE e.date > datetime() - duration({hours: 48})]) as recent_48h,
                 size([e IN emails WHERE e.date > datetime() - duration({days: 7})]) as week_count

            OPTIONAL MATCH (e_inner)-[:ABOUT]->(entity)
            WHERE e_inner IN emails
            WITH c, emails, recent_48h, week_count,
                 COUNT(DISTINCT entity) as entity_count

            WITH c, emails, recent_48h, week_count, entity_count,
                 size(apoc.coll.toSet([e IN emails | e.sender])) as unique_senders,
                 size(apoc.coll.toSet([e IN emails | e.business_line])) as lob_count

            WITH c, size(emails) as total, recent_48h, week_count,
                 entity_count, unique_senders, lob_count,
                 (recent_48h * 3.0)
                 + (entity_count * 2.0)
                 + (lob_count * 2.0)
                 + (5.0 / CASE WHEN unique_senders > 0 THEN unique_senders ELSE 1 END)
                 + (toFloat(recent_48h) / CASE WHEN week_count > 0 THEN week_count ELSE 1 END * 5.0)
                 as priority_score

            RETURN c.id as community_id,
                   c.name as name,
                   c.business_line as business_line,
                   total,
                   recent_48h,
                   week_count,
                   entity_count,
                   unique_senders,
                   lob_count,
                   round(priority_score * 100) / 100 as priority_score
            ORDER BY priority_score DESC
        """).data()

    driver.close()

    return results


def check_community_drift() -> list[dict]:
    """Identify communities that need re-labeling due to composition change.

    A community needs re-labeling when:
      - New emails since last label > 20% of community size
      - Community has no label yet
      - Label is older than 7 days and community has new emails

    Returns list of community IDs that need re-labeling.
    """
    driver = _get_driver()

    with driver.session() as session:
        # Add labeled_at timestamp if not present
        session.run("""
            MATCH (c:Community) WHERE c.labeled_at IS NULL
            SET c.labeled_at = datetime('1970-01-01T00:00:00Z'),
                c.labeled_email_count = 0
        """)

        drifted = session.run("""
            MATCH (c:Community)<-[:IN_COMMUNITY]-(e:Email)
            WITH c, COUNT(e) as current_count

            WITH c, current_count,
                 COALESCE(c.labeled_email_count, 0) as labeled_count,
                 COALESCE(c.labeled_at, datetime('1970-01-01T00:00:00Z')) as labeled_at

            WITH c, current_count, labeled_count, labeled_at,
                 current_count - labeled_count as new_since_label,
                 duration.between(labeled_at, datetime()).days as days_since_label

            WHERE
                c.name IS NULL
                OR (new_since_label > current_count * 0.2 AND current_count > 5)
                OR (days_since_label > 7 AND new_since_label > 0)

            RETURN c.id as community_id,
                   c.name as current_name,
                   current_count,
                   labeled_count,
                   new_since_label,
                   days_since_label,
                   CASE
                       WHEN c.name IS NULL THEN 'unlabeled'
                       WHEN new_since_label > current_count * 0.2 THEN 'drifted'
                       ELSE 'stale'
                   END as reason
            ORDER BY new_since_label DESC
        """).data()

    driver.close()

    return drifted


def relabel_drifted_communities() -> dict:
    """Check for drifted communities and re-label them via LLM.

    Called by the daily neo4j-refresh flow. Only re-labels communities
    that have changed significantly since last labeling.
    """
    drifted = check_community_drift()

    if not drifted:
        return {"relabeled": 0, "reason": "no drift detected"}

    logger.info(f"Found {len(drifted)} communities needing re-label")

    # Get fresh samples from drifted communities
    driver = _get_driver()
    community_summaries = []

    with driver.session() as session:
        for d in drifted:
            cid = d["community_id"]
            summary = session.run("""
                MATCH (e:Email)-[:IN_COMMUNITY]->(c:Community {id: $cid})
                WITH c, collect(e) as emails
                RETURN c.id as community_id,
                       size(emails) as email_count,
                       [e IN emails | e.subject][0..5] as sample_subjects,
                       [e IN emails | e.body_preview][0..3] as sample_bodies,
                       [e IN emails | e.account][0..5] as sample_accounts
            """, cid=cid).single()

            if summary:
                community_summaries.append(dict(summary))

    driver.close()

    if not community_summaries:
        return {"relabeled": 0, "reason": "no summaries retrieved"}

    # LLM labels them
    labels = label_communities_via_llm(community_summaries)

    # Apply new labels + update tracking
    driver = _get_driver()
    with driver.session() as session:
        for cid_str, label in labels.items():
            session.run("""
                MATCH (c:Community {id: $cid})
                SET c.business_line = $biz,
                    c.urgency = $urgency,
                    c.name = $name,
                    c.labeled_at = datetime(),
                    c.labeled_email_count = size([(e:Email)-[:IN_COMMUNITY]->(c) | e])
                WITH c
                MATCH (e:Email)-[:IN_COMMUNITY]->(c)
                SET e.business_line = c.business_line,
                    e.urgency_score = CASE WHEN e.urgency_score < c.urgency THEN c.urgency ELSE e.urgency_score END,
                    e.action_required = CASE WHEN c.urgency >= 6 THEN true ELSE e.action_required END
            """, cid=cid_str, biz=label.get("business_line", ""), urgency=label.get("urgency", 5), name=label.get("name", ""))

    driver.close()

    relabeled_names = {cid: labels.get(str(cid), {}).get("name", "?") for cid in [d["community_id"] for d in drifted]}

    logger.info(f"Re-labeled {len(labels)} communities: {relabeled_names}")

    return {
        "relabeled": len(labels),
        "communities": [
            {
                "id": d["community_id"],
                "reason": d["reason"],
                "old_name": d["current_name"],
                "new_name": labels.get(str(d["community_id"]), {}).get("name", "?"),
                "new_since_label": d["new_since_label"],
            }
            for d in drifted
        ],
    }


def get_graph_stats() -> dict:
    """Return graph statistics."""
    driver = _get_driver()

    with driver.session() as session:
        stats = session.run("""
            MATCH (e:Email) WITH COUNT(e) as emails
            OPTIONAL MATCH (:Email)-[r:SIMILAR_TO]->() WITH emails, COUNT(r) as similarity_edges
            OPTIONAL MATCH (:Email)-[a:ABOUT]->() WITH emails, similarity_edges, COUNT(a) as entity_edges
            OPTIONAL MATCH (c:Community) WITH emails, similarity_edges, entity_edges, COUNT(c) as communities
            OPTIONAL MATCH (:Contact) WITH emails, similarity_edges, entity_edges, communities, COUNT(*) as contacts
            RETURN emails, similarity_edges, entity_edges, communities, contacts
        """).single()

    driver.close()

    return {
        "email_nodes": stats["emails"],
        "similarity_edges": stats["similarity_edges"],
        "entity_edges": stats["entity_edges"],
        "communities": stats["communities"],
        "contacts": stats["contacts"],
    }
