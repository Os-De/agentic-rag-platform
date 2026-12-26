"""Custom RAG metrics (Phase 5) — scraped from /metrics alongside HTTP metrics.

Dashboards: monitoring/grafana/provisioning/dashboards/rag-platform.json
Alerts:     monitoring/prometheus/alerts.yml
"""

from prometheus_client import Counter, Histogram

RAG_REQUESTS = Counter(
    "rag_requests_total",
    "Chat requests through the agent",
    ["provider", "outcome"],  # outcome: success | error
)

RAG_AGENT_SECONDS = Histogram(
    "rag_agent_seconds",
    "End-to-end agent latency per request",
    ["provider"],
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300),
)

RAG_REWRITES = Counter(
    "rag_query_rewrites_total", "Query rewrites triggered by empty grading"
)

RAG_CORRECTIONS = Counter(
    "rag_query_corrections_total", "Spelling/ambiguity corrections by the analyzer"
)

RAG_TOP_SCORE = Histogram(
    "rag_retrieval_top_score",
    "Best similarity score per request (low = knowledge-base gap)",
    buckets=tuple(round(i / 10, 1) for i in range(11)),
)

# ── Eval program: per-node latency, tokens and spend ─────────────────────────
# evals/common.py parses rag_node_seconds; alerts.yml watches rag_cost_dollars_total.

RAG_NODE_SECONDS = Histogram(
    "rag_node_seconds",
    "Latency per agent graph node",
    ["node"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60, 120),
)

RAG_TOKENS = Counter(
    "rag_tokens_total",
    "LLM tokens consumed",
    ["provider", "direction"],  # direction: input | output
)

RAG_COST_DOLLARS = Counter(
    "rag_cost_dollars_total",
    "Estimated LLM spend in USD (see llm/pricing.py)",
    ["provider", "model"],
)
