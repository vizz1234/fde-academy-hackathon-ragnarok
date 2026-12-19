import io
import math
import struct
import wave

import pytest

from voice_ai import engines, transcribe_file as tf

RATE = 8000


def make_wav(path, seconds, rate=RATE):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(seconds * rate))))
    return path


def dur(b):
    with wave.open(io.BytesIO(b)) as w:
        return w.getnframes() / w.getframerate()


def test_short_file_single_chunk(tmp_path):
    chunks = tf.split_wav(make_wav(tmp_path / "a.wav", 10))
    assert len(chunks) == 1 and abs(dur(chunks[0]) - 10) < 0.01


def test_80s_split_chunks_within_28s_and_cover_everything(tmp_path):
    chunks = tf.split_wav(make_wav(tmp_path / "a.wav", 80))
    assert len(chunks) == 3
    assert all(dur(c) <= 28.001 for c in chunks)
    # 1 s overlap: total length = 80 s + 2 overlaps
    assert abs(sum(dur(c) for c in chunks) - 82) < 0.05


def test_exact_boundary_has_no_empty_chunk(tmp_path):
    chunks = tf.split_wav(make_wav(tmp_path / "a.wav", 28))
    assert len(chunks) == 1


def test_chunks_are_valid_wavs_with_same_format(tmp_path):
    for c in tf.split_wav(make_wav(tmp_path / "a.wav", 60)):
        with wave.open(io.BytesIO(c)) as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)


def test_join_dedupes_boundary_words():
    out = tf.join_transcripts(["mera claim kal file hua tha", "file hua tha aur abhi pending hai"])
    assert out == "mera claim kal file hua tha aur abhi pending hai"


def test_join_ignores_case_and_punctuation_on_overlap():
    assert tf.join_transcripts(["status is open.", "Open, and pending"]) == "status is open. and pending"


def test_join_keeps_text_without_overlap_and_skips_empty():
    assert tf.join_transcripts(["one two", "", "three four"]) == "one two three four"


async def test_transcribe_file_uses_engine_per_chunk(tmp_path, monkeypatch):
    calls = []
    texts = iter(["a b c", "c d e", "e f g"])

    async def fake(audio, filename, language):
        calls.append((filename, language, dur(audio)))
        return {"text": next(texts), "engine": "fake"}
    monkeypatch.setattr(engines, "transcribe", fake)
    out = await tf.transcribe_file(make_wav(tmp_path / "a.wav", 80), "hi-IN")
    assert out == "a b c d e f g"
    assert len(calls) == 3 and all(c[1] == "hi-IN" and c[2] <= 28.001 for c in calls)


def test_cli_prints_transcript(tmp_path, monkeypatch, capsys):
    async def fake(audio, filename, language):
        return {"text": "hello there", "engine": "fake"}
    monkeypatch.setattr(engines, "transcribe", fake)
    monkeypatch.setattr(engines, "load_dotenv_keys", lambda *a, **k: None)
    assert tf.main([str(make_wav(tmp_path / "a.wav", 5))]) == 0
    assert capsys.readouterr().out.strip() == "hello there"
