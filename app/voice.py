"""Voice layer with local Whisper, optional cloud STT, Edge TTS, and keyed Sarvam TTS."""

from __future__ import annotations

import asyncio
import atexit
from collections import OrderedDict
from collections.abc import AsyncIterator
import os
import threading
import wave
import base64
import ctypes
import io
import json
import logging
import re
import select
import subprocess
import time
from pathlib import Path
from typing import Any

import edge_tts
import httpx
import numpy as np

from app.budget import remaining, turn_budget
from app.speech_style import UNIT_WORDS as _SPOKEN_UNIT_WORD, CURRENCY_WORDS as _SPOKEN_CURRENCY_WORD
from app.config import BASE_DIR, GEMINI_FALLBACK_MODELS, INDICF5_LANGUAGES, canonical_language, get_voice_config, runtime_config
from app.indic_numbers import prepare_text_for_indicf5, prepare_spoken_numbers, _LETTER_PHONETICS
from app.tts_voices import INDICF5_MODELS, f5_languages, reference_pair, selected_voice

_WHISPER_MODEL: Any = None
_WHISPER_DEVICE_USED: str = "uninitialized"
_GEMINI_STT_COOLDOWN_UNTIL: float = 0.0
_CUDA_LIBS_PRELOADED: bool = False
_REAL_ASYNC_CLIENT = httpx.AsyncClient
_REAL_EDGE_COMMUNICATE = edge_tts.Communicate
_SARVAM_TTS_CLIENT: httpx.AsyncClient | None = None
_TTS_CACHE: OrderedDict[tuple[str, str, str, str], tuple[bytes, str, str]] = OrderedDict()
_TTS_CACHE_MAX = 128
_INDICF5_LOCK = threading.Lock()
_INDICF5_PROC: subprocess.Popen[str] | None = None
_INDICF5_LAST_ERROR: str | None = None
_INDICF5_MODEL_SOURCE: str | None = None

INDICF5_PROMPTS_DIR = BASE_DIR / "assets" / "indicf5_prompts"
INDICF5_WORKER_SCRIPT = BASE_DIR / "scripts" / "indicf5_worker.py"


def _shutdown_indicf5_worker() -> None:
    global _INDICF5_PROC, _INDICF5_MODEL_SOURCE
    proc = _INDICF5_PROC
    _INDICF5_PROC = None
    _INDICF5_MODEL_SOURCE = None
    if proc and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


atexit.register(_shutdown_indicf5_worker)


def release_unused_local_tts(provider: str) -> None:
    """Keep only the selected local TTS model resident in GPU memory."""
    if provider not in {"hybrid", "indicf5"}:
        _shutdown_indicf5_worker()


def indicf5_status() -> dict[str, Any]:
    """Report local IndicF5 GPU runtime, prompt, and cached Hugging Face weight status."""
    py_path = Path(runtime_config.indicf5_python)
    hf_cache = Path(os.getenv("HF_HOME") or (Path.home() / ".cache" / "huggingface")) / "hub" / "models--ai4bharat--IndicF5"
    weights_cached = hf_cache.exists() and any(hf_cache.rglob("model.safetensors"))
    languages = f5_languages()
    prompt_languages = [lang for lang in sorted(languages) if _resolve_indicf5_prompt(lang)[0]]
    prompts_ready = bool(prompt_languages)
    return {
        "venv_ready": py_path.exists(),
        "prompts_ready": prompts_ready,
        "prompt_languages": prompt_languages,
        "model": runtime_config.indicf5_model,
        "supported_languages": sorted(languages),
        "experimental_languages": ["English"] if runtime_config.indicf5_model == "ai4bharat/IndicF5" else [],
        "english_fallback": None,
        "weights_cached": weights_cached,
        "has_hf_token": bool(runtime_config.hf_token),
        "ready": bool(py_path.exists() and prompts_ready and weights_cached),
        "last_error": _INDICF5_LAST_ERROR,
    }


def _resolve_indicf5_prompt(language: str, voice_id: str | None = None) -> tuple[Path | None, str]:
    """Require the requested language's reference pair; let the caller route failures."""
    return reference_pair(language, voice_id or selected_voice("indicf5", language), INDICF5_PROMPTS_DIR)


def _synthesize_indicf5_sync(clean: str, language: str, voice_id: str | None = None, model_id: str | None = None) -> tuple[bytes | None, str]:
    """Run one IndicF5 synthesis request against the persistent `.venv_indicf5` GPU worker."""
    global _INDICF5_PROC, _INDICF5_LAST_ERROR, _INDICF5_MODEL_SOURCE
    model_id = model_id or "ai4bharat/IndicF5"
    if model_id not in INDICF5_MODELS:
        _INDICF5_LAST_ERROR = "Unsupported F5 checkpoint."
        return None, ""
    language = canonical_language(language) or language
    if language not in f5_languages(model_id):
        _INDICF5_LAST_ERROR = f"Unsupported F5 language: {language}."
        return None, ""
    py_path = Path(runtime_config.indicf5_python)
    if not py_path.exists() or not INDICF5_WORKER_SCRIPT.exists():
        _INDICF5_LAST_ERROR = "Local .venv_indicf5 GPU runtime not installed."
        return None, ""
    voice_id = voice_id or selected_voice("indicf5", language)
    ref_wav, ref_txt = _resolve_indicf5_prompt(language, voice_id)
    if not ref_wav or not ref_txt:
        _INDICF5_LAST_ERROR = f"IndicF5 {language} reference audio/transcript missing. Use a matching voice or install this language's prompt."
        return None, ""

    spoken_text = normalize_for_tts(clean, language) if language == "English" else prepare_text_for_indicf5(clean, language)
    if not _INDICF5_LOCK.acquire(timeout=max(0.1, remaining(40.0))):
        return None, ""
    try:
        if _INDICF5_PROC is not None and _INDICF5_MODEL_SOURCE != model_id:
            _shutdown_indicf5_worker()
        if _INDICF5_PROC is None or _INDICF5_PROC.poll() is not None:
            env = dict(os.environ)
            if runtime_config.hf_token:
                env["HF_TOKEN"] = runtime_config.hf_token
            env.pop("PYTHONPATH", None)
            env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
            _INDICF5_PROC = subprocess.Popen(
                [str(py_path), str(INDICF5_WORKER_SCRIPT), model_id],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                cwd="/tmp",
                env=env,
            )
            _INDICF5_MODEL_SOURCE = model_id
            if not select.select([_INDICF5_PROC.stdout], [], [], max(0.1, remaining(10.0)))[0]:
                raise TimeoutError("F5 worker startup timed out")
            ready_line = _INDICF5_PROC.stdout.readline() if _INDICF5_PROC.stdout else ""
            if not ready_line:
                raise RuntimeError("IndicF5 worker exited during startup")

        req = {
            "cmd": "synth",
            "text": spoken_text,
            "language": language,
            "ref_audio": str(ref_wav),
            "ref_text": ref_txt,
            "hf_token": runtime_config.hf_token or None,
        }
        assert _INDICF5_PROC.stdin and _INDICF5_PROC.stdout
        _INDICF5_PROC.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        _INDICF5_PROC.stdin.flush()
        if not select.select([_INDICF5_PROC.stdout], [], [], max(0.1, remaining(40.0)))[0]:
            raise TimeoutError("F5 speech generation timed out")
        resp_line = _INDICF5_PROC.stdout.readline()
        if not resp_line:
            _shutdown_indicf5_worker()
            raise RuntimeError("IndicF5 worker terminated unexpectedly")
        payload = json.loads(resp_line)
        if not payload.get("ok"):
            _INDICF5_LAST_ERROR = str(payload.get("error") or "IndicF5 synthesis failed")
            return None, ""
        _INDICF5_LAST_ERROR = None
        wav_bytes = base64.b64decode(payload["audio_base64"])
        dev = str(payload.get("device") or "gpu")
        return wav_bytes, f"indicf5:{dev}:{language}:{voice_id}"
    except Exception as exc:
        _INDICF5_LAST_ERROR = str(exc)
        _shutdown_indicf5_worker()
        return None, ""
    finally:
        _INDICF5_LOCK.release()


