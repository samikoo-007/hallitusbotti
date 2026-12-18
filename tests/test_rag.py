"""Tests for RAG context building."""

from __future__ import annotations

import unittest

from src.rag import RetrievedChunk, build_context


class RagContextTests(unittest.TestCase):
    def test_build_context_separates_law_and_guide(self) -> None:
        chunks = [
            RetrievedChunk(
                chunk_id="g1",
                source_file="guide.pdf",
                chapter="Opas",
                page_number=1,
                text_content="Suositus teksti",
                score=0.8,
                source_type="guide",
            ),
            RetrievedChunk(
                chunk_id="l1",
                source_file="finlex_aoyl_ajantasa",
                chapter="Laki",
                page_number=0,
                text_content="Laki teksti",
                score=0.9,
                source_type="law",
                section="1 §",
            ),
        ]
        context = build_context(chunks)
        self.assertIn("LAKI (Finlex):", context)
        self.assertIn("SUOSITUS (opas):", context)
        self.assertIn("Laki teksti", context)
        self.assertIn("Suositus teksti", context)


if __name__ == "__main__":
    unittest.main()
