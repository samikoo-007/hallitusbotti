"""Cloudflare Workers AI -kielimalli (ilmaistaso) ja päiväkiintiö.

Tietosuoja: pilveen lähetetään vain kysymys ja julkisten lähteiden palat. Jos kontekstissa on
sisäinen lähde (linkable: false), käytetään paikallista Ollamaa. Kysymyksiä ei tallenneta.
Kiintiö: oma päivälaskuri (UTC) muistissa; Cloudflaren Free-tasolla ylitys ei laskuta vaan
palauttaa virheen, jolloin kutsuja siirtyy Ollamaan.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timezone

import httpx

from src.config import settings

logger = logging.getLogger(__name__)

_day = ""
_count = 0


class CloudUnavailable(Exception):
    """Pilvimalli ei vastannut ennen ensimmäistä sanaa: käytä Ollamaa."""


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def enabled() -> bool:
    return settings.llm_provider == "workers_ai" and bool(settings.cf_account_id and settings.cf_ai_token)


def quota_left() -> bool:
    global _day, _count
    if _day != _today():
        _day, _count = _today(), 0
    return _count < settings.workers_ai_daily_limit


def _use_quota() -> None:
    global _count
    quota_left()
    _count += 1


async def stream_tokens(client: httpx.AsyncClient, messages: list[dict]) -> AsyncIterator[str]:
    """Palauttaa sanapalat. Nostaa CloudUnavailable, jos mitään ei ehditty saada."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{settings.cf_account_id}/ai/v1/chat/completions"
    got_any = False
    _use_quota()
    try:
        async with client.stream(
            "POST",
            url,
            headers={"Authorization": f"Bearer {settings.cf_ai_token}"},
            json={
                "model": settings.workers_ai_model,
                "messages": messages,
                "stream": True,
                "max_tokens": settings.answer_max_tokens,
                # Gemma 4 ajattelee oletuksena ensin; ajattelu söisi vastauksen pituusrajan.
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=settings.workers_ai_timeout_seconds,
        ) as response:
            if response.status_code != 200:
                await response.aread()
                logger.warning("Workers AI error body: %s", response.text[:300])
                logger.warning("Workers AI status %s", response.status_code)
                raise CloudUnavailable()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    payload = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = payload.get("choices") or []
                if not choices:
                    continue
                token = (choices[0].get("delta") or {}).get("content") or ""
                if token:
                    got_any = True
                    yield token
    except httpx.HTTPError as exc:
        logger.warning("Workers AI request failed: %s", type(exc).__name__)
        if not got_any:
            raise CloudUnavailable() from exc
        raise
    if not got_any:
        logger.warning("Workers AI returned no answer text")
        raise CloudUnavailable()
