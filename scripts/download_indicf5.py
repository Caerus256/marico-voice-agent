"""Prepare reference prompts and download/verify AI4Bharat IndicF5 weights on GPU.

Usage:
    .venv/bin/python scripts/download_indicf5.py --prompts-only
    HF_TOKEN=hf_xxx .venv/bin/python scripts/download_indicf5.py
    .venv/bin/python scripts/download_indicf5.py --token hf_xxx
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from dotenv import load_dotenv
load_dotenv(BASE_DIR / ".env")

import edge_tts

PROMPTS_DIR = BASE_DIR / "assets" / "indicf5_prompts"

REFERENCE_SCRIPTS: dict[str, tuple[str, str]] = {
    "Telugu": (
        "te-IN-MohanNeural",
        "నమస్కారం అండి, మీ దుకాణం స్టాక్ మరియు ఆర్డర్ వివరాల కోసం మారికో నుండి మాట్లాడుతున్నాను.",
    ),
    "Hindi": (
        "hi-IN-MadhurNeural",
        "नमस्ते जी, मैं मैरिको से आपकी दुकान के स्टॉक और नए ऑर्डर के बारे में बात कर रहा हूँ।",
    ),
    "Tamil": (
        "ta-IN-ValluvarNeural",
        "வணக்கம், உங்கள் கடையின் ஸ்டாக் மற்றும் புதிய ஆர்டர் குறித்து மாரிகோவில் இருந்து பேசுகிறேன்.",
    ),
    "Kannada": (
        "kn-IN-GaganNeural",
        "ನಮಸ್ಕಾರ, ನಿಮ್ಮ ಅಂಗಡಿಯ ಸ್ಟಾಕ್ ಮತ್ತು ಹೊಸ ಆರ್ಡರ್ ಬಗ್ಗೆ ಮಾರಿಕೋದಿಂದ ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ.",
    ),
    "Malayalam": (
        "ml-IN-MidhunNeural",
        "നമസ്കാരം, നിങ്ങളുടെ കടയിലെ സ്റ്റോക്കും പുതിയ ഓർഡറും സംബന്ധിച്ച് മാരിക്കോയിൽ നിന്ന് സംസാരിക്കുന്നു.",
    ),
    "Marathi": (
        "mr-IN-ManoharNeural",
        "नमस्कार, तुमच्या दुकानाच्या स्टॉक आणि नवीन ऑर्डरसाठी मी मॅरिकोमधून बोलत आहे.",
    ),
    "Gujarati": (
        "gu-IN-NiranjanNeural",
        "નમસ્તે, તમારી દુકાનના સ્ટોક અને નવા ઓર્ડર વિશે હું મેરિકોમાંથી વાત કરી રહ્યો છું.",
    ),
    "Bengali": (
        "bn-IN-BashkarNeural",
        "নমস্কার, আপনার দোকানের স্টক এবং নতুন অর্ডারের জন্য আমি ম্যারিকো থেকে বলছি।",
    ),
    "Odia": (
        "or-IN-SubhasiniNeural",
        "ନମସ୍କାର, ଆପଣଙ୍କ ଦୋକାନର ଷ୍ଟକ୍ ଏବଂ ନୂଆ ଅର୍ଡର ପାଇଁ ମୁଁ ମାରିକୋରୁ କହୁଛି।",
    ),
    "Assamese": (
        "as-IN-YashicaNeural",
        "নমস্কাৰ, আপোনাৰ দোকানৰ ষ্টক আৰু নতুন অৰ্ডাৰৰ বাবে মই মেৰিকোৰ পৰা কৈছোঁ।",
    ),
    "Punjabi": (
        "pa-IN-OjasNeural",
        "ਸਤ ਸ੍ਰੀ ਅਕਾਲ, ਤੁਹਾਡੀ ਦੁਕਾਨ ਦੇ ਸਟਾਕ ਅਤੇ ਨਵੇਂ ਆਰਡਰ ਲਈ ਮੈਂ ਮੈਰੀਕੋ ਤੋਂ ਬੋਲ ਰਿਹਾ ਹਾਂ।",
    ),
}


async def generate_reference_prompts() -> None:
    """Create crisp 24 kHz mono WAV reference clips for IndicF5 zero-shot voice cloning.

    Uses Edge-TTS for languages with native Edge neural voices, Sarvam Bulbul v3 for
    Odia/Punjabi (not offered by Edge-TTS), and Edge Bengali-script fallback for Assamese.
    """
    from app.config import get_voice_config, runtime_config
    from app.voice import _synthesize_sarvam

    PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    for lang, (voice_name, transcript) in REFERENCE_SCRIPTS.items():
        wav_path = PROMPTS_DIR / f"{lang.lower()}.wav"
        txt_path = PROMPTS_DIR / f"{lang.lower()}.txt"
        if wav_path.exists() and wav_path.stat().st_size > 4000:
            if not txt_path.exists() or not txt_path.read_text(encoding="utf-8").strip():
                raise RuntimeError(f"Existing reference {wav_path.name} has no exact transcript. Restore it before continuing.")
            # A reference and its transcript are a pair; new example text cannot relabel existing audio.
            continue
        raw_audio: bytes | None = None
        # Use only the requested language; a different language's audio is not a native prompt.
        edge_candidates = [voice_name]
        for cand_voice in edge_candidates:
            try:
                comm = edge_tts.Communicate(transcript, cand_voice, rate="+0%")
                mp3_chunks: list[bytes] = []
                async for chunk in comm.stream():
                    if chunk.get("type") == "audio":
                        mp3_chunks.append(chunk["data"])
                mp3 = b"".join(mp3_chunks)
                if mp3:
                    raw_audio = mp3
                    break
            except Exception:
                continue
        # 2. Fall back to Sarvam Bulbul v3 (covers Odia od-IN and Punjabi pa-IN natively)
        if not raw_audio and runtime_config.sarvam_api_key:
            try:
                cfg = get_voice_config(lang)
                locale = cfg.get("sarvam_code") or cfg.get("locale", "")
                raw_audio = await _synthesize_sarvam(transcript, locale)
            except Exception:
                raw_audio = None
        if not raw_audio:
            print(f"  [WARN] Could not synthesize prompt for {lang} ({voice_name})")
            continue
        try:
            subprocess.run(
                ["ffmpeg", "-nostdin", "-y", "-i", "pipe:0", "-ar", "24000", "-ac", "1", "-f", "wav", str(wav_path)],
                input=raw_audio,
                capture_output=True,
                check=True,
            )
            txt_path.write_text(transcript, encoding="utf-8")
            print(f"  [OK] Prompt saved: {wav_path.name} ({wav_path.stat().st_size // 1024} KB)")
        except Exception as exc:
            print(f"  [WARN] Failed ffmpeg conversion for {lang}: {exc}")


def download_and_benchmark(hf_token: str) -> int:
    indic_py = BASE_DIR / ".venv_indicf5" / "bin" / "python"
    if not indic_py.exists():
        print("ERROR: .venv_indicf5 not found. Create it with PyTorch cu128 + IndicF5 first.")
        return 1
    env = dict(os.environ)
    if hf_token:
        env["HF_TOKEN"] = hf_token

    code = """