async def _synthesize_indicf5(clean: str, language: str, voice_id: str | None = None, model_id: str | None = None) -> tuple[bytes | None, str]:
    """Synthesize complete sentences independently without returning a partial reply."""
    parts = []
    label = ""
    for sentence in split_speech_sentences(clean, max_chars=135):
        audio, label = await asyncio.to_thread(_synthesize_indicf5_sync, sentence, language, voice_id, model_id)
        if not audio:
            return None, label
        parts.append(audio)
    return (merge_wav_audio(parts), label) if parts else (None, "")


def warmup_indicf5_async() -> None:
    """Pre-load IndicF5 into GPU VRAM in a background daemon thread when weights are cached."""
    if (runtime_config.tts_provider or "").lower() not in {"hybrid", "indicf5"}:
        return
    status = indicf5_status()
    if not (status["venv_ready"] and status["prompts_ready"] and status["weights_cached"]):
        return
    if _INDICF5_PROC is not None and _INDICF5_PROC.poll() is None:
        return

    def _bg() -> None:
        try:
            _synthesize_indicf5_sync("నమస్కారం.", "Telugu")
        except Exception:
            pass

    threading.Thread(target=_bg, name="indicf5-warmup", daemon=True).start()




def reset_stt_cooldown() -> None:
    """Clear Gemini STT cooldown when API keys are updated."""
    global _GEMINI_STT_COOLDOWN_UNTIL
    _GEMINI_STT_COOLDOWN_UNTIL = 0.0


def _preload_cuda_libs() -> None:
    """Preload pip-installed nvidia-cublas-cu12 libraries so ctranslate2 finds libcublas.so.12."""
    global _CUDA_LIBS_PRELOADED
    if _CUDA_LIBS_PRELOADED:
        return
    try:
        import nvidia.cublas

        lib_dir = Path(nvidia.cublas.__file__).resolve().parent / "lib"
        for name in ("libcublasLt.so.12", "libcublas.so.12"):
            candidate = lib_dir / name
            if candidate.exists():
                ctypes.CDLL(str(candidate), mode=ctypes.RTLD_GLOBAL)
        _CUDA_LIBS_PRELOADED = True
    except Exception:
        pass

MIME_BY_EXT: dict[str, str] = {
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
}


def detect_audio_mime(audio_bytes: bytes | None) -> str:
    """Detect WAV (Sarvam) vs MP3 (Edge-TTS / ElevenLabs) from magic bytes."""
    if audio_bytes and audio_bytes[:4] == b"RIFF":
        return "audio/wav"
    return "audio/mpeg"


