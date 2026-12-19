"""Session isolation and per-conversation answer reuse in `app.app.ask`."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

Q = "What depreciation applies to plastic parts under the version 4 policy wording?"


class SessionMemoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["APP_STATE_DIR"] = self.tmp.name
        import app as rag_svc

        self.svc = rag_svc
        self.svc.STATE.sessions.clear()
        self.svc.STATE.answer_memo.clear()
        self.calls = 0

        def fake_chat(prompt, system=None, max_tokens=0, temperature=0.0, json_mode=False):
            self.calls += 1
            return json.dumps({"answer": "Plastic parts are depreciated at 40 percent.", "value": "40", "sources": [], "refused": False})

        self.patch = mock.patch.object(self.svc.llm, "chat_text", fake_chat)
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.svc.STATE.sessions.clear()
        self.svc.STATE.answer_memo.clear()
        os.environ.pop("APP_STATE_DIR", None)
        self.tmp.cleanup()

    def ask(self, uid: str, role: str, conv: str, q: str = Q):
        req = self.svc.Ask(question=q, user={"id": uid, "role": role}, conversation_id=conv)
        return self.svc.ask(req, x_retrieval_mode=None, x_channel=None)

    def test_repeat_in_same_conversation_skips_the_model(self) -> None:
        first = self.ask("ST-031", "claims_manager", "c1")
        n = self.calls
        self.assertGreaterEqual(n, 1)
        second = self.ask("ST-031", "claims_manager", "c1", Q.upper() + "  ")
        self.assertEqual(self.calls, n, "a repeated question must not call the model again")
        self.assertEqual(first["answer"], second["answer"])
        self.assertNotEqual(first.get("trace_id"), second.get("trace_id"))

    def test_other_conversation_other_user_or_role_does_not_reuse(self) -> None:
        self.ask("ST-031", "claims_manager", "c1")
        n = self.calls
        self.ask("ST-031", "claims_manager", "c2")
        self.assertGreater(self.calls, n)
        n = self.calls
        self.ask("ST-003", "claims_executive", "c1")
        self.assertGreater(self.calls, n)
        n = self.calls
        self.ask("ST-031", "claims_executive", "c1")
        self.assertGreater(self.calls, n)

    def test_sessions_are_keyed_by_user_and_conversation(self) -> None:
        self.ask("ST-031", "claims_manager", "shared", "Status of claim CL-26-0001184?")
        keys = list(self.svc.STATE.sessions)
        self.assertTrue(keys and all(k.startswith("ST-031::") for k in keys), keys)
        # another user with the same conversation id must not inherit the claim
        self.assertEqual(self.svc.STATE.sessions.get("shared"), None)
        self.assertEqual(self.svc.STATE.sessions.get("ST-003::shared"), None)

    def test_no_conversation_id_is_never_memoised(self) -> None:
        self.ask("ST-031", "claims_manager", None)  # type: ignore[arg-type]
        n = self.calls
        self.ask("ST-031", "claims_manager", None)  # type: ignore[arg-type]
        self.assertGreater(self.calls, n)


if __name__ == "__main__":
    unittest.main()
