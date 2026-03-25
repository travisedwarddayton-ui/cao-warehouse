# Cao Holdings — Multi-LOB Automation Warehouse

Consolidated automation engine for Cao Holdings (Bakery Chain, ~20 stores) and Winin Sportsbook (Puerto Rico). Ingests data from 7+ business systems, reconciles across lines of business, and surfaces the next best action via an AI-powered operational dashboard.

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                Docker: cao-warehouse                     │
│                                                          │
│  ┌──────────────┐     ┌───────────────────────────────┐  │
│  │ n8n :5678    │────▶│ engine :8100                  │  │
│  │ Orchestration│     │ FastAPI + DuckDB + embeddings  │  │
│  └──────┬───────┘     └────────┬──────────┬───────────┘  │
│         │                      │          │              │
│         ▼                      ▼          ▼              │
│  ┌──────────────┐     ┌────────────┐ ┌────────────────┐  │
│  │ Delivery     │     │ neo4j :7474│ │ ollama :11434  │  │
│  │ WhatsApp     │     │ Entity     │ │ smollm2:1.7b   │  │
│  │ Email / Dash │     │ Graph      │ │ llama3.1:8b    │  │
│  └──────────────┘     └────────────┘ └────────────────┘  │
└─────────────────────────────────────────────────────────┘
```

See [docs/docker-architecture.md](docs/docker-architecture.md) for Docker (dev) architecture.
See [docs/gcp-architecture.md](docs/gcp-architecture.md) for GCP (production) architecture.

### Production Target: GCP-Native

The Docker stack is for local development. Production runs on GCP managed services:

| Dev (Docker) | Production (GCP) |
|---|---|
| DuckDB | **BigQuery** |
| n8n (Docker) | **n8n on Cloud Run** |
| Neo4j (Docker) | **Neo4j Aura Free** |
| Ollama | **Gemini 2.5 Flash** |
| IMAP (passwords) | **Gmail API (service account)** |
| sentence-transformers | **Vertex AI Embeddings** (or keep local) |

Estimated production cost: **$15-25/month** (vs $0 local, but 24/7 uptime).

## Lines of Business

| LOB | What it automates | Key systems |
|-----|-------------------|-------------|
| **Bakery** | POS-R365 reconciliation, Uber Eats settlement, lease tracking | POS, Restaurant 365, Uber Eats, Bank |
| **Sportsbook** | ATH Movil deposit automation (24/7), player verification | Sportsbook platform, ATH Movil email |
| **Property** | Rent collection monitoring, lease renewals, tenant tracking | Buildium |
| **Fitness** | Member churn analysis, conversion tracking | Gym management software |
| **Email** | 7-account consolidation, Neo4j graph classification, semantic search, daily briefing | IMAP, WhatsApp, Neo4j |

## Stack

| Service | Role | Port |
|---------|------|------|
| **engine** | FastAPI — business logic, DuckDB queries, embeddings, classification | 8100 |
| **n8n** | Workflow orchestration — all operational processes are n8n flows | 5678 |
| **neo4j** | Email graph (community detection) + entity graph (cross-LOB relationships, "next best action") | 7474 |
| **ollama** | Local LLM — email classification (smollm2) + briefing narration (llama3.1) | 11434 |

## Data Architecture

```
External Systems (POS, R365, Uber, IMAP, Buildium, QuickBooks, etc.)
    │
    ▼  n8n orchestrates
DuckDB (source of truth)
    ├── Structured data: 5 schemas, FK constraints, column annotations
    ├── Vector embeddings: sentence-transformer (384-dim), HNSW indexed
    └── information_schema: agent reads PKs/FKs to discover relationships
    │
    ▼  agent indexes
Neo4j (intelligence layer)
    ├── Email graph: (:Email) nodes + SIMILAR_TO edges + community detection
    ├── Entity graph: (:Store), (:Tenant), (:Player), (:Member) nodes
    └── Cross-LOB edges: (:Email)-[:ABOUT]->(:Store) links emails to entities
    │
    ▼  Cypher traversal
