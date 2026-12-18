"""Anonyymit käyttömittarit (taso 1) ja käyttäjän itse lähettämä palaute (taso 2).

Periaate: botti on muistiton. Kysymysten tekstiä EI tallenneta mittareihin.
Ainoa poikkeus on palaute, jonka käyttäjä itse päättää lähettää; se säilytetään
ilman tunnistetietoja (ei IP:tä, sähköpostia eikä otsakkeita) ja poistetaan
automaattisesti `feedback_retention_days` päivän jälkeen.
"""

from __future__ import annotations

import fcntl
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.config import settings

logger = logging.getLogger(__name__)

_FEEDBACK_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl$")
_METRICS_FILE_RE = re.compile(r"^(\d{4}-\d{2})\.jsonl$")
METRICS_RETENTION_MONTHS = 12


class FeedbackLimitReached(Exception):
    """Päivän palautekatto täynnä."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            fh.write(line)
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
    try:
        path.chmod(0o640)
    except OSError:
        pass


# --- Taso 1: mittarit -------------------------------------------------------


def source_id(source_file: str, chapter: str, section: str, source_type: str) -> str:
    """Lähteen tunniste mittareihin (ei tekstiä)."""
    if source_type == "law" and section:
        return f"{source_file}|{chapter[:60]}|{section}"
    return source_file


def record_metrics(
    *,
    outcome: str,
    best_score: float | None,
    sources: list[str],
    first_token_s: float | None,
    total_s: float,
    now: datetime | None = None,
) -> None:
    """Tallentaa yhden kysymyksen anonyymit mittarit. Ei koskaan kysymyksen tekstiä."""
    if not settings.metrics_enabled:
        return
    now = now or _now()
    record = {
        "hour": now.strftime("%Y-%m-%dT%H"),
        "outcome": outcome,  # answer | unknown | error
        "best_score": round(best_score, 4) if best_score is not None else None,
        "threshold": settings.similarity_threshold,
        "sources": sources[: settings.context_chunks],
        "first_token_s": round(first_token_s, 2) if first_token_s is not None else None,
        "total_s": round(total_s, 2),
        "model": settings.ollama_model,
    }
    try:
        _append_jsonl(settings.metrics_dir / f"{now.strftime('%Y-%m')}.jsonl", record)
    except OSError as exc:
        logger.error("Metrics write failed: %s", type(exc).__name__)


def purge_old_metrics(now: datetime | None = None) -> int:
    now = now or _now()
    cutoff = (now.year * 12 + now.month - 1) - METRICS_RETENTION_MONTHS
    removed = 0
    if not settings.metrics_dir.is_dir():
        return 0
    for f in settings.metrics_dir.iterdir():
        m = _METRICS_FILE_RE.match(f.name)
        if not m:
            continue
        y, mo = map(int, m.group(1).split("-"))
        if y * 12 + mo - 1 < cutoff:
            f.unlink(missing_ok=True)
            removed += 1
    return removed


# --- Taso 2: käyttäjän lähettämä palaute -------------------------------------


def purge_old_feedback(now: datetime | None = None) -> int:
    """Poistaa yli säilytysajan vanhat palautetiedostot. Palauttaa poistettujen määrän."""
    now = now or _now()
    cutoff = (now - timedelta(days=settings.feedback_retention_days)).date()
    removed = 0
    if not settings.feedback_dir.is_dir():
        return 0
    for f in settings.feedback_dir.iterdir():
        m = _FEEDBACK_FILE_RE.match(f.name)
        if not m:
            continue
        if datetime.strptime(m.group(1), "%Y-%m-%d").date() < cutoff:
            f.unlink(missing_ok=True)
            removed += 1
    return removed


def store_feedback(
    *,
    rating: str,
    question: str,
    answer: str,
    sources: list[str],
    comment: str,
    now: datetime | None = None,
) -> None:
    """Tallentaa käyttäjän itse lähettämän palautteen ilman tunnistetietoja."""
    now = now or _now()
    purge_old_feedback(now)
    path = settings.feedback_dir / f"{now.strftime('%Y-%m-%d')}.jsonl"
    if path.is_file():
        with path.open(encoding="utf-8") as fh:
            if sum(1 for _ in fh) >= settings.feedback_daily_cap:
                raise FeedbackLimitReached
    _append_jsonl(
        path,
        {
            "hour": now.strftime("%Y-%m-%dT%H"),
            "rating": rating,
            "question": question,
            "answer": answer,
            "sources": sources,
            "comment": comment,
            "model": settings.ollama_model,
        },
    )
