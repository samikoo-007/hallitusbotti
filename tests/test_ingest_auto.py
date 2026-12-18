"""Automaattinen indeksointi (ingest_all.py --auto): laki säilyy, PDF:t indeksoidaan uudelleen."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import ingest_all  # noqa: E402
from ingest_common import save_vector_store  # noqa: E402
from testidata import EMBEDDING_DIM, luo_testi_pdf  # noqa: E402


def _fake_embed(_client, _url, _model, texts):
    return np.full((len(texts), EMBEDDING_DIM), 0.5, dtype=np.float32)


def _law_chunk(n: int) -> dict:
    return {
        "chunk_id": f"laki_{n}",
        "source_file": "finlex_aoyl_ajantasa",
        "source_type": "law",
        "chapter": "Yhtiökokous",
        "page_number": 0,
        "text_content": f"Lakipykälä {n}",
    }


class AutoIngestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="hallitusbotti-auto-"))
        self.config = {
            "sources_dir": self.root / "sources",
            "processed_dir": self.root / "processed",
            "vector_store_dir": self.root / "vector_store",
            "archive_dir": self.root / "archive",
            "ollama_base_url": "http://ollama.invalid",
            "embedding_model": "testimalli",
            "chunk_max_chars": 1500,
            "chunk_min_chars": 80,
            "top_k": 3,
        }
        self.config["sources_dir"].mkdir()
        for name, value in [
            ("load_config", lambda: self.config),
            ("embed_texts", _fake_embed),
        ]:
            p = patch.object(ingest_all, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.finlex = patch.object(ingest_all, "collect_finlex_chunks", return_value=[_law_chunk(9)])
        self.finlex_mock = self.finlex.start()
        self.addCleanup(self.finlex.stop)

    def _existing_store(self) -> np.ndarray:
        """Indeksi, jossa kaksi lakipalaa ja yksi vanha oppaan pala."""
        guide = {**_law_chunk(0), "chunk_id": "vanha_1", "source_file": "vanha.pdf", "source_type": "guide"}
        chunks = [_law_chunk(1), _law_chunk(2), guide]
        embeddings = np.arange(3 * EMBEDDING_DIM, dtype=np.float32).reshape(3, EMBEDDING_DIM)
        save_vector_store(self.config["vector_store_dir"], chunks=chunks, embeddings=embeddings, embedding_model="t")
        return embeddings

    def _store(self) -> tuple[list[dict], np.ndarray]:
        d = self.config["vector_store_dir"]
        return json.loads((d / "chunks.json").read_text(encoding="utf-8")), np.load(d / "embeddings.npy")

    def test_reuses_law_and_reindexes_pdfs(self) -> None:
        old = self._existing_store()
        luo_testi_pdf(self.config["sources_dir"])
        self.assertEqual(ingest_all.run_ingest_all(auto=True, skip_smoke_test=True), 0)
        chunks, emb = self._store()
        self.finlex_mock.assert_not_called()
        self.assertEqual([c["chunk_id"] for c in chunks[:2]], ["laki_1", "laki_2"])
        np.testing.assert_array_equal(emb[:2], old[:2])
        self.assertNotIn("vanha.pdf", {c["source_file"] for c in chunks})
        self.assertTrue(all(c["source_file"] == "testiopas.pdf" for c in chunks[2:]))
        self.assertGreater(len(chunks), 2)
        self.assertEqual(len(chunks), len(emb))

    def test_empty_folder_keeps_only_law(self) -> None:
        old = self._existing_store()
        self.assertEqual(ingest_all.run_ingest_all(auto=True, skip_smoke_test=True), 0)
        chunks, emb = self._store()
        self.assertEqual([c["source_type"] for c in chunks], ["law", "law"])
        np.testing.assert_array_equal(emb, old[:2])

    def test_without_existing_store_fetches_law(self) -> None:
        luo_testi_pdf(self.config["sources_dir"])
        self.assertEqual(ingest_all.run_ingest_all(auto=True, skip_smoke_test=True), 0)
        self.finlex_mock.assert_called_once()
        chunks, _ = self._store()
        self.assertEqual(chunks[0]["chunk_id"], "laki_9")

    def test_keeps_five_automatic_backups_and_all_manual_ones(self) -> None:
        self._existing_store()
        archive = self.config["archive_dir"]
        manual = archive / "vector_store_20200101_000000"
        manual.mkdir(parents=True)
        for i in range(7):
            (archive / f"{ingest_all.AUTO_BACKUP_PREFIX}_2020010{i}_000000").mkdir()
        self.assertEqual(ingest_all.run_ingest_all(auto=True, skip_smoke_test=True), 0)
        autos = sorted(p.name for p in archive.glob(f"{ingest_all.AUTO_BACKUP_PREFIX}_*"))
        self.assertEqual(len(autos), ingest_all.AUTO_BACKUP_KEEP)
        self.assertNotIn(f"{ingest_all.AUTO_BACKUP_PREFIX}_20200100_000000", autos)
        self.assertTrue(manual.is_dir())


if __name__ == "__main__":
    unittest.main()
