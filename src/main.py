"""Hallitusbotti FastAPI backend."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from src.config import settings
from src.prompts import SYSTEM_PROMPT, UNKNOWN_ANSWER
from src.query_expansion import expand_query
from src.rag import RetrievedChunk, VectorStore, build_context, select_context
from src.sources import SourceRegistry
from src import llm_cloud, telemetry

logger = logging.getLogger(__name__)
vector_store = VectorStore(settings)
source_registry = SourceRegistry()


class ChatRequest(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=2000)]

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("message cannot be empty")
        return cleaned


class FeedbackRequest(BaseModel):
    rating: Literal["down", "up"] = "down"
    question: Annotated[str, Field(min_length=1, max_length=2000)]
    answer: Annotated[str, Field(min_length=1, max_length=8000)]
    sources: Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=10)] = []
    comment: Annotated[str, Field(max_length=500)] = ""


def sse_event(event_type: str, **fields: Any) -> str:
    payload = {"type": event_type, **fields}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    vector_store.load()
    source_registry.load()
    telemetry.purge_old_feedback()
    telemetry.purge_old_metrics()
    yield


app = FastAPI(title="Hallitusbotti", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=[],
    allow_headers=[],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self'; style-src 'self'; script-src 'self'"
    )
    return response


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt() -> str:
    return "User-agent: *\nDisallow: /\n"


@app.get("/aineisto")
async def aineisto() -> dict[str, Any]:
    """Etusivun aineistoruutu: julkisten oppaiden nimet ja sisäisten lukumäärä (ei nimiä)."""
    files = vector_store.guide_source_files()
    public = [source_registry.resolve(f)[0] for f in files if not source_registry.is_internal(f)]
    return {"oppaat": public, "sisaisia": len(files) - len(public)}


async def stream_unknown() -> AsyncIterator[str]:
    yield sse_event("status")
    yield sse_event("unknown", content=UNKNOWN_ANSWER)


async def stream_llm_response(
    client: httpx.AsyncClient,
    user_message: str,
    context: str,
    allow_cloud: bool = False,
) -> AsyncIterator[str]:
    yield sse_event("status", content="Luetaan lähteet ja kirjoitetaan vastausta.")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "Konteksti:\n"
                f"{context}\n\n"
                "Kysymys:\n"
                f"{user_message}"
            ),
        },
    ]

    if allow_cloud and llm_cloud.enabled() and llm_cloud.quota_left():
        try:
            async for token in llm_cloud.stream_tokens(client, messages):
                yield sse_event("token", content=token)
            return
        except llm_cloud.CloudUnavailable:
            logger.warning("Workers AI unavailable, falling back to Ollama")
        except httpx.HTTPError:
            yield sse_event("error", content="Vastaus katkesi. Yritä hetken päästä uudelleen.")
            return

    body: dict[str, Any] = {
        "model": settings.ollama_model,
        "messages": messages,
        "stream": True,
        "keep_alive": settings.ollama_keep_alive,
        "options": {"num_predict": settings.answer_max_tokens},
    }
    if settings.ollama_num_gpu is not None:
        body["options"]["num_gpu"] = settings.ollama_num_gpu
    # Päättelevät mallit (esim. gemma4) voivat muuten käyttää koko vastauskiintiön päättelyyn.
    if settings.ollama_think is not None:
        body["think"] = settings.ollama_think
    got_token = False
    done_reason = ""
    try:
        async with client.stream(
            "POST",
            f"{settings.ollama_base_url}/api/chat",
            json=body,
            timeout=settings.ollama_timeout_seconds,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                token = payload.get("message", {}).get("content", "")
                if token:
                    got_token = True
                    yield sse_event("token", content=token)
                if payload.get("done"):
                    done_reason = str(payload.get("done_reason", ""))
                    break
    except httpx.HTTPError as exc:
        logger.error("Ollama chat request failed: %s", type(exc).__name__)
        yield sse_event("error", content="Palvelu ei juuri nyt vastaa. Yritä hetken päästä uudelleen.")
        return
    if not got_token:
        logger.warning("Ollama returned no answer text (done_reason=%s)", done_reason or "?")
        yield sse_event("error", content="Malli ei tuottanut vastausta. Yritä hetken päästä uudelleen.")


async def retrieve(client: httpx.AsyncClient, message: str) -> list[RetrievedChunk]:
    """Haku: (laajennettu) kysymys -> ehdokkaat -> konteksti (lakipykälille etusija)."""
    query = expand_query(message) if settings.query_expansion else message
    query_vector = await vector_store.embed_query(client, query)
    candidates = vector_store.search(query_vector, max(settings.search_candidates, settings.context_chunks))
    return select_context(candidates, settings.context_chunks, settings.law_min_chunks, settings.law_score_margin)


async def chat_event_stream(message: str) -> AsyncIterator[str]:
    """Kysymysvirta. Mittareihin tallennetaan vain anonyymit tiedot (ei kysymyksen tekstiä)."""
    started = time.perf_counter()
    stats: dict[str, Any] = {"outcome": "error", "best_score": None, "sources": [], "first_token_s": None}
    try:
        async for event in _chat_event_stream(message, stats, started):
            yield event
    finally:
        telemetry.record_metrics(
            outcome=stats["outcome"],
            best_score=stats["best_score"],
            sources=stats["sources"],
            first_token_s=stats["first_token_s"],
            total_s=time.perf_counter() - started,
        )


async def _chat_event_stream(message: str, stats: dict[str, Any], started: float) -> AsyncIterator[str]:
    if not vector_store.is_ready:
        yield sse_event("error", content="Hakuindeksi ei ole valmis.")
        return

    try:
        async with httpx.AsyncClient() as client:
            retrieved = await retrieve(client, message)
            stats["sources"] = [
                telemetry.source_id(c.source_file, c.chapter, c.section, c.source_type) for c in retrieved
            ]
            if not retrieved:
                stats["outcome"] = "unknown"
                async for event in stream_unknown():
                    yield event
                return

            best_score = max(chunk.score for chunk in retrieved)
            stats["best_score"] = best_score
            if best_score < settings.similarity_threshold:
                stats["outcome"] = "unknown"
                async for event in stream_unknown():
                    yield event
                return

            source_items = source_registry.to_event_items(retrieved)
            context = build_context(retrieved)
            llm_failed = False
            allow_cloud = not any(source_registry.is_internal(c.source_file) for c in retrieved)
            async for event in stream_llm_response(client, message, context, allow_cloud):
                if stats["first_token_s"] is None and '"type": "token"' in event:
                    stats["first_token_s"] = time.perf_counter() - started
                if '"type": "error"' in event:
                    llm_failed = True
                yield event
            stats["outcome"] = "error" if llm_failed else "answer"
            if source_items:
                yield sse_event("sources", items=source_items)
            yield sse_event("done")
    except httpx.HTTPError as exc:
        logger.error("RAG request failed: %s", type(exc).__name__)
        yield sse_event("error", content="Haku epäonnistui. Yritä hetken päästä uudelleen.")
    except Exception as exc:
        logger.error("Unexpected chat failure: %s", type(exc).__name__)
        yield sse_event("error", content="Odottamaton virhe. Yritä hetken päästä uudelleen.")


@app.post("/chat")
async def chat(request_body: ChatRequest) -> StreamingResponse:
    return StreamingResponse(
        chat_event_stream(request_body.message),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/feedback")
async def feedback(request_body: FeedbackRequest) -> dict[str, str]:
    """Käyttäjän itse lähettämä palaute. Ei tallenna IP:tä, sähköpostia eikä otsakkeita."""
    if not settings.feedback_enabled:
        raise HTTPException(status_code=404)
    try:
        telemetry.store_feedback(
            rating=request_body.rating,
            question=request_body.question.strip(),
            answer=request_body.answer.strip(),
            sources=[s.strip() for s in request_body.sources if s.strip()],
            comment=request_body.comment.strip(),
        )
    except telemetry.FeedbackLimitReached:
        raise HTTPException(status_code=429, detail="Palautteita on tänään vastaanotettu enimmäismäärä.")
    except OSError as exc:
        logger.error("Feedback write failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Palautteen tallennus epäonnistui.")
    return {"status": "ok"}


if settings.static_dir.is_dir() and any(settings.static_dir.iterdir()):
    app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="static")
