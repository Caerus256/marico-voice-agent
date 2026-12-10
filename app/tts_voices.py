"""Language-scoped F5 reference recordings and checkpoint capabilities."""
from __future__ import annotations

import io
import json
from pathlib import Path
import re
import subprocess
import uuid
import wave

from app.config import BASE_DIR, INDICF5_LANGUAGES, LANGUAGE_VOICE_MAP, canonical_language, runtime_config

INDICF5_PROMPTS_DIR = BASE_DIR / "assets" / "indicf5_prompts"
INDICF5_MODELS = ("ai4bharat/IndicF5",)
ACTIVE_F5_MODELS = INDICF5_MODELS
ENGLISH_EDGE_VOICES = [
    {"id": "en-IN-PrabhatNeural", "name": "Prabhat · Indian English"},
    {"id": "en-IN-NeerjaNeural", "name": "Neerja · Indian English"},
]
F5_REFERENCE_LANGUAGES = INDICF5_LANGUAGES | {"English"}


def f5_languages(model_id: str | None = None) -> frozenset[str]:
    return F5_REFERENCE_LANGUAGES


def reference_pair(language: str, voice_id: str, directory: Path | None = None) -> tuple[Path | None, str]:
    directory = directory or INDICF5_PROMPTS_DIR
    language = canonical_language(language)
    if language not in F5_REFERENCE_LANGUAGES:
        return None, ""
    if voice_id == "default":
        wav = directory / Path(LANGUAGE_VOICE_MAP[language]["ref_audio"]).name
    elif re.fullmatch(r"[a-f0-9]{32}", voice_id):
        wav = directory / "custom" / language.lower() / f"{voice_id}.wav"
    else:
        return None, ""
    try:
        transcript = wav.with_suffix(".txt").read_text(encoding="utf-8").strip()
        if transcript and wav.is_file() and wav.stat().st_size:
            return wav, transcript
    except (OSError, UnicodeError):
        pass
    return None, ""


def voice_catalog() -> dict:
    indic = {}
    for language in sorted(F5_REFERENCE_LANGUAGES):
        choices = []
        if reference_pair(language, "default")[0]:
            choices.append({"id": "default", "name": "Original reference"})
        for meta in sorted((INDICF5_PROMPTS_DIR / "custom" / language.lower()).glob("*.json")):
            try:
                item = json.loads(meta.read_text(encoding="utf-8"))
                if reference_pair(language, meta.stem)[0] and isinstance(item.get("name"), str):
                    choices.append({"id": meta.stem, "name": item["name"][:60]})
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        indic[language] = choices
    return {
        "indicf5": indic,
        "edge-male": {"English": ENGLISH_EDGE_VOICES},
    }


def voice_selections() -> dict:
    try:
        value = json.loads(runtime_config.tts_voices_json)
        return {key: value[key] for key in ("indicf5", "edge-male") if key in value} if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def selected_voice(provider: str, language: str) -> str:
    language = canonical_language(language)
    choices = voice_selections().get(provider, {})
    voice_id = choices.get(language) if isinstance(choices, dict) else None
    if provider == "indicf5":
        return voice_id if isinstance(voice_id, str) and reference_pair(language, voice_id)[0] else "default"
    if provider in {"edge-male", "edge-expressive"} and language == "English":
        return voice_id if voice_id in {v["id"] for v in ENGLISH_EDGE_VOICES} else "en-IN-PrabhatNeural"
    return ""


def validate_selections(selections: dict) -> dict:
    catalog = voice_catalog()
    normalized = {}
    for provider, languages in selections.items():
        if provider not in catalog or not isinstance(languages, dict):
            raise ValueError("Choose an IndicF5 reference or an Indian-English Edge speaker.")
        normalized[provider] = {}
        for language, voice_id in languages.items():
            language = canonical_language(language)
            if voice_id not in {item["id"] for item in catalog[provider].get(language, [])}:
                raise ValueError(f"Invalid {provider} voice for {language or 'this language'}.")
            normalized[provider][language] = voice_id
    return normalized


def save_reference(raw: bytes, language: str, name: str, transcript: str) -> dict:
    language = canonical_language(language)
    if language not in F5_REFERENCE_LANGUAGES:
        raise ValueError("Choose a supported Indian language or English for the reference recording.")
    name, transcript = name.strip(), transcript.strip()
    if not 1 <= len(name) <= 60 or not 1 <= len(transcript) <= 1200:
        raise ValueError("Provide a voice name (up to 60 characters) and the exact transcript (up to 1,200 characters).")
    if not raw or len(raw) > 10_000_000:
        raise ValueError("Reference audio must be smaller than 10 MB.")
    # Restrict decoding to this byte stream; uploaded playlists cannot open local files or URLs.
    try:
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-t", "21", "-ac", "1", "-ar", "24000", "-f", "wav", "-acodec", "pcm_s16le", "pipe:1"],
            input=raw, capture_output=True, timeout=15, check=True,
        )
        with wave.open(io.BytesIO(result.stdout), "rb") as audio:
            frames = audio.readframes(24_000 * 21)
            duration = len(frames) / 48_000
        import numpy as np
        samples = np.frombuffer(frames, dtype="<i2").astype(float) / 32768
        if not 5 <= duration <= 8 or not samples.size or float(np.std(samples)) < 0.001:
            raise ValueError("Use a clear, non-silent 5–8 second recording with its exact transcript.")
    except (subprocess.SubprocessError, OSError, wave.Error, EOFError) as exc:
        raise ValueError("Could not decode the reference audio. Upload a valid WAV, MP3, OGG or WebM file.") from exc
    directory = INDICF5_PROMPTS_DIR / "custom" / language.lower()
    directory.mkdir(parents=True, exist_ok=True)
    voice_id = uuid.uuid4().hex
    path = directory / voice_id
    # Publish metadata last so an interrupted upload is never offered in the selector.
    path.with_suffix(".wav").write_bytes(result.stdout)
    path.with_suffix(".txt").write_text(transcript, encoding="utf-8")
    path.with_suffix(".json").write_text(json.dumps({"name": name}, ensure_ascii=False), encoding="utf-8")
    return {"id": voice_id, "name": name, "language": language}
