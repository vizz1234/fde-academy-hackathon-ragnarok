import httpx
import pytest

from voice_ai import engines
from voice_ai.engines import SttUnavailable, TtsUnavailable
from helpers import ASK

REPLY = {"answer": "You must report within 48 hours.", "value": "48 hours",
         "sources": ["01_Policy_Wording_Private_Car_v4.pdf, clause F1"], "refused": False}
USER = {"id": "ST-003", "role": "claims_executive"}


def ask(client, **over):
    body = {"question": "How soon?", "user": USER, "conversation_id": "c-1"}
    body.update(over)
    return client.post("/voice/ask", json=body)


def stub_ask(mock, reply=REPLY, status=200):
    return mock.post(ASK).mock(return_value=httpx.Response(status, json=reply))


def test_page_served(client):
    r = client.get("/voice")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]


# ---- /voice/stt
def stt(client, data=b"abc", name="s.webm", ctype="audio/webm", lang=""):
    return client.post("/voice/stt", files={"audio": (name, data, ctype)}, data={"language": lang})


def test_stt_empty_400(client):
    assert stt(client, b"").status_code == 400


def test_stt_too_large_413(client):
    assert stt(client, b"0" * (10 * 1024 * 1024 + 1)).status_code == 413


def test_stt_bad_type_415(client):
    assert stt(client, b"MZ\x90", "evil.exe", "application/x-msdownload").status_code == 415
    assert stt(client, b"<html>", "x.html", "text/html").status_code == 415


@pytest.mark.parametrize("name,ctype", [("a.webm", "audio/webm"), ("a.wav", "audio/wav"), ("a.mp3", "audio/mpeg"), ("a.ogg", "audio/ogg"), ("a.m4a", "audio/mp4")])
def test_stt_accepts_audio_types(client, monkeypatch, name, ctype):
    async def fake(audio, filename, language):
        return {"text": "hello", "engine": "sarvam"}
    monkeypatch.setattr(engines, "transcribe", fake)
    r = stt(client, b"abc", name, ctype)
    assert r.status_code == 200 and r.json()["text"] == "hello"


def test_stt_passes_language_primary_subtag(client, monkeypatch):
    got = {}

    async def fake(audio, filename, language):
        got["l"] = language
        return {"text": "x", "engine": "sarvam"}
    monkeypatch.setattr(engines, "transcribe", fake)
    stt(client, lang="hi-IN")
    assert got["l"] in ("hi", "hi-IN")
    stt(client, lang="")
    assert got["l"] in (None, "")


def test_stt_failure_503_no_secrets(client, monkeypatch, keys):
    async def fake(audio, filename, language):
        raise SttUnavailable(["sarvam", "groq"])
    monkeypatch.setattr(engines, "transcribe", fake)
    r = stt(client)
    assert r.status_code == 503
    for v in keys.values():
        assert v not in r.text


def test_stt_unexpected_error_is_503_not_traceback(client, monkeypatch, keys):
    async def fake(audio, filename, language):
        raise RuntimeError("boom " + keys["GROQ_API_KEY"])
    monkeypatch.setattr(engines, "transcribe", fake)
    r = stt(client)
    assert r.status_code in (500, 503)
    assert keys["GROQ_API_KEY"] not in r.text and "Traceback" not in r.text


# ---- /voice/ask
def test_ask_passthrough_unchanged(client, mock):
    stub_ask(mock)
    r = ask(client)
    assert r.status_code == 200 and r.json() == REPLY


def test_ask_forwards_exact_body(client, mock):
    route = stub_ask(mock)
    ask(client)
    import json
    sent = json.loads(route.calls.last.request.content)
    assert sent == {"question": "How soon?", "user": USER, "conversation_id": "c-1"}


def test_ask_empty_question_400(client, mock):
    route = stub_ask(mock)
    assert ask(client, question="   ").status_code == 400
    assert ask(client, question="").status_code == 400
    assert not route.called


def test_ask_truncates_2000(client, mock):
    import json
    route = stub_ask(mock)
    ask(client, question="q" * 5000)
    assert len(json.loads(route.calls.last.request.content)["question"]) == 2000


@pytest.mark.parametrize("role", ["admin", "", "CUSTOMER", None, "root"])
def test_ask_bad_role_400(client, mock, role):
    route = stub_ask(mock)
    assert ask(client, user={"id": "x", "role": role}).status_code == 400
    assert not route.called


def test_ask_missing_user_400(client, mock):
    stub_ask(mock)
    assert client.post("/voice/ask", json={"question": "hi"}).status_code == 400


