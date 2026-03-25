# Cao Holdings — GCP-Native Architecture

## Migration: Docker Local → GCP Managed

The system migrates from a local Docker stack to GCP-managed services for production. This eliminates infrastructure management for Carlos's team while preserving the same data architecture and API contracts.

### Service Migration Map

| Role | Docker (dev) | GCP (production) | Why |
|------|-------------|-------------------|-----|
| **Source of truth** | DuckDB (warehouse.duckdb) | **BigQuery** (dataset: bakery) | Serverless, no disk management, free tier covers volume |
| **Orchestration** | n8n (Docker :5678) | **Cloud Run** (n8n container) | Scales to zero, no VM to manage |
| **Graph intelligence** | Neo4j (Docker :7474) | **Neo4j Aura Free** | Managed, 200K nodes free, same Cypher |
| **LLM classification** | Ollama (Docker :11434) | **Gemini 2.5 Flash** (Vertex AI) | Pay-per-use, no GPU management |
| **Compute engine** | FastAPI (Docker :8100) | **Cloud Run** (engine container) | Same Docker image, GCP hosts it |
| **Email access** | IMAP (passwords) | **Gmail API** (service account) | Domain-wide delegation, no passwords |
| **Embeddings** | sentence-transformers (in engine) | **Vertex AI Embeddings** (or keep in engine) | Optional migration |

### Cost Estimate (Carlos's Volume)

| Service | Monthly Cost |
|---------|-------------|
| BigQuery (155K emails, ~10GB) | $0-5 (free tier) |
| Cloud Run (engine + n8n) | $10-20 |
| Neo4j Aura Free | $0 |
| Gemini 2.5 Flash | $1-2 |
| Cloud Storage (attachments) | $1-5 |
| **Total** | **$15-25/month** |

vs. a GCE VM running Docker: ~$30-50/month with manual management.

## Architecture Diagram

```mermaid
graph TB
    subgraph GCP["Google Cloud Platform"]
        subgraph CLOUDRUN["Cloud Run"]
            ENGINE["engine<br/>FastAPI v2.0.0<br/>─────────────<br/>BigQuery client<br/>Neo4j driver<br/>Vertex AI client<br/>sentence-transformers"]
            N8N["n8n<br/>Orchestration<br/>─────────────<br/>10 operational flows<br/>HTTP → engine"]
        end

        subgraph MANAGED["Managed Services"]
            BQ[("BigQuery<br/>─────────────<br/>bakery dataset<br/>5 LOB tables<br/>email.emails<br/>email.attachments<br/>email.classification_log")]
            GCS[("Cloud Storage<br/>─────────────<br/>Attachment blobs<br/>Email backups")]
            GEMINI["Gemini 2.5 Flash<br/>─────────────<br/>Email classification<br/>Community labeling<br/>Briefing narration"]
        end

        subgraph GMAIL["Google Workspace"]
            GMAIL_API["Gmail API<br/>─────────────<br/>Service account<br/>Domain-wide delegation<br/>yvette@ + carlos@<br/>caobakerycafe.com"]
        end
    end

    subgraph EXTERNAL["External (managed separately)"]
        NEO4J_AURA["Neo4j Aura Free<br/>─────────────<br/>Email graph<br/>Community detection<br/>Entity relationships"]
    end

    subgraph DELIVERY["Delivery"]
        WA["WhatsApp"]
        DASH["Looker Studio"]
        EMAIL_OUT["Email alerts"]
    end

    N8N -->|"HTTP calls"| ENGINE
    ENGINE --> BQ
    ENGINE --> GCS
    ENGINE -->|"Vertex AI"| GEMINI
    ENGINE -->|"bolt://"| NEO4J_AURA
    ENGINE -->|"Gmail API"| GMAIL_API
    N8N --> DELIVERY

    style CLOUDRUN fill:#1e40af,color:#fff
    style MANAGED fill:#0f766e,color:#fff
    style GMAIL fill:#dc2626,color:#fff
    style NEO4J_AURA fill:#018bff,color:#fff
```

## Design Principles (unchanged)

1. **Each tool does ONE job — no duplication**
   - n8n = orchestration (what runs when)
   - BigQuery = source of truth (structured data + analytics)
   - Neo4j Aura = intelligence layer (graph classification, community detection)
   - Gemini = LLM inference (edge cases, labeling, narration)

2. **All processes are n8n flows — no standalone scripts, no cron jobs**

3. **BigQuery is source of truth** (replaces DuckDB)
   - Same schema structure, different SQL dialect
   - Streaming inserts for real-time email ingestion
   - Queryable from Looker Studio for Carlos's dashboards

4. **Neo4j for email classification (not flat ML)**
   - Same graph model: Email nodes, SIMILAR_TO edges, Community nodes
   - Yvette's 199 Gmail labels = pre-defined communities
   - New emails classified by neighbor proximity
   - Gemini fallback for edge cases (replaces Ollama)

