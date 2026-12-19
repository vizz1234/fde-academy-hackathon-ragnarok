"""Cached multimodal OpenRouter client (Text, Vision, Audio) with automatic fallback & SQLite disk cache."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from typing import Any

# Load app/.env or parent .env without overriding existing env vars
for _env_candidate in [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"),
]:
    if os.path.exists(_env_candidate):
        with open(_env_candidate, encoding="utf-8-sig") as _f:
            for _line in _f:
                _k, _eq, _v = _line.strip().partition("=")
                if _eq and not _k.startswith("#") and _v.strip():
                    os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")
os.makedirs(CACHE_DIR, exist_ok=True)
CACHE_DB = os.path.join(CACHE_DIR, "llm_cache.sqlite3")
_CACHE_LOCK = threading.Lock()
_CALL_META = threading.local()


def get_last_call_meta() -> dict[str, Any]:
    return getattr(_CALL_META, "last", {"model": "none", "cached": False, "fallback_hops": 0, "latency_ms": 0.0})

DEFAULT_TEXT_CHAIN = [
    ("https://openrouter.ai/api/v1", "google/gemma-4-26b-a4b-it:free", "OPENROUTER_API_KEY"),
    ("https://openrouter.ai/api/v1", "nvidia/nemotron-3.5-lightning:free", "OPENROUTER_API_KEY"),
    ("https://openrouter.ai/api/v1", "nvidia/nemotron-3-ultra-550b-a55b:free", "OPENROUTER_API_KEY"),
    ("https://openrouter.ai/api/v1", "google/gemma-4-26b-a4b-it", "OPENROUTER_API_KEY"),
]

DEFAULT_VISION_CHAIN = [
    ("https://openrouter.ai/api/v1", os.environ.get("VISION_MODEL", "nvidia/nemotron-3.5-super-vl:free"), "OPENROUTER_API_KEY"),
    ("https://openrouter.ai/api/v1", "google/gemma-4-26b-a4b-it:free", "OPENROUTER_API_KEY"),
    ("https://openrouter.ai/api/v1", "google/gemma-4-31b-it:free", "OPENROUTER_API_KEY"),
]

DEFAULT_AUDIO_CHAIN = [
    ("https://openrouter.ai/api/v1", os.environ.get("AUDIO_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"), "OPENROUTER_API_KEY"),
]


def _init_cache() -> None:
    with _CACHE_LOCK:
        conn = sqlite3.connect(CACHE_DB)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS cache ("
            "cache_key TEXT PRIMARY KEY, kind TEXT, model TEXT, response TEXT, created_at REAL)"
        )
        conn.commit()
        conn.close()


_init_cache()


def cache_get(cache_key: str) -> str | None:
    if os.environ.get("LLM_NO_CACHE"):
        return None
    with _CACHE_LOCK:
        conn = sqlite3.connect(CACHE_DB)
        row = conn.execute("SELECT response FROM cache WHERE cache_key = ?", (cache_key,)).fetchone()
        conn.close()
        return row[0] if row else None


def cache_put(cache_key: str, kind: str, model: str, response: str) -> None:
    if not response:
        return
    with _CACHE_LOCK:
        conn = sqlite3.connect(CACHE_DB)
        conn.execute(
            "INSERT OR REPLACE INTO cache (cache_key, kind, model, response, created_at) VALUES (?, ?, ?, ?, ?)",
            (cache_key, kind, model, response, time.time()),
        )
        conn.commit()
        conn.close()


def _parse_chain_env() -> list[tuple[str, str, str]]:
    raw = os.environ.get("LLM_CHAIN", "")
    parsed = [tuple(m.split("|")) for m in raw.split(",") if m.count("|") == 2]
    return parsed or DEFAULT_TEXT_CHAIN  # type: ignore[return-value]


def _post_chat(
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout: int = 35,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key or 'none'}",
        "HTTP-Referer": "https://lanesure-claims.local",
        "X-Title": "LaneSure-RAGnarok",
        # Groq's Cloudflare front blocks urllib's default "Python-urllib" agent (HTTP 403, error code 1010)
        "User-Agent": "LaneSure-RAGnarok/1.0",
    }
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    msg = data["choices"][0]["message"]
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return (content or "").strip()


def chat_text(
    prompt: str,
    system: str | None = None,
    max_tokens: int = 1600,
    temperature: float = 0.0,
    json_mode: bool = False,
) -> str:
    t0 = time.perf_counter()
    if os.environ.get("LLM_MOCK"):
        _CALL_META.last = {"model": "mock", "cached": False, "fallback_hops": 0, "latency_ms": 0.1, "prompt_chars": len(prompt)}
        return '{"answer": "MOCK", "value": null}' if json_mode else "MOCK"

    key_hash = hashlib.sha256(f"text_v2|{system or ''}|{json_mode}|{prompt}".encode("utf-8")).hexdigest()
    cached = cache_get(key_hash)
    if cached is not None:
        _CALL_META.last = {
            "model": "sqlite_cache",
            "cached": True,
            "fallback_hops": 0,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "prompt_chars": len(prompt),
        }
        return cached

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    errors = []
    for hop_idx, (base_url, model, key_env) in enumerate(_parse_chain_env()):
        api_key = os.environ.get(key_env, "")
        if key_env != "NONE" and not api_key:
            continue
        # Ensure generous max_tokens >= 1600 for OpenRouter :free reasoning models so thinking tokens never truncate content!
        eff_max_tokens = max(max_tokens, 1600) if "openrouter.ai" in base_url else max_tokens
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": eff_max_tokens,
            "temperature": temperature,
        }
        if "openrouter.ai" in base_url and "nemotron" in model:
            payload["reasoning"] = {"effort": "low"}
        if json_mode and "openrouter.ai" not in base_url:
            payload["response_format"] = {"type": "json_object"}
        try:
            out = _post_chat(base_url, api_key, payload, timeout=22)
            if out:
                cache_put(key_hash, "text", model, out)
                _CALL_META.last = {
                    "model": model,
                    "cached": False,
                    "fallback_hops": hop_idx,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "prompt_chars": len(prompt),
                }
                return out
            errors.append(f"{model}: empty")
        except urllib.error.HTTPError as e:
            errors.append(f"{model}: HTTP {e.code}")
            if e.code == 429:
                time.sleep(1.0)
        except Exception as e:
            errors.append(f"{model}: {type(e).__name__}")
    raise RuntimeError("All text models failed: " + "; ".join(errors))


def analyze_image_bytes(img_bytes: bytes, mime_type: str, instruction: str) -> str:
    img_sha = hashlib.sha256(img_bytes).hexdigest()
    key_hash = hashlib.sha256(f"vision_v1|{img_sha}|{instruction}".encode("utf-8")).hexdigest()
    cached = cache_get(key_hash)
    if cached is not None:
        return cached

    b64 = base64.b64encode(img_bytes).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": instruction},
                {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
            ],
        }
    ]
    errors = []
    for base_url, model, key_env in DEFAULT_VISION_CHAIN:
        api_key = os.environ.get(key_env, "")
        if not api_key:
            continue
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": 1400,
            "temperature": 0.0,
            "reasoning": {"effort": "low"},
        }
        try:
            out = _post_chat(base_url, api_key, payload, timeout=50)
            if out:
                cache_put(key_hash, "vision", model, out)
                return out
            errors.append(f"{model}: empty")
        except Exception as e:
            errors.append(f"{model}: {type(e).__name__}: {e}")
    raise RuntimeError("All vision models failed: " + "; ".join(errors))


def transcribe_wav_bytes(wav_bytes: bytes, instruction: str) -> str:
    wav_sha = hashlib.sha256(wav_bytes).hexdigest()
    key_hash = hashlib.sha256(f"audio_v1|{wav_sha}|{instruction}".encode("utf-8")).hexdigest()
    cached = cache_get(key_hash)
    if cached is not None:
        return cached

    b64 = base64.b64encode(wav_bytes).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": instruction},
                {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}},
            ],
        }
    ]
    errors = []
    for base_url, model, key_env in DEFAULT_AUDIO_CHAIN:
        api_key = os.environ.get(key_env, "")
        if not api_key:
            continue
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": 1600,
            "temperature": 0.0,
            "reasoning": {"effort": "low"},
        }
        try:
            out = _post_chat(base_url, api_key, payload, timeout=60)
            if out:
                cache_put(key_hash, "audio", model, out)
                return out
            errors.append(f"{model}: empty")
        except Exception as e:
            errors.append(f"{model}: {type(e).__name__}: {e}")
    raise RuntimeError("All audio models failed: " + "; ".join(errors))
