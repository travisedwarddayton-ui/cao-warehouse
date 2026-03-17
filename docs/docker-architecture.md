# Cao Holdings — Docker Architecture

## Container Topology

```mermaid
graph TB
    subgraph DOCKER["Docker Network: cao-warehouse"]
        subgraph ENGINE["engine :8100"]
            API["FastAPI v2.0.0"]
            DUCK[("DuckDB<br/>warehouse.duckdb<br/>─────────────<br/>5 LOB schemas<br/>FK constraints<br/>Column annotations<br/>Vector embeddings")]
            ST["sentence-transformers<br/>all-MiniLM-L6-v2<br/>(384-dim embeddings)"]
            SKL["scikit-learn<br/>Email classifier<br/>(trained from clusters)"]
        end

        subgraph N8N["n8n :5678"]
            FLOWS["Operational Flows<br/>─────────────<br/>email-ingest<br/>email-briefing<br/>bakery-reconcile<br/>sportsbook-deposit<br/>property-rent-check<br/>fitness-churn<br/>neo4j-refresh<br/>dashboard-refresh"]
        end

        subgraph NEO4J["neo4j :7474"]
            GRAPH[("Entity Graph<br/>─────────────<br/>Stores, Tenants<br/>Players, Members<br/>Emails, Alerts<br/>Cross-LOB edges")]
        end

        subgraph OLLAMA["ollama :11434"]
            SM["smollm2:1.7b<br/>Classification<br/>(edge cases)"]
            LL["llama3.1:8b<br/>Briefing narration<br/>(daily summary)"]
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

    style ENGINE fill:#1e40af,color:#fff
    style N8N fill:#ff6d00,color:#fff
    style NEO4J fill:#018bff,color:#fff
    style OLLAMA fill:#7c3aed,color:#fff
```

## Data Flow

```mermaid
graph LR
    subgraph INGEST["n8n Ingests"]
        I1["IMAP trigger"]
        I2["Cron: daily extracts"]
        I3["IMAP: ATH Movil"]
    end

    subgraph PROCESS["Engine Processes"]
        P1["Parse + Store<br/>(DuckDB)"]
        P2["Embed<br/>(sentence-transformer)"]
        P3["Classify<br/>(sklearn / LLM fallback)"]
        P4["Reconcile / Validate<br/>(DuckDB SQL)"]
    end

    subgraph INTELLIGENCE["Intelligence Layer"]
        N["Neo4j<br/>Entity refresh"]
        L["LLM<br/>Briefing narration"]
    end

    subgraph OUTPUT["n8n Delivers"]
        O1["WhatsApp alert"]
        O2["Email to Amy"]
        O3["Dashboard update"]
        O4["Morning briefing"]
    end

    I1 --> P1 --> P2 --> P3
    I2 --> P4
    I3 --> P1
    P3 --> N --> L
    P4 --> N
    L --> O4
    P3 -->|"urgency >= 8"| O1
    P4 -->|"flagged"| O2
    N --> O3
```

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
        V7[("neo4j_data<br/>graph database")]
        V8[("ollama_models<br/>smollm2:1.7b<br/>llama3.1:8b")]
        V9[("n8n_data<br/>workflows<br/>credentials<br/>execution history")]
    end

    subgraph CONTAINERS["Containers"]
        E["engine"]
        N["neo4j"]
        O["ollama"]
        N8["n8n"]
    end

    V1 --> E
    V2 --> E
    V3 --> E
    V4 --> E
    V5 --> E
    V6 --> E
    V7 --> N
    V8 --> O
    V9 --> N8
```

## Port Map

```mermaid
graph LR
    subgraph HOST["Host Machine"]
        H1[":8100"]
        H2[":5678"]
        H3[":7474"]
        H4[":7687"]
        H5[":11434"]
    end

    subgraph CONTAINERS["Containers"]
        C1["engine<br/>FastAPI + DuckDB"]
        C2["n8n<br/>Workflow UI"]
        C3["neo4j<br/>Browser UI"]
        C4["neo4j<br/>Bolt protocol"]
        C5["ollama<br/>LLM API"]
    end

    H1 --> C1
    H2 --> C2
    H3 --> C3
    H4 --> C4
    H5 --> C5
```

## Service Dependencies

```mermaid
graph TD
    NEO4J["neo4j<br/>(starts first)"]
    OLLAMA["ollama<br/>(starts first)"]
    ENGINE["engine<br/>(waits for neo4j healthy)"]
    N8N["n8n<br/>(waits for engine healthy)"]

    NEO4J -->|"healthy"| ENGINE
    OLLAMA -->|"started"| ENGINE
    ENGINE -->|"healthy"| N8N

    style NEO4J fill:#018bff,color:#fff
    style OLLAMA fill:#7c3aed,color:#fff
    style ENGINE fill:#1e40af,color:#fff
    style N8N fill:#ff6d00,color:#fff
```