@pytest.mark.parametrize("role", ["customer", "claims_executive", "claims_manager"])
def test_ask_valid_roles(client, mock, role):
    stub_ask(mock)
    uid = "CU-10421" if role == "customer" else "ST-003"  # ids must match their role (EC-74)
    assert ask(client, user={"id": uid, "role": role}).status_code == 200


def test_ask_unreachable_502(client, mock):
    mock.post(ASK).mock(side_effect=httpx.ConnectError("nope"))
    r = ask(client)
    assert r.status_code == 502 and "/ask" in r.text


def test_ask_timeout_502(client, mock):
    mock.post(ASK).mock(side_effect=httpx.ReadTimeout("slow"))
    assert ask(client).status_code == 502


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_ask_upstream_5xx_502(client, mock, status):
    mock.post(ASK).mock(return_value=httpx.Response(status, text="err"))
    assert ask(client).status_code == 502


def test_ask_non_json_502(client, mock):
    mock.post(ASK).mock(return_value=httpx.Response(200, text="<html>oops</html>"))
    r = ask(client)
    assert r.status_code == 502 and "oops" not in r.text


def test_ask_conversation_id_preserved(client, mock):
    import json
    route = stub_ask(mock)
    ask(client, conversation_id="c-77")
    ask(client, conversation_id="c-77", question="and the second?")
    ids = [json.loads(c.request.content)["conversation_id"] for c in route.calls]
    assert ids == ["c-77", "c-77"]


def test_ask_url_read_at_call_time(client, mock, monkeypatch):
    other = "http://other.test/ask"
    route = mock.post(other).mock(return_value=httpx.Response(200, json=REPLY))
    monkeypatch.setenv("ASK_URL", other)
    assert ask(client).status_code == 200 and route.called


def test_ask_error_does_not_leak_keys(client, mock, keys):
    mock.post(ASK).mock(return_value=httpx.Response(500, text=keys["SARVAM_API_KEY"]))
    r = ask(client)
    for v in keys.values():
        assert v not in r.text


# ---- /voice/tts and /voice/speakable
def test_tts_returns_audio(client, monkeypatch):
    async def fake(text, lang):
        return b"RIFFxxxx", "audio/wav"
    monkeypatch.setattr(engines, "synthesize", fake)
    r = client.post("/voice/tts", json={"text": "namaste", "lang": "hi-IN"})
    assert r.status_code == 200 and r.headers["content-type"].split(";")[0] in ("audio/wav", "audio/mpeg")
    assert r.content == b"RIFFxxxx"


def test_tts_503_when_no_engine(client, monkeypatch, keys):
    async def fake(text, lang):
        raise TtsUnavailable("none")
    monkeypatch.setattr(engines, "synthesize", fake)
    r = client.post("/voice/tts", json={"text": "hello", "lang": "en-IN"})
    assert r.status_code == 503
    for v in keys.values():
        assert v not in r.text


def test_tts_empty_text_400(client):
    assert client.post("/voice/tts", json={"text": "  ", "lang": "en-IN"}).status_code == 400


def test_tts_speaks_speakable_text_not_raw(client, monkeypatch):
    seen = {}

    async def fake(text, lang):
        seen["t"] = text
        return b"x", "audio/wav"
    monkeypatch.setattr(engines, "synthesize", fake)
    client.post("/voice/tts", json={"text": "See 01_Policy_Wording_Private_Car_v4.pdf for Rs 35,970", "lang": "en-IN"})
    assert ".pdf" not in seen["t"] and "rupees" in seen["t"].lower()


def test_speakable_endpoint(client):
    r = client.post("/voice/speakable", json={"text": "Pay ₹2,74,000 per 01_Policy_Wording_Private_Car_v4.pdf", "lang": "en-IN"})
    assert r.status_code == 200
    j = r.json()
    assert "rupees" in j["speech"].lower() and ".pdf" not in j["speech"]


def test_speakable_endpoint_with_sources(client):
    r = client.post("/voice/speakable", json={"text": "ok", "sources": ["a.pdf, c1", "a.pdf, c1", "db"]})
    assert r.status_code == 200 and r.json()["sources"] == ["a.pdf, c1", "db"]


def test_stt_normalises_ids_in_the_transcript(client, monkeypatch):
    async def fake(audio, filename, language):
        return {"text": "status of claim CL260001184 at G 114", "engine": "sarvam"}
    monkeypatch.setattr(engines, "transcribe", fake)
    r = stt(client)
    assert r.status_code == 200
    assert r.json()["text"] == "status of claim CL-26-0001184 at G-114"


def test_stt_fixes_nil_dep_mishearing(client, monkeypatch):
    async def fake(audio, filename, language):
        return {"text": "agar nil depth hai", "engine": "sarvam"}
    monkeypatch.setattr(engines, "transcribe", fake)
    assert stt(client).json()["text"] == "agar Nil Dep hai"


