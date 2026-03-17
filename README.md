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

See [docs/docker-architecture.md](docs/docker-architecture.md) for full Mermaid diagrams.

## Lines of Business

| LOB | What it automates | Key systems |
|-----|-------------------|-------------|
| **Bakery** | POS-R365 reconciliation, Uber Eats settlement, lease tracking | POS, Restaurant 365, Uber Eats, Bank |
| **Sportsbook** | ATH Movil deposit automation (24/7), player verification | Sportsbook platform, ATH Movil email |
| **Property** | Rent collection monitoring, lease renewals, tenant tracking | Buildium |
| **Fitness** | Member churn analysis, conversion tracking | Gym management software |
| **Email** | 7-account consolidation, AI triage, semantic search, daily briefing | IMAP, WhatsApp |

## Stack

| Service | Role | Port |
|---------|------|------|
| **engine** | FastAPI — business logic, DuckDB queries, embeddings, classification | 8100 |
| **n8n** | Workflow orchestration — all operational processes are n8n flows | 5678 |
| **neo4j** | Live entity graph — cross-LOB relationships, "next best action" | 7474 |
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
    └── Live entity graph: stores, tenants, players, members, emails
        Cross-LOB edges: "this email is about Store #5's lease"
    │
    ▼  Cypher traversal
LLM narrates → Dashboard / WhatsApp / Email alerts
```

### Why this stack?

- **n8n** = process DAG. Visual orchestration, error handling, execution history. Don't duplicate in Neo4j.
- **DuckDB** = schema metadata + analytical queries + vector search. One database for structured and semantic data.
- **Neo4j** = live entity relationships. The only thing DuckDB and n8n can't do: cross-LOB entity traversal in real time.
- **Ollama** = local LLM. Free, private, runs in Docker. Small model classifies, large model narrates.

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
| POST | `/email/embed` | Embed all unembedded emails (sentence-transformer) |
| POST | `/email/search` | Semantic search across all emails |
| POST | `/email/train-classifier` | Cluster embeddings, return samples for LLM labeling |
| POST | `/email/save-classifier` | Save trained classifier after LLM labels clusters |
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
| `email-ingest` | IMAP IDLE (push) | Extract → embed → classify → WhatsApp if urgent |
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

### Bulk (initial 50K+ backlog)
1. IMAP extract → DuckDB `email.emails`
2. sentence-transformer embeds subject+body → DuckDB `email.embeddings` (384-dim, ~500 emails/sec)
3. KMeans clusters → LLM labels 20 clusters (20 LLM calls, not 50K)
4. Train sklearn classifier on labeled data
5. All 50K emails classified in minutes

### Ongoing (55-80 emails/day)
1. IMAP IDLE push → parse → DuckDB insert → embed
2. Trained classifier predicts label (<1ms)
3. Low confidence → LLM fallback (smollm2)
4. Urgency >= 8 → immediate WhatsApp alert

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
│       ├── embeddings.py       # Sentence-transformer + vector search + classifier
│       ├── extractors/         # email_ingest.py, attachments.py, imap_stream.py
│       └── classification/     # triage.py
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
