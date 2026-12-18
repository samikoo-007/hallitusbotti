"""Testit: anonyymit mittarit (taso 1) ja käyttäjän lähettämä palaute (taso 2)."""

from __future__ import annotations

import dataclasses
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import src.main as main_mod
import src.telemetry as telemetry
from src.main import app, vector_store
from src.rag import RetrievedChunk
from testidata import lataa_vektorivarasto

SECRET_QUESTION = "Naapurini Virtanen asunnossa B12 ei maksa vastikkeita, mitä teen?"


def _events(text: str) -> list[dict]:
    return [json.loads(line.removeprefix("data: ")) for line in text.split("\n\n") if line.startswith("data: ")]


class TelemetryTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.settings = dataclasses.replace(
            telemetry.settings,
            metrics_enabled=True,
            metrics_dir=base / "metrics",
            feedback_enabled=True,
            feedback_dir=base / "feedback",
            feedback_retention_days=30,
            feedback_daily_cap=3,
        )
        self.patches = [
            patch.object(telemetry, "settings", self.settings),
            patch.object(main_mod, "settings", self.settings),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def metric_lines(self) -> list[dict]:
        lines = []
        for f in sorted(self.settings.metrics_dir.glob("*.jsonl")):
            lines += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
        return lines


class MetricsTests(TelemetryTestBase):
    @classmethod
    def setUpClass(cls) -> None:
        lataa_vektorivarasto(vector_store)

    def test_unknown_question_records_metrics_without_text(self) -> None:
        client = TestClient(app)
        low = RetrievedChunk("c1", "test.pdf", "Luku", 1, "teksti", 0.1)
        with patch("src.main.vector_store.embed_query", new=AsyncMock(return_value=[0.0] * 768)):
            with patch("src.main.vector_store.search", return_value=[low]):
                r = client.post("/chat", json={"message": SECRET_QUESTION})
        self.assertTrue(any(e["type"] == "unknown" for e in _events(r.text)))
        lines = self.metric_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["outcome"], "unknown")
        self.assertEqual(lines[0]["sources"], ["test.pdf"])
        raw = "".join(f.read_text(encoding="utf-8") for f in self.settings.metrics_dir.glob("*.jsonl"))
        for word in ("Virtanen", "B12", "vastik", "naapuri"):
            self.assertNotIn(word, raw)
        self.assertEqual(
            set(lines[0]), {"hour", "outcome", "best_score", "threshold", "sources", "first_token_s", "total_s", "model"}
        )

    def test_answer_records_outcome_and_first_token(self) -> None:
        client = TestClient(app)
        chunk = RetrievedChunk("c2", "finlex_aoyl_ajantasa", "Yhtiökokous", 0, "laki", 0.9, source_type="law", section="20 §")

        async def fake_llm(*_a, **_k):
            yield 'data: {"type": "status"}\n\n'
            yield 'data: {"type": "token", "content": "Vastaus."}\n\n'

        with patch("src.main.vector_store.embed_query", new=AsyncMock(return_value=[0.0] * 768)):
            with patch("src.main.vector_store.search", return_value=[chunk]):
                with patch("src.main.stream_llm_response", new=fake_llm):
                    client.post("/chat", json={"message": SECRET_QUESTION})
        (line,) = self.metric_lines()
        self.assertEqual(line["outcome"], "answer")
        self.assertEqual(line["sources"], ["finlex_aoyl_ajantasa|Yhtiökokous|20 §"])
        self.assertIsNotNone(line["first_token_s"])

    def test_metrics_disabled_writes_nothing(self) -> None:
        with patch.object(telemetry, "settings", dataclasses.replace(self.settings, metrics_enabled=False)):
            telemetry.record_metrics(outcome="answer", best_score=0.5, sources=[], first_token_s=None, total_s=1.0)
        self.assertFalse(self.settings.metrics_dir.exists())

    def test_purge_old_metrics_keeps_12_months(self) -> None:
        d = self.settings.metrics_dir
        d.mkdir(parents=True)
        for name in ("2025-10.jsonl", "2025-11.jsonl", "2026-11.jsonl", "muu.txt"):
            (d / name).write_text("{}\n")
        removed = telemetry.purge_old_metrics(datetime(2026, 11, 26, tzinfo=timezone.utc))
        self.assertEqual(removed, 1)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["2025-11.jsonl", "2026-11.jsonl", "muu.txt"])


class FeedbackTests(TelemetryTestBase):
    def payload(self, **kw) -> dict:
        base = {"rating": "down", "question": "Kysymys?", "answer": "Vastaus.", "sources": ["AOYL 6 luku 20 §"], "comment": ""}
        base.update(kw)
        return base

    def test_feedback_stored_without_identity(self) -> None:
        client = TestClient(app)
        r = client.post(
            "/feedback",
            json=self.payload(comment="väärä pykälä"),
            headers={"Cf-Access-Authenticated-User-Email": "kayttaja@example.com", "CF-Connecting-IP": "203.0.113.5"},
        )
        self.assertEqual(r.status_code, 200)
        files = list(self.settings.feedback_dir.glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        raw = files[0].read_text(encoding="utf-8")
        rec = json.loads(raw)
        self.assertEqual(rec["comment"], "väärä pykälä")
        self.assertEqual(set(rec), {"hour", "rating", "question", "answer", "sources", "comment", "model"})
        self.assertNotIn("example.com", raw)
        self.assertNotIn("203.0.113.5", raw)

    def test_feedback_validation(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.post("/feedback", json=self.payload(question="")).status_code, 422)
        self.assertEqual(client.post("/feedback", json=self.payload(rating="love")).status_code, 422)
        self.assertEqual(client.post("/feedback", json=self.payload(comment="x" * 501)).status_code, 422)
        self.assertEqual(client.post("/feedback", json=self.payload(sources=["s"] * 11)).status_code, 422)

    def test_daily_cap(self) -> None:
        client = TestClient(app)
        codes = [client.post("/feedback", json=self.payload()).status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])

    def test_disabled_returns_404(self) -> None:
        off = dataclasses.replace(self.settings, feedback_enabled=False)
        with patch.object(main_mod, "settings", off):
            self.assertEqual(TestClient(app).post("/feedback", json=self.payload()).status_code, 404)

    def test_purge_after_30_days(self) -> None:
        d = self.settings.feedback_dir
        d.mkdir(parents=True)
        now = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)
        old = (now - timedelta(days=31)).strftime("%Y-%m-%d")
        edge = (now - timedelta(days=30)).strftime("%Y-%m-%d")
        for name in (f"{old}.jsonl", f"{edge}.jsonl", "2026-11-26.jsonl"):
            (d / name).write_text("{}\n")
        self.assertEqual(telemetry.purge_old_feedback(now), 1)
        self.assertFalse((d / f"{old}.jsonl").exists())
        self.assertTrue((d / f"{edge}.jsonl").exists())


class FrontendPrivacyTests(unittest.TestCase):
    def test_privacy_notice_in_footer_and_panel(self) -> None:
        client = TestClient(app)
        html = client.get("/").text
        self.assertIn("Botti ei tallenna kysymyksiäsi", html)
        js = client.get("/app.js").text
        self.assertIn("poistetaan 30 vuorokauden kuluttua", js)
        self.assertIn('fetch("/feedback"', js)


if __name__ == "__main__":
    unittest.main()