def test_page_is_hands_free(client):
    """One tap starts listening, silence ends it, the question is sent, the reply is spoken, then it listens again."""
    html = client.get("/voice").text
    for needle in ("watchSilence", "SILENCE_MS", "listenAgain", 'id="conv"', 'id="auto" checked'):
        assert needle in html


# ---- human-like conversation: a spoken acknowledgement while the answer is being worked out
def test_ack_returns_audio_and_is_cached(client, monkeypatch):
    from voice_ai import router
    router._ACK_CACHE.clear()
    calls = []

    async def fake(text, lang):
        calls.append(text)
        return b"AUDIO", "audio/mpeg"
    monkeypatch.setattr(engines, "synthesize", fake)
    r1 = client.get("/voice/ack?lang=en-IN&n=0")
    r2 = client.get("/voice/ack?lang=en-IN&n=0")
    assert r1.status_code == 200 and r1.content == b"AUDIO" and r2.content == b"AUDIO"
    assert len(calls) == 1                      # the second request came from the cache, no second TTS charge


def test_ack_phrases_are_fixed_and_safe(client, monkeypatch):
    from voice_ai import router
    router._ACK_CACHE.clear()
    seen = []

    async def fake(text, lang):
        seen.append((text, lang))
        return b"x", "audio/mpeg"
    monkeypatch.setattr(engines, "synthesize", fake)
    client.get("/voice/ack?lang=hi-IN&n=1")
    client.get("/voice/ack?lang=xx&n=999")     # unknown language and index fall back, never an error
    assert all(t and len(t) < 60 and not any(c.isdigit() for c in t) for t, _ in seen)
    assert seen[0][1] == "hi-IN" and seen[1][1] == "en-IN"


def test_ack_unavailable_is_204_not_error(client, monkeypatch):
    from voice_ai import router
    router._ACK_CACHE.clear()

    async def boom(text, lang):
        raise engines.TtsUnavailable("down")
    monkeypatch.setattr(engines, "synthesize", boom)
    assert client.get("/voice/ack?lang=en-IN&n=0").status_code == 204


def test_long_answers_are_not_clipped_to_a_few_sentences():
    from voice_ai.speech_text import to_speakable
    text = " ".join(f"Sentence number {i} explains one more step of the calculation." for i in range(20))
    spoken = to_speakable(text, "en-IN")
    assert len(spoken) > 900 and spoken.count("Sentence") >= 14


def test_page_plays_an_acknowledgement_for_voice_questions(client):
    html = client.get("/voice").text
    assert "playAck" in html and "/ack?lang=" in html


def test_page_supports_interrupting_the_assistant(client):
    """While the assistant speaks the page watches the mic and stops speaking when the person starts talking."""
    html = client.get("/voice").text
    for needle in ("startBargeIn", "interrupt()", "BARGE_MS", "echoCancellation: true"):
        assert needle in html


def test_page_ignores_echo_and_false_interruptions(client):
    html = client.get("/voice").text
    for needle in ("looksLikeEcho", "resumeAfterFalseTrigger"):
        assert needle in html


def test_page_speaks_the_conversational_wording_but_shows_the_original(client):
    html = client.get("/voice").text
    assert "spokenFor" in html and "/speech" in html


# ---- /voice/intent: small talk never reaches /ask
def test_intent_answers_smalltalk_locally(client):
    r = client.post("/voice/intent", json={"text": "Can you hear me?"})
    assert r.status_code == 200
    j = r.json()
    assert j["kind"] == "smalltalk" and "hear you" in j["reply"].lower() and j["end"] is False


def test_intent_sends_real_questions_on(client):
    r = client.post("/voice/intent", json={"text": "What is the status of claim CL-26-0004802?"})
    assert r.status_code == 200 and r.json() == {"kind": "query"}


@pytest.mark.parametrize("body", [{}, {"text": 5}, {"text": None}])
def test_intent_bad_payload_is_silent_not_an_error(client, body):
    r = client.post("/voice/intent", json=body)
    assert r.status_code == 200 and r.json()["kind"] == "silent"


def test_intent_random_talk_never_reaches_ask(client):
    for text in ("okay stop it", "tell me a joke", "and the", "how are you"):
        assert client.post("/voice/intent", json={"text": text}).json()["kind"] != "query"


def test_intent_follow_up_needs_a_previous_insurance_question(client):
    assert client.post("/voice/intent", json={"text": "why?"}).json()["kind"] != "query"
    assert client.post("/voice/intent", json={"text": "why?", "after_query": True}).json()["kind"] == "query"
