#!/usr/bin/env python3
"""PDF chunk extraction — delegates full ingest to ingest_all.py."""

from __future__ import annotations

import sys
from pathlib import Path

import fitz
import re

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ingest_common import DEFAULT_CHUNK_MAX_CHARS, DEFAULT_CHUNK_MIN_CHARS, normalize_whitespace

HEADING_MIN_FONT_SIZE = 13.0
BODY_MAX_FONT_SIZE = 12.5

HEADER_FOOTER_PATTERNS = (
    re.compile(r"^Taloyhtiön hyvä hallintotapa", re.I),
    re.compile(r"^Suomen Kiinteistöliitto", re.I),
    re.compile(r"^AOYL\s*="),
    re.compile(r"^Sisällys$", re.I),
    re.compile(r"^\d{1,3}$"),
)


def slugify(name: str) -> str:
    from pathlib import Path

    stem = Path(name).stem.lower()
    slug = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")
    return slug or "document"


def is_noise_line(text: str) -> bool:
    cleaned = text.strip()
    if not cleaned:
        return True
    return any(pattern.search(cleaned) for pattern in HEADER_FOOTER_PATTERNS)


def extract_page_segments(page: fitz.Page) -> list[dict[str, str | float]]:
    segments: list[dict[str, str | float]] = []
    page_dict = page.get_text("dict")
    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            text = normalize_whitespace(" ".join(span.get("text", "") for span in spans))
            if is_noise_line(text):
                continue
            size = max(float(span.get("size", 0.0)) for span in spans)
            segments.append({"text": text, "size": size})
    return segments


def update_chapter(current: str, text: str, size: float) -> str:
    if size < HEADING_MIN_FONT_SIZE:
        return current
    if len(text) > 160:
        return current
    if text.lower().startswith("suositus "):
        return text
    return text


def split_long_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    remaining = text
    while len(remaining) > max_chars:
        window = remaining[: max_chars + 1]
        split_at = window.rfind("\n\n")
        if split_at < max_chars // 2:
            candidates = [window.rfind(". "), window.rfind("! "), window.rfind("? ")]
            split_at = max(candidates)
        if split_at < max_chars // 2:
            split_at = window.rfind(" ")
        if split_at <= 0:
            split_at = max_chars
        else:
            split_at += 1
        part = remaining[:split_at].strip()
        if part:
            parts.append(part)
        remaining = remaining[split_at:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def flush_paragraph(
    paragraph: str,
    *,
    source_file: str,
    slug: str,
    chapter: str,
    page_number: int,
    chunk_max_chars: int,
    chunk_min_chars: int,
    chunks: list[dict],
    counter: list[int],
) -> None:
    cleaned = normalize_whitespace(paragraph)
    if len(cleaned) < chunk_min_chars:
        return

    for piece in split_long_text(cleaned, chunk_max_chars):
        if len(piece) < chunk_min_chars:
            continue
        counter[0] += 1
        chunks.append(
            {
                "chunk_id": f"{slug}_{counter[0]:04d}",
                "source_file": source_file,
                "source_type": "guide",
                "chapter": chapter or "Esisivu",
                "page_number": page_number,
                "text_content": piece,
                "tags": [],
            }
        )


def _extract_body_text_chunks(
    doc: fitz.Document,
    *,
    source_file: str,
    slug: str,
    chunk_max_chars: int,
    chunk_min_chars: int,
) -> list[dict]:
    chunks: list[dict] = []
    counter = [0]
    chapter = "Johdanto"

    for page_index in range(len(doc)):
        page_number = page_index + 1
        segments = extract_page_segments(doc[page_index])
        if not segments:
            continue

        paragraph_parts: list[str] = []
        for segment in segments:
            text = str(segment["text"])
            size = float(segment["size"])
            chapter = update_chapter(chapter, text, size)

            if size <= BODY_MAX_FONT_SIZE:
                paragraph_parts.append(text)
                continue

            if paragraph_parts:
                flush_paragraph(
                    " ".join(paragraph_parts),
                    source_file=source_file,
                    slug=slug,
                    chapter=chapter,
                    page_number=page_number,
                    chunk_max_chars=chunk_max_chars,
                    chunk_min_chars=chunk_min_chars,
                    chunks=chunks,
                    counter=counter,
                )
                paragraph_parts = []

        if paragraph_parts:
            flush_paragraph(
                " ".join(paragraph_parts),
                source_file=source_file,
                slug=slug,
                chapter=chapter,
                page_number=page_number,
                chunk_max_chars=chunk_max_chars,
                chunk_min_chars=chunk_min_chars,
                chunks=chunks,
                counter=counter,
            )

    return chunks


def _extract_slide_deck_chunks(
    doc: fitz.Document,
    *,
    source_file: str,
    slug: str,
    chunk_max_chars: int,
    chunk_min_chars: int,
) -> list[dict]:
    import logging

    chunks: list[dict] = []
    counter = [0]
    chapter = "Johdanto"

    for page_index in range(len(doc)):
        page_number = page_index + 1
        segments = extract_page_segments(doc[page_index])
        if not segments:
            continue

        for segment in segments:
            chapter = update_chapter(chapter, str(segment["text"]), float(segment["size"]))

        page_text = normalize_whitespace(" ".join(str(segment["text"]) for segment in segments))
        flush_paragraph(
            page_text,
            source_file=source_file,
            slug=slug,
            chapter=chapter,
            page_number=page_number,
            chunk_max_chars=chunk_max_chars,
            chunk_min_chars=chunk_min_chars,
            chunks=chunks,
            counter=counter,
        )

    return chunks


def extract_chunks_from_pdf(
    pdf_path,
    chunk_max_chars: int = DEFAULT_CHUNK_MAX_CHARS,
    chunk_min_chars: int = DEFAULT_CHUNK_MIN_CHARS,
) -> list[dict]:
    import logging
    from pathlib import Path

    source_file = pdf_path.name
    slug = slugify(source_file)

    with fitz.open(pdf_path) as doc:
        chunks = _extract_body_text_chunks(
            doc,
            source_file=source_file,
            slug=slug,
            chunk_max_chars=chunk_max_chars,
            chunk_min_chars=chunk_min_chars,
        )
        if chunks:
            return chunks

        logging.info("No body-text chunks in %s; using slide-deck fallback", source_file)
        return _extract_slide_deck_chunks(
            doc,
            source_file=source_file,
            slug=slug,
            chunk_max_chars=chunk_max_chars,
            chunk_min_chars=chunk_min_chars,
        )


def main() -> int:
    from ingest_all import main as ingest_all_main

    return ingest_all_main()


if __name__ == "__main__":
    import sys

    sys.exit(main())
