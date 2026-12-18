#!/usr/bin/env python3
"""Finlex REST (1599/2009 AOYL, ajantasainen) -> section chunks for Hallitusbotti.

V7 (2026-11-26):
- Endpoint: GET .../akn/fi/act/statute-consolidated/2009/1599/fin@latest/main.akn
  Accept: application/zip -> zip, jossa main.xml (Akoma Ntoso). Aiempi V6 haki
  /act/statute/2009/1599/fin@ eli ALKUPERÄISEN 2009-tekstin ilman muutoksia.
- Viite sisältää luvun: section = "4 luku 2 §".
- Linkki pykälään: https://www.finlex.fi/fi/lainsaadanto/2009/1599#<eId>
  (Finlexin sivu käyttää samoja eId-tunnisteita, esim. part_2__chp_4__sec_2).
- Palan teksti alkaa otsikolla "Asunto-osakeyhtiölaki 4 luku Kunnossapito – 2 § Yhtiön
  kunnossapitovastuu" ja luvun hakusanoilla (arkikielen synonyymit hakua varten).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import logging
import re
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ingest_common import (
    PROJECT_ROOT,
    load_config,
    load_schema,
    normalize_whitespace,
    save_processed_file,
    validate_chunks,
)

AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
NS = {"akn": AKN_NS}

FINLEX_API_URL = (
    "https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute-consolidated/2009/1599/fin@latest/main.akn"
)
FINLEX_WEB_BASE = "https://www.finlex.fi/fi/lainsaadanto/2009/1599"
SOURCE_FILE = "finlex_aoyl_ajantasa"
LAW_TITLE = "Asunto-osakeyhtiölaki"
FINLEX_DOCUMENT_ID = "2009/1599"
USER_AGENT = "HallitusbottiFinlexIngest/2.0"
MAX_ZIP_XML_BYTES = 20 * 1024 * 1024

# Luvun aiheeseen liittyvät arkikielen hakusanat. Lisätään vain palan alkuun
# hakua varten (sanastoero, esim. "korjaus" vs. lain "kunnossapito").
# VAIN luvuille, joissa arkikieli poikkeaa lain termeistä. Isoille luvuille
# (7 luku johto, 6 luku yhtiökokous) yhteiset hakusanat tekivät pykälistä liian
# samankaltaisia (7:5 § putosi sijalle 41-53), joten ne jätetään pois.
CHAPTER_KEYWORDS: dict[str, str] = {
    "Kunnossapito": "korjaus, korjaaminen, korjausvastuu, remontti, vika, vaurio, rikki, ikkunat, ovet, putket, vastuunjako yhtiö vai osakas",
    "Muutostyöt": "remontti, remontointi, oma remontti, muutos asunnossa, remontti-ilmoitus, lupa remonttiin",
    "Yhtiövastike": "vastike, hoitovastike, rahoitusvastike, maksu, maksamatta, vastikkeen korotus",
    "Pääsy osakehuoneistoon ja osakehuoneiston ottaminen yhtiön hallintaan": "hallintaan otto, häätö, maksamattomat vastikkeet, pääsy asuntoon, huoneistoon meneminen",
    "Vahingonkorvaus": "korvaus, vahinko, vahingon korvaaminen, vastuu vahingosta, vesivahinko",
}


def fetch_finlex_xml(url: str = FINLEX_API_URL) -> bytes:
    """Hakee ajantasaisen säädöksen zip-pakettina ja palauttaa main.xml:n tavut."""
    with httpx.Client(timeout=120.0) as client:
        response = client.get(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/zip"},
        )
        response.raise_for_status()
        return extract_main_xml(response.content)


def extract_main_xml(zip_bytes: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        names = [n for n in archive.namelist() if n.rsplit("/", 1)[-1] == "main.xml"]
        if not names:
            raise RuntimeError("Finlex zip: main.xml puuttuu")
        info = archive.getinfo(names[0])
        if info.file_size > MAX_ZIP_XML_BYTES:
            raise RuntimeError("Finlex zip: main.xml liian suuri")
        return archive.read(info)


def consolidated_version(root: ET.Element) -> str:
    """Esim. '20260535' = viimeisin muutossäädös 535/2026."""
    for element in root.iter(f"{{{AKN_NS}}}FRBRversionNumber"):
        value = element.get("value")
        if value:
            return value
    return ""


def section_web_url(e_id: str) -> str:
    # Uusissa/muutetuissa pykälissä eId:ssä on versiopääte (esim. ...sec_38v20260535);
    # Finlexin verkkosivun ankkuri on ilman sitä.
    anchor = re.sub(r"v\d{8}$", "", e_id)
    return f"{FINLEX_WEB_BASE}#{anchor}" if anchor else FINLEX_WEB_BASE


def element_text(element: ET.Element) -> str:
    parts = [normalize_whitespace(text) for text in element.itertext()]
    return normalize_whitespace(" ".join(part for part in parts if part))


def build_section_chapter_map(root: ET.Element) -> dict[ET.Element, tuple[str, str]]:
    """section -> (luvun nimi, luvun numero esim. '4 luku')."""
    mapping: dict[ET.Element, tuple[str, str]] = {}

    def walk(element: ET.Element, current: tuple[str, str]) -> None:
        tag = element.tag.rsplit("}", 1)[-1]
        chapter = current
        if tag == "chapter":
            heading = element.find("akn:heading", NS)
            num = element.find("akn:num", NS)
            title = element_text(heading) if heading is not None else ""
            number = element_text(num) if num is not None else ""
            chapter = (title or current[0], number)
        if tag == "section":
            mapping[element] = chapter
        for child in element:
            walk(child, chapter)

    walk(root, (LAW_TITLE, ""))
    return mapping


def section_body_text(section: ET.Element) -> str:
    """Pykälän teksti ilman numeroa ja otsikkoa (ne tulevat palan otsikkoriville)."""
    parts = []
    for child in section:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag in ("num", "heading"):
            continue
        parts.append(element_text(child))
    return normalize_whitespace(" ".join(p for p in parts if p))


def parse_sections(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    chapter_map = build_section_chapter_map(root)
    version = consolidated_version(root)
    chunks: list[dict] = []
    counter = 0

    for section in root.findall(".//akn:section", NS):
        num_el = section.find("akn:num", NS)
        if num_el is None or not num_el.text:
            continue
        section_num = normalize_whitespace(num_el.text)
        heading_el = section.find("akn:heading", NS)
        section_heading = element_text(heading_el) if heading_el is not None else ""
        body_text = section_body_text(section)
        if not body_text:
            continue

        counter += 1
        e_id = section.get("eId", "")
        chapter, chapter_num = chapter_map.get(section, (LAW_TITLE, ""))
        section_label = f"{chapter_num} {section_num}".strip()
        header = f"{LAW_TITLE} {chapter_num} {chapter} – {section_num} {section_heading}".replace("  ", " ").strip()
        keywords = CHAPTER_KEYWORDS.get(chapter, "")
        lines = [header]
        if keywords:
            lines.append(f"Hakusanat: {keywords}")
        lines.append(body_text)
        text_content = "\n".join(lines)

        chunks.append(
            {
                "chunk_id": f"{SOURCE_FILE}_{counter:04d}",
                "source_file": SOURCE_FILE,
                "source_type": "law",
                "chapter": chapter,
                "section": section_label,
                "page_number": 0,
                "finlex_document_id": FINLEX_DOCUMENT_ID,
                "finlex_version": version,
                "finlex_section_url": section_web_url(e_id),
                "ingested_at": datetime.now(UTC).isoformat(),
                "text_content": text_content,
                "tags": ["finlex", "aoyl", "law", "consolidated"],
            }
        )

    return chunks


def xml_hash(xml_bytes: bytes) -> str:
    return hashlib.sha256(xml_bytes).hexdigest()


def write_xml_cache(path: Path, xml_bytes: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(xml_bytes)


def read_hash_file(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8").strip()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest Finlex AOYL (1599/2009) into section chunks.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 0 if cached XML hash matches remote; 1 if update needed.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and validate only; do not write processed JSON.",
    )
    parser.add_argument(
        "--xml-cache",
        type=Path,
        default=PROJECT_ROOT / "data" / "sources_finlex" / "aoyl_fin.xml",
        help="Path to cache downloaded Finlex XML.",
    )
    parser.add_argument(
        "--hash-file",
        type=Path,
        default=PROJECT_ROOT / "data" / "sources_finlex" / "aoyl_fin.sha256",
        help="Path to store last successful XML hash.",
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args()
    config = load_config()
    schema = load_schema()

    logging.info("Fetching Finlex AOYL from %s", FINLEX_API_URL)
    xml_bytes = fetch_finlex_xml()
    digest = xml_hash(xml_bytes)
    previous = read_hash_file(args.hash_file)

    if args.check:
        if digest == previous and args.xml_cache.is_file():
            logging.info("Finlex XML unchanged (hash %s)", digest[:12])
            return 0
        logging.info("Finlex XML changed or missing cache")
        return 1

    chunks = parse_sections(xml_bytes)
    if not chunks:
        logging.error("No sections parsed from Finlex XML")
        return 1

    validate_chunks(chunks, schema)
    logging.info("Parsed %s law sections", len(chunks))

    write_xml_cache(args.xml_cache, xml_bytes)
    args.hash_file.write_text(digest + "\n", encoding="utf-8")

    if args.dry_run:
        logging.info("Dry run complete; not writing processed JSON")
        return 0

    output = save_processed_file(Path(config["processed_dir"]), SOURCE_FILE, chunks)
    logging.info("Wrote %s chunks to %s", len(chunks), output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
