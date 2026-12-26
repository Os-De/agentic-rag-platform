#!/usr/bin/env bash
# Production entrypoint: WEB_CONCURRENCY workers (default 1 for dev).
# Note: rate-limit buckets and /metrics are per worker; with more than one, use Redis
# for slowapi and prometheus_client multiprocess mode. Conversation memory is shared.
set -euo pipefail
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "${WEB_CONCURRENCY:-1}"
