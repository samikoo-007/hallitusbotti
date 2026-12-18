"""Shared ingestion utilities for PDF and Finlex sources."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jsonschema
import numpy as np
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = PROJECT_ROOT / "data" / "schema.json"

DEFAULT_CHUNK_MAX_CHARS = 1500
DEFAULT_CHUNK_MIN_CHARS = 80

VECTOR_STORE_METADATA_FIELDS = (
    "chunk_id",
    "source_file",
    "chapter",
    "page_number",
    "text_content",
    "source_type",
    "section",
    "finlex_document_id",
    "finlex_version",
    "finlex_section_url",
)


def load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def load_config() -> dict[str, str | int | Path]:
    load_env_file(PROJECT_ROOT / ".env")
    load_env_file(PROJECT_ROOT / ".env.example")

    def path_from_env(name: str, default: str) -> Path:
        raw = os.environ.get(name, default)
        path = Path(raw)
        return path if path.is_absolute() else PROJECT_ROOT / path

    return {
        "sources_dir": path_from_env("DATA_SOURCES_DIR", "data/sources"),
        "processed_dir": path_from_env("DATA_PROCESSED_DIR", "data/processed"),
        "vector_store_dir": path_from_env("VECTOR_STORE_DIR", "data/vector_store"),
        "archive_dir": path_from_env("DATA_ARCHIVE_DIR", "data/archive"),
        "ollama_base_url": os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
        "embedding_model": os.environ.get("OLLAMA_EMBEDDING_MODEL", "embeddinggemma"),
        "chunk_max_chars": int(os.environ.get("INGEST_CHUNK_MAX_CHARS", DEFAULT_CHUNK_MAX_CHARS)),
        "chunk_min_chars": int(os.environ.get("INGEST_CHUNK_MIN_CHARS", DEFAULT_CHUNK_MIN_CHARS)),
        "top_k": int(os.environ.get("TOP_K_CHUNKS", "5")),
    }


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def validate_chunks(chunks: list[dict], schema: dict) -> None:
    for chunk in chunks:
        jsonschema.validate(instance=chunk, schema=schema)


EMBED_RETRY_DELAYS_SECONDS = (5, 15, 45)
_sleep = time.sleep


def ollama_options() -> dict:
    """Ollaman pyyntökohtaiset asetukset .envistä. OLLAMA_NUM_GPU=0 laskee prosessorilla."""
    raw = os.environ.get("OLLAMA_NUM_GPU", "").strip()
    return {"num_gpu": int(raw)} if raw else {}


def _post_embed(client: httpx.Client, url: str, body: dict, index: int) -> httpx.Response:
    """Upotuspyyntö uudelleenyrityksillä: yksittäinen Ollaman häiriö ei kaada koko ajoa."""
    for attempt, delay in enumerate((*EMBED_RETRY_DELAYS_SECONDS, None), start=1):
        try:
            response = client.post(url, json=body, timeout=120.0)
            if response.status_code < 500:
                response.raise_for_status()
                return response
            error: Exception = httpx.HTTPStatusError(
                f"Ollama {response.status_code}", request=response.request, response=response
            )
        except httpx.TransportError as exc:
            error = exc
        if delay is None:
            raise error
        logging.warning("Embedding chunk %s failed (%s), retry %s in %ss", index, error, attempt, delay)
        _sleep(delay)
    raise RuntimeError("unreachable")


def embed_texts(client: httpx.Client, base_url: str, model: str, texts: list[str]) -> np.ndarray:
    vectors: list[list[float]] = []
    options = ollama_options()
    for index, text in enumerate(texts, start=1):
        body: dict = {"model": model, "input": text}
        if options:
            body["options"] = options
        response = _post_embed(client, f"{base_url}/api/embed", body, index)
        payload = response.json()
        embedding = payload.get("embeddings") or payload.get("embedding")
        if isinstance(embedding, list) and embedding and isinstance(embedding[0], list):
            embedding = embedding[0]
        if not isinstance(embedding, list) or not embedding:
            raise RuntimeError(f"Unexpected embedding response for chunk {index}")
        vectors.append(embedding)
        if index % 25 == 0 or index == len(texts):
            logging.info("Embedded %s/%s chunks", index, len(texts))
    return np.asarray(vectors, dtype=np.float32)


def save_processed_file(processed_dir: Path, source_file: str, chunks: list[dict]) -> Path:
    processed_dir.mkdir(parents=True, exist_ok=True)
    output_path = processed_dir / f"{Path(source_file).stem}.json"
    payload = {
        "source_file": source_file,
        "generated_at": datetime.now(UTC).isoformat(),
        "chunk_count": len(chunks),
        "chunks": chunks,
    }
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def backup_vector_store(
    vector_store_dir: Path, archive_dir: Path, *, prefix: str = "vector_store", keep: int | None = None
) -> Path | None:
    """Kopioi indeksin arkistoon. keep: säilytä vain näin monta uusinta tällä etuliitteellä tehtyä."""
    if not vector_store_dir.is_dir():
        return None
    required = ("embeddings.npy", "chunks.json", "manifest.json")
    if not all((vector_store_dir / name).is_file() for name in required):
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    target = archive_dir / f"{prefix}_{stamp}"
    shutil.copytree(vector_store_dir, target)
    logging.info("Backed up vector store to %s", target)
    if keep is not None:
        old = sorted(p for p in archive_dir.glob(f"{prefix}_*") if p.is_dir())[:-keep]
        for path in old:
            shutil.rmtree(path)
            logging.info("Removed old backup %s", path)
    return target


def chunk_to_metadata(index: int, chunk: dict) -> dict:
    row: dict = {"index": index}
    for field in VECTOR_STORE_METADATA_FIELDS:
        if field in chunk:
            row[field] = chunk[field]
    if "source_type" not in row:
        row["source_type"] = chunk.get("source_type", "guide")
    return row


def save_vector_store(
    vector_store_dir: Path,
    *,
    chunks: list[dict],
    embeddings: np.ndarray,
    embedding_model: str,
) -> None:
    if len(chunks) != len(embeddings):
        raise ValueError("Chunk count does not match embedding count")

    vector_store_dir.mkdir(parents=True, exist_ok=True)
    np.save(vector_store_dir / "embeddings.npy", embeddings)

    metadata = [chunk_to_metadata(index, chunk) for index, chunk in enumerate(chunks)]
    (vector_store_dir / "chunks.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    law_count = sum(1 for chunk in chunks if chunk.get("source_type") == "law")
    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "embedding_model": embedding_model,
        "dimensions": int(embeddings.shape[1]),
        "chunk_count": len(chunks),
        "law_chunk_count": law_count,
        "guide_chunk_count": len(chunks) - law_count,
    }
    (vector_store_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def cosine_top_k(query_vector: np.ndarray, matrix: np.ndarray, top_k: int) -> tuple[np.ndarray, np.ndarray]:
    query_norm = query_vector / (np.linalg.norm(query_vector) + 1e-12)
    matrix_norm = matrix / (np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-12)
    scores = matrix_norm @ query_norm
    if top_k >= len(scores):
        order = np.argsort(scores)[::-1]
    else:
        order = np.argpartition(scores, -top_k)[-top_k:]
        order = order[np.argsort(scores[order])[::-1]]
    return order, scores[order]


def smoke_test_search(
    client: httpx.Client,
    config: dict[str, str | int | Path],
    chunks: list[dict],
    embeddings: np.ndarray,
) -> None:
    query = "Mitä tarkoittaa yhdenvertaisuusperiaate taloyhtiössä?"
    query_vector = embed_texts(
        client,
        str(config["ollama_base_url"]),
        str(config["embedding_model"]),
        [query],
    )[0]
    indices, scores = cosine_top_k(query_vector, embeddings, int(config["top_k"]))
    logging.info("Smoke test query: %s", query)
    for rank, (idx, score) in enumerate(zip(indices, scores, strict=False), start=1):
        chunk = chunks[int(idx)]
        preview = chunk["text_content"][:120].replace("\n", " ")
        logging.info(
            "  #%s score=%.4f source=%s section=%s preview=%s...",
            rank,
            float(score),
            chunk.get("source_file"),
            chunk.get("section", ""),
            preview,
        )


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00ad", "").strip())
