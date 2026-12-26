# Architecture — System Design

## 1. Context

Multi-user platform where authenticated users ingest documents and query them through an **agentic RAG pipeline**, with full observability, evaluation, fine-tuning, and drift monitoring around it. Design targets: **provider independence** (local ↔ API models), **security by default** (RBAC), **operability** (traces + metrics), **reproducibility** (config-driven, containerized).

## 2. Container view

```mermaid
flowchart TB
    subgraph Host
        OLLAMA[Ollama\nlocal LLMs]
    end
    subgraph Compose["Docker Compose"]
        API[api — FastAPI :8000]
        QD[(qdrant :6333)]
        PG[(postgres :5432)]
        UI[ui — Streamlit :8501\nprofile: ui]
        PROM[prometheus :9090\nprofile: monitoring]
        GRAF[grafana :3000\nprofile: monitoring]
        MLF[mlflow :5000\nprofile: mlops]
        PHX[phoenix :6006\nprofile: tracing]
        JAE[jaeger :16686\nprofile: tracing]
    end
    subgraph SaaS
        LS[LangSmith]
        OAI[OpenAI / Anthropic APIs]
    end
    UI --> API
    API --> QD & PG
    API --> OLLAMA
    API --> OAI
    API -.traces.-> LS
    API -.OTel.-> PHX & JAE
    PROM --> API
    GRAF --> PROM
```

The API reaches host Ollama via `host.docker.internal:11434`. Everything else is service-to-service on the compose network.

## 3. Request flow — `/api/v1/chat`

```mermaid
sequenceDiagram
    participant C as Client
    participant A as FastAPI
    participant G as LangGraph agent
    participant Q as Qdrant
    participant L as LLM (Ollama/OpenAI/Anthropic)
    C->>A: POST /chat {question, provider?} + JWT
    A->>A: verify JWT, check role ≥ viewer, rate limit
    A->>G: invoke(question)
    G->>L: analyze query (spell/route/intent)
    G->>Q: retrieve top-k chunks
    G->>L: grade each chunk (relevant?)
    alt no relevant chunks & rewrites left
        G->>L: rewrite query
        G->>Q: retrieve again
    end
    G->>L: generate grounded answer + citations
    G-->>A: {answer, documents, tokens}
    A-->>C: {answer, sources[], usage, analysis}
```

## 4. Agent graph (LangGraph)

```mermaid
flowchart LR
    S((start)) --> AQ[analyze_query\nspell + ambiguity + route + intent]
    AQ -->|route: direct\nsmall talk| GD[generate_direct]
    AQ -->|route: retrieve| R[retrieve\nsemantic + phase-ranked]
    R --> GR[grade_documents\nstructured output + fallback]
    GR -->|relevant docs| GEN[generate]
    GR -->|none relevant,\nrewrites left| RW[rewrite_query]
    RW --> R
    GR -->|none relevant,\nno rewrites left| GEN
    GEN --> E((end))
    GD --> E
```

CRAG-lite with pre-retrieval analysis (ADR-009): the analyzer fixes typos before
they poison retrieval, routes small talk past the pipeline, and flags superlative
phase questions for metadata-ranked retrieval. Conversation memory: a
Postgres checkpointer keyed by user + `conversation_id` (ADR-012) carries recent turns, and
the analyzer uses them to turn follow-ups into standalone queries. The small-talk verdict is
double-checked in code, because that route skips the documents. If the grader rejects every
chunk and no rewrites are left, the generator reads the best matches itself. Strategy
knobs per request (`grading`, `max_rewrites`, `top_k`) power the eval program's
model×strategy matrix.

## 5. Data model (PostgreSQL)

| Table | Purpose | Key columns |
|---|---|---|
| `users` | auth + RBAC | id, email (unique), hashed_password (bcrypt), role, is_active |
| `documents` | ingestion registry + dedup | id, filename, content_hash (sha256), num_chunks, uploaded_by |
| `audit_log` | privileged-action trail | actor, action, resource, detail, created_at |
| `query_log` | drift-detection window | user_email, question, created_at |

