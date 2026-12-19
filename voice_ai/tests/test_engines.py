import httpx
import pytest
import respx

from voice_ai import engines
from voice_ai.engines import SttUnavailable, TtsUnavailable

AUDIO = b"RIFF" + b"\0" * 64
OK_SARVAM = {"transcript": "mera claim kya hai", "text": "mera claim kya hai"}
OK_GROQ = {"text": "my claim status"}


def route_all(mock, sarvam=None, groq=None):
    s = mock.post(engines.SARVAM_STT_URL)
    g = mock.post(engines.GROQ_STT_URL)
    if sarvam is not None:
        s.mock(sarvam)
    if groq is not None:
        g.mock(groq)
    return s, g


def resp(status=200, body=None):
    return httpx.Response(status, json=body if body is not None else {})


@pytest.fixture(autouse=True)
def no_local(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("local unavailable")
    monkeypatch.setattr(engines, "_local_transcribe", boom)


async def test_sarvam_first_when_key(mock, keys):
    s, g = route_all(mock, resp(200, OK_SARVAM), resp(200, OK_GROQ))
    r = await engines.transcribe(AUDIO, "a.webm", "hi")
    assert r["engine"].lower().startswith("sarvam")
    assert r["text"] == "mera claim kya hai"
    assert s.called and not g.called


async def test_sarvam_uses_codemix_mode(mock, keys):
    s, _ = route_all(mock, resp(200, OK_SARVAM), resp(200, OK_GROQ))
    await engines.transcribe(AUDIO, "a.webm", "hi")
    assert b"codemix" in s.calls.last.request.content


@pytest.mark.parametrize("status", [429, 402, 500, 502, 503])
async def test_falls_to_groq_on_sarvam_failure(mock, keys, status):
    s, g = route_all(mock, resp(status), resp(200, OK_GROQ))
    r = await engines.transcribe(AUDIO, "a.webm", "en")
    assert r["engine"].lower().startswith("groq")
    assert r["text"] == "my claim status"
    assert s.called and g.called


async def test_falls_to_groq_on_sarvam_timeout(mock, keys):
    s, g = route_all(mock, None, resp(200, OK_GROQ))
    s.mock(side_effect=httpx.ReadTimeout("slow"))
    r = await engines.transcribe(AUDIO, "a.webm", None)
    assert r["engine"].lower().startswith("groq")


async def test_skips_sarvam_without_key(mock, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_groq_SECRET456")
    s, g = route_all(mock, resp(200, OK_SARVAM), resp(200, OK_GROQ))
    r = await engines.transcribe(AUDIO, "a.webm", "en")
    assert not s.called and g.called
    assert r["engine"].lower().startswith("groq")


async def test_skips_groq_without_key_uses_local(mock, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "sk_sarvam_SECRET123")
    s, g = route_all(mock, resp(503), resp(200, OK_GROQ))
    monkeypatch.setattr(engines, "_local_transcribe", lambda *a, **k: "local text")
    r = await engines.transcribe(AUDIO, "a.webm", "en")
    assert not g.called
    assert r == {"text": "local text", "engine": r["engine"]} and "whisper" in r["engine"].lower()


async def test_no_keys_goes_local(mock, monkeypatch):
    s, g = route_all(mock, resp(200, OK_SARVAM), resp(200, OK_GROQ))
    monkeypatch.setattr(engines, "_local_transcribe", lambda *a, **k: "offline text")
    r = await engines.transcribe(AUDIO, "a.webm", None)
    assert r["text"] == "offline text" and not s.called and not g.called


async def test_all_fail_raises_typed_without_keys(mock, keys):
    route_all(mock, resp(500), resp(429))
    with pytest.raises(SttUnavailable) as ei:
        await engines.transcribe(AUDIO, "a.webm", "en")
    msg = str(ei.value) + repr(ei.value) + " ".join(ei.value.engines)
    for v in keys.values():
        assert v not in msg
    assert len(ei.value.engines) >= 2
    assert all(isinstance(n, str) for n in ei.value.engines)


async def test_auth_failure_401_also_falls_through_without_leak(mock, keys):
    route_all(mock, resp(401), resp(200, OK_GROQ))
    r = await engines.transcribe(AUDIO, "a.webm", "en")
    assert r["engine"].lower().startswith("groq")


async def test_empty_transcript_from_sarvam_falls_through(mock, keys):
    route_all(mock, resp(200, {"transcript": "", "text": ""}), resp(200, OK_GROQ))
    r = await engines.transcribe(AUDIO, "a.webm", "en")
    assert r["text"] == "my claim status"


async def test_keys_not_in_request_body_or_url(mock, keys):
    s, g = route_all(mock, resp(200, OK_SARVAM), resp(200, OK_GROQ))
    await engines.transcribe(AUDIO, "a.webm", "hi")
    for v in keys.values():
        assert v.encode() not in s.calls.last.request.content
        assert v not in str(s.calls.last.request.url)


async def test_timeouts_are_bounded(mock, keys, monkeypatch):
    seen = []
    orig = httpx.AsyncClient.__init__

    def spy(self, *a, **k):
        seen.append(k.get("timeout"))
        orig(self, *a, **k)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", spy)
    route_all(mock, resp(200, OK_SARVAM), resp(200, OK_GROQ))
    await engines.transcribe(AUDIO, "a.webm", "hi")
    assert seen and all(t is not None and t is not False for t in seen)


async def test_tts_returns_audio_bytes(mock, keys):
    import base64
    wav = b"RIFFfakewav"
    mock.post(engines.SARVAM_TTS_URL).mock(return_value=httpx.Response(200, content=wav, headers={"content-type": "audio/wav"}))
    audio, mime = await engines.synthesize("namaste", "hi-IN")
    assert isinstance(audio, (bytes, bytearray)) and len(audio) > 0
    assert mime.startswith("audio/")


@pytest.mark.parametrize("status", [429, 402, 500, 503])
async def test_tts_unavailable_on_failure(mock, keys, status):
    mock.post(engines.SARVAM_TTS_URL).mock(return_value=httpx.Response(status))
    with pytest.raises(TtsUnavailable):
        await engines.synthesize("hello", "en-IN")


async def test_tts_unavailable_without_key(mock):
    r = mock.post(engines.SARVAM_TTS_URL).mock(return_value=httpx.Response(200, content=b"x"))
    with pytest.raises(TtsUnavailable):
        await engines.synthesize("hello", "en-IN")
    assert not r.called


async def test_tts_timeout_is_unavailable(mock, keys):
    mock.post(engines.SARVAM_TTS_URL).mock(side_effect=httpx.ConnectTimeout("x"))
    with pytest.raises(TtsUnavailable):
        await engines.synthesize("hello", "en-IN")


async def test_local_stt_off_by_default(monkeypatch, keys, mock):
    """Deployed app uses hosted APIs only: without VOICE_LOCAL_STT=1 the local model is never tried."""
    monkeypatch.delenv("VOICE_LOCAL_STT", raising=False)
    called = []
    monkeypatch.setattr(engines, "_local_transcribe", lambda *a, **k: called.append(1) or "local")
    mock.post(engines.SARVAM_STT_URL).mock(return_value=httpx.Response(503))
    mock.post(engines.GROQ_STT_URL).mock(return_value=httpx.Response(429))
    with pytest.raises(engines.SttUnavailable) as e:
        await engines.transcribe(b"abc", "a.webm", None)
    assert not called
    assert any("faster-whisper" in n for n in e.value.engines)
    assert all(v not in " ".join(e.value.engines) for v in keys.values())


async def test_punctuation_only_transcript_falls_through(mock, keys):
    """A silent clip often comes back as '.': it is not speech, so the next engine is tried."""
    route_all(mock, resp(200, {"transcript": ".", "text": "."}), resp(200, OK_GROQ))
    r = await engines.transcribe(AUDIO, "a.webm", "en")
    assert r["text"] == "my claim status"


async def test_punctuation_only_from_every_engine_is_unavailable(mock, keys):
    route_all(mock, resp(200, {"transcript": ". ", "text": ". "}), resp(200, {"text": "..."}))
    with pytest.raises(engines.SttNoSpeech):
        await engines.transcribe(AUDIO, "a.webm", "en")


async def test_hallucinated_transcript_falls_through(mock, keys):
    """Silence or noise often comes back as 'Thank you.' from Whisper: it is not speech, so the next engine is tried."""
    route_all(mock, resp(200, {"transcript": "Thank you.", "text": "Thank you."}), resp(200, OK_GROQ))
    r = await engines.transcribe(AUDIO, "a.webm", "en")
    assert r["text"] == "my claim status"


async def test_hallucination_from_every_engine_is_unavailable(mock, keys):
    route_all(mock, resp(200, {"transcript": "Thanks for watching!", "text": "Thanks for watching!"}), resp(200, {"text": "you"}))
    with pytest.raises(engines.SttNoSpeech):
        await engines.transcribe(AUDIO, "a.webm", "en")
