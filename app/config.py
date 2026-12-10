"""Application configuration, language-to-voice mappings, and runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_raw_dataset_path = os.getenv("DATASET_PATH", "Marico_Synthetic_Data.xlsx")
EXCEL_PATH = Path(_raw_dataset_path) if Path(_raw_dataset_path).is_absolute() else (BASE_DIR / _raw_dataset_path)
OUTPUTS_DIR = Path(os.getenv("MARICO_OUTPUTS_DIR") or (BASE_DIR / "outputs"))
UPLOADED_DATASETS_DIR = OUTPUTS_DIR / "uploaded_datasets"
OMS_RECORDS_PATH = OUTPUTS_DIR / "oms_records.json"
FRONTEND_DIR = BASE_DIR / "frontend"

# Cloud-audio alternatives used only by the opt-in Gemini STT path.
GEMINI_FALLBACK_MODELS: list[str] = ["gemini-3.5-flash", "gemini-3.5-flash-lite"]

SARVAM_TTS_LOCALES = {"hi-IN", "te-IN", "kn-IN", "ml-IN", "od-IN", "en-IN", "ta-IN", "mr-IN", "gu-IN", "bn-IN", "pa-IN"}

OPENROUTER_ALLOWED_MODELS: tuple[str, ...] = (
    "anthropic/claude-haiku-5.5",
    "openai/gpt-6-luna",
    "z-ai/glm-5.3-flash",
)

# Expressive conversational primary voices + male alternatives across Indian languages + English
LANGUAGE_VOICE_MAP: dict[str, dict[str, str]] = {
    "Hindi": {
        "voice": "hi-IN-SwaraNeural",
        "male_voice": "hi-IN-MadhurNeural",
        "fallback_voice": "en-IN-NeerjaExpressiveNeural",
        "locale": "hi-IN",
        "whisper_code": "hi",
    },
    "English": {
        "voice": "en-IN-NeerjaExpressiveNeural",
        "male_voice": "en-IN-PrabhatNeural",
        "fallback_voice": "en-IN-NeerjaNeural",
        "locale": "en-IN",
        "whisper_code": "en",
    },
    "Tamil": {
        "voice": "ta-IN-PallaviNeural",
        "male_voice": "ta-IN-ValluvarNeural",
        "fallback_voice": "en-IN-NeerjaExpressiveNeural",
        "locale": "ta-IN",
        "whisper_code": "ta",
    },
    "Gujarati": {
        "voice": "gu-IN-DhwaniNeural",
        "male_voice": "gu-IN-NiranjanNeural",
        "fallback_voice": "hi-IN-SwaraNeural",
        "locale": "gu-IN",
        "whisper_code": "gu",
    },
    "Marathi": {
        "voice": "mr-IN-AarohiNeural",
        "male_voice": "mr-IN-ManoharNeural",
        "fallback_voice": "hi-IN-SwaraNeural",
        "locale": "mr-IN",
        "whisper_code": "mr",
    },
    "Telugu": {
        "voice": "te-IN-ShrutiNeural",
        "male_voice": "te-IN-MohanNeural",
        "fallback_voice": "en-IN-NeerjaExpressiveNeural",
        "locale": "te-IN",
        "whisper_code": "te",
    },
    "Kannada": {
        "voice": "kn-IN-SapnaNeural",
        "male_voice": "kn-IN-GaganNeural",
        "fallback_voice": "en-IN-NeerjaExpressiveNeural",
        "locale": "kn-IN",
        "whisper_code": "kn",
    },
    "Malayalam": {
        "voice": "ml-IN-SobhanaNeural",
        "male_voice": "ml-IN-MidhunNeural",
        "fallback_voice": "en-IN-NeerjaExpressiveNeural",
        "locale": "ml-IN",
        "whisper_code": "ml",
    },
    "Bengali": {
        "voice": "bn-IN-TanishaaNeural",
        "male_voice": "bn-IN-BashkarNeural",
        "fallback_voice": "hi-IN-SwaraNeural",
        "locale": "bn-IN",
        "whisper_code": "bn",
    },
    "Odia": {
        "voice": "or-IN-SubhasiniNeural",
        "male_voice": "bn-IN-BashkarNeural",
        "fallback_voice": "bn-IN-TanishaaNeural",
        "locale": "or-IN",
        "whisper_code": "or",
        "sarvam_code": "od-IN",
    },
    "Assamese": {
        "voice": "as-IN-YashicaNeural",
        "male_voice": "bn-IN-BashkarNeural",
        "fallback_voice": "bn-IN-TanishaaNeural",
        "locale": "as-IN",
        "whisper_code": "as",
    },
    "Punjabi": {
        "voice": "pa-IN-GurpreetNeural",
        "male_voice": "pa-IN-OjasNeural",
        "fallback_voice": "hi-IN-SwaraNeural",
        "locale": "pa-IN",
        "whisper_code": "pa",
    },
}


# Default reference pairs are explicit and language-scoped. Custom references use the same contract.
for _language, _voice in LANGUAGE_VOICE_MAP.items():
    _reference = BASE_DIR / "assets" / "indicf5_prompts" / _language.lower()
    _voice["ref_audio"] = str(_reference.with_suffix(".wav"))
    _voice["ref_text_path"] = str(_reference.with_suffix(".txt"))
    _voice["ref_text"] = _reference.with_suffix(".txt").read_text(encoding="utf-8").strip() if _reference.with_suffix(".txt").is_file() else ""

# Published IndicF5 capabilities exclude English, even with an English reference clip.
INDICF5_LANGUAGES = frozenset({
    "Assamese", "Bengali", "Gujarati", "Hindi", "Kannada", "Malayalam",
    "Marathi", "Odia", "Punjabi", "Tamil", "Telugu",
})


LANGUAGE_ALIASES: dict[str, set[str]] = {
    "Hindi": {"hindi", "hinglish", "hindi/hinglish", "hin", "हिन्दी", "हिंदी"},
    "English": {"english", "eng", "indian english", "en-us", "en-gb"},
    "Tamil": {"tamil", "tam", "தமிழ்"},
    "Gujarati": {"gujarati", "gujrati", "guj", "ગુજરાતી"},
    "Marathi": {"marathi", "mar", "मराठी"},
    "Telugu": {"telugu", "tel", "తెలుగు"},
    "Kannada": {"kannada", "kanada", "kan", "ಕನ್ನಡ"},
    "Malayalam": {"malayalam", "malyalam", "mal", "മലയാളം"},
    "Bengali": {"bengali", "bangla", "ben", "বাংলা"},
    "Odia": {"odia", "oriya", "ori", "od", "ଓଡ଼ିଆ"},
    "Assamese": {"assamese", "asamiya", "axomiya", "asm", "অসমীয়া"},
    "Punjabi": {"punjabi", "panjabi", "pan", "ਪੰਜਾਬੀ"},
}


def canonical_language(value: str | None) -> str | None:
    """Map an STT or LLM language name, native autonym, or code to a supported call language."""
    code = (value or "").strip().lower()
    if not code:
        return None
    for name, config in LANGUAGE_VOICE_MAP.items():
        if (
            code == name.lower()
            or code in LANGUAGE_ALIASES.get(name, set())
            or code in (
                config.get("whisper_code", ""), config.get("locale", "").lower(),
                config.get("sarvam_code", "").lower(),
            )
        ):
            return name
    return None


def get_voice_config(language: str) -> dict[str, str]:
    """Return voice config for any language, gracefully falling back to expressive Indian English."""
    if not language:
        return LANGUAGE_VOICE_MAP["English"]
    if language in LANGUAGE_VOICE_MAP:
        return LANGUAGE_VOICE_MAP[language]
    low = language.strip().lower()
    for k, v in LANGUAGE_VOICE_MAP.items():
        if k.lower() == low:
            return v
    return LANGUAGE_VOICE_MAP["English"]


@dataclass
class RuntimeConfig:
    """Mutable runtime settings editable via .env or Web UI API."""

    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "sarvam"))
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-4-hydrogen"))
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = field(default_factory=lambda: os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"))
    groq_stt_model: str = field(default_factory=lambda: os.getenv("GROQ_STT_MODEL", "whisper-large-v3"))
    groq_fallback_models: str = field(default_factory=lambda: os.getenv("GROQ_FALLBACK_MODELS", "qwen/qwen3.8-27b,openai/gpt-oss-20b"))
    openrouter_api_key: str = field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY", ""))
    openrouter_model: str = field(default_factory=lambda: os.getenv("OPENROUTER_MODEL", "openai/gpt-6-luna"))
    ollama_base_url: str = field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"))
    ollama_model: str = field(default_factory=lambda: os.getenv("OLLAMA_MODEL", "qwen3:4b"))
    tts_provider: str = field(default_factory=lambda: os.getenv("TTS_PROVIDER", "hybrid"))
    tts_voices_json: str = field(default_factory=lambda: os.getenv("TTS_VOICES_JSON", "{}"))
    indicf5_model: str = "ai4bharat/IndicF5"
    stt_provider: str = field(default_factory=lambda: os.getenv("STT_PROVIDER", "sarvam"))
    speaking_speed: float = field(default_factory=lambda: max(0.5, min(2.0, float(os.getenv("SPEAKING_SPEED", "1.15")))))
    sarvam_api_key: str = field(default_factory=lambda: os.getenv("SARVAM_API_KEY", ""))
    sarvam_model: str = field(default_factory=lambda: os.getenv("SARVAM_MODEL", "sarvam-105b-conversations"))
    elevenlabs_api_key: str = field(default_factory=lambda: os.getenv("ELEVENLABS_API_KEY", ""))
    hf_token: str = field(default_factory=lambda: os.getenv("HF_TOKEN", ""))
    indicf5_python: str = field(default_factory=lambda: os.getenv("INDICF5_PYTHON", str(BASE_DIR / ".venv_indicf5" / "bin" / "python")))
    whisper_model: str = field(default_factory=lambda: os.getenv("WHISPER_MODEL", "large-v3-turbo"))
    local_gpu_pricing_mode: str = field(default_factory=lambda: os.getenv("LOCAL_GPU_PRICING_MODE", "local_electricity"))
    simulated_hour: int = 16

    def llm_provider_chain(self) -> list[str]:
        """Try the selected brain first, then configured cloud alternatives, then offline."""
        pref = (self.llm_provider or "sarvam").strip().lower()
        if pref == "deterministic":
            return ["deterministic-fallback"]
        if pref == "ollama":
            return [f"ollama:{self.ollama_model}", "deterministic-fallback"]
        configured = {
            "gemini": f"gemini:{self.gemini_model}" if self.gemini_api_key else None,
            "sarvam": f"sarvam:{self.sarvam_model}" if self.sarvam_api_key else None,
            "groq": f"groq:{self.groq_model}" if self.groq_api_key else None,
            "openrouter": f"openrouter:{self.openrouter_model}"
            if self.openrouter_api_key and self.openrouter_model in OPENROUTER_ALLOWED_MODELS else None,
        }
        order = list(dict.fromkeys([pref, "sarvam", "groq", "gemini", "openrouter"]))
        chain = []
        for name in order:
            if not configured.get(name):
                continue
            chain.append(configured[name])
            if name == 'groq':
                chain.extend('groq:'+model.strip() for model in self.groq_fallback_models.split(',') if model.strip())
        return list(dict.fromkeys(chain)) + ["deterministic-fallback"]

    def active_provider_label(self) -> str:
        """Configured primary; each turn reports the provider that actually answered."""
        return self.llm_provider_chain()[0]

    def active_stt_label(self) -> str:
        """Choose configured speech without silently downloading a local model."""
        pref = (self.stt_provider or "sarvam").strip().lower()
        if pref == "sarvam" and not self.sarvam_api_key:
            return "groq" if self.groq_api_key else "browser"
        return pref if pref in {"whisper", "regional", "sarvam", "groq", "auto", "browser"} else "browser"

    def active_tts_label(self) -> str:
        """Resolve the selected voice backend, using Edge if its key is missing."""
        pref = (self.tts_provider or "edge-male").lower()
        if pref in {"hybrid", "indicf5"}:
            return "Edge Indian English + IndicF5 Indian languages"
        if pref == "sarvam" and self.sarvam_api_key:
            return "sarvam:bulbul-v3"
        if pref == "elevenlabs" and self.elevenlabs_api_key:
            return "elevenlabs:flash-v2.5"
        if pref == "edge-expressive":
            return "edge-expressive"
        return "edge-male"


runtime_config = RuntimeConfig()
