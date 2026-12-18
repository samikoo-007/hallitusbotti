# Adding PDF sources to Hallitusbotti

## Source types

| Type | Folder | Registry | Indexed | UI link |
|------|--------|----------|---------|---------|
| Public guide | `data/sources/` | `sources_registry.json` | Yes | Yes (one row per PDF) |
| RAG-only internal | `data/sources/` | `linkable: false` | Yes | No |
| Excluded | `data/sources_excluded/` | none | No | No |

## Public PDF with citation

```bash
cp new_guide.pdf /opt/hallitusbotti/data/sources/
```

Add to `data/sources_registry.json`:

```json
"new_guide.pdf": {
  "title": "Guide title",
  "url": "https://publisher.example/guide.pdf",
  "source_type": "guide"
}
```

Re-ingest (service stopped):

```bash
sudo systemctl stop hallitusbotti
cd /opt/hallitusbotti
.venv/bin/python scripts/ingest_all.py
sudo systemctl start hallitusbotti
```

## Internal PDF (RAG only, no link)

```json
"internal.pdf": {
  "title": "Internal guide",
  "linkable": false
}
```

Same ingest steps. UI will not show a source row.

## Notes

- Registry key must match filename in `data/sources/` exactly.
- V6 citations show **one link per document** (no page numbers).
- Do not put `linkable: false` files in `sources_excluded/` unless they must not be indexed.
