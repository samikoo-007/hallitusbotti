"""Vector store loading and similarity search."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import httpx
import numpy as np

from src.config import Settings


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    source_file: str
    chapter: str
    page_number: int
    text_content: str
    score: float
    source_type: str = "guide"
    section: str = ""
    finlex_section_url: str = ""


class VectorStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._chunks: list[dict] = []
        self._embeddings: np.ndarray | None = None
        self._normalized: np.ndarray | None = None

    @property
    def is_ready(self) -> bool:
        return self._embeddings is not None and len(self._chunks) > 0

    def load(self) -> None:
        store_dir = self.settings.vector_store_dir
        embeddings_path = store_dir / "embeddings.npy"
        chunks_path = store_dir / "chunks.json"
        if not embeddings_path.is_file() or not chunks_path.is_file():
            raise FileNotFoundError(f"Vector store missing under {store_dir}")

        self._embeddings = np.load(embeddings_path).astype(np.float32)
        self._chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        if len(self._chunks) != len(self._embeddings):
            raise ValueError("Vector store chunk count does not match embeddings")
        # Normalisoidaan kerran latauksessa (ei joka kysymyksellä).
        self._normalized = self._embeddings / (np.linalg.norm(self._embeddings, axis=1, keepdims=True) + 1e-12)

    def guide_source_files(self) -> list[str]:
        """Indeksin oppaiden ja omien aineistojen (ei lain) tiedostonimet."""
        return sorted(
            {c.get("source_file", "") for c in self._chunks if c.get("source_type", "guide") != "law"} - {""}
        )

    async def embed_query(self, client: httpx.AsyncClient, query: str) -> np.ndarray:
        response = await client.post(
            f"{self.settings.ollama_base_url}/api/embed",
            json={
                "model": self.settings.embedding_model,
                "input": query,
                "keep_alive": self.settings.ollama_keep_alive,
                **(
                    {"options": {"num_gpu": self.settings.ollama_num_gpu}}
                    if self.settings.ollama_num_gpu is not None
                    else {}
                ),
            },
            timeout=self.settings.ollama_timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        embedding = payload.get("embeddings") or payload.get("embedding")
        if isinstance(embedding, list) and embedding and isinstance(embedding[0], list):
            embedding = embedding[0]
        if not isinstance(embedding, list) or not embedding:
            raise RuntimeError("Unexpected embedding response from Ollama")
        return np.asarray(embedding, dtype=np.float32)

    def search(self, query_vector: np.ndarray, top_k: int) -> list[RetrievedChunk]:
        if self._embeddings is None:
            raise RuntimeError("Vector store not loaded")

        query_norm = query_vector / (np.linalg.norm(query_vector) + 1e-12)
        matrix_norm = self._normalized
        if matrix_norm is None or matrix_norm.shape != self._embeddings.shape:
            matrix_norm = self._embeddings / (np.linalg.norm(self._embeddings, axis=1, keepdims=True) + 1e-12)
        scores = matrix_norm @ query_norm

        k = min(top_k, len(scores))
        indices = np.argpartition(scores, -k)[-k:]
        indices = indices[np.argsort(scores[indices])[::-1]]

        results: list[RetrievedChunk] = []
        for idx in indices:
            chunk = self._chunks[int(idx)]
            results.append(
                RetrievedChunk(
                    chunk_id=chunk["chunk_id"],
                    source_file=chunk["source_file"],
                    chapter=chunk["chapter"],
                    page_number=int(chunk.get("page_number", 0)),
                    text_content=chunk["text_content"],
                    score=float(scores[int(idx)]),
                    source_type=str(chunk.get("source_type", "guide")),
                    section=str(chunk.get("section", "")),
                    finlex_section_url=str(chunk.get("finlex_section_url", "")),
                )
            )
        return results


def select_context(
    candidates: list[RetrievedChunk],
    size: int,
    law_min: int,
    law_margin: float,
) -> list[RetrievedChunk]:
    """Valitsee kontekstiin `size` parasta palaa ja varmistaa vähintään `law_min`
    lakipykälää, jos niitä on ehdokkaissa enintään `law_margin` heikommilla pisteillä
    kuin paras osuma. Oppaat eivät näin peitä lakia (havainto 26.11.: Q01, Q03)."""
    ranked = sorted(candidates, key=lambda c: c.score, reverse=True)
    chosen = ranked[:size]
    if not chosen:
        return chosen
    best = chosen[0].score
    law_in = [c for c in chosen if c.source_type == "law"]
    extra_law = [c for c in ranked[size:] if c.source_type == "law" and c.score >= best - law_margin]
    while len(law_in) < law_min and extra_law:
        non_law = [c for c in chosen if c.source_type != "law"]
        if not non_law:
            break
        chosen.remove(non_law[-1])
        add = extra_law.pop(0)
        chosen.append(add)
        law_in.append(add)
    return sorted(chosen, key=lambda c: c.score, reverse=True)


def build_context(chunks: list[RetrievedChunk]) -> str:
    if not chunks:
        return ""

    law_parts: list[str] = []
    guide_parts: list[str] = []
    for chunk in chunks:
        if chunk.source_type == "law":
            law_parts.append(chunk.text_content)
        else:
            guide_parts.append(chunk.text_content)

    sections: list[str] = []
    if law_parts:
        sections.append("LAKI (Finlex):\n" + "\n\n---\n\n".join(law_parts))
    if guide_parts:
        sections.append("SUOSITUS (opas):\n" + "\n\n---\n\n".join(guide_parts))
    return "\n\n===\n\n".join(sections)
