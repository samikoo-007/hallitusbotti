"""Tests for FastAPI chat endpoint."""

from __future__ import annotations

import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import dataclasses

import src.telemetry as telemetry
from src.main import app, source_registry, vector_store
from src.rag import RetrievedChunk
from testidata import lataa_vektorivarasto


class ChatEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        lataa_vektorivarasto(vector_store)

    def setUp(self) -> None:
        self.client = TestClient(app)
        # Testiajot eivät saa kirjoittaa oikeisiin käyttömittareihin.
        self._metrics_off = patch.object(
            telemetry, "settings", dataclasses.replace(telemetry.settings, metrics_enabled=False)
        )
        self._metrics_off.start()
        self.addCleanup(self._metrics_off.stop)

    def test_health(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_robots_txt(self) -> None:
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Disallow: /", response.text)

    def test_chat_rejects_empty_message(self) -> None:
        response = self.client.post("/chat", json={"message": "   "})
        self.assertEqual(response.status_code, 422)

    def test_chat_unknown_when_no_results(self) -> None:
        with patch("src.main.vector_store.embed_query", new=AsyncMock(return_value=[0.0] * 768)):
            with patch("src.main.vector_store.search", return_value=[]):
                response = self.client.post("/chat", json={"message": "Tämä liittyykö mihinkään?"})
                self.assertEqual(response.status_code, 200)
                events = [
                    json.loads(line.removeprefix("data: "))
                    for line in response.text.split("\n\n")
                    if line.startswith("data: ")
                ]
                self.assertTrue(any(event.get("type") == "unknown" for event in events))

    def test_chat_unknown_when_similarity_low(self) -> None:
        low_score_chunk = RetrievedChunk(
            chunk_id="test_0001",
            source_file="test.pdf",
            chapter="Test",
            page_number=1,
            text_content="Irrelevantti teksti.",
            score=0.1,
        )
        with patch("src.main.vector_store.embed_query", new=AsyncMock(return_value=[0.0] * 768)):
            with patch("src.main.vector_store.search", return_value=[low_score_chunk]):
                response = self.client.post("/chat", json={"message": "Kerro yhdenvertaisuudesta"})
                self.assertEqual(response.status_code, 200)
                events = [
                    json.loads(line.removeprefix("data: "))
                    for line in response.text.split("\n\n")
                    if line.startswith("data: ")
                ]
                self.assertTrue(any(event.get("type") == "unknown" for event in events))

    def test_chat_passes_when_similarity_near_threshold(self) -> None:
        borderline_chunk = RetrievedChunk(
            chunk_id="test_0003",
            source_file="taloyhtionhyvahallintotapa-suositus2021.pdf",
            chapter="Valtakirja",
            page_number=43,
            text_content="Yhtiökokouskutsun mukana toimitetaan valtakirjalomake.",
            score=0.5239,
        )

        async def mock_stream_llm(*_args, **_kwargs):
            yield 'data: {"type": "token", "content": "Vastaus."}\n\n'
            yield 'data: {"type": "done"}\n\n'

        with patch("src.main.vector_store.embed_query", new=AsyncMock(return_value=[0.0] * 768)):
            with patch("src.main.vector_store.search", return_value=[borderline_chunk]):
                with patch("src.main.stream_llm_response", new=mock_stream_llm):
                    response = self.client.post(
                        "/chat",
                        json={"message": "Haluan lähettää serkkuni äänestämään yhtiökokoukseen, kuinka toimin?"},
                    )
                    events = [
                        json.loads(line.removeprefix("data: "))
                        for line in response.text.split("\n\n")
                        if line.startswith("data: ")
                    ]
                    self.assertFalse(any(event.get("type") == "unknown" for event in events))
                    self.assertTrue(any(event.get("type") == "token" for event in events))

    def test_chat_emits_sources_after_tokens(self) -> None:
        chunk = RetrievedChunk(
            chunk_id="test_0002",
            source_file="taloyhtionhyvahallintotapa-suositus2021.pdf",
            chapter="Hallitus",
            page_number=60,
            text_content="Hallituksen jäsenet valitaan.",
            score=0.9,
        )

        async def mock_stream_llm(*_args, **_kwargs):
            yield 'data: {"type": "status", "content": "Muodostetaan vastausta…"}\n\n'
            yield 'data: {"type": "token", "content": "Vastaus."}\n\n'

        # Testi ei saa riippua palvelimen lähdeluettelosta (data/sources_registry.json ei ole repossa).
        registry_entry = {chunk.source_file: {"title": "Testiopas", "url": "https://esimerkki.fi/opas.pdf"}}
        with patch.dict(source_registry._guide_entries, registry_entry), \
                patch("src.main.vector_store.embed_query", new=AsyncMock(return_value=[0.0] * 768)):
            with patch("src.main.vector_store.search", return_value=[chunk]):
                with patch("src.main.stream_llm_response", new=mock_stream_llm):
                    response = self.client.post("/chat", json={"message": "Kuka voi olla hallituksessa?"})
                    self.assertEqual(response.status_code, 200)
                    events = [
                        json.loads(line.removeprefix("data: "))
                        for line in response.text.split("\n\n")
                        if line.startswith("data: ")
                    ]
                    source_events = [event for event in events if event.get("type") == "sources"]
                    self.assertEqual(len(source_events), 1)
                    items = source_events[0]["items"]
                    self.assertTrue(items)
                    self.assertNotIn("#page=", items[0]["url"])
                    self.assertEqual(items[0]["source_type"], "guide")
                    source_index = events.index(source_events[0])
                    token_index = next(i for i, event in enumerate(events) if event.get("type") == "token")
                    done_index = next(i for i, event in enumerate(events) if event.get("type") == "done")
                    self.assertLess(token_index, source_index)
                    self.assertLess(source_index, done_index)


if __name__ == "__main__":
    unittest.main()
