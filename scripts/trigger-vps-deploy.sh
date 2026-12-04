#!/usr/bin/env bash
# Dispara deploy na VPS via webhook (Cloudflare Tunnel).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

get_env() {
  local key="$1"
  [[ -f .env ]] || return 0
  grep -E "^${key}=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' | sed 's/^["'\'']//;s/["'\'']$//' || true
}

URL="$(get_env CORTEX_DEPLOY_WEBHOOK_URL)"
SECRET="$(get_env CORTEX_DEPLOY_WEBHOOK_SECRET)"
[[ -n "$URL" ]] || { echo "CORTEX_DEPLOY_WEBHOOK_URL ausente no .env" >&2; exit 1; }
[[ -n "$SECRET" ]] || { echo "CORTEX_DEPLOY_WEBHOOK_SECRET ausente no .env" >&2; exit 1; }

echo "[trigger] POST $URL"
curl -fsS -X POST "$URL" -H "Authorization: Bearer $SECRET" -H "Content-Type: application/json"