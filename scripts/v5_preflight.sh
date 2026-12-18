#!/usr/bin/env bash
# V5.1 — Esivalmistelu: varmista että FastAPI on valmis tunnelille.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="${APP_HOST:-127.0.0.1}"
PORT="${APP_PORT:-8808}"
BASE="http://${HOST}:${PORT}"

fail=0

check() {
  local name="$1"
  shift
  if "$@" >/dev/null 2>&1; then
    echo "OK  $name"
  else
    echo "FAIL $name"
    fail=1
  fi
}

health_ok() {
  local body
  body="$(curl -sf "${BASE}/health")" || return 1
  [[ "$body" == *'"status":"ok"'* ]]
}

robots_ok() {
  local body
  body="$(curl -sf "${BASE}/robots.txt")" || return 1
  grep -qi 'Disallow: /' <<<"$body"
}

header_nosniff() {
  curl -sfI "${BASE}/" | grep -qi 'x-content-type-options: nosniff'
}

index_noindex() {
  local body
  body="$(curl -sf "${BASE}/")" || return 1
  grep -qi 'noindex' <<<"$body"
}

echo "=== Hallitusbotti V5.1 preflight ==="
echo "Root: $ROOT"
echo "URL:  $BASE"
echo

check "health endpoint" health_ok
check "bind localhost only" bash -c "ss -tlnp 2>/dev/null | grep -q '${HOST}:${PORT}'"
check "robots.txt Disallow" robots_ok
check "security header nosniff" header_nosniff
check "index noindex meta" index_noindex
check ".env exists" test -f "${ROOT}/.env"
check "vector store" test -d "${ROOT}/data/vector_store"
check "venv uvicorn" test -x "${ROOT}/.venv/bin/uvicorn"

if pgrep -f "uvicorn src.main:app --host ${HOST} --port ${PORT}" >/dev/null; then
  echo "OK  uvicorn process running"
else
  echo "FAIL uvicorn process running"
  fail=1
fi

echo
if [[ "$fail" -eq 0 ]]; then
  echo "Preflight PASSED — valmis V5.2 (systemd) ja tunnelille."
  exit 0
fi

echo "Preflight FAILED — korjaa yllä olevat kohdat ennen jatkamista."
exit 1
