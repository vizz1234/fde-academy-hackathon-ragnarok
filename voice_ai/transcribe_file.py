"""Transcribe a long PCM WAV by cutting it into <= 28 s chunks (Sarvam REST limit is 30 s).

    python voice_ai/transcribe_file.py PATH.wav [--language hi-IN]

Chunks overlap by 1 s so no word is cut in half; repeated words at a boundary are dropped when joining.
Used for scenario E5 (helpline recording, about 80 s). Prints the joined transcript to stdout only.
"""
import argparse
import asyncio
import io
import re
import sys
import wave
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voice_ai import engines  # noqa: E402

CHUNK_S = 28
OVERLAP_S = 1
MAX_DEDUPE_WORDS = 8


def split_wav(path, chunk_s: float = CHUNK_S, overlap_s: float = OVERLAP_S) -> list:
    """Return a list of in-memory WAV files (bytes), each at most chunk_s seconds."""
    with wave.open(str(path), "rb") as w:
        params = w.getparams()
        rate, total = w.getframerate(), w.getnframes()
        size = int(chunk_s * rate)
        step = max(1, size - int(overlap_s * rate))
        chunks, start = [], 0
        while True:
            w.setpos(start)
            frames = w.readframes(min(size, total - start))
            buf = io.BytesIO()
            with wave.open(buf, "wb") as out:
                out.setnchannels(params.nchannels)
                out.setsampwidth(params.sampwidth)
                out.setframerate(rate)
                out.writeframes(frames)
            chunks.append(buf.getvalue())
            if start + size >= total:
                break
            start += step
    return chunks


def _norm(word: str) -> str:
    return re.sub(r"[^\w]", "", word, flags=re.UNICODE).lower()


def join_transcripts(parts: list) -> str:
    """Join chunk transcripts, removing words repeated across the 1 s overlap."""
    words: list = []
    for part in parts:
        new = (part or "").split()
        if not new:
            continue
        k = min(MAX_DEDUPE_WORDS, len(words), len(new))
        while k > 0:
            if [_norm(w) for w in words[-k:]] == [_norm(w) for w in new[:k]] and all(_norm(w) for w in new[:k]):
                break
            k -= 1
        words.extend(new[k:])
    return " ".join(words)


async def transcribe_file(path, language=None) -> str:
    texts = []
    for i, chunk in enumerate(split_wav(path)):
        res = await engines.transcribe(chunk, f"chunk_{i:02d}.wav", language)
        texts.append(res["text"])
    return join_transcripts(texts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("wav")
    ap.add_argument("--language", default=None, help="BCP-47 hint such as hi-IN; omit to auto-detect")
    a = ap.parse_args(argv)
    engines.load_dotenv_keys()
    try:
        text = asyncio.run(transcribe_file(a.wav, a.language))
    except engines.SttUnavailable as e:
        print("speech-to-text unavailable: " + ", ".join(e.engines), file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
