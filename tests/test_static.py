"""Tests for static frontend files."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from src.main import app


class StaticFrontendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_index_html_served(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Hallitusbotti", response.text)
        self.assertIn("noindex", response.text)

    def test_static_assets(self) -> None:
        for path in ("/style.css", "/app.js"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)

    def test_perustyyli(self) -> None:
        response = self.client.get("/")
        self.assertIn('data-theme="tekoaly"', response.text)
        self.assertIn("/perustyyli/perustyyli.css", response.text)
        self.assertEqual(self.client.get("/perustyyli/perustyyli.css").status_code, 200)
        self.assertEqual(self.client.get("/perustyyli/fontit/Archivo-Variable.woff2").status_code, 200)

    def test_chat_elements_present(self) -> None:
        response = self.client.get("/")
        for element_id in ("chat-form", "chat-input", "send-btn", "chat-messages", "status-banner", "status-text"):
            self.assertIn(f'id="{element_id}"', response.text)


if __name__ == "__main__":
    unittest.main()
