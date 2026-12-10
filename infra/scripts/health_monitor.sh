#!/usr/bin/env bash
set -euo pipefail

# Lightweight VPS health & capacity check for FrameForge production Compose stack.
COMPOSE_FILE="${COMPOSE_FILE:-compose.prod.yaml}"
DISK_WARN_PCT="${DISK_WARN_PCT:-80}"

echo "=== FrameForge Health Check ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="

docker compose -f "$COMPOSE_FILE" ps

echo "--- Internal Readiness Probes ---"
docker compose -f "$COMPOSE_FILE" exec -T backend \
  python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/ready', timeout=3).read().decode())"

docker compose -f "$COMPOSE_FILE" exec -T preview \
  python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:4100/healthz', timeout=3).read().decode())"

echo "--- Redis Queue Backlog ---"
docker compose -f "$COMPOSE_FILE" exec -T redis redis-cli LLEN arq:queue

echo "--- Disk Usage ---"
ROOT_PCT="$(df -P / | awk 'NR==2 {gsub("%","",$5); print $5}')"
echo "Root filesystem usage: ${ROOT_PCT}%"
if (( ROOT_PCT >= DISK_WARN_PCT )); then
  echo "WARNING: Root filesystem usage >= ${DISK_WARN_PCT}%" >&2
  exit 2
fi

