"""Ollama-kutsu: päättely pois oletuksena ja tyhjästä vastauksesta virheilmoitus."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import unittest
from unittest.mock import patch

import httpx

import src.main as main_mod


def _ndjson(*rows: dict) -> bytes:
    return "".join(json.dumps(r) + "\n" for r in rows).encode()


class OllamaResponseTests(unittest.TestCase):
    def _run(self, rows: list[dict], *, think: bool | None = False) -> tuple[list[dict], dict]:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, content=_ndjson(*rows))

        async def collect() -> list[dict]:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return [
                    json.loads(e.removeprefix("data: "))
                    async for e in main_mod.stream_llm_response(client, "Kysymys?", "Konteksti", False)
                ]

        settings = dataclasses.replace(main_mod.settings, ollama_think=think)
        with patch.object(main_mod, "settings", settings):
            events = asyncio.run(collect())
        return events, seen["body"]

    def test_think_false_is_sent_by_default(self) -> None:
        _, body = self._run([{"message": {"content": "Vastaus."}, "done": True}])
        self.assertIs(body["think"], False)

    def test_think_auto_omits_field(self) -> None:
        _, body = self._run([{"message": {"content": "Vastaus."}, "done": True}], think=None)
        self.assertNotIn("think", body)

    def test_answer_tokens_are_streamed(self) -> None:
        events, _ = self._run([{"message": {"content": "Hei"}}, {"message": {"content": "!"}, "done": True}])
        self.assertEqual("".join(e["content"] for e in events if e["type"] == "token"), "Hei!")
        self.assertFalse(any(e["type"] == "error" for e in events))

    def test_only_thinking_gives_error_instead_of_silence(self) -> None:
        rows = [{"message": {"content": "", "thinking": "Pohdin..."}}, {"message": {"content": ""}, "done": True, "done_reason": "length"}]
        events, _ = self._run(rows)
        self.assertFalse(any(e["type"] == "token" for e in events))
        self.assertTrue(any(e["type"] == "error" for e in events))


if __name__ == "__main__":
    unittest.main()