def clean_text_for_tts(text: str, language: str = "English") -> str:
    """Normalize text for natural conversational speech across Edge, Sarvam, and ElevenLabs.

    Strips markdown/SKU codes, turns '.0'/'.00' whole-rupee decimals into clean cardinals so
    regional TTS voices don't spell digits individually, converts 'x 10' into spoken unit words,
    and shortens verbose machine order IDs for speech.
    """
    cleaned = re.sub(r"[*_`#>]+", " ", text or "")
    # Remove internal SKU codes like (P001), [ITEM-A1], etc. so TTS doesn't spell codes
    cleaned = re.sub(r"[\(\[]\s*[A-Z]{1,5}[-_]?\d{1,5}[A-Z0-9]*\s*[\)\]]", " ", cleaned)
    # Turn newlines and stiff punctuation (parentheses, em-dashes, semicolons) into natural spoken pauses
    cleaned = re.sub(r"\n+", ". ", cleaned)
    cleaned = re.sub(r"\s*[—–]\s*", ", ", cleaned)
    cleaned = re.sub(r"\s*;\s*", ". ", cleaned)
    cleaned = re.sub(r"\(([^()]{1,120})\)", r", \1", cleaned)
    cleaned = re.sub(r"\s+,", ",", cleaned)
    # Keep order identifiers in backend/UI records, never in spoken audio.
    cleaned = re.sub(r"\bORD-\d{8}-([A-Z0-9]{4,8})\b", "", cleaned)
    # Strip trailing .0 / .00 on whole numbers so TTS says "3260" instead of "3 2 6 0 dot 0 0"
    cleaned = re.sub(r"(?<!\d)(\d+)\.0+\b", r"\1", cleaned)
    # Convert readback 'x 10' / '× 10' into natural localized spoken quantity
    unit_word = _SPOKEN_UNIT_WORD.get(language, "pieces")
    cleaned = re.sub(r"\s*[x×]\s*(\d+)\b", f", \\1 {unit_word}", cleaned)
    # Separate stuck numbers and units for natural pronunciation
    cleaned = re.sub(r"(\d+)\s*ml\b", r"\1 ml", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(\d+)\s*kg\b", r"\1 kilo", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(\d+)\s*gm?s?\b", r"\1 grams", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(\d+)\s*l\b", r"\1 litre", cleaned, flags=re.IGNORECASE)
    # Localized currency pronunciation across all 12 supported languages (avoiding duplicate currency words)
    currency_word = _SPOKEN_CURRENCY_WORD.get(language, "rupees")
    cleaned = re.sub(
        r"(?:₹|Rs\.?|రూ\.|रु\.?|ரூ\.?|ರೂ\.?|રૂ\.?|രൂ\.?|টা\.?|ଟ\.?|ট\.?|ਰੁ\.?)\s*(\d+(?:,\d{2,3})*(?:\.\d+)?)",
        rf"\1 {currency_word}",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = cleaned.replace("₹", f"{currency_word} ")
    cleaned = re.sub(rf"\b{re.escape(currency_word)}\s+{re.escape(currency_word)}\b", currency_word, cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def normalize_for_tts(text: str, lang: str = "English") -> str:
    """Prepare speech independently from the displayed transcript and OMS values."""
    language = canonical_language(lang) or lang
    plain = re.sub(r"(?m)^\s*(?:[-•]+|\d+[.)])\s+", "", text or "")
    cleaned = clean_text_for_tts(plain, language)
    if language == "English":
        cleaned = re.sub(r"(?<![\w.])1\s+grams\b", "1 gram", cleaned)
        cleaned = re.sub(r"(?<![\w.])1\s+ml\b", "1 millilitre", cleaned)
    letters = _LETTER_PHONETICS.get(language, {})
    def acronym(value):
        return " ".join(letters.get(ch, ch) for ch in value)
    cleaned = re.sub(r"\bMRP\b", lambda _: acronym("MRP"), cleaned, flags=re.I)
    # Full native measurement words are clearer than isolated M/L letter phonetics.
    # The shared unit table localizes ml; English keeps its requested "m l" below.
    cleaned = prepare_spoken_numbers(cleaned, language)
    if language == "English":
        cleaned = re.sub(r"\bmillilit(?:re|er)s?\b", "m l", cleaned, flags=re.I)
        cleaned = re.sub(r"[?!।]+", ".", cleaned)
        cleaned = re.sub(r"[^A-Za-z\s,.]", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


_SARVAM_SPEAKERS: dict[str, str] = {
    "hi-IN": "shubh", "te-IN": "shubh", "kn-IN": "shubh",
    "ml-IN": "shubh", "od-IN": "shubh", "en-IN": "ratan",
    "ta-IN": "ratan", "mr-IN": "ratan", "gu-IN": "ratan",
    "bn-IN": "rehan", "pa-IN": "mani",
}


def clear_tts_cache() -> None:
    """Clear the in-memory synthesized audio cache."""
    _TTS_CACHE.clear()


def _tts_provider_for_language(language: str) -> str:
    """Route by model capability before reading cache or opening a synthesis worker."""
    pref = (runtime_config.tts_provider or "auto").strip().lower()
    if pref in {"hybrid", "indicf5"}:
        return "edge-male" if canonical_language(language) == "English" else "indicf5"
    return pref


def _log_tts_request(language, provider, voice_id, text):
    ref, _ = _resolve_indicf5_prompt(language, voice_id) if provider == "indicf5" else (None, "")
    logging.getLogger("uvicorn.error.tts").info(json.dumps({
        "active_lang": language, "tts_engine": provider,
        "ref_audio_path": str(ref) if ref else None,
        "normalized_text": (normalize_for_tts(text, language) if language == "English" else prepare_text_for_indicf5(text, language)) if provider == "indicf5" else text,
    }, ensure_ascii=False))


def _tts_cache_allowed() -> bool:
    """Skip cache when unit tests monkeypatch HTTP or Edge-TTS clients."""
    return httpx.AsyncClient is _REAL_ASYNC_CLIENT and edge_tts.Communicate is _REAL_EDGE_COMMUNICATE


def _tts_cache_voice_id(pref: str, language: str, voice_id: str | None = None, fallback_voice: str | None = None) -> str:
    voice_id = selected_voice(pref, language) if voice_id is None else voice_id
    if pref == "indicf5":
        voice_id = f"speech-v5:ai4bharat/IndicF5:{voice_id}"
    elif language in {"Assamese", "Odia", "Punjabi"}:
        voice_id = f"{voice_id}|{runtime_config.indicf5_model}:{fallback_voice or selected_voice('indicf5', language)}"
    return f"{voice_id}|model-only" if pref == "indicf5" else voice_id


def _tts_cache_get(pref: str, language: str, clean: str, voice_id: str | None = None) -> tuple[bytes, str, str] | None:
    if not _tts_cache_allowed():
        return None
    key = (pref, language, clean, _tts_cache_voice_id(pref, language) if voice_id is None else voice_id)
    hit = _TTS_CACHE.get(key)
    if hit is not None:
        _TTS_CACHE.move_to_end(key)
    return hit


def is_tts_cached(text: str, language: str = "Hindi") -> bool:
    """Return True if synthesized audio for (active TTS provider, language, cleaned text) is already in LRU cache."""
    if not _tts_cache_allowed():
        return False
    language = canonical_language(language) or "English"
    clean = normalize_for_tts(text, language)
    if not clean:
        return False
    pref = _tts_provider_for_language(language)
    return _tts_cache_get(pref, language, clean) is not None


def _tts_cache_put(pref: str, language: str, clean: str, audio: bytes, media_type: str, voice_label: str, voice_id: str | None = None) -> None:
    if not _tts_cache_allowed() or not audio or len(audio) > 2_000_000:
        return
    key = (pref, language, clean, _tts_cache_voice_id(pref, language) if voice_id is None else voice_id)
    _TTS_CACHE[key] = (audio, media_type, voice_label)
    _TTS_CACHE.move_to_end(key)
    while len(_TTS_CACHE) > _TTS_CACHE_MAX:
        _TTS_CACHE.popitem(last=False)


def _get_sarvam_client() -> httpx.AsyncClient:
    global _SARVAM_TTS_CLIENT
    if _SARVAM_TTS_CLIENT is None or _SARVAM_TTS_CLIENT.is_closed:
        _SARVAM_TTS_CLIENT = _REAL_ASYNC_CLIENT(
            timeout=httpx.Timeout(connect=8.0, read=20.0, write=10.0, pool=5.0),
            limits=httpx.Limits(max_keepalive_connections=8, max_connections=16),
        )
    return _SARVAM_TTS_CLIENT


def split_speech_sentences(text: str, max_chars: int = 120) -> list[str]:
    """Split speech text into natural sentence/clause phrases for fast first-chunk TTS."""
    raw = (text or "").strip()
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"(?<=[.!?।;])\s+|(?<=[!?।;])(?=\S)|(?<=\.)(?=[^\W\d_])", raw) if p.strip()]
    phrases: list[str] = []
    for part in parts:
        if len(part) <= max_chars:
            phrases.append(part)
        else:
            # Break long item lists cleanly on ':' or ',' while keeping chunks balanced
            sub = part
            while len(sub) > max_chars:
                cut = max(sub.rfind(": ", 0, max_chars), sub.rfind(", ", 0, max_chars))
                if cut < 24:
                    cut = sub.rfind(" ", 0, max_chars)
                cut = cut + 1 if cut > 0 else max_chars
                chunk = sub[:cut].strip()
                if chunk:
                    phrases.append(chunk)
                sub = sub[cut:].strip()
            if sub:
                phrases.append(sub)
    return phrases or [raw]


def _wav_to_streamable_mp3(wav_bytes: bytes) -> bytes | None:
    """Encode a WAV chunk into headerless MPEG frames that concatenate seamlessly."""
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "wav",
                "-i",
                "pipe:0",
                "-f",
                "mp3",
                "-b:a",
                "64k",
                "-ar",
                "24000",
                "-ac",
                "1",
                "-write_xing",
                "0",
                "-id3v2_version",
                "0",
                "pipe:1",
            ],
            input=wav_bytes,
            capture_output=True,
            check=True,
        )
        return proc.stdout if proc.stdout else None
    except Exception:
        return None


async def _stream_sarvam_mp3(clean: str, locale: str) -> AsyncIterator[bytes]:
    """Stream live MP3 frames directly from Sarvam Bulbul v3 (~300-400 ms TTFA)."""
    key = runtime_config.sarvam_api_key
    sarvam_locale = "od-IN" if locale == "or-IN" else locale
    speaker = _SARVAM_SPEAKERS.get(sarvam_locale)
    if not key or not speaker:
        return
    chunks = split_speech_text(clean, limit=2000)
    client = _get_sarvam_client()
    for chunk_idx, chunk in enumerate(chunks):
        payload = {
            "text": chunk,
            "target_language_code": sarvam_locale,
            "speaker": speaker,
            "model": "bulbul:v3",
            "pace": 1.05,
            "temperature": 0.65,
            "speech_sample_rate": 24000,
            "output_audio_codec": "mp3",
            "enable_preprocessing": True,
        }
        async with client.stream(
            "POST",
            "https://api.sarvam.ai/text-to-speech/stream",
            headers={"api-subscription-key": key},
            json=payload,
        ) as resp:
            if resp.status_code != 200:
                if chunk_idx == 0:
                    return
                raise RuntimeError(f"Sarvam TTS stream segment {chunk_idx} failed with HTTP {resp.status_code}")
            segment_bytes = 0
            async for data in resp.aiter_bytes(chunk_size=4096):
                if data:
                    segment_bytes += len(data)
                    yield data
            if segment_bytes == 0 and chunk_idx > 0:
                raise RuntimeError(f"Sarvam TTS stream segment {chunk_idx} returned empty audio")


