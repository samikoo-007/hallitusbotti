# Finlex V6 — ingest and maintenance runbook

## Overview

Hallitusbotti indexes PDF guides and **Asunto-osakeyhtiölaki (1599/2009)** from Finlex open data.
Ingest is batch-only — no runtime Finlex API calls in chat.

## Endpoints (Finlex API spike 2026-08-31)

| Item | Value |
|------|-------|
| API | `GET https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute/2009/1599/fin%40` |
| Headers | `User-Agent: HallitusbottiFinlexIngest/1.0`, `accept: application/xml` |
| Fallback | `fin@` returns `originalVersion` — may not include all later amendments |
| Web base | `https://www.finlex.fi/fi/lainsaadanto/2009/1599` |
| Section URL | `{web_base}#P{n}` where n is section number (e.g. `6 §` → `#P6`) |

## Full ingest (PDF + Finlex)

**Stops chat during ingest** — plan requires service stopped.

```bash
# sudo user
sudo systemctl stop hallitusbotti

# service user (e.g. hallitusbotti)
cd /opt/hallitusbotti
.venv/bin/python scripts/ingest_all.py

# verify
.venv/bin/python -m unittest discover -s tests -q

# sudo user
sudo systemctl start hallitusbotti
curl -s http://127.0.0.1:8808/health
./scripts/v5_preflight.sh
```

`ingest_all.py` auto-backs up `data/vector_store/` to `data/archive/vector_store_YYYYMMDD_HHMMSS/` before writing.

Legacy entry point `scripts/ingest_data.py` delegates to `ingest_all.py`.

## Finlex-only check (quarterly)

```bash
cd /opt/hallitusbotti
.venv/bin/python scripts/ingest_finlex.py --check
# exit 0 = unchanged; exit 1 = re-ingest needed
```

If changed: run full `ingest_all.py` (service stopped).

## Dry-run Finlex parser

```bash
.venv/bin/python scripts/ingest_finlex.py --dry-run
```

## Manifest fields (post-V6)

- `chunk_count` — total chunks
- `law_chunk_count` — Finlex sections
- `guide_chunk_count` — PDF chunks

## Rollback

Restore from latest `data/archive/vector_store_*` and restart service.
