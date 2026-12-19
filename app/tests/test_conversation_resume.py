"""A returning user can reload a past conversation; nobody can read another user's."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

from fastapi.testclient import TestClient

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

CONV = "11111111-2222-3333-4444-555555555555"


class ConversationResumeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["APP_STATE_DIR"] = self.tmp.name
        os.environ["LLM_MOCK"] = "1"
        from backend import config, memory
        from backend.main import app as workspace_app

        config.STATE_DIR = Path(self.tmp.name)
        self.memory = memory
        self.client = TestClient(workspace_app)

    def tearDown(self) -> None:
        os.environ.pop("LLM_MOCK", None)
        os.environ.pop("APP_STATE_DIR", None)
        self.tmp.cleanup()

    def get(self, path: str, uid: str):
        return self.client.get(path, headers={"X-User-ID": uid})

    def test_history_returns_own_turns_in_order(self) -> None:
        self.memory.record_turn(CONV, "CU-11738", "status of CL-26-0001184?", "Settled.", "CL-26-0001184")
        self.memory.record_turn(CONV, "CU-11738", "what was paid?", "Rs 12,000.", "CL-26-0001184")
        r = self.get(f"/api/conversations/{CONV}", "CU-11738")
        self.assertEqual(r.status_code, 200)
        turns = r.json()["turns"]
        self.assertEqual([t["question"] for t in turns], ["status of CL-26-0001184?", "what was paid?"])
        self.assertEqual(turns[1]["answer"], "Rs 12,000.")

    def test_another_user_gets_nothing_for_the_same_conversation_id(self) -> None:
        self.memory.record_turn(CONV, "CU-11738", "private question", "private answer", None)
        for other in ("CU-12200", "ST-003", "ST-031"):
            r = self.get(f"/api/conversations/{CONV}", other)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["turns"], [], other)

    def test_latest_is_per_user(self) -> None:
        self.memory.record_turn(CONV, "CU-11738", "q1", "a1", None)
        self.memory.record_turn("99999999-aaaa-bbbb-cccc-dddddddddddd", "ST-031", "q2", "a2", None)
        mine = self.get("/api/conversations/latest", "CU-11738").json()
        self.assertEqual(mine["conversation_id"], CONV)
        self.assertEqual([t["question"] for t in mine["turns"]], ["q1"])
        none = self.get("/api/conversations/latest", "CU-12200").json()
        self.assertIsNone(none["conversation_id"])
        self.assertEqual(none["turns"], [])

    def test_bad_identity_and_bad_id_are_rejected(self) -> None:
        self.assertEqual(self.get(f"/api/conversations/{CONV}", "hacker").status_code, 400)
        self.assertEqual(self.get("/api/conversations/x'%20OR%201=1", "CU-11738").status_code, 400)


if __name__ == "__main__":
    unittest.main()
