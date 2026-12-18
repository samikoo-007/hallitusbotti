"""Tests for system prompts."""

from __future__ import annotations

import unittest

from src.prompts import SYSTEM_PROMPT


class PromptTests(unittest.TestCase):
    def test_procedural_how_to_guidance_present(self) -> None:
        self.assertIn("kuinka toimin", SYSTEM_PROMPT.lower())
        self.assertIn("numeroituina askelina", SYSTEM_PROMPT.lower())


if __name__ == "__main__":
    unittest.main()