async def _synthesize_sarvam(clean: str, locale: str) -> bytes | None:
    """Use Sarvam Bulbul v3 REST synthesis (parallel chunking when multi-chunk)."""
    key = runtime_config.sarvam_api_key
    locale = "od-IN" if locale == "or-IN" else locale
    if not key or locale not in _SARVAM_SPEAKERS:
        return None
    try:
        chunks = split_speech_text(clean)
        payload_base = {
            "language_code": locale,
            "speaker": _SARVAM_SPEAKERS[locale],
            "model": "bulbul:v3",
            "pace": 1.05,
            "temperature": 0.65,
            "speech_sample_rate": 24000,
            "enable_preprocessing": True,
        }
        # Reuse a persistent HTTP connection pool in production to skip per-turn TLS handshakes,
        # while honoring monkeypatched httpx.AsyncClient in unit tests.
        if httpx.AsyncClient is _REAL_ASYNC_CLIENT:
            client = _get_sarvam_client()

            async def _fetch_chunk(chunk_text: str) -> list[bytes]:
                resp = await client.post(
                    "https://api.sarvam.ai/text-to-speech",
                    headers={"api-subscription-key": key},
                    json={"text": chunk_text, **payload_base},
                    timeout=remaining(15),
                )
                resp.raise_for_status()
                values = resp.json().get("audios") or []
                return [base64.b64decode(v) for v in values]

            results = await asyncio.gather(*(_fetch_chunk(c) for c in chunks))
            audios: list[bytes] = []
            for part in results:
                if not part:
                    return None
                audios.extend(part)
        else:
            audios = []
            async with httpx.AsyncClient(timeout=remaining(15)) as client:
                for chunk in chunks:
                    resp = await client.post(
                        "https://api.sarvam.ai/text-to-speech",
                        headers={"api-subscription-key": key},
                        json={"text": chunk, **payload_base},
                        timeout=remaining(15),
                    )
                    resp.raise_for_status()
                    values = resp.json().get("audios") or []
                    if not values:
                        return None
                    audios.extend(base64.b64decode(value) for value in values)
        return merge_wav_audio(audios)
    except Exception:
        return None


def split_speech_text(text, limit=2000):
    chunks = []
    while len(text) > limit:
        split = max(text.rfind(mark, 0, limit) for mark in (". ", "।", "? ", "! ", "; ", " "))
        split = split+1 if split > 0 else limit
        chunks.append(text[:split])
        text = text[split:]
    if text:
        chunks.append(text)
    return chunks


def merge_wav_audio(audios):
    if len(audios) == 1:
        return audios[0]
    output = io.BytesIO()
    params = None
    with wave.open(output, "wb") as dest:
        for audio in audios:
            with wave.open(io.BytesIO(audio), "rb") as src:
                current = (src.getnchannels(), src.getsampwidth(), src.getframerate(), src.getcomptype())
                if params is None:
                    params = current
                    dest.setnchannels(current[0]); dest.setsampwidth(current[1]); dest.setframerate(current[2])
                if current != params:
                    raise ValueError("Speech chunks have incompatible WAV formats")
                dest.writeframes(src.readframes(src.getnframes()))
    return output.getvalue()


async def _synthesize_elevenlabs(clean: str) -> bytes | None:
    """Synthesize conversational speech via ElevenLabs Flash v2.5."""
    key = runtime_config.elevenlabs_api_key
    if not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=remaining(8.0)) as client:
            resp = await client.post(
                "https://api.elevenlabs.io/v1/text-to-speech/EXAVITQu4vr4xnSDxMaL",
                headers={"xi-api-key": key, "Content-Type": "application/json"},
                json={
                    "text": clean,
                    "model_id": "eleven_flash_v2_5",
                    "voice_settings": {"stability": 0.45, "similarity_boost": 0.75},
                },
            )
            if resp.status_code == 200 and resp.content:
                return resp.content
    except Exception:
        return None
    return None


def _edge_voice_candidates(lang_cfg: dict[str, str], pref: str) -> list[str]:
    if lang_cfg.get("locale", "").startswith("en-"):
        chosen = selected_voice(pref, "English")
        return list(dict.fromkeys([chosen or "en-IN-PrabhatNeural", "en-IN-NeerjaNeural"]))
    primary = lang_cfg.get("male_voice", lang_cfg["voice"]) if pref in ("edge-male", "sarvam", "indicf5", "auto") else lang_cfg["voice"]
    candidates = [
        primary,
        lang_cfg["voice"],
        lang_cfg.get("male_voice", ""),
        lang_cfg["fallback_voice"],
        "hi-IN-SwaraNeural",
        "en-IN-NeerjaExpressiveNeural",
    ]
    language_prefix = lang_cfg["locale"].split("-")[0] + "-"
    return list(dict.fromkeys(v for v in candidates if v and v.startswith(language_prefix)))


def expected_tts_voice_label(language: str = "Hindi") -> str:
    """Fast non-blocking preview label for the voice engine configured for a language."""
    language = canonical_language(language) or "English"
    lang_cfg = get_voice_config(language)
    pref = _tts_provider_for_language(language)
    locale = lang_cfg.get("locale", "hi-IN")
    sarvam_locale = "od-IN" if locale == "or-IN" else locale
    if pref == "indicf5" and _resolve_indicf5_prompt(language)[0]:
        return f"indicf5:gpu:{language}:{selected_voice(pref, language)}"
    if pref == "indicf5":
        return f"{pref}:unavailable:strict"
    if pref == "sarvam" and runtime_config.sarvam_api_key and sarvam_locale in _SARVAM_SPEAKERS:
        return f"sarvam:bulbul-v3:{locale}:stream"
    if pref == "elevenlabs" and runtime_config.elevenlabs_api_key:
        return "elevenlabs:flash-v2.5:stream"
    voices = _edge_voice_candidates(lang_cfg, pref)
    if voices:
        return voices[0]
    if language in {"Assamese", "Odia", "Punjabi"} and indicf5_status().get("ready"):
        return "indicf5:gpu:fallback"
    return "browser-fallback"


async def _stream_elevenlabs_mp3(clean: str) -> AsyncIterator[bytes]:
    key = runtime_config.elevenlabs_api_key
    if not key:
        return
    client = _get_sarvam_client()
    async with client.stream(
        "POST",
        "https://api.elevenlabs.io/v1/text-to-speech/EXAVITQu4vr4xnSDxMaL/stream",
        headers={"xi-api-key": key, "Content-Type": "application/json"},
        json={
            "text": clean,
            "model_id": "eleven_flash_v2_5",
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.75},
        },
    ) as resp:
        if resp.status_code != 200:
            return
        async for data in resp.aiter_bytes(chunk_size=4096):
            if data:
                yield data


