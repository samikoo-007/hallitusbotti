#!/usr/bin/env python3
"""Unified ingest: PDF guides + Finlex AOYL -> vector store."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import httpx
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ingest_common import (
    PROJECT_ROOT,
    backup_vector_store,
    embed_texts,
    load_config,
    load_schema,
    save_processed_file,
    save_vector_store,
    smoke_test_search,
    validate_chunks,
)
from ingest_data import extract_chunks_from_pdf
from ingest_finlex import SOURCE_FILE, parse_sections, fetch_finlex_xml, write_xml_cache, xml_hash

FINLEX_XML_CACHE = PROJECT_ROOT / "data" / "sources_finlex" / "aoyl_fin.xml"
FINLEX_HASH_FILE = PROJECT_ROOT / "data" / "sources_finlex" / "aoyl_fin.sha256"


def collect_pdf_chunks(config: dict, schema: dict) -> list[dict]:
    sources_dir = Path(config["sources_dir"])
    processed_dir = Path(config["processed_dir"])
    pdf_files = sorted(sources_dir.glob("*.pdf"))
    if not pdf_files:
        raise FileNotFoundError(f"No PDF files found in {sources_dir}")

    all_chunks: list[dict] = []
    for pdf_path in pdf_files:
        logging.info("Processing PDF %s", pdf_path.name)
        chunks = extract_chunks_from_pdf(
            pdf_path,
            chunk_max_chars=int(config["chunk_max_chars"]),
            chunk_min_chars=int(config["chunk_min_chars"]),
        )
        for chunk in chunks:
            chunk.setdefault("source_type", "guide")
        validate_chunks(chunks, schema)
        save_processed_file(processed_dir, pdf_path.name, chunks)
        all_chunks.extend(chunks)
    return all_chunks


def collect_finlex_chunks(schema: dict) -> list[dict]:
    logging.info("Processing Finlex AOYL (1599/2009)")
    xml_bytes = fetch_finlex_xml()
    write_xml_cache(FINLEX_XML_CACHE, xml_bytes)
    FINLEX_HASH_FILE.write_text(xml_hash(xml_bytes) + "\n", encoding="utf-8")
    chunks = parse_sections(xml_bytes)
    validate_chunks(chunks, schema)
    save_processed_file(Path(load_config()["processed_dir"]), SOURCE_FILE, chunks)
    return chunks


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest PDF + Finlex sources into vector store.")
    parser.add_argument("--skip-smoke-test", action="store_true")
    parser.add_argument("--skip-backup", action="store_true", help="Do not backup existing vector store.")
    parser.add_argument("--pdf-only", action="store_true", help="Skip Finlex (emergency rebuild).")
    parser.add_argument(
        "--law-only",
        action="store_true",
        help="Rebuild only Finlex law chunks; keep existing guide chunks and their embeddings (no PDFs needed).",
    )
    return parser.parse_args()


def load_existing_guides(vector_store_dir: Path) -> tuple[list[dict], np.ndarray]:
    chunks = json.loads((vector_store_dir / "chunks.json").read_text(encoding="utf-8"))
    embeddings = np.load(vector_store_dir / "embeddings.npy")
    keep = [i for i, c in enumerate(chunks) if c.get("source_type", "guide") != "law"]
    return [chunks[i] for i in keep], embeddings[keep]


def run_ingest_all(
    *, skip_smoke_test: bool = False, skip_backup: bool = False, pdf_only: bool = False, law_only: bool = False
) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config()
    schema = load_schema()
    vector_store_dir = Path(config["vector_store_dir"])
    archive_dir = Path(config["archive_dir"])

    if not skip_backup:
        backup_vector_store(vector_store_dir, archive_dir)

    reused_embeddings = None
    if law_only:
        all_chunks, reused_embeddings = load_existing_guides(vector_store_dir)
        logging.info("Reusing %s guide chunks from existing vector store", len(all_chunks))
    else:
        all_chunks = collect_pdf_chunks(config, schema)
    if not pdf_only:
        all_chunks.extend(collect_finlex_chunks(schema))

    if not all_chunks:
        logging.error("No chunks to index")
        return 1

    start = len(reused_embeddings) if reused_embeddings is not None else 0
    texts = [chunk["text_content"] for chunk in all_chunks[start:]]
    with httpx.Client() as client:
        embeddings = embed_texts(
            client,
            str(config["ollama_base_url"]),
            str(config["embedding_model"]),
            texts,
        )
        if reused_embeddings is not None:
            embeddings = np.vstack([reused_embeddings.astype(np.float32), embeddings])
        save_vector_store(
            vector_store_dir,
            chunks=all_chunks,
            embeddings=embeddings,
            embedding_model=str(config["embedding_model"]),
        )
        logging.info(
            "Vector store saved: %s chunks (%s law)",
            len(all_chunks),
            sum(1 for c in all_chunks if c.get("source_type") == "law"),
        )
        if not skip_smoke_test:
            smoke_test_search(client, config, all_chunks, embeddings)
    return 0


def main() -> int:
    args = parse_args()
    return run_ingest_all(
        skip_smoke_test=args.skip_smoke_test,
        skip_backup=args.skip_backup,
        pdf_only=args.pdf_only,
        law_only=args.law_only,
    )


if __name__ == "__main__":
    sys.exit(main())