Vector payloads in Qdrant carry `source`, `doc_id`, `chunk_index`, and `phase_number`
(range-indexed integer) for citation, filtered retrieval, and structural ranking
(ADR-009). Collections are created hybrid-capable (dense + BM25 sparse).

## 6. Security design

- **AuthN:** OAuth2 password flow → short-lived JWT (HS256). Password hashing: bcrypt.
- **AuthZ:** hierarchical RBAC enforced by FastAPI dependencies.

| Action | viewer | engineer | admin |
|---|---|---|---|
| `/chat`, list documents | ✅ | ✅ | ✅ |
| `/ingest` (write to vector DB) | ❌ | ✅ | ✅ |
| register users, manage roles, audit log | ❌ | ❌ | ✅ |

- Bootstrap: admin seeded from env on first startup; registration is admin-only after that.
- Implemented hardening: per-IP rate limiting on `/token` and `/chat` (slowapi, env-tunable), audit log on every privileged action (`GET /api/v1/admin/audit`), account disable (`is_active`) that preserves history, self-demotion guard, self-service password change, upload size limit + extension allowlist, unknown-source 404 guard, CORS from env, non-root container user.
- Remaining backlog: external IdP (OIDC), token refresh/revocation, Redis-backed global rate limits, deeper prompt-injection defenses (context/instruction separation is in place via prompt design).

## 7. Observability design

| Signal | Tool | What it answers |
|---|---|---|
| Traces (SaaS) | **LangSmith** (env-enabled) | Why was this answer wrong/slow? Which node? What prompt? |
| Traces (self-hosted, ADR-011) | **OpenTelemetry** — Phoenix (OpenInference) or Jaeger (OpenLLMetry), `TRACING_BACKEND` | Same questions, but trace data never leaves your infra |
| Metrics | Prometheus (`/metrics`) → Grafana | Is the service healthy? RED: rate, errors, duration |
| Logs | structlog (JSON in prod) | Forensics, correlation via request context |

Implemented custom metrics (`core/metrics.py`): request counter per provider/outcome, agent latency histogram per provider, per-node latency histograms, token + estimated-cost counters, rewrite + correction counters, best-retrieval-score histogram (knowledge-base coverage signal). A Grafana dashboard is provisioned automatically; Prometheus alert rules cover API down, error rate > 5%, slow p95, cost-budget burn, and low retrieval scores (`monitoring/prometheus/alerts.yml`).

## 8. MLOps loop

```
ingest → serve (RAG) → collect traces/queries/costs
   ↑                          ↓
register ← fine-tune ← curate dataset (from real usage)
   ↓
evaluate (RAGAS + evals/ gates) → promote to serving (Ollama adapter)
                             ↓
                 monitor drift → trigger re-curation
```

MLflow tracks experiments and registers model versions; RAGAS scores and the
`evals/` baseline/matrix/Pareto tooling gate promotion; drift jobs close the loop.

## 9. Deployment topology

- **Local dev:** `docker-compose.yml` with profiles; Ollama on host GPU.
- **Production VM:** `docker-compose.prod.yml` — Caddy terminates TLS (automatic Let's Encrypt) and is the only exposed service; API runs as non-root with healthchecks; monitoring binds to localhost (SSH tunnel). See ADR-010.
- **Managed cloud:** Azure Container Apps / GCP Cloud Run + Qdrant Cloud + managed Postgres + Key Vault/Secret Manager — step-by-step in `infra/azure.md` and `infra/gcp.md`.
- **CD:** git tag `v*` → GitHub Actions builds/pushes GHCR images → optional cloud deploy + smoke test (`.github/workflows/cd.yml`).

## 10. Key trade-offs (details in ADRs)

- LangGraph over plain chains: explicit state machines are debuggable and extensible — worth the learning curve.
- Qdrant over Milvus/pgvector: best dev-experience + built-in dashboard; pgvector would cut a service but caps scale features.
- Per-chunk LLM grading adds latency/cost — accepted for quality and pedagogy; skippable per request (`grading:false`) and measured by the eval matrix.
- Sync SQLAlchemy for simplicity at current load; async is a documented future migration.
