"""Etusivun aineistoruutu (/aineisto): julkiset oppaat nimellä, sisäisistä vain lukumäärä."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.main import app, source_registry, vector_store


def _chunk(source_file: str, source_type: str = "guide") -> dict:
    return {"chunk_id": source_file, "source_file": source_file, "source_type": source_type,
            "chapter": "", "page_number": 1, "text_content": "teksti"}


class AineistoTests(unittest.TestCase):
    def _get(self, chunks: list[dict], guides: dict) -> dict:
        with patch.object(vector_store, "_chunks", chunks), patch.object(source_registry, "_guide_entries", guides):
            response = TestClient(app).get("/aineisto")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_public_titles_and_internal_count_without_names(self) -> None:
        chunks = [_chunk("julkinen.pdf"), _chunk("julkinen.pdf"), _chunk("salainen_muistio.pdf"),
                  _chunk("finlex_aoyl_ajantasa", "law")]
        data = self._get(chunks, {"julkinen.pdf": {"title": "Julkinen opas", "url": "https://example.org/a.pdf"}})
        self.assertEqual(data, {"oppaat": ["Julkinen opas"], "sisaisia": 1})
        self.assertNotIn("salainen", str(data))

    def test_law_only(self) -> None:
        self.assertEqual(self._get([_chunk("finlex_aoyl_ajantasa", "law")], {}), {"oppaat": [], "sisaisia": 0})

    def test_front_page_has_placeholder(self) -> None:
        html = TestClient(app).get("/").text
        self.assertIn('id="aineisto-oppaat"', html)
        self.assertNotIn("hyvä hallintotapa", html.lower())


if __name__ == "__main__":
    unittest.main()
