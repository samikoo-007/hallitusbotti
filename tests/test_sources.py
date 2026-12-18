"""Tests for external source registry and links."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.rag import RetrievedChunk
from src.sources import SourceRegistry


class SourceRegistryTests(unittest.TestCase):
    def test_build_pdf_dedup_by_source_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            registry_path = Path(tmp) / "sources_registry.json"
            registry_path.write_text(
                json.dumps(
                    {
                        "test.pdf": {
                            "title": "Testiopas",
                            "url": "https://example.org/test.pdf",
                        }
                    }
                ),
                encoding="utf-8",
            )
            registry = SourceRegistry(guide_path=registry_path, law_path=Path(tmp) / "law.json")
            chunks = [
                RetrievedChunk(
                    chunk_id="a",
                    source_file="test.pdf",
                    chapter="Luku 1",
                    page_number=12,
                    text_content="Teksti",
                    score=0.8,
                    source_type="guide",
                ),
                RetrievedChunk(
                    chunk_id="b",
                    source_file="test.pdf",
                    chapter="Luku 1",
                    page_number=5,
                    text_content="Toinen",
                    score=0.7,
                    source_type="guide",
                ),
            ]
            items = registry.to_event_items(chunks)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["url"], "https://example.org/test.pdf")
            self.assertEqual(items[0]["label"], "Testiopas")
            self.assertNotIn("s.", items[0]["label"])

    def test_law_link_uses_section_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            law_path = Path(tmp) / "law_registry.json"
            law_path.write_text(
                json.dumps(
                    {
                        "finlex_aoyl_ajantasa": {
                            "title": "Asunto-osakeyhtiölaki (1599/2009)",
                            "url": "https://www.finlex.fi/fi/lainsaadanto/2009/1599",
                            "source_type": "law",
                            "linkable": True,
                        }
                    }
                ),
                encoding="utf-8",
            )
            registry = SourceRegistry(guide_path=Path(tmp) / "guide.json", law_path=law_path)
            chunks = [
                RetrievedChunk(
                    chunk_id="a",
                    source_file="finlex_aoyl_ajantasa",
                    chapter="Luku 6",
                    page_number=0,
                    text_content="Laki",
                    score=0.9,
                    source_type="law",
                    section="6 §",
                    finlex_section_url="https://www.finlex.fi/fi/lainsaadanto/2009/1599#P6",
                ),
                RetrievedChunk(
                    chunk_id="b",
                    source_file="finlex_aoyl_ajantasa",
                    chapter="Luku 7",
                    page_number=0,
                    text_content="Laki2",
                    score=0.7,
                    source_type="law",
                    section="7 §",
                    finlex_section_url="https://www.finlex.fi/fi/lainsaadanto/2009/1599#P7",
                ),
            ]
            items = registry.to_event_items(chunks)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["label"], "Asunto-osakeyhtiölaki (1599/2009), 6 §")
            self.assertEqual(items[0]["url"], "https://www.finlex.fi/fi/lainsaadanto/2009/1599#P6")
            self.assertEqual(items[0]["source_type"], "law")

    def test_linkable_false_skips_link_even_with_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            registry_path = Path(tmp) / "sources_registry.json"
            registry_path.write_text(
                json.dumps(
                    {
                        "internal.pdf": {
                            "title": "Sisäinen ohje",
                            "url": "https://example.org/internal.pdf",
                            "linkable": False,
                        }
                    }
                ),
                encoding="utf-8",
            )
            registry = SourceRegistry(guide_path=registry_path, law_path=Path(tmp) / "law.json")
            chunks = [
                RetrievedChunk(
                    chunk_id="a",
                    source_file="internal.pdf",
                    chapter="Ohje",
                    page_number=3,
                    text_content="Sisäinen teksti",
                    score=0.9,
                    source_type="guide",
                ),
            ]
            self.assertEqual(registry.to_event_items(chunks), [])

    def test_unregistered_pdf_is_internal_and_registered_public_is_not(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            registry_path = Path(tmp) / "sources_registry.json"
            registry_path.write_text(
                json.dumps(
                    {
                        "julkinen.pdf": {"title": "Julkinen opas", "url": "https://example.org/julkinen.pdf"},
                        "sisainen.pdf": {"title": "Sisäinen", "linkable": False},
                    }
                ),
                encoding="utf-8",
            )
            law_path = Path(tmp) / "law.json"
            law_path.write_text(json.dumps({"finlex_aoyl_ajantasa": {"title": "Laki"}}), encoding="utf-8")
            registry = SourceRegistry(guide_path=registry_path, law_path=law_path)
            self.assertTrue(registry.is_internal("oma_muistio.pdf"))
            self.assertTrue(registry.is_internal("sisainen.pdf"))
            self.assertFalse(registry.is_internal("julkinen.pdf"))
            self.assertFalse(registry.is_internal("finlex_aoyl_ajantasa"))


if __name__ == "__main__":
    unittest.main()