5. **Gmail API replaces IMAP**
   - Service account with domain-wide delegation
   - No passwords, no MFA issues, no app passwords
   - history.list for incremental polling (not IMAP IDLE)

6. **n8n calls engine HTTP endpoints — engine does the compute**

## Email Classification Pipeline (updated)

### Bootstrap (one-time)

```
Gmail API (service account)
    → Pull yvette's 122K labeled emails
    → For each email with Gmail label(s):
        1. INSERT into BigQuery (source of truth)
        2. Embed with sentence-transformers (384-dim)
        3. CREATE (:Email) node in Neo4j with embedding
        4. CREATE (:Community {name: gmail_label, gmail_label_id: id})
        5. CREATE (email)-[:IN_COMMUNITY]->(community)
        6. Build SIMILAR_TO edges from vector similarity
    → Result: 199 communities pre-loaded with real examples
```

### Ongoing (every 5 minutes)

```
n8n trigger (every 5 min)
    → engine: GET Gmail history.list (new emails since last poll)
    → engine: INSERT into BigQuery
    → engine: Embed new email (sentence-transformers)
    → engine: CREATE (:Email) in Neo4j
    → engine: Find nearest neighbors → majority vote → community label
    → engine: Apply Gmail label via Gmail API
    → If no confident match → Gemini 2.5 Flash classifies
    → Log classification to BigQuery (audit + rule extraction)
```

### Daily Refresh (6am)

```
n8n trigger (cron 6am)
    → engine: Check community drift (new patterns emerging)
    → engine: If drift detected → Gemini suggests new/merged communities
    → engine: Recompute priority scores
    → engine: Generate daily briefing via Gemini
    → Deliver briefing via WhatsApp / email
```

## Engine Changes Required

### db.py — BigQuery replaces DuckDB

```python
# Before (DuckDB)
import duckdb
con = duckdb.connect("/app/data/db/warehouse.duckdb")

# After (BigQuery)
from google.cloud import bigquery
client = bigquery.Client(project="cao-bakery-1544556972380")
```

### graph.py — Gmail labels as communities

New function: `import_labeled_communities()`
- Creates Community nodes from Gmail labels (not Louvain)
- Links existing labeled emails to their communities
- Louvain becomes optional (for discovering NEW communities only)

### email_cc/router.py — Gmail API replaces IMAP

- `/email/extract` uses Gmail API `history.list` instead of IMAP
- `/email/stream/start|stop` replaced by polling via n8n schedule
- Service account credentials loaded from environment

### LLM calls — Gemini replaces Ollama

```python
# Before (Ollama)
httpx.post("http://ollama:11434/api/generate", json={...})

# After (Gemini)
from google.oauth2 import service_account
import google.auth.transport.requests
requests.post(f"https://us-central1-aiplatform.googleapis.com/v1/projects/{PROJECT}/locations/us-central1/publishers/google/models/gemini-2.5-flash:generateContent", ...)
```

## GCP Projects & Credentials

| Project | ID | Purpose |
|---------|-----|---------|
| Cao Bakery | cao-bakery-1544556972380 | Gmail API, BigQuery |
| Braided Case (yvette) | braided-case-491318-q1 | Vertex AI (Gemini), billing enabled |

### Service Accounts

| Account | Project | Access |
|---------|---------|--------|
| bakeryemailsa@cao-bakery-...iam | cao-bakery | Gmail API (caobakerycafe.com domain) |
| yevettemails@braided-case-...iam | braided-case | Vertex AI, BigQuery, Cloud Storage |

### Domain-Wide Delegation

| Domain | Client ID | Scope |
|--------|-----------|-------|
| caobakerycafe.com | 114622805085600663339 | https://mail.google.com/ |
| duorecovery.com | 118301283310344061582 | https://mail.google.com/ |

## Migration Path

### Phase 1: Email pipeline on GCP (NOW)
- BigQuery ingest running (yvette + carlos emails)
- Gmail API service accounts working
- Gemini 2.5 Flash classification tested
- Deploy n8n email-ingest flow pointing to engine on GCP

### Phase 2: Engine on Cloud Run
- Dockerize engine (already has Dockerfile)
- Deploy to Cloud Run
- Point n8n to Cloud Run URL instead of localhost:8100

### Phase 3: n8n on Cloud Run
- Deploy n8n container to Cloud Run (or GCE for persistence)
- Migrate workflow definitions

### Phase 4: Neo4j Aura
- Create Neo4j Aura Free instance
- Migrate graph schema + data
- Update engine NEO4J_URI

### Phase 5: Decommission Docker local
- All services running on GCP
- Docker stack becomes dev-only