async def _stream_indicf5_mp3(clean: str, language: str, voice_id: str | None = None, model_id: str | None = None) -> AsyncIterator[bytes]:
    """Stream local GPU IndicF5 sentence-by-sentence as seamless MP3 frames."""
    # Prepare each segment once in the synthesis worker, after selecting its checkpoint.
    phrases = split_speech_sentences(clean, max_chars=135)
    voice_id = voice_id or selected_voice("indicf5", language)
    model_id = model_id or "ai4bharat/IndicF5"
    for idx, phrase in enumerate(phrases):
        wav, _ = await _synthesize_indicf5(phrase, language, voice_id, model_id)
        if not wav:
            if idx == 0:
                return
            raise RuntimeError(f"IndicF5 TTS segment {idx} returned no audio")
        mp3 = await asyncio.to_thread(_wav_to_streamable_mp3, wav)
        if mp3:
            yield mp3
        else:
            if idx == 0:
                return
            raise RuntimeError(f"IndicF5 TTS segment {idx} failed MP3 encoding")


async def _stream_edge_voice_mp3(clean: str, voice: str) -> AsyncIterator[bytes]:
    communicate = edge_tts.Communicate(clean, voice, rate="+4%")
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            yield chunk["data"]


async def _peek_stream(gen: AsyncIterator[bytes], first_timeout: float = 12.0) -> tuple[bytes, AsyncIterator[bytes]] | None:
    """Await the very first non-empty audio chunk so fallback happens cleanly before HTTP 200."""
    try:
        async with asyncio.timeout(first_timeout):
            first = await gen.__anext__()
        if first:
            return first, gen
    except (StopAsyncIteration, TimeoutError, Exception):
        pass
    try:
        await gen.aclose()
    except Exception:
        pass
    return None


def _wrap_cached_stream(
    first_chunk: bytes,
    rest: AsyncIterator[bytes],
    pref: str,
    language: str,
    clean: str,
    media_type: str,
    voice_label: str,
    voice_id: str | None = None,
) -> AsyncIterator[bytes]:
    async def _gen() -> AsyncIterator[bytes]:
        buf = [first_chunk]
        completed = False
        try:
            yield first_chunk
            async for chunk in rest:
                if chunk:
                    buf.append(chunk)
                    yield chunk
            completed = True
        finally:
            try:
                await rest.aclose()
            except Exception:
                pass
            if completed:
                _tts_cache_put(pref, language, clean, b"".join(buf), media_type, voice_label, voice_id)

    return _gen()


async def open_speech_stream(text: str, language: str = "Hindi") -> tuple[AsyncIterator[bytes] | None, str, str]:
    """Open a low-TTFA progressive audio stream, peeking chunk 0 before committing to a provider."""
    language = canonical_language(language) or "English"
    clean = normalize_for_tts(text, language)
    if not clean:
        return None, "audio/mpeg", ""

    lang_cfg = get_voice_config(language)
    pref = _tts_provider_for_language(language)
    voice_id = selected_voice(pref, language)
    f5_model = "ai4bharat/IndicF5"
    strict = pref == "indicf5"
    fallback_voice = selected_voice("indicf5", language)
    cache_voice_id = _tts_cache_voice_id(pref, language, voice_id, fallback_voice)

    _log_tts_request(language, pref, voice_id, clean)
    cached = _tts_cache_get(pref, language, clean, cache_voice_id)
    if cached is not None:
        audio_bytes, media_type, voice_label = cached

        async def _from_cache() -> AsyncIterator[bytes]:
            yield audio_bytes

        return _from_cache(), media_type, f"{voice_label}:cached"

    if pref == "indicf5":
        peeked = await _peek_stream(_stream_indicf5_mp3(clean, language, voice_id, f5_model), first_timeout=35.0)
        if peeked:
            first, rest = peeked
            label = f"indicf5:gpu:{language}:{voice_id}:stream"
            return _wrap_cached_stream(first, rest, pref, language, clean, "audio/mpeg", label, cache_voice_id), "audio/mpeg", label

    if pref == "sarvam" and runtime_config.sarvam_api_key and httpx.AsyncClient is _REAL_ASYNC_CLIENT:
        locale = lang_cfg.get("locale", "hi-IN")
        sarvam_locale = "od-IN" if locale == "or-IN" else locale
        if sarvam_locale in _SARVAM_SPEAKERS:
            peeked = await _peek_stream(_stream_sarvam_mp3(clean, locale), first_timeout=10.0)
            if peeked:
                first, rest = peeked
                label = f"sarvam:bulbul-v3:{locale}:stream"
                return _wrap_cached_stream(first, rest, pref, language, clean, "audio/mpeg", label, cache_voice_id), "audio/mpeg", label

    if pref == "elevenlabs" and runtime_config.elevenlabs_api_key and httpx.AsyncClient is _REAL_ASYNC_CLIENT:
        peeked = await _peek_stream(_stream_elevenlabs_mp3(clean), first_timeout=8.0)
        if peeked:
            first, rest = peeked
            label = "elevenlabs:flash-v2.5:stream"
            return _wrap_cached_stream(first, rest, pref, language, clean, "audio/mpeg", label, cache_voice_id), "audio/mpeg", label

    if strict and pref not in {"auto", "edge-male", "edge-expressive"}:
        return None, "audio/mpeg", f"{pref}:unavailable:strict"

    for voice in _edge_voice_candidates(lang_cfg, pref):
        peeked = await _peek_stream(_stream_edge_voice_mp3(clean, voice), first_timeout=8.0)
        if peeked:
            first, rest = peeked
            return _wrap_cached_stream(first, rest, pref, language, clean, "audio/mpeg", voice, cache_voice_id), "audio/mpeg", voice

    if not strict and pref != "indicf5" and language in {"Assamese", "Odia", "Punjabi"} and indicf5_status().get("ready"):
        peeked = await _peek_stream(_stream_indicf5_mp3(clean, language, fallback_voice, f5_model), first_timeout=35.0)
        if peeked:
            first, rest = peeked
            label = "indicf5:gpu:fallback"
            return _wrap_cached_stream(first, rest, pref, language, clean, "audio/mpeg", label, cache_voice_id), "audio/mpeg", label

    return None, "audio/mpeg", "browser-fallback"


async def synthesize_speech(text: str, language: str = "Hindi"):
    budget_sec = 45 if _tts_provider_for_language(language) in {"indicf5"} else 25
    try:
        with turn_budget(budget_sec):
            async with asyncio.timeout(remaining(budget_sec)):
                return await _synthesize_speech(text, language)
    except TimeoutError:
        return None, "indicf5:unavailable:deadline" if _tts_provider_for_language(language) == "indicf5" else "browser-fallback:voice-deadline"


