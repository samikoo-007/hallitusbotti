#!/usr/bin/env python3
"""Benchmark Hallitusbotti RAG + Ollama latency (cold vs warm)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import settings  # noqa: E402
from src.prompts import SYSTEM_PROMPT  # noqa: E402
from src.rag import VectorStore, build_context  # noqa: E402

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

DEFAULT_QUERY = "Voiko serkkuni edustaa minua yhtiökokouksessa?"
BENCHMARK_DIR = PROJECT_ROOT / "data" / "benchmarks"


@dataclass
class RunMetrics:
    label: str
    phase: str
    query: str
    embed_ms: float
    search_ms: float
    rag_gate_ms: float
    first_event_ms: float
    first_token_ms: float | None
    total_ms: float
    best_score: float | None
    chunk_count: int
    context_chars: int
    outcome: str
    top_k: int
    similarity_threshold: float
    ollama_model: str
    embedding_model: str
    keep_alive: str | None


@dataclass
class BenchmarkReport:
    label: str
    created_at: str
    config: dict[str, Any]
    cold: RunMetrics
    warm: RunMetrics


async def unload_models(client: httpx.AsyncClient, models: list[str]) -> None:
    for model in models:
        try:
            await client.post(
                f"{settings.ollama_base_url}/api/generate",
                json={"model": model, "prompt": "", "keep_alive": 0},
                timeout=30.0,
            )
        except httpx.HTTPError as exc:
            logger.warning("Unload failed for %s: %s", model, exc)


async def measure_rag_llm(
    *,
    label: str,
    phase: str,
    query: str,
    vector_store: VectorStore,
    keep_alive: str | None,
) -> RunMetrics:
    embed_ms = 0.0
    search_ms = 0.0
    rag_gate_ms = 0.0
    first_event_ms = 0.0
    first_token_ms: float | None = None
    best_score: float | None = None
    chunk_count = 0
    context_chars = 0
    outcome = "unknown"
    started = time.perf_counter()

    async with httpx.AsyncClient() as client:
        embed_start = time.perf_counter()
        query_vector = await vector_store.embed_query(client, query)
        embed_ms = (time.perf_counter() - embed_start) * 1000

        search_start = time.perf_counter()
        retrieved = vector_store.search(query_vector, settings.top_k_chunks)
        search_ms = (time.perf_counter() - search_start) * 1000
        chunk_count = len(retrieved)
        if retrieved:
            best_score = max(chunk.score for chunk in retrieved)

        if not retrieved or (best_score is not None and best_score < settings.similarity_threshold):
            outcome = "unknown"
            total_ms = (time.perf_counter() - started) * 1000
            return RunMetrics(
                label=label,
                phase=phase,
                query=query,
                embed_ms=round(embed_ms, 1),
                search_ms=round(search_ms, 1),
                rag_gate_ms=round(rag_gate_ms, 1),
                first_event_ms=round((time.perf_counter() - started) * 1000, 1),
                first_token_ms=None,
                total_ms=round(total_ms, 1),
                best_score=round(best_score, 4) if best_score is not None else None,
                chunk_count=chunk_count,
                context_chars=0,
                outcome=outcome,
                top_k=settings.top_k_chunks,
                similarity_threshold=settings.similarity_threshold,
                ollama_model=settings.ollama_model,
                embedding_model=settings.embedding_model,
                keep_alive=keep_alive,
            )

        context = build_context(retrieved)
        context_chars = len(context)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Konteksti oppaasta:\n{context}\n\nKysymys:\n{query}",
            },
        ]
        payload: dict[str, Any] = {
            "model": settings.ollama_model,
            "messages": messages,
            "stream": True,
        }
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive

        outcome = "answer"
        async with client.stream(
            "POST",
            f"{settings.ollama_base_url}/api/chat",
            json=payload,
            timeout=settings.ollama_timeout_seconds,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                now_ms = (time.perf_counter() - started) * 1000
                if first_event_ms == 0.0:
                    first_event_ms = now_ms
                token = event.get("message", {}).get("content", "")
                if token and first_token_ms is None:
                    first_token_ms = now_ms
                if event.get("done"):
                    break

    total_ms = (time.perf_counter() - started) * 1000
    return RunMetrics(
        label=label,
        phase=phase,
        query=query,
        embed_ms=round(embed_ms, 1),
        search_ms=round(search_ms, 1),
        rag_gate_ms=0.0,
        first_event_ms=round(first_event_ms, 1),
        first_token_ms=round(first_token_ms, 1) if first_token_ms is not None else None,
        total_ms=round(total_ms, 1),
        best_score=round(best_score, 4) if best_score is not None else None,
        chunk_count=chunk_count,
        context_chars=context_chars,
        outcome=outcome,
        top_k=settings.top_k_chunks,
        similarity_threshold=settings.similarity_threshold,
        ollama_model=settings.ollama_model,
        embedding_model=settings.embedding_model,
        keep_alive=keep_alive,
    )


async def measure_e2e_sse(label: str, phase: str, query: str, base_url: str) -> dict[str, Any]:
    started = time.perf_counter()
    first_event_ms = 0.0
    first_token_ms: float | None = None
    outcome = "error"
    async with httpx.AsyncClient() as client:
        async with client.stream(
            "POST",
            f"{base_url.rstrip('/')}/chat",
            json={"message": query},
            timeout=settings.ollama_timeout_seconds,
        ) as response:
            response.raise_for_status()
            buffer = ""
            async for chunk in response.aiter_text():
                buffer += chunk
                while "\n\n" in buffer:
                    part, buffer = buffer.split("\n\n", 1)
                    line = part.strip()
                    if not line.startswith("data: "):
                        continue
                    now_ms = (time.perf_counter() - started) * 1000
                    if first_event_ms == 0.0:
                        first_event_ms = now_ms
                    event = json.loads(line[6:])
                    event_type = event.get("type")
                    if event_type == "token" and first_token_ms is None:
                        first_token_ms = now_ms
                    if event_type in {"unknown", "error", "done"}:
                        outcome = event_type
    total_ms = (time.perf_counter() - started) * 1000
    return {
        "label": label,
        "phase": phase,
        "first_event_ms": round(first_event_ms, 1),
        "first_token_ms": round(first_token_ms, 1) if first_token_ms is not None else None,
        "total_ms": round(total_ms, 1),
        "outcome": outcome,
    }


async def run_benchmark(
    *,
    label: str,
    query: str,
    keep_alive: str | None,
    include_e2e: bool,
    e2e_base_url: str,
) -> BenchmarkReport:
    if keep_alive is None:
        keep_alive = settings.ollama_keep_alive
    vector_store = VectorStore(settings)
    vector_store.load()

    async with httpx.AsyncClient() as client:
        await unload_models(
            client,
            [settings.ollama_model, settings.embedding_model],
        )
        await asyncio.sleep(1.0)

    cold = await measure_rag_llm(
        label=label,
        phase="cold",
        query=query,
        vector_store=vector_store,
        keep_alive=keep_alive,
    )
    warm = await measure_rag_llm(
        label=label,
        phase="warm",
        query=query,
        vector_store=vector_store,
        keep_alive=keep_alive,
    )

    report = BenchmarkReport(
        label=label,
        created_at=datetime.now(UTC).isoformat(),
        config={
            "top_k_chunks": settings.top_k_chunks,
            "similarity_threshold": settings.similarity_threshold,
            "ollama_model": settings.ollama_model,
            "embedding_model": settings.embedding_model,
            "keep_alive": keep_alive,
            "ollama_base_url": settings.ollama_base_url,
        },
        cold=cold,
        warm=warm,
    )

    if include_e2e:
        async with httpx.AsyncClient() as client:
            await unload_models(
                client,
                [settings.ollama_model, settings.embedding_model],
            )
            await asyncio.sleep(1.0)
        e2e_cold = await measure_e2e_sse(label, "cold", query, e2e_base_url)
        e2e_warm = await measure_e2e_sse(label, "warm", query, e2e_base_url)
        payload = asdict(report)
        payload["e2e"] = {"cold": e2e_cold, "warm": e2e_warm}
        return report, payload

    return report, asdict(report)


def save_report(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def print_run(metrics: RunMetrics) -> None:
    print(
        f"  [{metrics.phase}] embed={metrics.embed_ms}ms search={metrics.search_ms}ms "
        f"1st_token={metrics.first_token_ms}ms total={metrics.total_ms}ms "
        f"score={metrics.best_score} chunks={metrics.chunk_count} ctx={metrics.context_chars}ch "
        f"-> {metrics.outcome}"
    )


def print_report(payload: dict[str, Any]) -> None:
    print(f"\n=== Benchmark: {payload['label']} ({payload['created_at']}) ===")
    print(f"Config: TOP_K={payload['config']['top_k_chunks']} keep_alive={payload['config']['keep_alive']}")
    print_run(RunMetrics(**payload["cold"]))
    print_run(RunMetrics(**payload["warm"]))
    if "e2e" in payload:
        for phase in ("cold", "warm"):
            e = payload["e2e"][phase]
            print(
                f"  [e2e {phase}] 1st_event={e['first_event_ms']}ms "
                f"1st_token={e['first_token_ms']}ms total={e['total_ms']}ms -> {e['outcome']}"
            )


def compare_reports(before_path: Path, after_path: Path) -> None:
    before = json.loads(before_path.read_text(encoding="utf-8"))
    after = json.loads(after_path.read_text(encoding="utf-8"))
    print(f"\n=== Vertailu: {before['label']} -> {after['label']} ===")
    for phase in ("cold", "warm"):
        b = before[phase]
        a = after[phase]
        if b.get("first_token_ms") and a.get("first_token_ms"):
            delta = a["first_token_ms"] - b["first_token_ms"]
            pct = (delta / b["first_token_ms"]) * 100
            sign = "+" if delta > 0 else ""
            print(
                f"  {phase} first_token: {b['first_token_ms']}ms -> {a['first_token_ms']}ms "
                f"({sign}{delta:.0f}ms, {sign}{pct:.1f}%)"
            )
        print(
            f"  {phase} embed: {b['embed_ms']}ms -> {a['embed_ms']}ms | "
            f"ctx: {b['context_chars']} -> {a['context_chars']} chars"
        )


async def main_async(args: argparse.Namespace) -> int:
    if args.compare:
        before_path, after_path = (Path(p) for p in args.compare)
        compare_reports(before_path, after_path)
        return 0

    _report, payload = await run_benchmark(
        label=args.label,
        query=args.query,
        keep_alive=args.keep_alive,
        include_e2e=args.e2e,
        e2e_base_url=args.e2e_url,
    )
    print_report(payload)
    if args.output:
        save_report(Path(args.output), payload)
        print(f"\nTallennettu: {args.output}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Hallitusbotti cold/warm latency")
    parser.add_argument("--label", default="run", help="Run label (e.g. before, after)")
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Test query")
    parser.add_argument("--keep-alive", default=None, help="Ollama keep_alive for chat (e.g. 24h)")
    parser.add_argument("--output", help="JSON output path")
    parser.add_argument("--e2e", action="store_true", help="Also benchmark HTTP /chat SSE")
    parser.add_argument("--e2e-url", default="http://127.0.0.1:8808", help="Base URL for E2E test")
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        help="Compare two saved benchmark JSON files",
    )
    args = parser.parse_args()
    if not args.output and not args.compare:
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        args.output = str(BENCHMARK_DIR / f"benchmark_{args.label}_{ts}.json")
    raise SystemExit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
