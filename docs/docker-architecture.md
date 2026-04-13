# Cao Holdings — Architecture Documentation

> **SUPERSEDED** — DuckDB has been removed. Neo4j is the sole database (structured data + vectors + relationships).
> This document reflects the pre-migration design. The live architecture is Neo4j-only; see `engine/graph_db.py` for the current schema.

## System Overview

Four Docker services collaborate to ingest data from 7+ business systems, classify and connect information across 5 lines of business, and surface the next best action for Carlos and his team.

```mermaid
graph TB
    subgraph DOCKER["Docker Network: cao-warehouse"]
        subgraph ENGINE["engine :8100"]
            API["FastAPI v2.0.0"]
            DUCK[("DuckDB<br/>warehouse.duckdb<br/>─────────────<br/>5 LOB schemas<br/>FK constraints<br/>Column annotations<br/>Vector embeddings (384-dim)")]
            ST["sentence-transformers<br/>all-MiniLM-L6-v2<br/>Email + text embedding"]
            SKL["scikit-learn<br/>Fallback classifier<br/>(KMeans + silhouette)"]
        end

        subgraph N8N["n8n :5678"]
            FLOWS["Operational Flows<br/>─────────────<br/>email-ingest (5 min)<br/>email-briefing (7am)<br/>email-bootstrap (manual)<br/>neo4j-refresh (6am)<br/>dashboard-refresh (6:15am)<br/>+ 11 LOB flows (blocked)"]
        end

        subgraph NEO4J["neo4j :7474"]
            GRAPH[("Email + Entity Graph<br/>─────────────<br/>(:Email) nodes<br/>SIMILAR_TO edges<br/>SENT_BY → (:Contact)<br/>ABOUT → (:Store),(:Tenant)...<br/>IN_COMMUNITY → (:Community)<br/>Cross-LOB entity links")]
        end

        subgraph OLLAMA["ollama :11434"]
            SM["smollm2:1.7b<br/>Community labeling<br/>Classification edge cases"]
            LL["llama3.1:8b<br/>Briefing narration<br/>Daily summary generation"]
        end
    end

    subgraph EXTERNAL["External Systems (pending intake form)"]
        IMAP["IMAP<br/>7 Email Accounts"]
        POS["POS / R365"]
        UBER["Uber Eats"]
        ATH["ATH Movil<br/>(email)"]
        BUILD["Buildium"]
        QB["QuickBooks"]
        GYM["Gym Software"]
    end

    subgraph DELIVERY["Delivery"]
        WA["WhatsApp<br/>(Carlos alerts)"]
        DASH["Dashboard<br/>(operational view)"]
        EMAIL_OUT["Email<br/>(Amy alerts)"]
    end

    N8N -->|"HTTP calls"| API
    API --> DUCK
    API --> ST
    API --> SKL
    API -->|"bolt://"| NEO4J
    API -->|"HTTP /api/generate"| OLLAMA
    N8N -->|"triggers"| EXTERNAL
    N8N --> DELIVERY

    style ENGINE fill:#a50c00,color:#fff
    style N8N fill:#ff6d00,color:#fff
    style NEO4J fill:#018bff,color:#fff
    style OLLAMA fill:#7c3aed,color:#fff
```

## Design Principles

### Each tool does one job — no duplication

| Tool | Responsibility | What it does NOT do |
|------|---------------|---------------------|
| **n8n** | Process orchestration — what runs when, in what order, with what error handling | Does not store data, does not compute, does not reason |
| **DuckDB** | Source of truth — structured data, schema metadata, vector embeddings, analytical queries | Does not orchestrate, does not traverse relationships |
| **Neo4j** | Live entity graph — cross-LOB relationships between specific business objects | Does not store raw data, does not replicate schema metadata, does not orchestrate |
| **Ollama** | LLM inference — classification edge cases, community labeling, briefing narration | Does not store state, does not make decisions (graph decides, LLM narrates) |

