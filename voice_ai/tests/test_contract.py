import json

import httpx
import pytest

from helpers import ASK, voice_questions

QS = voice_questions()


def test_questions_file_loaded():
    assert len(QS) >= 40


@pytest.mark.parametrize("q", QS, ids=[q["id"] for q in QS])
def test_passthrough_fidelity(client, mock, q):
    reply = {
        "answer": f"Answer for {q['id']} costs ₹2,74,000 per 01_Policy_Wording_Private_Car_v4.pdf",
        "value": q["id"] + "-val",
        "sources": ["01_Policy_Wording_Private_Car_v4.pdf, clause C8", "database: claims"],
        "refused": q["id"].startswith("F"),
    }
    route = mock.post(ASK).mock(return_value=httpx.Response(200, json=reply))
    r = client.post("/voice/ask", json={"question": q["question"], "user": q["user"], "conversation_id": q.get("conversation_id")})
    assert r.status_code == 200
    j = r.json()
    assert j["value"] == reply["value"] and j["sources"] == reply["sources"] and j["refused"] == reply["refused"]
    assert j == reply
    sent = json.loads(route.calls.last.request.content)
    assert sent["question"] == q["question"][:2000] and sent["user"] == q["user"]


def test_numeric_and_null_values_preserved(client, mock):
    for v in (35970, 0, None, "not_found", "40%", False):
        mock.post(ASK).mock(return_value=httpx.Response(200, json={"answer": "a", "value": v, "sources": [], "refused": False}))
        r = client.post("/voice/ask", json={"question": "q", "user": {"id": "CU-10421", "role": "customer"}})
        assert r.json()["value"] == v and type(r.json()["value"]) is type(v)
