import pytest
import respx
from fastapi.testclient import TestClient

from helpers import ASK, SECRET_KEYS  # noqa


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.setenv("VOICE_RATE_LIMIT", "0")   # most tests make hundreds of calls; test_ratelimit.py turns it on
    for k in ("SARVAM_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASK_URL", ASK)
    # Local faster-whisper is opt-in (deployed app = hosted APIs only). Tests of the full chain enable it;
    # test_engines.py::test_local_stt_off_by_default checks the default.
    monkeypatch.setenv("VOICE_LOCAL_STT", "1")


@pytest.fixture
def keys(monkeypatch):
    for k, v in SECRET_KEYS.items():
        monkeypatch.setenv(k, v)
    return SECRET_KEYS


@pytest.fixture
def mock():
    with respx.mock(assert_all_called=False) as m:
        yield m


@pytest.fixture
def client():
    from voice_ai.server import app
    return TestClient(app, raise_server_exceptions=False)
