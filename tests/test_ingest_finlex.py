"""Tests for Finlex section parsing."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from ingest_common import load_schema, validate_chunks  # noqa: E402
from ingest_finlex import extract_main_xml, parse_sections, section_web_url  # noqa: E402


class FinlexIngestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = load_schema()
        xml_path = PROJECT_ROOT / "data" / "sources_finlex" / "aoyl_fin.xml"
        if not xml_path.is_file():
            raise unittest.SkipTest("Finlex XML cache missing; run ingest_finlex first")
        cls.xml_bytes = xml_path.read_bytes()

    def test_parse_sections_count(self) -> None:
        chunks = parse_sections(self.xml_bytes)
        self.assertGreater(len(chunks), 300)
        self.assertLess(len(chunks), 450)

    def test_consolidated_version_and_chapter_numbers(self) -> None:
        chunks = parse_sections(self.xml_bytes)
        self.assertTrue(all(c["finlex_version"] for c in chunks), "ajantasaisen version numero puuttuu")
        self.assertTrue(all(" luku " in c["section"] for c in chunks))
        by_ref = {c["section"]: c for c in chunks}
        repair = by_ref["4 luku 2 §"]
        self.assertTrue(repair["text_content"].startswith("Asunto-osakeyhtiölaki 4 luku Kunnossapito – 2 § Yhtiön kunnossapitovastuu"))
        self.assertIn("Hakusanat:", repair["text_content"])
        self.assertTrue(repair["finlex_section_url"].endswith("#part_2__chp_4__sec_2"))
        # V7: ajantasaisessa laissa 6 luvun 38 § (puuttui alkuperäisestä 2009-tekstistä)
        self.assertIn("6 luku 38 §", by_ref)
        self.assertNotRegex(by_ref["6 luku 38 §"]["finlex_section_url"], r"v\d{8}$")

    def test_section_metadata(self) -> None:
        chunks = parse_sections(self.xml_bytes)
        first = chunks[0]
        self.assertEqual(first["source_type"], "law")
        self.assertEqual(first["source_file"], "finlex_aoyl_ajantasa")
        self.assertIn("§", first["section"])
        self.assertEqual(first["page_number"], 0)
        self.assertTrue(first["finlex_section_url"].startswith("https://www.finlex.fi/"))
        self.assertIn("Asunto-osakeyhtiölaki", first["text_content"])

    def test_schema_validation(self) -> None:
        chunks = parse_sections(self.xml_bytes)
        validate_chunks(chunks, self.schema)


class FinlexHelpersTests(unittest.TestCase):
    def test_extract_main_xml_from_zip(self) -> None:
        import io
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("main.xml", b"<akomaNtoso/>")
            z.writestr("media/kuva.png", b"x")
        self.assertEqual(extract_main_xml(buf.getvalue()), b"<akomaNtoso/>")

    def test_section_web_url_strips_version_suffix(self) -> None:
        self.assertTrue(section_web_url("part_3__chp_6__sec_38v20260535").endswith("#part_3__chp_6__sec_38"))
        self.assertTrue(section_web_url("part_2__chp_4__sec_2").endswith("#part_2__chp_4__sec_2"))


if __name__ == "__main__":
    unittest.main()
