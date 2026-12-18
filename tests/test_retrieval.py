"""Testit: kyselylaajennus ja kontekstin valinta (lakipykälien etusija)."""

from __future__ import annotations

import unittest

from src.query_expansion import expand_query
from src.rag import RetrievedChunk, select_context


def chunk(cid: str, score: float, kind: str) -> RetrievedChunk:
    return RetrievedChunk(cid, "x", "Luku", 0 if kind == "law" else 1, "teksti", score, source_type=kind)


class QueryExpansionTests(unittest.TestCase):
    def test_repair_maps_to_maintenance(self) -> None:
        out = expand_query("Kenelle kuuluu ikkunoiden korjaus?")
        self.assertTrue(out.startswith("Kenelle kuuluu ikkunoiden korjaus?"))
        self.assertIn("kunnossapito", out)

    def test_renovation_maps_to_alteration_not_maintenance(self) -> None:
        out = expand_query("Pitääkö asunnon remontista ilmoittaa taloyhtiölle?")
        self.assertIn("muutostyö", out)
        self.assertNotIn("kunnossapito,", out)

    def test_board_meeting_not_expanded_to_general_meeting(self) -> None:
        out = expand_query("Kuinka usein hallituksen kokous pidetään?")
        self.assertNotIn("yhtiökokous", out)

    def test_unrelated_question_unchanged(self) -> None:
        self.assertEqual(expand_query("Mikä on Suomen pääkaupunki?"), "Mikä on Suomen pääkaupunki?")

    def test_no_duplicate_terms(self) -> None:
        out = expand_query("Kunnossapito: kenelle kuuluu korjaus?")
        self.assertEqual(out.count("kunnossapito,"), 0)


class SelectContextTests(unittest.TestCase):
    def test_takes_top_n(self) -> None:
        cands = [chunk(f"g{i}", 0.9 - i * 0.01, "guide") for i in range(10)]
        self.assertEqual([c.chunk_id for c in select_context(cands, 3, 0, 0.1)], ["g0", "g1", "g2"])

    def test_promotes_close_law_over_weakest_guides(self) -> None:
        cands = [chunk("g0", 0.70, "guide"), chunk("g1", 0.69, "guide"), chunk("g2", 0.68, "guide"),
                 chunk("l0", 0.65, "law"), chunk("l1", 0.64, "law")]
        out = [c.chunk_id for c in select_context(cands, 3, 2, 0.08)]
        self.assertEqual(out, ["g0", "l0", "l1"])

    def test_does_not_promote_distant_law(self) -> None:
        cands = [chunk("g0", 0.70, "guide"), chunk("g1", 0.69, "guide"), chunk("l0", 0.50, "law")]
        out = [c.chunk_id for c in select_context(cands, 2, 2, 0.08)]
        self.assertEqual(out, ["g0", "g1"])

    def test_empty(self) -> None:
        self.assertEqual(select_context([], 6, 2, 0.08), [])


if __name__ == "__main__":
    unittest.main()
