"""Persistent GPU worker for local AI4Bharat IndicF5 TTS.

Runs inside `.venv_indicf5/bin/python` so PyTorch CUDA 12.8 + transformers<4.50 + numpy 1.26.4
stay cleanly isolated from the main FastAPI environment. Communicates via newline-delimited JSON
over stdin/stdout; all library logs are redirected to stderr.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

# Keep stdout strictly reserved for JSON protocol responses
_PROTO_OUT = sys.stdout
sys.stdout = sys.stderr


def _send(payload: dict) -> None:
    _PROTO_OUT.write(json.dumps(payload, ensure_ascii=False) + "\n")
    _PROTO_OUT.flush()


def main() -> None:
    model_id = sys.argv[1] if len(sys.argv) > 1 else "ai4bharat/IndicF5"
    if model_id != "ai4bharat/IndicF5":
        raise ValueError("Unsupported F5 checkpoint")
    model = None
    device = "cpu"
    device_label = "cpu"
    ref_cache: dict[tuple[str, str], tuple[str, str]] = {}
    infer_fn = None
    preprocess_ref_fn = None

    def ensure_model(hf_token: str | None = None):
        nonlocal model, device, device_label, infer_fn, preprocess_ref_fn
        if model is not None:
            return model
        import soundfile as sf
        import torch
        import torchaudio
        from transformers import AutoModel

        # torchaudio 2.11+ delegates load() to torchcodec; use soundfile directly for WAV prompts.
        def _sf_load(path, *args, **kwargs):
            data, sr = sf.read(str(path), dtype="float32", always_2d=True)
            return torch.from_numpy(data.T.copy()), sr

        torchaudio.load = _sf_load

        try:
            from f5_tts.infer.utils_infer import infer_process, preprocess_ref_audio_text
            infer_fn = infer_process
            preprocess_ref_fn = preprocess_ref_audio_text
        except Exception:
            infer_fn = None
            preprocess_ref_fn = None

        tok = (hf_token or os.getenv("HF_TOKEN") or "").strip() or None
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is unavailable. Run the app from your host terminal to test local F5 speech.")
        device = "cuda"
        device_label = (
            f"cuda:{torch.cuda.get_device_name(0)}"
            if device == "cuda"
            else "cpu"
        )
        with contextlib.redirect_stdout(sys.stderr):
            loaded = AutoModel.from_pretrained(
                "ai4bharat/IndicF5", trust_remote_code=True, token=tok, local_files_only=True,
            )
            loaded = loaded.to(device)
            loaded.eval()
        model = loaded
        return model

    _send({"ok": True, "event": "worker_started"})

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as exc:
            _send({"ok": False, "error": f"Invalid JSON: {exc}"})
            continue

        cmd = req.get("cmd")
        if cmd == "ping":
            _send({"ok": True, "loaded": model is not None, "device": device_label})
            continue
        if cmd == "shutdown":
            _send({"ok": True, "event": "shutdown"})
            break

        if cmd == "synth":
            text = str(req.get("text") or "").strip()
            ref_audio = str(req.get("ref_audio") or "").strip()
            ref_text = str(req.get("ref_text") or "").strip()
            hf_token = req.get("hf_token")
            if not text:
                _send({"ok": False, "error": "Empty text"})
                continue
            if not ref_audio or not Path(ref_audio).exists():
                _send({"ok": False, "error": f"Missing reference audio: {ref_audio}"})
                continue
            t0 = time.monotonic()
            try:
                import numpy as np
                import soundfile as sf
                import torch

                m = ensure_model(hf_token)
                autocast_ctx = (
                    torch.autocast("cuda", dtype=torch.bfloat16)
                    if device == "cuda"
                    else contextlib.nullcontext()
                )
                with torch.inference_mode(), autocast_ctx, contextlib.redirect_stdout(sys.stderr):
                    if infer_fn and preprocess_ref_fn and hasattr(m, "ema_model") and hasattr(m, "vocoder"):
                        cache_key = (ref_audio, ref_text)
                        if cache_key not in ref_cache:
                            ref_cache[cache_key] = preprocess_ref_fn(ref_audio, ref_text, device=device)
                        c_ref_audio, c_ref_text = ref_cache[cache_key]
                        audio, _, _ = infer_fn(
                            c_ref_audio,
                            c_ref_text,
                            text,
                            m.ema_model,
                            m.vocoder,
                            mel_spec_type="vocos",
                            nfe_step=32,
                            speed=1.0,
                            device=device,
                        )
                    else:
                        audio = m(text, ref_audio_path=ref_audio, ref_text=ref_text)
                arr = np.asarray(audio)
                if arr.dtype == np.int16:
                    arr = arr.astype(np.float32) / 32768.0
                else:
                    arr = arr.astype(np.float32)
                # Fast loudness normalization to -20 dBFS without pydub roundtrip overhead
                rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
                if rms > 1e-6:
                    target_rms = 0.1  # -20 dBFS
                    gain = min(target_rms / rms, 4.0)
                    arr = np.clip(arr * gain, -0.98, 0.98)
                buf = io.BytesIO()
                sf.write(buf, arr, samplerate=24000, format="WAV", subtype="PCM_16")
                wav_bytes = buf.getvalue()
                _send({
                    "ok": True,
                    "audio_base64": base64.b64encode(wav_bytes).decode("ascii"),
                    "device": device_label,
                    "ms": round((time.monotonic() - t0) * 1000),
                })
            except Exception as exc:
                msg = str(exc)
                if "GatedRepoError" in type(exc).__name__ or "401" in msg or "gated" in msg.lower():
                    msg = (
                        "ai4bharat/IndicF5 is a gated Hugging Face repo. Accept terms at "
                        "https://huggingface.co/ai4bharat/IndicF5 and add HF_TOKEN=hf_... in .env or AI settings."
                    )
                _send({"ok": False, "error": f"{type(exc).__name__}: {msg}"})
            continue

        _send({"ok": False, "error": f"Unknown command: {cmd}"})


if __name__ == "__main__":
    main()
