"""Upotuspyynnöt: uudelleenyritys Ollaman häiriöissä ja OLLAMA_NUM_GPU-asetus."""

from __future__ import annotations

import dataclasses
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import ingest_common  # noqa: E402

OK = {"embeddings": [[0.1, 0.2, 0.3]]}


class EmbedRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sleeps: list[float] = []
        p = patch.object(ingest_common, "_sleep", self.sleeps.append)
        p.start()
        self.addCleanup(p.stop)

    def _client(self, responses: list) -> tuple[httpx.Client, list[dict]]:
        bodies: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return httpx.Response(item[0], json=item[1])

        return httpx.Client(transport=httpx.MockTransport(handler)), bodies

    def test_retries_server_errors_then_succeeds(self) -> None:
        client, _ = self._client([(500, {"error": "ErrorDeviceLost"}), (500, {}), (200, OK)])
        vectors = ingest_common.embed_texts(client, "http://o", "m", ["teksti"])
        self.assertEqual(vectors.shape, (1, 3))
        self.assertEqual(self.sleeps, [5, 15])

    def test_retries_connection_errors(self) -> None:
        client, _ = self._client([httpx.ConnectError("yhteys katkesi"), (200, OK)])
        ingest_common.embed_texts(client, "http://o", "m", ["teksti"])
        self.assertEqual(self.sleeps, [5])

    def test_gives_up_after_all_retries(self) -> None:
        client, bodies = self._client([(500, {})] * 4)
        with self.assertRaises(httpx.HTTPStatusError):
            ingest_common.embed_texts(client, "http://o", "m", ["teksti"])
        self.assertEqual(len(bodies), 4)

    def test_client_error_is_not_retried(self) -> None:
        client, bodies = self._client([(404, {"error": "model not found"})])
        with self.assertRaises(httpx.HTTPStatusError):
            ingest_common.embed_texts(client, "http://o", "m", ["teksti"])
        self.assertEqual((len(bodies), self.sleeps), (1, []))

    def test_num_gpu_sent_only_when_set(self) -> None:
        with patch.dict(os.environ, {"OLLAMA_NUM_GPU": "0"}):
            client, bodies = self._client([(200, OK)])
            ingest_common.embed_texts(client, "http://o", "m", ["teksti"])
        self.assertEqual(bodies[0]["options"], {"num_gpu": 0})
        with patch.dict(os.environ, {"OLLAMA_NUM_GPU": ""}):
            client, bodies = self._client([(200, OK)])
            ingest_common.embed_texts(client, "http://o", "m", ["teksti"])
        self.assertNotIn("options", bodies[0])


class ChatNumGpuTests(unittest.TestCase):
    def test_query_embedding_and_chat_use_num_gpu(self) -> None:
        import asyncio

        import src.main as main_mod
        from src.rag import VectorStore

        seen: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            seen.append(body)
            if request.url.path == "/api/embed":
                return httpx.Response(200, json=OK)
            return httpx.Response(200, content=b'{"message": {"content": "Vastaus."}, "done": true}\n')

        settings = dataclasses.replace(main_mod.settings, ollama_num_gpu=0)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await VectorStore(settings).embed_query(client, "kysymys")
                with patch.object(main_mod, "settings", settings):
                    [e async for e in main_mod.stream_llm_response(client, "k", "konteksti", False)]

        asyncio.run(run())
        self.assertEqual(seen[0]["options"], {"num_gpu": 0})
        self.assertEqual(seen[1]["options"]["num_gpu"], 0)


if __name__ == "__main__":
    unittest.main()