async def _synthesize_speech(text: str, language: str = "Hindi") -> tuple[bytes | None, str]:
    """Synthesize speech using the selected provider, with Edge as a failure fallback."""
    language = canonical_language(language) or "English"
    clean = normalize_for_tts(text, language)
    if not clean:
        return None, ""

    lang_cfg = get_voice_config(language)
    pref = _tts_provider_for_language(language)
    voice_id = selected_voice(pref, language)
    f5_model = "ai4bharat/IndicF5"
    strict = pref == "indicf5"
    fallback_voice = selected_voice("indicf5", language)
    cache_voice_id = _tts_cache_voice_id(pref, language, voice_id, fallback_voice)

    _log_tts_request(language, pref, voice_id, clean)
    cached = _tts_cache_get(pref, language, clean, cache_voice_id)
    if cached is not None:
        return cached[0], cached[2]

    if pref == "indicf5":
        wav, voice_label = await _synthesize_indicf5(clean, language, voice_id, f5_model)
        if wav:
            _tts_cache_put(pref, language, clean, wav, detect_audio_mime(wav), voice_label, cache_voice_id)
            return wav, voice_label

    if pref == "sarvam" and runtime_config.sarvam_api_key:
        locale = lang_cfg.get("locale", "hi-IN")
        label = f"sarvam:bulbul-v3:{locale}"
        if httpx.AsyncClient is _REAL_ASYNC_CLIENT:
            mp3_parts: list[bytes] = []
            try:
                async for part in _stream_sarvam_mp3(clean, locale):
                    mp3_parts.append(part)
            except Exception:
                mp3_parts = []
            if mp3_parts:
                mp3 = b"".join(mp3_parts)
                _tts_cache_put(pref, language, clean, mp3, "audio/mpeg", label, cache_voice_id)
                return mp3, label
        wav = await _synthesize_sarvam(clean, locale)
        if wav:
            _tts_cache_put(pref, language, clean, wav, detect_audio_mime(wav), label, cache_voice_id)
            return wav, label

    if pref == "elevenlabs" and runtime_config.elevenlabs_api_key:
        mp3 = await _synthesize_elevenlabs(clean)
        if mp3:
            _tts_cache_put(pref, language, clean, mp3, "audio/mpeg", "elevenlabs:flash-v2.5", cache_voice_id)
            return mp3, "elevenlabs:flash-v2.5"

    if strict and pref not in {"auto", "edge-male", "edge-expressive"}:
        return None, f"{pref}:unavailable:strict"

    voices = _edge_voice_candidates(lang_cfg, pref)
    for voice in voices:
        try:
            communicate = edge_tts.Communicate(clean, voice, rate="+4%")
            chunks: list[bytes] = []
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio":
                    chunks.append(chunk["data"])
            audio = b"".join(chunks)
            if audio:
                _tts_cache_put(pref, language, clean, audio, "audio/mpeg", voice, cache_voice_id)
                return audio, voice
        except Exception:
            continue

    # Edge-TTS has no native voices for Assamese, Odia, or Punjabi; if local IndicF5 is ready,
    # fall back to it so those languages still produce authentic native speech instead of silence.
    if not strict and pref != "indicf5" and language in {"Assamese", "Odia", "Punjabi"} and indicf5_status().get("ready"):
        wav, voice_label = await _synthesize_indicf5(clean, language, fallback_voice, f5_model)
        if wav:
            label = f"{voice_label}:fallback"
            _tts_cache_put(pref, language, clean, wav, detect_audio_mime(wav), label, cache_voice_id)
            return wav, label

    return None, "browser-fallback"