import os, time, soundfile as sf, torch, torchaudio
from transformers import AutoModel
def _sf_load(path, *args, **kwargs):
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return torch.from_numpy(data.T.copy()), sr
torchaudio.load = _sf_load
tok = os.getenv("HF_TOKEN") or None
print("CUDA available:", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu")
t0 = time.monotonic()
model = AutoModel.from_pretrained("ai4bharat/IndicF5", trust_remote_code=True, token=tok)
device = "cuda" if torch.cuda.is_available() else "cpu"
model = model.to(device).eval()
print(f"Model loaded on {device} in {time.monotonic()-t0:.2f}s")
for lang, text in [
    ("telugu", "మీ ఆర్డర్‌లో 10 పీసులు Parachute Coconut Oil 500 ml చేర్చాను. మొత్తం 1760 రూపాయలు."),
    ("hindi", "आपके ऑर्डर में 10 पीस Parachute Coconut Oil 500 ml जोड़ दिए हैं। कुल 1760 रुपये।"),
]:
    ref_wav = f"assets/indicf5_prompts/{lang}.wav"
    ref_txt = open(f"assets/indicf5_prompts/{lang}.txt", encoding="utf-8").read().strip()
    s = time.monotonic()
    with torch.inference_mode():
        wav = model(text, ref_audio_path=ref_wav, ref_text=ref_txt)
    dur = len(wav) / 24000.0
    elapsed = time.monotonic() - s
    print(f"  [{lang}] generated {dur:.2f}s audio in {elapsed:.2f}s (RTF={elapsed/max(dur,0.01):.2f})")
"""
    proc = subprocess.run([str(indic_py), "-c", code], cwd=str(BASE_DIR), env=env)
    return proc.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="Download prompts and AI4Bharat IndicF5 weights.")
    parser.add_argument("--token", default="", help="Hugging Face access token (hf_...)")
    parser.add_argument("--prompts-only", action="store_true", help="Only generate local reference prompt WAVs")
    args = parser.parse_args()

    print("1. Preparing reference speaker prompts in assets/indicf5_prompts/...")
    asyncio.run(generate_reference_prompts())
    if args.prompts_only:
        return 0

    tok = (args.token or os.getenv("HF_TOKEN") or "").strip()
    if not tok:
        print(
            "\nNOTE: ai4bharat/IndicF5 is a gated Hugging Face repository (instant auto-approval).\n"
            "  1. Visit https://huggingface.co/ai4bharat/IndicF5 and click 'Agree and access repository'.\n"
            "  2. Create a free Read token at https://huggingface.co/settings/tokens.\n"
            "  3. Run: HF_TOKEN=hf_YOUR_TOKEN .venv/bin/python scripts/download_indicf5.py\n"
            "     (or paste your HF_TOKEN in AI Settings in the web UI)."
        )
        return 2

    print("\n2. Downloading ai4bharat/IndicF5 and benchmarking on GPU...")
    return download_and_benchmark(tok)


if __name__ == "__main__":
    raise SystemExit(main())
