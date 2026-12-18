"""Hakudiagnostiikka: näyttää kysymyksen top-N osumat pisteineen ja missä odotettu pykälä on.

Käyttö:
  PYTHONPATH=. .venv/bin/python scripts/diagnose_query.py "Kenelle kuuluu ikkunoiden korjaus?" \
      --expect "Kunnossapito|2 §" --top 10

Ei tulosta sisäisten (linkable:false) lähteiden tekstiä: niistä näytetään vain "SISÄINEN".
Ei tallenna mitään (mittarit pois päältä).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os

os.environ.setdefault("METRICS_ENABLED", "0")

import httpx  # noqa: E402
import numpy as np  # noqa: E402

from src.config import settings  # noqa: E402
from src.rag import VectorStore  # noqa: E402


def internal_sources() -> set[str]:
    p = settings.sources_registry_path
    if not p.is_file():
        return set()
    reg = json.loads(p.read_text(encoding="utf-8"))
    return {k for k, v in reg.items() if isinstance(v, dict) and v.get("linkable") is False}


def label(chunk: dict, internal: set[str]) -> str:
    if chunk["source_file"] in internal:
        return "SISÄINEN"
    if chunk.get("source_type") == "law":
        head = chunk["text_content"].split(":", 1)[-1].strip()[:55]
        return f"LAKI {chunk['chapter'][:22]} | {head}"
    return f"OPAS {chunk['source_file'][:28]} | {chunk['chapter'][:30]}"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("questions", nargs="+")
    ap.add_argument("--expect", action="append", default=[], help='"Luvun nimen alku|pykälä", esim. "Kunnossapito|2 §"')
    ap.add_argument("--top", type=int, default=8)
    args = ap.parse_args()

    store = VectorStore(settings)
    store.load()
    chunks = store._chunks
    emb = store._embeddings / (np.linalg.norm(store._embeddings, axis=1, keepdims=True) + 1e-12)
    internal = internal_sources()

    async with httpx.AsyncClient() as client:
        for q in args.questions:
            qv = await store.embed_query(client, q)
            scores = emb @ (qv / (np.linalg.norm(qv) + 1e-12))
            order = np.argsort(scores)[::-1]
            gate = "YLI" if scores[order[0]] >= settings.similarity_threshold else "ALLE"
            print(f"\n### {q}\n    paras {scores[order[0]]:.4f} → {gate} kynnyksen {settings.similarity_threshold}")
            for rank, idx in enumerate(order[: args.top], 1):
                mark = "  ←top-k" if rank <= settings.context_chunks else ""
                print(f"    {rank:2d}. {scores[idx]:.4f}  {label(chunks[idx], internal)}{mark}")
            for exp in args.expect:
                ch, sec = exp.split("|")
                pos = next(
                    (r for r, i in enumerate(order, 1)
                     if chunks[i].get("source_type") == "law" and chunks[i]["chapter"].startswith(ch) and (chunks[i].get("section") == sec or chunks[i].get("section", "").endswith(" " + sec))),
                    None,
                )
                sc = next((scores[i] for i in order if chunks[i].get("source_type") == "law"
                           and chunks[i]["chapter"].startswith(ch) and (chunks[i].get("section") == sec or chunks[i].get("section", "").endswith(" " + sec))), None)
                print(f"    odotettu {exp}: sija {pos} / {len(order)}" + (f", pisteet {sc:.4f}" if sc is not None else ""))


if __name__ == "__main__":
    asyncio.run(main())
