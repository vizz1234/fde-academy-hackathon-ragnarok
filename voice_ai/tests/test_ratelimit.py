"""Per-client request limit on /voice/*: stops one visitor from using up the speech credit."""
import pytest

from voice_ai import ratelimit

BODY = {"text": "tell me a joke"}


@pytest.fixture(autouse=True)
def limit_on(monkeypatch):
    monkeypatch.setenv("VOICE_RATE_LIMIT", "5")
    ratelimit.reset()


def hit(client, n=1, headers=None):
    return [client.post("/voice/intent", json=BODY, headers=headers or {}).status_code for _ in range(n)]


def test_requests_over_the_limit_get_429_with_retry_after(client):
    codes = hit(client, 7)
    assert codes == [200] * 5 + [429] * 2
    r = client.post("/voice/intent", json=BODY)
    assert r.status_code == 429 and r.headers["retry-after"] and "Too many" in r.json()["detail"]


def test_the_voice_page_is_not_counted(client):
    for _ in range(10):
        assert client.get("/voice").status_code == 200
    assert hit(client, 5) == [200] * 5


def test_limit_zero_turns_it_off(client, monkeypatch):
    monkeypatch.setenv("VOICE_RATE_LIMIT", "0")
    assert hit(client, 20) == [200] * 20


def test_bad_setting_falls_back_to_the_default(client, monkeypatch):
    monkeypatch.setenv("VOICE_RATE_LIMIT", "lots")
    assert hit(client, 20) == [200] * 20          # default (90 a minute) is far above 20


def test_window_slides(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])
    assert hit(client, 5) == [200] * 5 and hit(client) == [429]
    now[0] += 61
    assert hit(client) == [200]


def test_forwarded_header_is_ignored_unless_proxy_is_trusted(client, monkeypatch):
    # a visitor cannot dodge the limit by inventing an address
    codes = [client.post("/voice/intent", json=BODY, headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code for i in range(7)]
    assert codes[-1] == 429
    ratelimit.reset()
    monkeypatch.setenv("VOICE_TRUST_PROXY", "1")      # behind Cloud Run: the last hop is the real client
    a = [client.post("/voice/intent", json=BODY, headers={"X-Forwarded-For": "1.1.1.1, 7.7.7.7"}).status_code for _ in range(6)]
    b = client.post("/voice/intent", json=BODY, headers={"X-Forwarded-For": "1.1.1.1, 8.8.8.8"}).status_code
    assert a[-1] == 429 and b == 200


def test_every_voice_post_is_limited(client):
    for path, body in (("/voice/tts", {"text": "hi"}), ("/voice/speech", {"answer": "ok"}), ("/voice/ask", {})):
        ratelimit.reset()
        codes = [client.post(path, json=body).status_code for _ in range(7)]
        assert codes[-1] == 429, path


def test_memory_is_bounded(monkeypatch):
    for i in range(ratelimit.MAX_CLIENTS + 50):
        ratelimit._hits[f"ip{i}"].append(0.0)
    ratelimit._trim(1000.0)
    assert len(ratelimit._hits) <= ratelimit.MAX_CLIENTS
