"""The voice router is mounted in the main app and points at the app's own /ask."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
temporary = tempfile.TemporaryDirectory()
os.environ["APP_STATE_DIR"] = temporary.name
from backend.main import app
from fastapi.testclient import TestClient


class VoiceMountTests(unittest.TestCase):
    def test_voice_routes_present(self):
        paths = set(app.openapi()["paths"])
        for p in ("/voice", "/voice/stt", "/voice/ask", "/voice/tts", "/voice/speakable"):
            self.assertIn(p, paths)

    def test_ask_url_defaults_to_own_ask(self):
        self.assertTrue(os.environ["ASK_URL"].endswith("/ask"))

    def test_voice_page_and_core_still_work(self):
        c = TestClient(app)
        self.assertEqual(c.get("/voice").status_code, 200)
        self.assertEqual(c.get("/health").status_code, 200)

    def test_voice_rejects_bad_ask_payload(self):
        r = TestClient(app).post("/voice/ask", json={"question": ""})
        self.assertIn(r.status_code, (400, 422))


if __name__ == "__main__":
    unittest.main()