### Why Neo4j for emails (not just entities)?

Each email is a node in Neo4j because emails are **relationship-rich objects**, not just rows in a table. An email has a sender, a recipient account, content similarity to other emails, entity references (Store #5, Tenant T008), and belongs to a thread. KMeans sees only content vectors. Neo4j sees all of these relationships simultaneously, enabling:

- **Community detection** instead of flat clustering — no k to choose, communities emerge from graph topology
- **Dynamic classification** — new emails join communities via neighbor edges, no retraining
- **Cross-LOB intelligence** — "3 emails from the same landlord in 48 hours about Store #5" is a graph pattern, not a vector query
- **Escalation detection** — path queries surface patterns that flat classification misses

## Email Intelligence Pipeline

The email system is the most complex subsystem — it combines IMAP ingestion, vector embeddings, graph-based community detection, and LLM narration into a single pipeline. Every technology in the stack has a specific role at a specific stage.

### Complete Data Journey: Email → Intelligence

This diagram shows the full lifecycle of an email from arrival to actionable intelligence, including every technology and data format transformation along the way.

```mermaid
graph TB
    subgraph STAGE1["Stage 1: IMAP Ingestion"]
        direction LR
        IMAP["📧 IMAP IDLE<br/>7 accounts<br/>carlos@devarona.com<br/>carlos@lapanaderia.com<br/>carlos@sportsbook-pr.com<br/>carlos@devaronaproperty.com<br/>carlos@duelfitness.com<br/>admin@duelfitness.com<br/>carlos.devarona@gmail.com"]
        PARSE["Parse RFC 2822<br/>→ email_id<br/>→ sender<br/>→ subject<br/>→ body_preview (200 chars)<br/>→ message_id (dedup)<br/>→ attachments"]
    end

    subgraph STAGE2["Stage 2: DuckDB — Structured Storage"]
        direction LR
        DUCK_INSERT[("INSERT INTO<br/>email.emails<br/>─────────────<br/>Structured fields<br/>PK: email_id<br/>FK: account → email.accounts<br/>Annotated columns")]
        DUCK_SCHEMA["Schema metadata:<br/>information_schema<br/>PK/FK constraints<br/>COMMENT ON COLUMN<br/>(agent reads these)"]
    end

    subgraph STAGE3["Stage 3: Embedding — Semantic Vectors"]
        direction LR
        ST["sentence-transformers<br/>all-MiniLM-L6-v2<br/>(80MB model, in-process)"]
        ENCODE["Encode:<br/>subject + body_preview<br/>→ 384-dim float vector<br/>normalized (unit length)"]
        DUCK_VEC[("INSERT INTO<br/>email.embeddings<br/>─────────────<br/>FLOAT[384] column<br/>HNSW indexed<br/>(cosine metric)")]
    end

    subgraph STAGE4["Stage 4: Arrow — Zero-Copy Transfer"]
        direction LR
        ARROW["DuckDB fetch_arrow_table()<br/>─────────────<br/>Zero-copy memory mapping<br/>No pandas overhead<br/>No serialization<br/>Columnar format"]
        BATCH["Arrow batches<br/>1000 rows each<br/>→ .to_pylist()<br/>→ Cypher UNWIND $rows"]
        VEC_SEARCH["DuckDB HNSW search:<br/>array_cosine_distance()<br/>→ top-5 neighbors<br/>per email<br/>(distance < 0.5)"]
    end

    subgraph STAGE5["Stage 5: Neo4j — Graph Construction"]
        direction TB
        subgraph NODES["Nodes (batch UNWIND)"]
            N_EMAIL["(:Email)<br/>email_id, subject,<br/>sender, date, urgency"]
            N_CONTACT["(:Contact)<br/>email address"]
            N_ACCOUNT["(:Account)<br/>email, business_line"]
            N_ENTITY["(:Store) (:Tenant)<br/>(:Player) (:Member)<br/>(:Property)"]
        end
        subgraph EDGES["Edges"]
            E_SIMILAR["SIMILAR_TO<br/>{score: 0.0-1.0}<br/>from vector search"]
            E_SENT["SENT_BY<br/>who sent it"]
            E_RECV["RECEIVED_BY<br/>which account"]
            E_ABOUT["ABOUT<br/>entity references<br/>(regex extraction)"]
        end
    end

    subgraph STAGE6["Stage 6: Neo4j — Community Detection"]
        direction LR
        LOUVAIN["Louvain algorithm<br/>─────────────<br/>Finds dense subgraphs<br/>in SIMILAR_TO network<br/>No k required<br/>Communities are emergent"]
        COMMUNITY["(:Community) nodes<br/>─────────────<br/>id, name, business_line<br/>urgency, labeled_at<br/>labeled_email_count"]
        IN_COMM["(:Email)-[:IN_COMMUNITY]<br/>→ (:Community)<br/>Every email belongs<br/>to exactly one"]
    end

    subgraph STAGE7["Stage 7: Community Intelligence"]
        direction TB
        subgraph PRIORITY["Priority (structural — no LLM)"]
            P_VEL["Velocity<br/>emails in last 48h<br/>(weight: 3x)"]
            P_ENT["Entity density<br/>linked stores/tenants<br/>(weight: 2x)"]
            P_LOB["Cross-LOB reach<br/>business lines touched<br/>(weight: 2x)"]
            P_SEND["Sender concentration<br/>fewer senders = urgent<br/>(weight: 5/n)"]
            P_ACC["Acceleration<br/>48h / 7d ratio<br/>(weight: 5x)"]
        end
        subgraph SEMANTIC["Meaning (LLM — periodic)"]
            SAMPLE["Sample 3-5 subjects<br/>from community"]
            LLM_LABEL["smollm2:1.7b<br/>→ business_line<br/>→ urgency (1-10)<br/>→ name (description)"]
            DRIFT["Drift detection:<br/>relabel when >20%<br/>new emails since<br/>last labeling"]
        end
    end

    subgraph STAGE8["Stage 8: Classification + Delivery"]
        direction LR
        TIER1["Tier 1: Community vote<br/>─────────────<br/>Neighbor majority<br/>via SIMILAR_TO edges<br/>Instant, no LLM"]
        TIER2["Tier 2: sklearn<br/>─────────────<br/>LogisticRegression<br/>on embedding vector<br/><1ms, no LLM"]
        TIER3["Tier 3: Keywords<br/>─────────────<br/>Pattern matching<br/>subject + body<br/>Fallback only"]
        DELIVER["n8n delivers:<br/>urgency >= 8 → WhatsApp<br/>flagged → Email to Amy<br/>all → Morning briefing"]
    end

    IMAP -->|"RFC 2822 bytes"| PARSE
    PARSE -->|"structured dict"| DUCK_INSERT
    DUCK_INSERT --> DUCK_SCHEMA
    DUCK_INSERT -->|"text fields"| ST
    ST --> ENCODE -->|"float[384]"| DUCK_VEC

    DUCK_INSERT -->|"fetch_arrow_table()"| ARROW
    DUCK_VEC -->|"HNSW query"| VEC_SEARCH
    ARROW -->|"1000-row batches"| BATCH
    BATCH -->|"UNWIND $rows"| N_EMAIL & N_CONTACT & N_ACCOUNT
    VEC_SEARCH -->|"UNWIND $edges"| E_SIMILAR
    N_EMAIL --> E_SENT & E_RECV & E_ABOUT
    PARSE -->|"regex entity<br/>extraction"| N_ENTITY
    N_ENTITY --> E_ABOUT

    E_SIMILAR -->|"graph topology"| LOUVAIN
    LOUVAIN --> COMMUNITY --> IN_COMM

    COMMUNITY --> P_VEL & P_ENT & P_LOB & P_SEND & P_ACC
    COMMUNITY --> SAMPLE --> LLM_LABEL
    LLM_LABEL --> DRIFT

    IN_COMM --> TIER1
    TIER1 -->|"no community"| TIER2
    TIER2 -->|"no model"| TIER3
    TIER1 & TIER2 & TIER3 --> DELIVER

    style STAGE1 fill:#374151,color:#fff
    style STAGE2 fill:#336791,color:#fff
    style STAGE3 fill:#7c3aed,color:#fff
    style STAGE4 fill:#dc2626,color:#fff
    style STAGE5 fill:#018bff,color:#fff
    style STAGE6 fill:#0891b2,color:#fff
    style STAGE7 fill:#059669,color:#fff
    style STAGE8 fill:#d97706,color:#fff
    style TIER1 fill:#16a34a,color:#fff
    style TIER2 fill:#ca8a04,color:#fff
    style TIER3 fill:#dc2626,color:#fff
```

### Stage-by-Stage Explanation

| Stage | Technology | Data Format | What Happens | Why This Tool |
|-------|-----------|-------------|-------------|---------------|
| **1. Ingest** | IMAP IDLE | RFC 2822 bytes | Push-based email delivery from 7 accounts. Parsed into structured fields. | IMAP IDLE = push, not poll. Instant delivery. |
| **2. Store** | DuckDB | SQL tables | Structured INSERT with PK/FK constraints and column annotations. Source of truth. | DuckDB = single store for structured + vectors. Schema metadata guides the graph agent. |
| **3. Embed** | sentence-transformers | float[384] | Subject + body encoded into dense vector. Stored in DuckDB with HNSW index. | all-MiniLM-L6-v2: 80MB, 500 emails/sec, runs in-process. No external API call. |
| **4. Transfer** | Apache Arrow | Arrow IPC batches | DuckDB `fetch_arrow_table()` → zero-copy columnar batches of 1000 rows. HNSW vector search finds top-5 neighbors per email. | Arrow eliminates serialization. 50K emails transfer in seconds, not minutes. |
| **5. Graph** | Neo4j | Cypher UNWIND | Batch create nodes (Email, Contact, Account, Entity) and edges (SIMILAR_TO, SENT_BY, RECEIVED_BY, ABOUT). | Neo4j stores relationships as first-class citizens. SIMILAR_TO edges from vectors, ABOUT edges from entity extraction. |
| **6. Communities** | Neo4j Louvain | Graph partitions | Louvain algorithm finds dense subgraphs in the SIMILAR_TO network. Communities emerge — no k parameter needed. | Graph topology determines groupings, not vector-space distance. Multi-dimensional: content + sender + entities. |
| **7. Intelligence** | Cypher + LLM | Priority scores + labels | **Priority**: 5 structural signals computed via Cypher (velocity, density, cross-LOB, concentration, acceleration). **Meaning**: LLM labels each community from samples. **Drift**: re-labels when composition changes >20%. | Priority is deterministic (graph). Meaning is semantic (LLM). Separation ensures priority is always correct even if LLM is slow. |
| **8. Classify** | 3-tier fallback | Classification result | Tier 1: graph community neighbor vote. Tier 2: sklearn on embedding. Tier 3: keyword pattern matching. Result delivered via n8n. | Cascading fallback ensures every email gets classified. Tier 1 is best (graph-aware), Tier 3 is worst (keywords only). |

### Bootstrap Pipeline (one-time, 50K+ email backlog)

The bootstrap flow runs once when Carlos's email accounts are first connected. It processes the entire historical backlog, builds the graph, and establishes the initial communities. All subsequent emails integrate dynamically.

```mermaid
graph LR
    TRIGGER["Manual trigger<br/>(run once)"]
    IMAP["Start 7 IMAP<br/>streams"]
    EXTRACT["Extract all<br/>historical emails<br/>→ DuckDB"]
    EMBED["Embed all<br/>sentence-transformer<br/>~500 emails/sec<br/>~100 sec for 50K"]
    ARROW["DuckDB →<br/>Arrow table<br/>(zero-copy)"]
    BUILD["Arrow batches<br/>→ Neo4j UNWIND<br/>nodes + edges<br/>~30 sec for 50K"]
    DETECT["Louvain<br/>community<br/>detection"]
    LABEL["LLM labels<br/>each community<br/>(~20 calls)"]
    TRAIN["Train sklearn<br/>fallback<br/>(silhouette<br/>optimal k)"]
    DONE["Graph ready<br/>daily classification<br/>begins"]

    TRIGGER --> IMAP --> EXTRACT --> EMBED --> ARROW --> BUILD --> DETECT --> LABEL --> TRAIN --> DONE

    style TRIGGER fill:#374151,color:#fff
    style EXTRACT fill:#336791,color:#fff
    style EMBED fill:#7c3aed,color:#fff
    style ARROW fill:#dc2626,color:#fff
    style BUILD fill:#018bff,color:#fff
    style DETECT fill:#0891b2,color:#fff
    style LABEL fill:#059669,color:#fff
    style TRAIN fill:#ca8a04,color:#fff
```

### Daily Refresh Cycle (6am, automated)

Communities evolve as new emails arrive. The daily refresh re-detects communities, re-labels any that have drifted, and computes fresh priority scores.

```mermaid
graph LR
    CRON["Cron 6am"]
    REDETECT["Re-run Louvain<br/>(communities may<br/>have merged/split)"]
    DRIFT["Check drift:<br/>>20% new emails?<br/>Label stale >7d?"]
    RELABEL["Re-sample +<br/>LLM re-label<br/>(only drifted)"]
    PRIORITY["Compute priority<br/>scores via Cypher<br/>(5 structural signals)"]
    BRIEF["7am: LLM narrates<br/>top communities<br/>→ WhatsApp briefing"]

    CRON --> REDETECT --> DRIFT
    DRIFT -->|"drifted"| RELABEL --> PRIORITY
    DRIFT -->|"stable"| PRIORITY
    PRIORITY --> BRIEF

    style RELABEL fill:#059669,color:#fff
    style PRIORITY fill:#d97706,color:#fff
    style BRIEF fill:#7c3aed,color:#fff
```

### Why community detection over KMeans?

| Problem | KMeans | Neo4j Communities |
|---------|--------|-------------------|
| Choosing k | Must guess or use silhouette/elbow (approximate) | Not needed — communities emerge from graph structure |
| New email arrives | Must retrain or predict from stale model | Add node + edges → instantly joins nearest community |
| Multi-dimensional similarity | Content vectors only | Content + sender + recipient + entities + threads |
| "3 emails from same landlord in 48h" | Can't detect | `MATCH (c:Contact)-[:SENT]->(e:Email) WHERE ...` |
| Escalation patterns | Not representable | Path query across time-ordered email chains |
| Cross-LOB connections | Flat label | `(:Email)-[:ABOUT]->(:Store)` links to bakery entity graph |

### Document Intelligence (Attachments)

Attachments (PDFs, DOCX, XLSX) go through a chunking + embedding pipeline so Carlos can search document content by meaning — "find the lease with the early termination clause" finds the specific paragraph, not just the file.

```mermaid
graph TB
    subgraph INPUT["Attachment Arrives"]
        FILE["Lease_Amendment.pdf<br/>15 pages, 245KB"]
    end

    subgraph EXTRACT["Text Extraction"]
        PDF["PyMuPDF<br/>page-by-page text"]
    end

    subgraph CHUNK["Chunking"]
        C1["Chunk 1<br/>page 1, pos 0<br/>500 tokens"]
        C2["Chunk 2<br/>page 1, pos 1<br/>500 tokens<br/>(100 overlap)"]
        C3["Chunk 3<br/>page 2, pos 2<br/>500 tokens"]
        CN["...<br/>Chunk 30"]
    end

    subgraph EMBED["Embed Each Chunk"]
        V1["384-dim vector"]
        V2["384-dim vector"]
        V3["384-dim vector"]
        VN["384-dim vector"]
    end

    subgraph NEO["Neo4j Graph"]
        ATT["(:Attachment)<br/>filename, pages"]
        CH1["(:Chunk {embedding})<br/>text, page 1"]
        CH2["(:Chunk {embedding})<br/>text, page 1"]
        CH3["(:Chunk {embedding})<br/>text, page 2"]
        CHN["(:Chunk {embedding})<br/>text, page 8"]
        ENT["(:Store), (:Property)<br/>entity nodes"]
    end

    FILE --> PDF
    PDF --> C1 & C2 & C3 & CN
    C1 --> V1 --> CH1
    C2 --> V2 --> CH2
    C3 --> V3 --> CH3
    CN --> VN --> CHN
    ATT -->|HAS_CHUNK| CH1 & CH2 & CH3 & CHN
    CH1 -->|NEXT_CHUNK| CH2 -->|NEXT_CHUNK| CH3
    CH1 & CH3 -->|ABOUT| ENT

    style INPUT fill:#374151,color:#fff
    style EXTRACT fill:#336791,color:#fff
    style CHUNK fill:#7c3aed,color:#fff
    style EMBED fill:#dc2626,color:#fff
    style NEO fill:#018bff,color:#fff
```

**Three storage layers, each does one job:**

| What | Where | Why |
|------|-------|-----|
| Raw PDF bytes | Docker volume `/app/data/email/attachments/` | Neo4j and DuckDB are not file stores |
| Metadata (filename, type, size, pages) | DuckDB `email.attachments` | Source of truth, SQL queryable |
| Chunks + embeddings | Neo4j `:Chunk` nodes with vector index | Semantic search + graph traversal in one Cypher query |

**Why chunks, not one embedding per document?**

A 15-page lease compressed into one 384-dim vector loses too much meaning — you can't distinguish the termination clause from the rent schedule. Chunking at 500 tokens preserves precise meaning per section, so vector search returns the exact paragraph Carlos needs.

**Semantic search over attachments:**

```cypher
// "Find the lease with the early termination clause"
CALL db.index.vector.queryNodes('chunk_embedding', 5, $queryVec)
YIELD node AS chunk, score
MATCH (att:Attachment)-[:HAS_CHUNK]->(chunk)
MATCH (email:Email)-[:HAS_ATTACHMENT]->(att)
OPTIONAL MATCH (chunk)-[:ABOUT]->(entity)
RETURN chunk.text, chunk.page, score,
       att.filename, email.sender, email.date,
       collect(DISTINCT entity) AS entities
// → "Page 3: ...early termination clause allows either party
//    to terminate with 90 days written notice..."
//    from Lease_Amendment_CoralGables.pdf
//    sent by landlord@coral-gables.com
//    linked to Store:store_05, Property:PROP-003
```

### Entity Extraction

When an email is added to the graph, the engine scans subject and body for entity references and creates `ABOUT` edges:

| Pattern | Entity Type | Example Match | Edge Created |
|---------|------------|---------------|--------------|
| `store_05`, `Store #5` | `:Store` | "POS mismatch at Store #5" | `(:Email)-[:ABOUT]->(:Store {store_id: "store_05"})` |
| `PROP-003` | `:Property` | "Lease renewal for PROP-003" | `(:Email)-[:ABOUT]->(:Property {property_id: "PROP-003"})` |
| `T008` | `:Tenant` | "T008 payment overdue" | `(:Email)-[:ABOUT]->(:Tenant {tenant_id: "T008"})` |
| `P003` | `:Player` | "P003 deposit flagged" | `(:Email)-[:ABOUT]->(:Player {player_id: "P003"})` |
| `M015` | `:Member` | "M015 hasn't checked in" | `(:Email)-[:ABOUT]->(:Member {member_id: "M015"})` |

These ABOUT edges are what connect the email graph to the operational entity graph, enabling queries like: "Show me everything happening with Store #5 — POS anomalies, lease status, AND related emails."

## Operational Data Flow

```mermaid
graph LR
    subgraph INGEST["n8n Ingests"]
        I1["IMAP trigger<br/>(email, every 5 min)"]
        I2["Cron: daily extracts<br/>(bakery, property,<br/>fitness, sportsbook)"]
        I3["IMAP: ATH Movil<br/>(deposit emails)"]
    end

    subgraph STORE["DuckDB Stores"]
        S1["email.emails +<br/>email.embeddings"]
        S2["bakery.pos_daily +<br/>bakery.r365_imports"]
        S3["sportsbook.deposits +<br/>sportsbook.players"]
        S4["property.rent_payments"]
        S5["fitness.attendance"]
    end

    subgraph PROCESS["Engine Processes"]
        P1["Email: embed →<br/>graph build →<br/>community classify"]
        P2["Bakery: POS vs R365<br/>reconciliation"]
        P3["Sportsbook: phone<br/>validation → auto-credit"]
        P4["Property: rent check<br/>→ escalation alerts"]
        P5["Fitness: attendance<br/>→ churn risk scoring"]
    end

    subgraph INTELLIGENCE["Neo4j Intelligence"]
        N1["Email communities<br/>(Louvain detection)"]
        N2["Entity nodes<br/>(stores, tenants, players)"]
        N3["Cross-LOB edges<br/>(email ABOUT store,<br/>tenant lease + email)"]
        N4["Next best action<br/>(Cypher traversal)"]
    end

    subgraph OUTPUT["n8n Delivers"]
        O1["WhatsApp → Carlos<br/>(urgent alerts)"]
        O2["Email → Amy<br/>(flagged reconciliations)"]
        O3["Dashboard<br/>(operational view)"]
        O4["Morning briefing<br/>(LLM narrated)"]
    end

    I1 --> S1 --> P1 --> N1
    I2 --> S2 & S4 & S5
    I3 --> S3
    S2 --> P2
    S3 --> P3
    S4 --> P4
    S5 --> P5
    P2 & P3 & P4 & P5 --> N2
    N1 & N2 --> N3 --> N4
    N4 --> O3 & O4
    P1 -->|"urgency >= 8"| O1
    P2 -->|"flagged"| O2
    P4 -->|"days_late >= 7"| O2
```

## DuckDB ↔ Neo4j Relationship

DuckDB and Neo4j serve complementary roles. Data flows from DuckDB (structured truth) into Neo4j (relationship intelligence). They are NOT duplicates.

```mermaid
graph TB
    subgraph DUCKDB["DuckDB (Source of Truth)"]
        D1["Structured tables<br/>with PK/FK constraints"]
        D2["Column annotations<br/>(COMMENT ON COLUMN)"]
        D3["Vector embeddings<br/>(HNSW indexed)"]
        D4["information_schema<br/>(relationship metadata)"]
    end

    subgraph NEO4J_GRAPH["Neo4j (Intelligence Layer)"]
        N1["(:Email) nodes<br/>+ SIMILAR_TO edges"]
        N2["(:Community) nodes<br/>(Louvain detected)"]
        N3["(:Store),(:Tenant),(:Player)<br/>entity nodes"]
        N4["ABOUT, SENT_BY, RECEIVED_BY<br/>relationship edges"]
        N5["Cross-LOB traversals<br/>(what DuckDB JOINs can't do)"]
    end

    subgraph AGENT["Graph Agent (engine)"]
        A1["Reads DuckDB data"]
        A2["Reads DuckDB information_schema"]
        A3["Builds Neo4j nodes + edges"]
        A4["Runs community detection"]
    end

    D1 --> A1
    D4 --> A2
    D3 -->|"vector search<br/>for SIMILAR_TO"| A3
    A1 --> A3
    A2 --> A3
    A3 --> N1 & N3 & N4
    A4 --> N2
    N1 --> N5
    N3 --> N5
    N4 --> N5

    style DUCKDB fill:#336791,color:#fff
    style NEO4J_GRAPH fill:#018bff,color:#fff
```

### What DuckDB answers (SQL):
- "Show me all flagged reconciliations for today" → `SELECT * FROM bakery.pos_r365_reconciliation WHERE status = 'flagged'`
- "How many emails came in this week by business line?" → `SELECT business_line, COUNT(*) ... GROUP BY ...`
- "Find emails semantically similar to 'lease dispute'" → Vector similarity search with HNSW

### What Neo4j answers (Cypher):
- "What's happening with Store #5 across ALL business lines?" → Traverse from (:Store) to emails, leases, reconciliations
- "Is this landlord escalating?" → `MATCH (c:Contact)-[:SENT]->(e:Email) WHERE ... WITH COUNT(e) ...`
- "What community does this new email belong to?" → Neighbor vote via SIMILAR_TO edges
- "What's the next best action for Carlos right now?" → Rank all flagged entities by urgency + recency + relationship density

## Volume Mounts

```mermaid
graph TB
    subgraph VOLUMES["Docker Volumes (persistent)"]
        V1[("warehouse_db<br/>warehouse.duckdb<br/>email_classifier.pkl")]
        V2[("bakery_data<br/>pos/ r365/ uber/<br/>reconciliation/")]
        V3[("sportsbook_data<br/>deposits/ players/<br/>validations/")]
        V4[("property_data<br/>properties/ tenants/<br/>rent_payments/ alerts/")]
        V5[("fitness_data<br/>members/ attendance/<br/>churn_risk/ first_timers/")]
        V6[("email_data<br/>emails/ attachments/<br/>classified/ briefings/")]
        V7[("neo4j_data<br/>email graph +<br/>entity graph +<br/>community data")]
        V8[("ollama_models<br/>smollm2:1.7b (1.8GB)<br/>llama3.1:8b (4.9GB)")]
        V9[("n8n_data<br/>workflows<br/>credentials<br/>execution history")]
    end

    subgraph CONTAINERS["Containers"]
        E["engine"]
        N["neo4j"]
        O["ollama"]
        N8["n8n"]
    end

    V1 & V2 & V3 & V4 & V5 & V6 --> E
    V7 --> N
    V8 --> O
    V9 --> N8
```

## Port Map

| Port | Service | Access |
|------|---------|--------|
| **:8100** | engine (FastAPI + DuckDB) | API calls from n8n and external |
| **:5678** | n8n (Workflow UI) | Browser: workflow editor, execution logs |
| **:7474** | neo4j (Browser UI) | Browser: graph visualization, Cypher queries |
| **:7687** | neo4j (Bolt protocol) | Engine ↔ Neo4j communication |
| **:11434** | ollama (LLM API) | Engine → LLM inference calls |

## Service Dependencies

```mermaid
graph TD
    NEO4J["neo4j<br/>(starts first, healthcheck)"]
    OLLAMA["ollama<br/>(starts first)"]
    ENGINE["engine<br/>(waits for neo4j healthy,<br/>inits DuckDB schema on startup)"]
    N8N["n8n<br/>(waits for engine healthy,<br/>runs all operational flows)"]

    NEO4J -->|"healthy"| ENGINE
    OLLAMA -->|"started"| ENGINE
    ENGINE -->|"healthy"| N8N

    style NEO4J fill:#018bff,color:#fff
    style OLLAMA fill:#7c3aed,color:#fff
    style ENGINE fill:#a50c00,color:#fff
    style N8N fill:#ff6d00,color:#fff
```
