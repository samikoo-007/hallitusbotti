#!/usr/bin/env python3
"""Mittaa, mihin vastausaika kuluu: haku, mallin lukuvaihe (prefill) ja kirjoitus.

Käyttää samaa hakua ja samaa järjestelmäohjetta kuin /chat. Ei tallenna mitään.

Käyttö (palvelimella, botin käyttäjänä):
  sudo -u hallitusbotti bash -c 'cd /opt/hallitusbotti && \
    PYTHONPATH=. .venv/bin/python scripts/latency_probe.py --chunks 6 4 3'

Vaihtoehdot:
  --chunks 6 4 3      kontekstipalojen määrät, jotka kokeillaan (oletus 6 4 3)
  --max-chars 0 1400  palan enimmäispituus merkkeinä, 0 = ei rajaa (oletus 0)
  --questions 2       kuinka monta testikysymystä ajetaan (1–4)
  --num-predict 160   kirjoitettavien sanapalojen enimmäismäärä mittauksessa
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import settings  # noqa: E402
from src.prompts import SYSTEM_PROMPT  # noqa: E402
from src.query_expansion import expand_query  # noqa: E402
from src.rag import VectorStore, build_context, select_context  # noqa: E402

QUESTIONS = [
    "Kuka päättää ikkunaremontista, hallitus vai yhtiökokous?",
    "Miten ja milloin yhtiökokous kutsutaan koolle?",
    "Mitä osakkaan pitää tehdä ennen huoneiston muutostyötä?",
    "Mitkä ovat hallituksen jäsenen tärkeimmät tehtävät ja vastuut?",
]


def trim(chunks, max_chars: int):
    if max_chars <= 0:
        return chunks
    return [replace(c, text_content=c.text_content[:max_chars]) for c in chunks]


async def run_one(client, store, question: str, n_chunks: int, max_chars: int, num_predict: int) -> dict:
    t0 = time.perf_counter()
    query = expand_query(question) if settings.query_expansion else question
    vec = await store.embed_query(client, query)
    t_embed = time.perf_counter() - t0
    candidates = store.search(vec, max(settings.search_candidates, n_chunks))
    chosen = trim(select_context(candidates, n_chunks, min(settings.law_min_chunks, n_chunks), settings.law_score_margin), max_chars)
    context = build_context(chosen)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Konteksti:\n{context}\n\nKysymys:\n{question}"},
    ]
    first_token = None
    final: dict = {}
    async with client.stream(
        "POST",
        f"{settings.ollama_base_url}/api/chat",
        json={"model": settings.ollama_model, "messages": messages, "stream": True,
              "keep_alive": settings.ollama_keep_alive, "options": {"num_predict": num_predict}},
        timeout=600,
    ) as resp:
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if not line:
                continue
            ev = json.loads(line)
            if first_token is None and ev.get("message", {}).get("content"):
                first_token = time.perf_counter() - t0
            if ev.get("done"):
                final = ev
                break
    ns = 1e9
    pe_n, pe_d = final.get("prompt_eval_count", 0), final.get("prompt_eval_duration", 0) / ns
    ev_n, ev_d = final.get("eval_count", 0), final.get("eval_duration", 0) / ns
    return {
        "palat": n_chunks, "konteksti_merkit": len(context),
        "haku_s": round(t_embed, 2), "lataus_s": round(final.get("load_duration", 0) / ns, 2),
        "luettu_tokenit": pe_n, "luku_s": round(pe_d, 1), "luku_tok_s": round(pe_n / pe_d, 1) if pe_d else None,
        "kirjoitettu_tokenit": ev_n, "kirjoitus_tok_s": round(ev_n / ev_d, 1) if ev_d else None,
        "eka_sana_s": round(first_token, 1) if first_token else None,
        "yhteensa_s": round(time.perf_counter() - t0, 1),
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", type=int, nargs="+", default=[6, 4, 3])
    ap.add_argument("--max-chars", type=int, nargs="+", default=[0])
    ap.add_argument("--questions", type=int, default=2)
    ap.add_argument("--num-predict", type=int, default=160)
    args = ap.parse_args()

    store = VectorStore(settings)
    store.load()
    print(f"Malli {settings.ollama_model}, järjestelmäohje {len(SYSTEM_PROMPT)} merkkiä")
    async with httpx.AsyncClient() as client:
        # Lämmitys: varmistaa, että malli on muistissa, ennen mittausta
        await run_one(client, store, "Mikä on yhtiökokous?", 1, 300, 5)
        for max_chars in args.max_chars:
            for n in args.chunks:
                for q in QUESTIONS[: args.questions]:
                    r = await run_one(client, store, q, n, max_chars, args.num_predict)
                    r["max_merkit"] = max_chars
                    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