def _decode_pcm_ffmpeg(audio_bytes: bytes) -> np.ndarray:
    """Decode any browser/telephony audio bytes (webm/ogg/mp3/wav) into 16kHz mono float32 PCM."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-threads",
            "0",
            "-i",
            "pipe:0",
            "-f",
            "f32le",
            "-ac",
            "1",
            "-acodec",
            "pcm_f32le",
            "-ar",
            "16000",
            "-",
        ],
        input=audio_bytes,
        capture_output=True,
        check=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32)


def _to_wav_16k_bytes(audio_bytes: bytes, trim_silence: bool = False) -> bytes:
    """Transcode any audio bytes into 16kHz mono WAV for Groq/Sarvam/Indic STT."""
    if trim_silence:
        try:
            trimmed = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-threads",
                    "0",
                    "-i",
                    "pipe:0",
                    "-af",
                    "silenceremove=start_periods=1:start_silence=0.15:start_threshold=-45dB:detection=peak,areverse,silenceremove=start_periods=1:start_silence=0.2:start_threshold=-45dB:detection=peak,areverse",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    "-f",
                    "wav",
                    "-",
                ],
                input=audio_bytes,
                capture_output=True,
                check=True,
            ).stdout
            # Only keep trimmed WAV when meaningful speech (>0.25s => >8000 PCM bytes) remains
            if len(trimmed) > 8100:
                return trimmed
        except Exception:
            pass
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-threads",
            "0",
            "-i",
            "pipe:0",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "wav",
            "-",
        ],
        input=audio_bytes,
        capture_output=True,
        check=True,
    )
    return proc.stdout


def _get_whisper_model() -> tuple[Any, str]:
    """Lazy-load faster-whisper; verify CUDA execution with a dummy probe before committing to GPU."""
    global _WHISPER_MODEL, _WHISPER_DEVICE_USED
    if _WHISPER_MODEL is not None:
        return _WHISPER_MODEL, _WHISPER_DEVICE_USED

    _preload_cuda_libs()
    from faster_whisper import WhisperModel

    model_size = runtime_config.whisper_model or "large-v3-turbo"
    try:
        candidate = WhisperModel(model_size, device="cuda", compute_type="float16")
        # Probe encoder execution because missing libcublas.so.12 fails lazily during transcribe(), not __init__()
        segs, _ = candidate.transcribe(np.zeros(3200, dtype=np.float32), vad_filter=False)
        list(segs)
        _WHISPER_MODEL = candidate
        _WHISPER_DEVICE_USED = f"cuda:{model_size}"
    except Exception:
        _WHISPER_MODEL = WhisperModel(model_size, device="cpu", compute_type="int8", cpu_threads=8)
        _WHISPER_DEVICE_USED = f"cpu:{model_size}"

    return _WHISPER_MODEL, _WHISPER_DEVICE_USED


def _transcribe_with_sarvam(wav_bytes: bytes, language_hint: str, keyterms: list[str] | None = None) -> dict[str, Any]:
    """Transcribe one short utterance with Sarvam Saaras v4.

    `keyterms` (brand and product names from the active catalog) bias recognition toward
    "Parachute", "Saffola", "Nihar"...; saaras:v4 accepts up to 50 terms of 64 characters.
    If the model echoes the keyterm list instead of transcribing speech, automatically
    retries once without keyterms to recover the speaker's actual utterance.
    """
    terms = [t[:64] for t in dict.fromkeys(keyterms or []) if t][:50]

    def _call(active_terms: list[str]) -> tuple[dict[str, Any], str, str]:
        data = {"model": "saaras:v4", "mode": "codemix", "language_code": "unknown"}
        if active_terms:
            data["keyterms"] = json.dumps(active_terms, ensure_ascii=False)
        with httpx.Client(timeout=remaining(28.0)) as client:
            resp = client.post(
                "https://api.sarvam.ai/speech-to-text",
                headers={"api-subscription-key": runtime_config.sarvam_api_key},
                data=data,
                files={"file": ("speech.wav", wav_bytes, "audio/wav")},
            )
        if resp.status_code != 200:
            raise RuntimeError(f"Sarvam STT returned HTTP {resp.status_code}")
        payload = resp.json()
        raw_text = str(payload.get("transcript") or "").strip()
        text = _normalize_whisper_units(raw_text)
        return payload, raw_text, text

    payload, raw_text, text = _call(terms)
    keyterm_echo = bool(terms and _is_keyterm_echo(text, terms))
    if keyterm_echo:
        # Retry once with zero keyterms so the retailer's actual regional speech is recovered.
        try:
            payload, raw_text, text = _call([])
            terms = []
            keyterm_echo = False
        except Exception:
            pass
    unclear = not text or keyterm_echo or _looks_garbled_transcript(text, terms)
    result = {
        "text": "" if unclear else text,
        "language": payload.get("language_code") or language_hint,
        "language_confidence": float(payload.get("language_probability") or 0),
        "confidence": 0.0 if unclear else None,
        "confidence_source": "not_provided_by_stt", "raw_transcript": raw_text, "keyterms_used": terms,
        "unclear": unclear,
        "silence": False,
        "device": "sarvam:saaras-v4",
    }
    if keyterm_echo:
        result["error"] = "Speech recognition echoed product names instead of your voice. Please repeat clearly."
    return result


def _transcribe_with_groq(wav_bytes: bytes, language_hint: str) -> dict[str, Any]:
    """Cloud Whisper fallback; use the full model by default for mixed-language speech."""
    from openai import OpenAI

    client = OpenAI(api_key=runtime_config.groq_api_key, base_url="https://api.groq.com/openai/v1", timeout=remaining(15), max_retries=0)
    lang_cfg = get_voice_config(language_hint)
    w_code = lang_cfg.get("whisper_code")
    bio = io.BytesIO(wav_bytes)
    bio.name = "speech.wav"
    resp = client.audio.transcriptions.create(
        model=runtime_config.groq_stt_model,
        file=bio,
        language=w_code if w_code in {"hi", "en", "ta", "te", "gu", "mr", "kn", "ml", "bn", "as", "pa"} else None,
    )
    raw_text = (getattr(resp, "text", "") or "").strip()
    text = _normalize_whisper_units(raw_text)
    return {
        "text": text, "raw_transcript": raw_text,
        "language": language_hint or "English",
        "confidence": None, "confidence_source": "not_provided_by_stt",
        "unclear": not bool(text),
        "silence": False,
        "device": f"groq:{runtime_config.groq_stt_model}",
    }


def _transcribe_with_google_web_speech(wav_bytes: bytes, language_hint: str) -> dict[str, Any]:
    """Free multi-language Indic STT (te-IN, kn-IN, ta-IN, hi-IN, en-IN, etc.) with zero API key or quota cap."""
    import speech_recognition as sr

    lang_cfg = get_voice_config(language_hint)
    locale = lang_cfg.get("locale", "en-IN")
    recognizer = sr.Recognizer()
    with sr.AudioFile(io.BytesIO(wav_bytes)) as src:
        audio_data = recognizer.record(src)
    text = recognizer.recognize_google(audio_data, language=locale)
    text = _normalize_whisper_units((text or "").strip())
    return {
        "text": text,
        "language": language_hint or locale,
        "confidence": 0.9 if text else 0.0,
        "unclear": not bool(text),
        "silence": False,
        "device": f"google-indic-stt:{locale}",
    }


def _normalize_whisper_units(text: str) -> str:
    text = re.sub(r"\bmilliliters?\b", "ml", text, flags=re.IGNORECASE)
    text = re.sub(r"\bkilograms?\b", "kg", text, flags=re.IGNORECASE)
    text = re.sub(r"\bgrams?\b", "g", text, flags=re.IGNORECASE)
    text = re.sub(r"(\d+)\s*(ml|kg|g)\b", r"\1 \2", text, flags=re.IGNORECASE)
    return text.strip()


def _transcribe_with_gemini(audio_bytes: bytes, mime_type: str, language_hint: str) -> dict[str, Any]:
    """Use the configured Gemini model's audio understanding for accurate regional & Hinglish STT."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=runtime_config.gemini_api_key)
    prompt = (
        f"You are an accurate speech-to-text transcriber for Indian General Trade retail phone calls.\n"
        f"Expected primary language: {language_hint} (the speaker may also use English or English brand/pack words like Parachute, Saffola, 500 ml, pieces, boxes).\n"
        f"Transcribe verbatim what the speaker says. Write regional Indian speech in its native script (e.g., Telugu script for Telugu, Tamil script for Tamil, Devanagari or Romanized Hinglish for Hindi) or English if speaking English.\n"
        f"If the audio has only static/noise/unintelligible mumbling with no clear words, set unclear=true and confidence=0.2.\n"
        f'Return ONLY valid JSON: {{"text": "...", "detected_language": "...", "confidence": 0.95, "unclear": false}}'
    )

    models = list(dict.fromkeys([runtime_config.gemini_model, *GEMINI_FALLBACK_MODELS]))
    last_exc: Exception | None = None
    for model_name in models:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                    prompt,
                ],
                config=types.GenerateContentConfig(temperature=0.0),
            )
            raw = (resp.text or "").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()
            parsed = json.loads(raw)
            text = str(parsed.get("text", "")).strip()
            unclear = bool(parsed.get("unclear", False))
            conf = float(parsed.get("confidence", 0.2 if unclear or not text else 0.92))
            return {
                "text": text,
                "language": str(parsed.get("detected_language") or language_hint or "English"),
                "confidence": round(max(0.0, min(1.0, conf)), 2),
                "unclear": unclear or not bool(text),
                "silence": False,
                "device": f"{model_name}-audio",
            }
        except Exception as exc:
            last_exc = exc
            continue
    if last_exc:
        raise last_exc
    raise RuntimeError("Gemini audio transcription produced empty result")


def _is_keyterm_echo(text: str, keyterms: list[str] | None) -> bool:
    """Detect when an STT model regurgitates comma-separated keyterms (full or prefix dump)."""
    if not text or not keyterms:
        return False
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) < 3:
        return False
    norm_terms = {t.casefold() for t in keyterms if t and len(t.strip()) >= 3}
    matched_parts = [p for p in parts if p.casefold() in norm_terms or any(t in p.casefold() for t in norm_terms)]
    # Prefix/embedded catalog dump: >=3 comma-separated bare product/brand keyterms with NO digits
    # inside them (e.g. "Set Wet Deodorant, Livon Serum, Saffola Gold, 340 g-వి ఒక 100 add చేయండి").
    bare_keyterm_parts = [
        p for p in matched_parts
        if not any(ch.isdigit() for ch in p) and len(p.split()) <= 5
    ]
    if len(bare_keyterm_parts) >= 3:
        return True
    # Require >=4 echoed terms, or >=3 when packed without spaces after commas (classic STT echo)
    if len(matched_parts) < 4 and not (len(matched_parts) >= 3 and re.search(r",[A-Za-z]", text)):
        return False
    # Check if stripping matched keyterms leaves no real spoken sentence or order counts
    residual = text.casefold()
    for term in sorted(norm_terms, key=len, reverse=True):
        residual = residual.replace(term, " ")
    # Remove standalone pack units that may appear next to echoed terms (e.g. "150 ml")
    residual = re.sub(r"\b\d+\s*(?:ml|g|kg|l|litre|litres)\b", " ", residual)
    residual_words = re.findall(r"[^\W\d_]+|\d+", residual)
    return len(residual_words) <= 1


