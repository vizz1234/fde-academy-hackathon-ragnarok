"""WebSocket /voice/ws: live speech-to-text relay to Sarvam. The Sarvam socket is faked; no network."""
import asyncio
import json

import pytest

from voice_ai import realtime


class FakeUpstream:
    """Stands in for the Sarvam socket: says session.begin, a partial after audio, then final + session.end on 'end'."""

    def __init__(self, final_text="claim CL260001231 ka status"):
        self.q = asyncio.Queue()
        self.q.put_nowait(json.dumps({"event": "session.begin", "request_id": "r"}))
        self.sent = []
        self.closed = False
        self.final_text = final_text
        self._partial_sent = False

    async def send(self, data):
        self.sent.append(data)
        if isinstance(data, bytes) and not self._partial_sent:
            self._partial_sent = True
            await self.q.put(json.dumps({"event": "transcript.partial", "utterance_idx": 0, "text": "claim"}))
        if isinstance(data, str) and json.loads(data).get("event") == "end":
            await self.q.put(json.dumps({"event": "transcript.final", "utterance_idx": 0, "text": self.final_text}))
            await self.q.put(json.dumps({"event": "session.end", "audio_duration_s": 1.0}))

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.q.get()
        if item is None:
            raise StopAsyncIteration
        return item

    async def close(self):
        self.closed = True
        await self.q.put(None)


@pytest.fixture(autouse=True)
def _fresh():
    realtime._open.clear()
    realtime._starts.clear()


@pytest.fixture
def upstream(monkeypatch, keys):
    import websockets

    up = FakeUpstream()
    seen = {}

    async def fake_connect(url, **kw):
        seen["url"], seen["headers"] = url, kw.get("additional_headers")
        return up

    monkeypatch.setattr(websockets, "connect", fake_connect)
    up.seen = seen
    return up


def collect(ws):
    out = []
    while True:
        msg = json.loads(ws.receive_text())
        out.append(msg)
        if msg["type"] in ("end",) or (msg["type"] == "error" and msg.get("fatal")):
            return out


def test_relays_ready_partial_final_end(client, upstream):
    with client.websocket_connect("/voice/ws") as ws:
        assert json.loads(ws.receive_text()) == {"type": "ready"}
        ws.send_bytes(b"\x00" * 3200)
        assert json.loads(ws.receive_text()) == {"type": "partial", "text": "claim"}
        ws.send_text(json.dumps({"event": "end"}))
        rest = collect(ws)
    types = [m["type"] for m in rest]
    assert types == ["final", "end"]
    assert rest[0]["text"] == "claim CL-26-0001231 ka status"  # the ID normaliser runs on the final text
    assert upstream.closed


def test_audio_goes_upstream_and_url_is_auto_codemix(client, upstream):
    with client.websocket_connect("/voice/ws") as ws:
        ws.receive_text()
        ws.send_bytes(b"\x01" * 3200)
        ws.receive_text()
        ws.send_text(json.dumps({"event": "end"}))
        collect(ws)
    assert b"\x01" * 3200 in upstream.sent
    assert "language_code=auto" in upstream.seen["url"] and "mode=codemix" in upstream.seen["url"]
    assert "stream_type=fast" in upstream.seen["url"]


def test_oversized_frame_is_not_forwarded(client, upstream):
    with client.websocket_connect("/voice/ws") as ws:
        ws.receive_text()
        ws.send_bytes(b"\x02" * (realtime.MAX_FRAME + 1))
        ws.send_bytes(b"\x03" * 3200)
        ws.receive_text()  # partial triggered by the good frame
        ws.send_text(json.dumps({"event": "end"}))
        collect(ws)
    assert not any(isinstance(s, bytes) and s[:1] == b"\x02" for s in upstream.sent)
    assert any(isinstance(s, bytes) and s[:1] == b"\x03" for s in upstream.sent)


def test_no_key_reports_unavailable(client):
    with client.websocket_connect("/voice/ws") as ws:
        msg = json.loads(ws.receive_text())
    assert msg == {"type": "error", "code": "unavailable", "fatal": True}


def test_cross_origin_is_refused(client, upstream):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/voice/ws", headers={"origin": "https://evil.example", "host": "testserver"}):
            pass


def test_same_origin_is_allowed(client, upstream):
    with client.websocket_connect("/voice/ws", headers={"origin": "http://testserver", "host": "testserver"}) as ws:
        assert json.loads(ws.receive_text()) == {"type": "ready"}
        ws.send_text(json.dumps({"event": "end"}))
        collect(ws)


def test_upstream_open_failure_is_a_fatal_error_not_a_crash(client, monkeypatch, keys):
    import websockets

    async def boom(url, **kw):
        raise OSError("no route")

    monkeypatch.setattr(websockets, "connect", boom)
    with client.websocket_connect("/voice/ws") as ws:
        msg = json.loads(ws.receive_text())
    assert msg["type"] == "error" and msg["fatal"] is True


def test_too_many_concurrent_sessions_refused(client, upstream, monkeypatch):
    monkeypatch.setattr(realtime, "MAX_CONCURRENT", 0)
    with client.websocket_connect("/voice/ws") as ws:
        msg = json.loads(ws.receive_text())
    assert msg["code"] == "rate_limited"


def test_key_is_sent_only_as_upstream_header(client, upstream, keys):
    with client.websocket_connect("/voice/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"event": "end"}))
        collect(ws)
    assert upstream.seen["headers"] == {"api-subscription-key": keys["SARVAM_API_KEY"]}
    assert keys["SARVAM_API_KEY"] not in upstream.seen["url"]


def test_end_is_sent_upstream_once(client, upstream):
    with client.websocket_connect("/voice/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"event": "end"}))
        collect(ws)
    ends = [s for s in upstream.sent if isinstance(s, str) and json.loads(s).get("event") == "end"]
    assert len(ends) == 1


def test_audio_beyond_the_time_cap_is_not_forwarded(client, upstream, monkeypatch):
    monkeypatch.setattr(realtime, "MAX_AUDIO_BYTES", 6400)  # two 100 ms frames
    with client.websocket_connect("/voice/ws") as ws:
        ws.receive_text()
        for _ in range(6):
            ws.send_bytes(b"\x05" * 3200)
        ws.send_text(json.dumps({"event": "end"}))
        try:
            collect(ws)
        except Exception:
            pass
    assert sum(1 for s in upstream.sent if isinstance(s, bytes)) <= 3
