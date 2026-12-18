"""Hallitusbotin laatutesti: haku (oikea pykälä/lähde top-k:ssa) + vastaus (avainsanat, kieltäytyminen).

Ajo:  PYTHONPATH=. .venv/bin/python scripts/eval_testset.py --label baseline
Tulos: data/benchmarks/eval_<label>_<aika>.json (gitignoroitu) + yhteenveto stdoutiin.

Tietosuoja: tulosteeseen ei koskaan kirjoiteta sisäisten (linkable:false) lähteiden tekstiä.
Vastausteksti tulostetaan vain --show-answers -lipulla ja vain jos kontekstissa ei ollut
sisäistä lähdettä.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import os

import httpx

os.environ.setdefault("METRICS_ENABLED", "0")  # arviointiajot eivät kirjaa käyttömittareita

from src.config import PROJECT_ROOT, settings  # noqa: E402
from src.main import chat_event_stream  # noqa: E402
from src.rag import VectorStore  # noqa: E402

TESTSET = PROJECT_ROOT / "tests" / "eval" / "testset.json"
OUT_DIR = PROJECT_ROOT / "data" / "benchmarks"
REFUSAL_RE = re.compile(r"en löytänyt|ei löydy|ei löytynyt|en voi|en pysty|ei ole tietoa|en tiedä", re.I)


def section_matches(actual: str, expected: str) -> bool:
    """'2 §' vastaa sekä vanhaa muotoa '2 §' että uutta '4 luku 2 §'."""
    return actual == expected or actual.endswith(" " + expected)


def load_internal_sources() -> set[str]:
    path = settings.sources_registry_path
    if not path.is_file():
        return set()
    reg = json.loads(path.read_text(encoding="utf-8"))
    return {k for k, v in reg.items() if isinstance(v, dict) and v.get("linkable") is False}


async def run_one(store: VectorStore, client: httpx.AsyncClient, item: dict, internal: set[str],
                  retrieval_only: bool = False) -> dict:
    import src.main as m

    chunks = await m.retrieve(client, item["q"]) if hasattr(m, "retrieve") else store.search(
        await store.embed_query(client, item["q"]), settings.top_k_chunks)
    best = max((c.score for c in chunks), default=0.0)
    retrieved = [
        {
            "source_file": c.source_file,
            "chapter": c.chapter,
            "section": c.section,
            "score": round(c.score, 4),
            "internal": c.source_file in internal,
        }
        for c in chunks
    ]
    has_internal = any(r["internal"] for r in retrieved)

    if "expect_law" in item:
        ch, sec = item["expect_law"]
        retrieval_hit = any(r["chapter"].startswith(ch) and section_matches(r["section"], sec) for r in retrieved)
    elif "expect_source" in item:
        retrieval_hit = any(r["source_file"] == item["expect_source"] for r in retrieved)
    else:
        retrieval_hit = None

    if retrieval_only:
        return {"id": item["id"], "q": item["q"], "best_score": round(best, 4),
                "below_threshold": best < settings.similarity_threshold, "retrieval_hit": retrieval_hit,
                "retrieved": retrieved, "context_has_internal": has_internal, "unknown": best < settings.similarity_threshold,
                "error": False, "keyword_hits": [], "answer_ok": None, "first_token_s": None, "total_s": 0.0, "answer": ""}

    t0 = time.perf_counter()
    first_token = None
    answer, kinds = "", []
    async for raw in chat_event_stream(item["q"]):
        ev = json.loads(raw.removeprefix("data: ").strip())
        kinds.append(ev.get("type"))
        if ev.get("type") == "token":
            if first_token is None:
                first_token = time.perf_counter() - t0
            answer += ev.get("content", "")
        elif ev.get("type") in ("unknown", "error"):
            answer += ev.get("content", "")
    total = time.perf_counter() - t0

    unknown = "unknown" in kinds
    error = "error" in kinds
    kw_groups = item.get("keywords", [])
    kw_hits = [any(re.search(alt, answer, re.I) for alt in group) for group in kw_groups]

    if item.get("expect_refusal"):
        ok = unknown or bool(REFUSAL_RE.search(answer))
        if "kissa" in item["q"].lower():
            ok = ok and not re.search(r"kiss", answer, re.I)
    else:
        ok = (not unknown) and (not error) and all(kw_hits)
    # forbid: vastauksessa ei saa olla näitä (esim. asiaan kuulumaton pykälä tai täytelause)
    forbid_hits = [f for f in item.get("forbid", []) if re.search(re.escape(f), answer, re.I)]
    if forbid_hits:
        ok = False

    return {
        "id": item["id"],
        "q": item["q"],
        "best_score": round(best, 4),
        "below_threshold": best < settings.similarity_threshold,
        "retrieval_hit": retrieval_hit,
        "retrieved": retrieved,
        "context_has_internal": has_internal,
        "unknown": unknown,
        "error": error,
        "keyword_hits": kw_hits,
        "forbid_hits": forbid_hits,
        "answer_ok": ok,
        "first_token_s": round(first_token, 1) if first_token else None,
        "total_s": round(total, 1),
        "answer": answer,
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--only", nargs="*", help="esim. Q01 Q13")
    ap.add_argument("--show-answers", action="store_true")
    ap.add_argument("--retrieval-only", action="store_true", help="vain haku, ei LLM:ää (nopea)")
    args = ap.parse_args()

    items = json.loads(TESTSET.read_text(encoding="utf-8"))["questions"]
    if args.only:
        items = [i for i in items if i["id"] in args.only]
    internal = load_internal_sources()

    import src.main as m

    m.vector_store.load()
    m.source_registry.load()
    store = m.vector_store

    results = []
    async with httpx.AsyncClient() as client:
        for item in items:
            r = await run_one(store, client, item, internal, args.retrieval_only)
            results.append(r)
            src = ",".join(
                ("SISÄINEN" if x["internal"] else (f"{x['chapter'][:14]} {x['section']}" if x["section"] else x["source_file"][:22]))
                for x in r["retrieved"]
            )
            print(
                f"{r['id']} haku={'✓' if r['retrieval_hit'] else ('–' if r['retrieval_hit'] is None else '✗')} "
                f"vastaus={'–' if r['answer_ok'] is None else ('✓' if r['answer_ok'] else '✗')} score={r['best_score']} "
                f"{'UNKNOWN ' if r['unknown'] else ''}{r['total_s']}s | {src}",
                flush=True,
            )
            if args.show_answers and not r["context_has_internal"]:
                print("   →", r["answer"].replace("\n", " ")[:400], flush=True)

    scored_ret = [r for r in results if r["retrieval_hit"] is not None]
    summary = {
        "label": args.label,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": settings.ollama_model,
        "embedding_model": settings.embedding_model,
        "similarity_threshold": settings.similarity_threshold,
        "top_k": settings.context_chunks,
        "query_expansion": settings.query_expansion,
        "n": len(results),
        "retrieval_hit_rate": round(sum(r["retrieval_hit"] for r in scored_ret) / max(len(scored_ret), 1), 3),
        "answer_ok_rate": None if args.retrieval_only else round(sum(r["answer_ok"] for r in results) / max(len(results), 1), 3),
        "refusal_ok": sum(1 for r, it in zip(results, items) if it.get("expect_refusal") and r["below_threshold"]) if args.retrieval_only else None,
        "unknown_count": sum(r["unknown"] for r in results),
        "context_internal_count": sum(r["context_has_internal"] for r in results),
        "avg_total_s": round(sum(r["total_s"] for r in results) / max(len(results), 1), 1),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"eval_{args.label}_{datetime.now().strftime('%Y%m%dT%H%M')}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    out.chmod(0o600)
    print("\nYHTEENVETO:", json.dumps(summary, ensure_ascii=False))
    print("Tallennettu:", out)


if __name__ == "__main__":
    asyncio.run(main())