def _looks_garbled_transcript(text: str, keyterms: list[str] | None = None) -> bool:
    """Catch repeated-script hallucinations and keyterm-list echoes."""
    if _is_keyterm_echo(text, keyterms):
        return True
    compact = re.sub(r"\s+", "", text)
    return bool(re.search(r"(.{2,4})\1{4,}", compact)
                or (len(compact) > 30 and len(set(compact)) < 5))


def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "audio.webm",
    language_hint: str | None = None,
    stt_engine: str | None = None,
    keyterms: list[str] | None = None,
) -> dict[str, Any]:
    """Transcribe audio with the explicitly selected provider."""
    global _GEMINI_STT_COOLDOWN_UNTIL
    hint = language_hint or "Hindi"
    if not audio_bytes:
        return {
            "text": "",
            "language": hint,
            "confidence": 0.0,
            "silence": True,
            "unclear": False,
            "device": "none",
            "error": "Empty audio payload",
        }

    ext = Path(filename).suffix.lower() or ".webm"
    mime_type = MIME_BY_EXT.get(ext, "audio/webm")

    # Decode via ffmpeg first to check duration & amplitude (and prepare PCM for Whisper)
    audio_np: np.ndarray | None = None
    try:
        audio_np = _decode_pcm_ffmpeg(audio_bytes)
        duration_sec = len(audio_np) / 16000.0
        max_amp = float(np.max(np.abs(audio_np))) if len(audio_np) > 0 else 0.0
        if duration_sec > 30:
            return {"text": "", "language": hint, "confidence": None, "silence": False, "unclear": True,
                    "device": "audio-duration-limit", "error": "This recording exceeds 30 seconds. Repeat it in shorter turns; no order was changed."}
        if duration_sec < 0.15 or max_amp < 0.004:
            return {
                "text": "",
                "language": hint,
                "confidence": 0.0,
                "silence": True,
                "unclear": False,
                "device": "vad-silence",
                "error": "No speech detected in microphone audio.",
            }
    except Exception:
        audio_np = None

    engine = (stt_engine or runtime_config.active_stt_label()).strip().lower()
    if engine == "sarvam":
        if not runtime_config.sarvam_api_key:
            return {"text": "", "language": hint, "confidence": 0.0, "unclear": True,
                    "silence": False, "device": "sarvam:saaras-v4",
                    "error": "Add a Sarvam API key in Configure AI Keys before using Sarvam STT."}
        try:
            short_clip = audio_np is not None and len(audio_np)/16000.0 <= 2.5
            wav_bytes = _to_wav_16k_bytes(audio_bytes, trim_silence=not short_clip)
            # Sarvam saaras:v4 recognizes Marico FMCG brands natively in codemix mode; passing
            # catalog keyterms actively causes product hallucinations ("Parachute Aloe Vera,
            # Livon Naturals Coconut Oil") and overwrites spoken brands ("Parachute" -> "Nihar").
            result = _transcribe_with_sarvam(wav_bytes, hint, [])
            result["duration_seconds"] = round(len(audio_np)/16000.0, 2) if audio_np is not None else None
            return result
        except Exception as exc:
            if runtime_config.groq_api_key:
                try:
                    result = _transcribe_with_groq(_to_wav_16k_bytes(audio_bytes), hint)
                    result["duration_seconds"] = round(len(audio_np)/16000.0, 2) if audio_np is not None else None
                    result['fallback_from'] = 'sarvam:saaras-v4'
                    result['provider_warning'] = 'Sarvam STT unavailable; used configured Groq Whisper.'
                    return result
                except Exception:
                    pass
            return {"text": "", "language": hint, "confidence": None, "unclear": True,
                    "silence": False, "device": "sarvam:saaras-v4",
                    "error": f"Sarvam STT failed: {exc}. Select another speech engine or type your reply; no text was guessed."}
    # This path runs only when the retailer explicitly selects Regional STT in the UI.
    if engine == "regional":
        try:
            wav_bytes = _to_wav_16k_bytes(audio_bytes)
            regional = _transcribe_with_google_web_speech(wav_bytes, hint)
            regional["duration_seconds"] = round(len(audio_np)/16000.0, 2) if audio_np is not None else None
            if regional["text"] and not _looks_garbled_transcript(regional["text"]):
                return regional
        except Exception:
            pass
    if engine in ("auto", "gemini") and runtime_config.gemini_api_key and time.time() >= _GEMINI_STT_COOLDOWN_UNTIL:
        try:
            g_res = _transcribe_with_gemini(audio_bytes, mime_type, hint)
            g_res["duration_seconds"] = round(len(audio_np)/16000.0, 2) if audio_np is not None else None
            return g_res
        except Exception as exc:
            msg = str(exc)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                _GEMINI_STT_COOLDOWN_UNTIL = time.time() + 60.0

    # Prepare 16kHz WAV for Groq Whisper or free Indic SpeechRecognition fallback
    wav_bytes: bytes | None = None
    if engine not in ("whisper", "regional"):
        try:
            wav_bytes = _to_wav_16k_bytes(audio_bytes)
        except Exception:
            wav_bytes = None

        if wav_bytes and runtime_config.groq_api_key:
            try:
                gr_res = _transcribe_with_groq(wav_bytes, hint)
                gr_res["duration_seconds"] = round(len(audio_np)/16000.0, 2) if audio_np is not None else None
                return gr_res
            except Exception:
                pass

        if wav_bytes and engine != 'groq':
            try:
                gw_res = _transcribe_with_google_web_speech(wav_bytes, hint)
                gw_res["duration_seconds"] = round(len(audio_np)/16000.0, 2) if audio_np is not None else None
                return gw_res
            except Exception:
                pass

    if engine != 'whisper':
        return {'text':'','language':hint,'confidence':None,'unclear':True,'silence':False,
                'device':engine,'error':'Speech recognition is unavailable. Retry, choose another engine, or type your reply. Local Whisper is loaded only when explicitly selected.'}

    # Local faster-whisper path on decoded float32 PCM (NEVER pass brand names as initial_prompt!)
    try:
        if audio_np is None:
            audio_np = _decode_pcm_ffmpeg(audio_bytes)
        model, device_used = _get_whisper_model()
        segments, info = model.transcribe(
            audio_np,
            language=None,
            initial_prompt=None,
            vad_filter=True,
            beam_size=5,
            temperature=0,
            condition_on_previous_text=False,
        )
        segs = list(segments)
        text = _normalize_whisper_units(" ".join(s.text.strip() for s in segs if s.text.strip()))
        if _looks_garbled_transcript(text):
            text = ""
            segs = []
        if segs:
            avg_lp = sum(getattr(s, "avg_logprob", -0.3) for s in segs) / len(segs)
            confidence = max(0.0, min(1.0, round(1.0 + avg_lp * 0.5, 2)))
        else:
            confidence = 0.0

        return {
            "text": text,
            "language": getattr(info, "language", hint),
            "language_confidence": float(getattr(info, "language_probability", 0) or 0),
            "confidence": confidence,
            "unclear": not bool(text) or confidence < 0.55,
            "silence": False,
            "device": device_used,
            "duration_seconds": round(len(audio_np) / 16000.0, 2) if audio_np is not None else None,
        }
    except Exception as exc:
        return {
            "text": "",
            "language": hint,
            "confidence": 0.0,
            "unclear": True,
            "silence": False,
            "device": "error",
            "error": str(exc),
        }
