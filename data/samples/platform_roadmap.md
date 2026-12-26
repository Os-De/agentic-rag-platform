# Platform Delivery Phases (sample document)

Phase 0 covers foundation and tooling: the monorepo, Docker Compose profiles, structured
logging and continuous integration.

Phase 1 builds ingestion and the vector store: loaders, chunking, deduplication and the
document registry.

Phase 2 delivers the RAG core: grounded answers with citations and an honest "I don't know".

Phase 3 adds the agentic layer: query analysis, relevance grading, query rewriting and
conversation memory.

Phase 4 secures the backend with JWT login, role-based access control, rate limiting and an
audit trail.

Phase 5 adds observability: tracing, Prometheus metrics, a Grafana dashboard and alerts.

Phase 6 introduces evaluation: RAGAS scoring, MLflow tracking and a quality gate.

Phase 7 covers fine-tuning with QLoRA and serving the merged model through Ollama.

Phase 8 detects drift by comparing production queries with a reference set.

Phase 9 is production and publishing: automatic HTTPS with Caddy, image releases through the
CD pipeline, and cloud deployment guides.
