"""Tests for PDF chunk extraction and schema validation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from ingest_common import validate_chunks  # noqa: E402
from ingest_data import extract_chunks_from_pdf  # noqa: E402
from testidata import luo_testi_pdf  # noqa: E402


class IngestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((PROJECT_ROOT / "data" / "schema.json").read_text(encoding="utf-8"))
        cls.pdf_dir = PROJECT_ROOT / "data" / "sources"
        cls.pdf_files = sorted(cls.pdf_dir.glob("*.pdf"))

    @unittest.skipUnless(
        sorted((PROJECT_ROOT / "data" / "sources").glob("*.pdf")),
        "data/sources/ on tyhjä (lähdeaineisto ei kuulu repoon)",
    )
    def test_pdf_sources_exist(self) -> None:
        self.assertTrue(self.pdf_files, "Expected at least one PDF in data/sources/")

    def test_extract_and_validate_chunks(self) -> None:
        if self.pdf_files:
            pdf_path = self.pdf_files[0]
        else:
            pdf_path = luo_testi_pdf(Path(tempfile.mkdtemp(prefix="hallitusbotti-testi-")))
        chunks = extract_chunks_from_pdf(pdf_path, chunk_max_chars=1500, chunk_min_chars=80)
        self.assertGreater(len(chunks), 10, "Expected multiple chunks from source PDF")
        validate_chunks(chunks, self.schema)

        first = chunks[0]
        self.assertEqual(first["source_file"], pdf_path.name)
        self.assertIn("text_content", first)
        self.assertGreaterEqual(first["page_number"], 1)


if __name__ == "__main__":
    unittest.main()