LLM narrates → Dashboard / WhatsApp / Email alerts
```

### Why this stack?

- **n8n** = process DAG. Visual orchestration, error handling, execution history. Every operational process is a flow — no standalone scripts, no cron jobs.
- **DuckDB** = source of truth + vector search. Structured data with FK constraints, column annotations, and HNSW-indexed embeddings. One database for structured and semantic data. The Neo4j agent reads `information_schema` to discover table relationships automatically.
- **Neo4j** = intelligence layer. Two roles: (1) email graph with community detection for classification, and (2) live cross-LOB entity graph for "next best action" reasoning. Emails connect to business entities via ABOUT edges, enabling queries that span email content and operational data simultaneously.
- **Ollama** = local LLM. Free, private, runs in Docker. smollm2:1.7b labels email communities and handles classification edge cases. llama3.1:8b narrates the daily briefing for Carlos.

## Quick Start

```bash
# Start all services
docker compose up -d

# Wait for healthy
docker compose ps

# Pull LLM models (first time only)
docker exec cao-warehouse-ollama-1 ollama pull smollm2:1.7b
docker exec cao-warehouse-ollama-1 ollama pull llama3.1:8b

# Verify
curl http://localhost:8100/health
```

## API Endpoints

### Email Command Center

| Method | Path | Description |
|--------|------|-------------|
| POST | `/email/stream/start` | Start IMAP IDLE streaming for all accounts |
| POST | `/email/stream/stop` | Stop all IMAP streams |
| GET | `/email/stream/status` | Check stream status |
| POST | `/email/extract` | Extract emails for a date |
| POST | `/email/classify` | Classify emails by urgency (keyword-based) |
| POST | `/email/classify-smart` | Smart classify: graph community → sklearn → keyword fallback |
| POST | `/email/embed` | Embed all unembedded emails (sentence-transformer) |
| POST | `/email/search` | Semantic search across all emails |
| POST | `/email/train-classifier` | KMeans cluster with auto-optimal k (silhouette), return samples |
| POST | `/email/save-classifier` | Save trained sklearn fallback classifier |
| POST | `/email/label-clusters` | Send cluster samples to LLM for auto-labeling |
| POST | `/email/graph/build` | One-time: build full email graph in Neo4j from DuckDB |
| POST | `/email/graph/detect-communities` | Run Louvain community detection on email graph |
| POST | `/email/graph/label-communities` | Detect communities + LLM label + apply to email nodes |
| POST | `/email/graph/classify/{email_id}` | Classify single email by graph neighborhood |
| GET | `/email/graph/stats` | Email graph statistics (nodes, edges, communities) |
| GET | `/email/briefing/{date}` | Get daily top-10 briefing |

### Bakery

| Method | Path | Description |
|--------|------|-------------|
| POST | `/bakery/extract/pos` | Extract POS daily sales |
| POST | `/bakery/extract/r365` | Extract R365 imports |
| POST | `/bakery/extract/uber` | Extract Uber Eats breakdown |
| POST | `/bakery/reconcile/pos-r365` | Reconcile POS vs R365, flag anomalies |
| POST | `/bakery/uber/journal-entries` | Generate Uber Eats journal entries for R365 |

### Sportsbook

| Method | Path | Description |
|--------|------|-------------|
| POST | `/sportsbook/extract` | Extract deposits and player roster |
| POST | `/sportsbook/validate` | Validate deposits against player accounts |

### Property

| Method | Path | Description |
|--------|------|-------------|
| POST | `/property/extract` | Extract properties, tenants, payments |
| POST | `/property/check-payments` | Check rent delinquency, generate escalation alerts |

### Fitness

| Method | Path | Description |
|--------|------|-------------|
| POST | `/fitness/extract` | Extract members, attendance, first-timers |
| POST | `/fitness/analyze-churn` | Calculate weekly churn risk scores |

### General

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Service health + stack info |
| GET | `/{lob}/results/{date}` | Get results for any LOB by date |

## DuckDB Schema

The warehouse uses a persistent DuckDB database with annotated schemas. All tables have:
- **PRIMARY KEY** and **FOREIGN KEY** constraints (metadata for relationship discovery)
- **COMMENT ON TABLE** describing business purpose
- **COMMENT ON COLUMN** describing each field's meaning, reconciliation dependencies, and alert triggers

The Neo4j agent reads `information_schema.referential_constraints` and `information_schema.key_column_usage` to automatically discover table relationships.

Schema definition: [schema.sql](schema.sql)

### Schemas

```
bakery.stores                    — Master store list (PK: store_id)
bakery.pos_daily                 — Daily POS sales (FK: store_id, PK: store_id+date)
bakery.r365_imports              — R365 imported sales (FK: store_id)
bakery.uber_eats                 — Uber Eats breakdown (FK: store_id)
bakery.bank_deposits             — Bank deposit records (FK: store_id)
bakery.pos_r365_reconciliation   — Reconciliation results (FK: store_id)
bakery.uber_journal_entries      — Generated journal entries (FK: store_id)
bakery.leases                    — Store leases with expiration alerts (FK: store_id)

property.properties              — Managed properties (PK: property_id)
property.tenants                 — Tenants (FK: property_id, PK: tenant_id)
property.rent_payments           — Monthly rent tracking (FK: tenant_id, property_id)
property.payment_alerts          — Escalation alerts (FK: tenant_id, property_id)

sportsbook.players               — Player accounts (PK: player_id)
sportsbook.deposits              — ATH Movil deposits (PK: deposit_id)
sportsbook.validations           — Validation results (FK: deposit_id, player_id)

fitness.members                  — Gym members (PK: member_id)
fitness.attendance               — Check-in records (FK: member_id)
fitness.first_timers             — Walk-in visitors (PK: visitor_id)
fitness.churn_risk               — Weekly risk scores (FK: member_id)

email.accounts                   — 7 email accounts mapped to LOBs (PK: account)
email.emails                     — All emails (FK: account, PK: email_id)
email.attachments                — Attachment metadata (FK: email_id)
email.classified                 — Classified emails with urgency scores (FK: email_id)
email.briefings                  — Daily top-10 briefing (FK: email_id)
email.embeddings                 — 384-dim vectors for semantic search (FK: email_id)
```

## n8n Flows

All operational processes run as n8n flows. The engine handles compute; n8n handles orchestration.

| Flow | Trigger | What it does |
|------|---------|-------------|
| `email-bootstrap-classifier` | Manual (one-time) | Extract 50K+ → embed → build Neo4j graph → community detection → LLM label → train sklearn fallback |
| `email-ingest` | Every 5 min | Extract → embed → Neo4j graph add → smart classify (community → sklearn → keyword) → WhatsApp if urgent |
| `email-briefing` | Cron 7am | Neo4j refresh → LLM briefing → WhatsApp to Carlos |
| `bakery-pos-extract` | Cron daily | Pull POS data → DuckDB |
| `bakery-r365-extract` | Cron daily | Pull R365 imports → DuckDB |
| `bakery-reconcile` | After POS+R365 | Compare → flag anomalies → email Amy |
| `bakery-uber-reconcile` | Cron daily | Uber Eats → journal entries → DuckDB |
| `bakery-lease-check` | Cron weekly | Check lease milestones → alert |
| `sportsbook-deposit` | IMAP trigger | Parse ATH → validate phone → auto-credit or flag |
| `sportsbook-player-sync` | Cron daily | Sync player roster → DuckDB |
| `property-rent-check` | Cron daily | Check payments → escalation alerts |
| `property-lease-renewals` | Cron weekly | Check tenant lease expirations → alert |
| `fitness-churn-analysis` | Cron weekly | Attendance trend → risk scores → alert |
| `fitness-conversion-track` | Cron daily | First-timer follow-up triggers |
| `neo4j-entity-refresh` | Cron 6am | DuckDB flagged items → Neo4j entity graph |
| `dashboard-refresh` | After neo4j refresh | Generate "next best action" list |

## Email Classification Pipeline

Email classification uses a **Neo4j graph approach** instead of flat KMeans clustering. Each email becomes a node with relationship edges, and communities emerge from graph topology via Louvain detection — no k to choose, no retraining when new emails arrive.

### Why graph-based classification?

- **No k selection problem** — communities emerge from the graph structure, not forced into a fixed number of clusters
- **Dynamic** — new emails join existing communities via neighbor edges, instantly classified without retraining
- **Multi-dimensional** — considers content similarity AND sender, recipient, entity references, threads simultaneously
- **Cross-LOB awareness** — email about "Store #5 lease" automatically connects to bakery entity graph via ABOUT edges
- **Pattern detection** — "3 emails from same landlord in 48 hours" is a graph traversal query, impossible with flat clustering

### Bootstrap (one-time, 50K+ backlog)
1. IMAP extract → DuckDB `email.emails`
2. sentence-transformer embeds subject+body → DuckDB `email.embeddings` (384-dim, ~500 emails/sec)
3. Build Neo4j graph: each email → node + 5 SIMILAR_TO edges + SENT_BY + RECEIVED_BY + ABOUT (entity links)
4. Louvain community detection → natural groupings emerge
5. LLM labels each community once (smollm2, ~20 calls)
6. Train sklearn fallback classifier (auto-selects optimal k via silhouette score)

### Ongoing (55-80 emails/day)
1. IMAP IDLE push → parse → DuckDB insert → embed
2. DuckDB vector search finds 5 nearest neighbors → Neo4j: add node + SIMILAR_TO edges + entity ABOUT edges
3. **Tier 1**: classify by graph community (neighbor majority vote, instant)
4. **Tier 2**: sklearn fallback if no community match (<1ms)
5. **Tier 3**: keyword triage fallback
6. Urgency >= 8 → immediate WhatsApp alert

## Project Structure

```
cao-warehouse/
├── docker-compose.yml          # 4-service stack
├── schema.sql                  # DuckDB DDL with constraints + annotations
├── .env                        # Credentials (gitignored)
├── docs/
│   └── docker-architecture.md  # Mermaid diagrams
├── engine/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app.py                  # FastAPI entrypoint + schema init
│   ├── db.py                   # DuckDB connection + schema management
│   ├── schema.sql              # Copied into container
│   ├── bakery/
│   │   ├── router.py
│   │   ├── extractors/         # pos.py, r365.py, uber_eats.py, bank.py
│   │   └── reconciliation/     # reconcile.py
│   ├── sportsbook/
│   │   ├── router.py
│   │   ├── extractors/         # ath_movil.py, players.py
│   │   └── validation/         # deposits.py
│   ├── property/
│   │   ├── router.py
│   │   ├── extractors/         # properties.py, tenants.py, rent_payments.py
│   │   └── alerting/           # rent_check.py
│   ├── fitness/
│   │   ├── router.py
│   │   ├── extractors/         # members.py, attendance.py, first_timers.py
│   │   └── analysis/           # churn.py
│   └── email_cc/
│       ├── router.py
│       ├── embeddings.py       # Sentence-transformer + vector search + sklearn classifier
│       ├── graph.py            # Neo4j email graph: nodes, edges, community detection, entity extraction
│       ├── extractors/         # email_ingest.py, attachments.py, imap_stream.py
│       └── classification/     # triage.py (keyword fallback)
├── flows/                      # n8n workflow definitions
└── data/                       # Parquet files per LOB (gitignored)
    ├── db/                     # warehouse.duckdb (gitignored)
    ├── bakery/
    ├── sportsbook/
    ├── property/
    ├── fitness/
    └── email/
```

## Business Impact

| Metric | Value |
|--------|-------|
| Annual hard savings | $54,345+ |
| Risk mitigation | $50K-$150K per avoided lease incident |
| Time recovered | ~1,040 hrs/yr (Amy) + 1-2 hrs/day (Carlos) |
| Revenue upside | 24/7 sportsbook deposits (was 9am-11pm) |
| Expansion potential | $4K/mo → $10K/mo (5 LOBs) |

## Status

- **Phase 1** (Bakery + Sportsbook): In progress — blocked on client intake form for system credentials
- **Property Management**: Scoped — Buildium integration pending
- **Fitness Studios**: Scoped — gym software TBD
- **Operational Dashboard**: Designed — DuckDB + Neo4j + LLM architecture deployed
