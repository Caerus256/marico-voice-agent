"""Per-call and per-language AI cost & token telemetry (LLM, tool-calling, STT, TTS).

Explicitly distinguishes cloud API billing (per-token / per-second / per-char) from
local GPU inference (electricity-only vs. serverless GPU vs. dedicated cloud T4/L4),
and attaches the exact pricing basis to every call and category.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.config import runtime_config

# Published 2026 cloud API rates in INR (excl. GST); USD-billed providers converted at ₹85/USD.
LLM_RATES_INR_PER_1M: dict[str, dict[str, float]] = {
    "sarvam": {"input": 10.0, "cached_input": 0.25, "output": 25.0},
    "gemini": {"input": 12.75, "cached_input": 3.19, "output": 51.0},
    "groq": {"input": 12.75, "cached_input": 6.38, "output": 51.0},
    "openrouter": {"input": 21.25, "cached_input": 5.31, "output": 85.0},
    "ollama": {"input": 0.0, "cached_input": 0.0, "output": 0.0},
    "deterministic": {"input": 0.0, "cached_input": 0.0, "output": 0.0},
}

STT_RATES_INR_PER_MIN: dict[str, float] = {
    "sarvam": 0.49,
    "groq": 0.09,
    "gemini": 0.15,
    "whisper": 0.0,
    "regional": 0.0,
    "browser": 0.0,
    "none": 0.0,
}

TTS_RATES_INR_PER_1K_CHARS: dict[str, float] = {
    "sarvam:bulbul-v4": 2.00,
    "sarvam": 3.00,
    "elevenlabs": 12.75,
    "indicf5": 0.0,  # Priced dynamically by active GPU compute seconds via LOCAL_GPU_PRICING_MODES
    "edge": 0.0,
    "browser": 0.0,
}

# Local / self-hosted GPU inference modes (INR per active GPU second).
LOCAL_GPU_PRICING_MODES: dict[str, dict[str, Any]] = {
    "local_electricity": {
        "label": "Local GPU · Electricity Only",
        "inr_per_gpu_sec": 0.000333,  # ~120 W load @ ₹10/kWh -> ₹0.000333 / GPU-sec (₹0 API)
        "basis": "Local GPU electricity (~120W @ ₹10/kWh · ₹0 API)",
        "api_fee_inr": 0.0,
    },
    "serverless_gpu": {
        "label": "Serverless GPU (per active sec)",
        "inr_per_gpu_sec": 0.020,  # ~₹0.02/GPU-sec on RunPod/Modal L4/4090, scales to zero
        "basis": "Serverless GPU (₹0.020 / active GPU-sec · ₹0 idle)",
        "api_fee_inr": 0.0,
    },
    "cloud_t4": {
        "label": "Dedicated Cloud T4 (₹40/hr @ 50% util)",
        "inr_per_gpu_sec": 0.0222,  # ₹40/hr ÷ (3600 × 0.50 util)
        "basis": "Dedicated Cloud T4 (₹40/hr @ 50% util)",
        "api_fee_inr": 0.0,
    },
    "cloud_l4": {
        "label": "Dedicated Cloud L4 (₹72/hr @ 50% util)",
        "inr_per_gpu_sec": 0.040,  # ₹72/hr ÷ (3600 × 0.50 util)
        "basis": "Dedicated Cloud L4 (₹72/hr @ 50% util)",
        "api_fee_inr": 0.0,
    },
}

# Average GPU compute speed for local IndicF5 at nfe_step=16 (measured ~1.93s for ~150 chars ≈ 80-100 chars/sec)
INDICF5_CHARS_PER_GPU_SEC: float = 95.0

TASK_TO_CATEGORY: dict[str, str] = {
    "interpret_turn": "llm_planning",
    "classify_resume_response": "llm_planning",
    "check_sales_context": "llm_planning",
    "quantity_phrase": "llm_planning",
    "resolve_unit_correction": "llm_validation",
    "resolve_initial_reply_role": "llm_validation",
    "resolve_cancel_scope": "llm_validation",
    "extract_quantity_evidence": "llm_planning",
    "render_grounded_reply": "llm_rendering",
    "translate_confirmation": "llm_rendering",
    "translate_sales_reply": "llm_rendering",
    "compose_complaint_reply": "llm_rendering",
    "compose_prior_call_reply": "llm_rendering",
    "readback_side_remark": "llm_rendering",
    "recovery_reply": "llm_rendering",
    "validate_reply": "llm_validation",
    "validate_scenario": "llm_validation",
    "tool_calling_agent": "llm_tool_calling",
}

CATEGORY_LABELS: dict[str, str] = {
    "llm_planning": "LLM · Planning & Extraction",
    "llm_rendering": "LLM · Regional Reply Rendering",
    "llm_tool_calling": "LLM · Open Tool-Calling Loop",
    "llm_validation": "LLM · Guardrail Validation",
    "stt": "STT · Speech-to-Text",
    "tts": "TTS · Text-to-Speech",
}

# Measured spoken character ratios vs English across our 12 catalog languages (REGIONAL_GREETINGS + readbacks)
LANGUAGE_CHAR_RATIO_VS_EN: dict[str, float] = {
    "English": 1.00,
    "Hindi": 0.97,
    "Telugu": 0.86,
    "Tamil": 0.83,
    "Kannada": 0.81,
    "Malayalam": 0.80,
    "Marathi": 0.75,
    "Gujarati": 0.75,
    "Odia": 0.75,
    "Assamese": 0.75,
    "Bengali": 0.74,
    "Punjabi": 0.74,
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_local_gpu_mode(mode: str | None = None) -> str:
    m = (mode or getattr(runtime_config, "local_gpu_pricing_mode", "local_electricity") or "local_electricity").strip().lower()
    return m if m in LOCAL_GPU_PRICING_MODES else "local_electricity"


def llm_provider_family(provider: str | None) -> str:
    low = (provider or "").strip().lower()
    for fam in ("sarvam", "gemini", "groq", "openrouter", "ollama", "deterministic"):
        if low.startswith(fam):
            return fam
    return "sarvam" if low else "deterministic"


def stt_provider_family(device_or_engine: str | None) -> str:
    low = (device_or_engine or "").strip().lower()
    if "sarvam" in low or "saaras" in low:
        return "sarvam"
    if "groq" in low:
        return "groq"
    if "gemini" in low:
        return "gemini"
    if "whisper" in low or "cuda" in low or "cpu" in low:
        return "whisper"
    if "google" in low or "regional" in low:
        return "regional"
    if "browser" in low:
        return "browser"
    return "none"


def tts_provider_family(voice_label: str | None) -> str:
    low = (voice_label or "").strip().lower()
    if "bulbul-v4" in low or "bulbul:v4" in low:
        return "sarvam:bulbul-v4"
    if "sarvam" in low or "bulbul" in low:
        return "sarvam"
    if "elevenlabs" in low:
        return "elevenlabs"
    if "indicf5" in low:
        return "indicf5"
    if "neural" in low or "edge" in low:
        return "edge"
    return "browser"


def compute_local_gpu_cost_inr(gpu_seconds: float, local_gpu_mode: str | None = None) -> float:
    mode = resolve_local_gpu_mode(local_gpu_mode)
    rate = LOCAL_GPU_PRICING_MODES[mode]["inr_per_gpu_sec"]
    return round(max(0.0, float(gpu_seconds or 0.0)) * rate, 6)


def describe_pricing_basis(category: str, provider: str | None, local_gpu_mode: str | None = None, cached: bool = False) -> str:
    mode = resolve_local_gpu_mode(local_gpu_mode)
    gpu_basis = LOCAL_GPU_PRICING_MODES[mode]["basis"]
    if category.startswith("llm_"):
        fam = llm_provider_family(provider)
        if fam == "sarvam":
            return "Sarvam 105B API (₹10/1M in · ₹0.25/1M cached · ₹25/1M out)"
        if fam == "gemini":
            return "Gemini API (₹12.75/1M in · ₹51/1M out)"
        if fam == "groq":
            return "Groq Cloud API (₹12.75/1M in · ₹51/1M out)"
        if fam == "openrouter":
            return "OpenRouter API (₹21.25/1M in · ₹85/1M out)"
        if fam == "ollama":
            return f"Ollama Local · {gpu_basis}"
        return "Deterministic Offline Engine (₹0)"
    if category == "stt":
        fam = stt_provider_family(provider)
        if fam == "sarvam":
            return "Sarvam Saaras v4 API (₹0.49/min billed/sec)"
        if fam == "groq":
            return "Groq Whisper API (₹0.09/min)"
        if fam == "gemini":
            return "Gemini Audio STT API (₹0.15/min)"
        if fam == "whisper":
            return f"Local Faster-Whisper · {gpu_basis}"
        if fam == "regional":
            return "Google Web Speech (Free · ₹0)"
        return "Browser WebSpeech (Free · ₹0)"
    if category == "tts":
        fam = tts_provider_family(provider)
        suffix = " · LRU cache hit (₹0)" if cached else ""
        if fam == "sarvam":
            return f"Sarvam Bulbul v3 API (₹3.00/1k chars){suffix}"
        if fam == "sarvam:bulbul-v4":
            return f"Sarvam Bulbul v4 Flash API (₹2.00/1k chars){suffix}"
        if fam == "elevenlabs":
            return f"ElevenLabs Flash v2.5 API (₹12.75/1k chars){suffix}"
        if fam == "indicf5":
            return f"IndicF5 Local GPU · {gpu_basis}{suffix}"
        if fam == "edge":
            return f"Edge Neural TTS (Free cloud · ₹0){suffix}"
        return "Browser SpeechSynthesis (Free · ₹0)"
    return "Standard"


def compute_llm_cost_inr(
    provider: str | None,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
    gpu_seconds: float | None = None,
    local_gpu_mode: str | None = None,
) -> float:
    fam = llm_provider_family(provider)
    if fam == "ollama":
        est_sec = gpu_seconds if gpu_seconds is not None else ((max(0, prompt_tokens) / 2000.0) + (max(0, completion_tokens) / 45.0))
        return compute_local_gpu_cost_inr(est_sec, local_gpu_mode)
    rates = LLM_RATES_INR_PER_1M[fam]
    cached = max(0, min(int(cached_tokens or 0), int(prompt_tokens or 0)))
    uncached = max(0, int(prompt_tokens or 0) - cached)
    out_tok = max(0, int(completion_tokens or 0))
    cost = (
        (uncached * rates["input"])
        + (cached * rates["cached_input"])
        + (out_tok * rates["output"])
    ) / 1_000_000.0
    return round(cost, 6)


def compute_stt_cost_inr(
    provider: str | None,
    duration_seconds: float,
    compute_seconds: float | None = None,
    local_gpu_mode: str | None = None,
) -> float:
    fam = stt_provider_family(provider)
    if fam == "whisper":
        gpu_sec = compute_seconds if compute_seconds is not None else max(0.2, float(duration_seconds or 0.0) * 0.12)
        return compute_local_gpu_cost_inr(gpu_sec, local_gpu_mode)
    rate = STT_RATES_INR_PER_MIN[fam]
    secs = max(0.0, float(duration_seconds or 0.0))
    return round((secs / 60.0) * rate, 6)


def compute_tts_cost_inr(
    provider: str | None,
    billable_chars: int,
    cached: bool = False,
    gpu_seconds: float | None = None,
    local_gpu_mode: str | None = None,
) -> float:
    if cached or billable_chars <= 0:
        return 0.0
    fam = tts_provider_family(provider)
    if fam in {"indicf5"}:
        secs = gpu_seconds if gpu_seconds is not None else (billable_chars / INDICF5_CHARS_PER_GPU_SEC if fam == "indicf5" else 0.0)
        return compute_local_gpu_cost_inr(secs, local_gpu_mode)
    rate = TTS_RATES_INR_PER_1K_CHARS[fam]
    return round((billable_chars / 1000.0) * rate, 6)


def make_llm_usage_event(
    *,
    task: str,
    provider: str,
    language: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
    estimated: bool = False,
    gpu_seconds: float | None = None,
) -> dict[str, Any]:
    category = TASK_TO_CATEGORY.get(task, "llm_planning")
    fam = llm_provider_family(provider)
    is_local = fam == "ollama"
    eff_gpu_sec = round(gpu_seconds if gpu_seconds is not None else ((max(0, prompt_tokens) / 2000.0) + (max(0, completion_tokens) / 45.0)), 2) if is_local else 0.0
    cost = compute_llm_cost_inr(provider, prompt_tokens, completion_tokens, cached_tokens, gpu_seconds=eff_gpu_sec if is_local else None)
    return {
        "category": category,
        "task": task,
        "provider": provider,
        "language": language,
        "prompt_tokens": int(prompt_tokens),
        "cached_tokens": int(cached_tokens),
        "completion_tokens": int(completion_tokens),
        "gpu_seconds": eff_gpu_sec,
        "is_local_inference": is_local,
        "cost_inr": cost,
        "pricing_basis": describe_pricing_basis(category, provider),
        "estimated": estimated,
        "timestamp": _utc_now_iso(),
    }


def make_stt_usage_event(
    *,
    provider: str,
    language: str,
    duration_seconds: float,
    compute_seconds: float | None = None,
) -> dict[str, Any]:
    secs = round(max(0.0, float(duration_seconds or 0.0)), 2)
    fam = stt_provider_family(provider)
    is_local = fam == "whisper"
    eff_gpu_sec = round(compute_seconds if compute_seconds is not None else max(0.2, secs * 0.12), 2) if is_local else 0.0
    return {
        "category": "stt",
        "task": "speech_to_text",
        "provider": provider or "none",
        "language": language,
        "duration_seconds": secs,
        "gpu_seconds": eff_gpu_sec,
        "is_local_inference": is_local,
        "cost_inr": compute_stt_cost_inr(provider, secs, compute_seconds=eff_gpu_sec if is_local else None),
        "pricing_basis": describe_pricing_basis("stt", provider),
        "timestamp": _utc_now_iso(),
    }


def make_tts_usage_event(
    *,
    provider: str,
    language: str,
    chars: int,
    cached: bool = False,
    gpu_seconds: float | None = None,
) -> dict[str, Any]:
    total_chars = max(0, int(chars or 0))
    billable = 0 if cached else total_chars
    fam = tts_provider_family(provider)
    is_local = fam in {"indicf5"}
    estimated_seconds = billable / INDICF5_CHARS_PER_GPU_SEC if fam == "indicf5" else 0.0
    eff_gpu_sec = round(0.0 if (cached or not is_local) else (gpu_seconds if gpu_seconds is not None else estimated_seconds), 2)
    return {
        "category": "tts",
        "task": "text_to_speech",
        "provider": provider or "browser",
        "language": language,
        "chars": total_chars,
        "billable_chars": billable,
        "cached": bool(cached),
        "gpu_seconds": eff_gpu_sec,
        "is_local_inference": is_local,
        "compute_time_available": not is_local or cached or gpu_seconds is not None or fam == "indicf5",
        "cost_inr": compute_tts_cost_inr(provider, billable, cached=cached, gpu_seconds=eff_gpu_sec if is_local else None),
        "pricing_basis": describe_pricing_basis("tts", provider, cached=cached),
        "timestamp": _utc_now_iso(),
    }


def _recompute_event_cost_and_basis(ev: dict[str, Any], local_gpu_mode: str) -> tuple[float, str, float, bool]:
    """Recompute cost/basis dynamically for local GPU events when user switches Local GPU pricing mode."""
    cat = ev.get("category") or ""
    provider = ev.get("provider") or ""
    cached = bool(ev.get("cached"))
    if cat == "tts" and tts_provider_family(provider) in {"indicf5"}:
        billable = int(ev.get("billable_chars") or 0)
        estimated_seconds = billable / INDICF5_CHARS_PER_GPU_SEC if tts_provider_family(provider) == "indicf5" else 0.0
        gpu_sec = float(ev.get("gpu_seconds") or (0.0 if cached else estimated_seconds))
        cost = 0.0 if cached else compute_local_gpu_cost_inr(gpu_sec, local_gpu_mode)
        return cost, describe_pricing_basis("tts", provider, local_gpu_mode, cached=cached), gpu_sec, True
    if cat == "stt" and stt_provider_family(provider) == "whisper":
        gpu_sec = float(ev.get("gpu_seconds") or max(0.2, float(ev.get("duration_seconds") or 0.0) * 0.12))
        cost = compute_local_gpu_cost_inr(gpu_sec, local_gpu_mode)
        return cost, describe_pricing_basis("stt", provider, local_gpu_mode), gpu_sec, True
    if cat.startswith("llm_") and llm_provider_family(provider) == "ollama":
        gpu_sec = float(ev.get("gpu_seconds") or ((int(ev.get("prompt_tokens") or 0) / 2000.0) + (int(ev.get("completion_tokens") or 0) / 45.0)))
        cost = compute_local_gpu_cost_inr(gpu_sec, local_gpu_mode)
        return cost, describe_pricing_basis(cat, provider, local_gpu_mode), gpu_sec, True
    cost = float(ev.get("cost_inr") or 0.0)
    basis = ev.get("pricing_basis") or describe_pricing_basis(cat, provider, local_gpu_mode, cached=cached)
    return cost, basis, float(ev.get("gpu_seconds") or 0.0), bool(ev.get("is_local_inference"))


def summarize_session_costs(
    usage_events: list[dict[str, Any]],
    order_value_inr: float = 0.0,
    local_gpu_mode: str | None = None,
) -> dict[str, Any]:
    """Compute live per-category and total INR cost breakdown for one CallSession."""
    mode = resolve_local_gpu_mode(local_gpu_mode)
    by_cat: dict[str, dict[str, Any]] = {
        cat: {
            "category": cat,
            "label": CATEGORY_LABELS[cat],
            "calls": 0,
            "prompt_tokens": 0,
            "cached_tokens": 0,
            "completion_tokens": 0,
            "duration_seconds": 0.0,
            "chars": 0,
            "billable_chars": 0,
            "cache_hits": 0,
            "gpu_seconds": 0.0,
            "is_local_inference": False,
            "providers": [],
            "pricing_basis": "",
            "cost_inr": 0.0,
        }
        for cat in CATEGORY_LABELS
    }
    by_lang: dict[str, float] = {}
    has_local_inference = False
    total_gpu_seconds = 0.0

    for ev in usage_events or []:
        cat = ev.get("category")
        if cat not in by_cat:
            continue
        bucket = by_cat[cat]
        cost, basis, gpu_sec, is_local = _recompute_event_cost_and_basis(ev, mode)
        bucket["calls"] += 1
        bucket["prompt_tokens"] += int(ev.get("prompt_tokens") or 0)
        bucket["cached_tokens"] += int(ev.get("cached_tokens") or 0)
        bucket["completion_tokens"] += int(ev.get("completion_tokens") or 0)
        bucket["duration_seconds"] = round(bucket["duration_seconds"] + float(ev.get("duration_seconds") or 0.0), 2)
        bucket["chars"] += int(ev.get("chars") or 0)
        bucket["billable_chars"] += int(ev.get("billable_chars") or 0)
        bucket["gpu_seconds"] = round(bucket["gpu_seconds"] + gpu_sec, 2)
        if is_local:
            bucket["is_local_inference"] = True
            has_local_inference = True
        total_gpu_seconds = round(total_gpu_seconds + gpu_sec, 2)
        if ev.get("cached"):
            bucket["cache_hits"] += 1
        prov = str(ev.get("provider") or "")
        if prov and prov not in bucket["providers"]:
            bucket["providers"].append(prov)
        # Keep the non-cached basis as the headline basis when mixed with cache hits
        if basis and (not bucket["pricing_basis"] or not ev.get("cached")):
            bucket["pricing_basis"] = basis
        bucket["cost_inr"] = round(bucket["cost_inr"] + cost, 6)
        lang = ev.get("language") or "Unknown"
        by_lang[lang] = round(by_lang.get(lang, 0.0) + cost, 6)

    total_cost = round(sum(b["cost_inr"] for b in by_cat.values()), 6)
    llm_cost = round(
        sum(by_cat[c]["cost_inr"] for c in ("llm_planning", "llm_rendering", "llm_tool_calling", "llm_validation")),
        6,
    )
    stt_cost = round(by_cat["stt"]["cost_inr"], 6)
    tts_cost = round(by_cat["tts"]["cost_inr"], 6)
    total_prompt = sum(by_cat[c]["prompt_tokens"] for c in ("llm_planning", "llm_rendering", "llm_tool_calling", "llm_validation"))
    total_cached = sum(by_cat[c]["cached_tokens"] for c in ("llm_planning", "llm_rendering", "llm_tool_calling", "llm_validation"))
    total_completion = sum(by_cat[c]["completion_tokens"] for c in ("llm_planning", "llm_rendering", "llm_tool_calling", "llm_validation"))

    categories_list = []
    for cat, b in by_cat.items():
        share_pct = round((b["cost_inr"] / total_cost) * 100.0, 1) if total_cost > 0 else 0.0
        categories_list.append({**b, "cost_inr": round(b["cost_inr"], 6), "share_pct": share_pct})

    cost_pct_of_order = round((total_cost / order_value_inr) * 100.0, 4) if order_value_inr > 0 else None
    return {
        "currency": "INR",
        "local_gpu_pricing_mode": mode,
        "local_gpu_pricing_basis": LOCAL_GPU_PRICING_MODES[mode]["basis"],
        "has_local_inference": has_local_inference,
        "local_gpu_seconds": total_gpu_seconds,
        "total_cost_inr": total_cost,
        "llm_cost_inr": llm_cost,
        "stt_cost_inr": stt_cost,
        "tts_cost_inr": tts_cost,
        "llm_tokens": {
            "prompt": total_prompt,
            "cached": total_cached,
            "completion": total_completion,
            "total": total_prompt + total_completion,
        },
        "stt_seconds": by_cat["stt"]["duration_seconds"],
        "tts_chars": by_cat["tts"]["chars"],
        "tts_billable_chars": by_cat["tts"]["billable_chars"],
        "tts_cache_hits": by_cat["tts"]["cache_hits"],
        "cost_pct_of_order_value": cost_pct_of_order,
        "by_category": categories_list,
        "by_language_inr": {k: round(v, 6) for k, v in by_lang.items()},
    }


def reference_language_benchmarks(local_gpu_mode: str | None = None) -> list[dict[str, Any]]:
    """5-turn confirmed order benchmark per language using measured token/char ratios & active GPU basis."""
    mode = resolve_local_gpu_mode(local_gpu_mode)
    rows: list[dict[str, Any]] = []
    for lang, ratio in LANGUAGE_CHAR_RATIO_VS_EN.items():
        est_chars = round(1050 * ratio)
        est_gpu_sec = est_chars / INDICF5_CHARS_PER_GPU_SEC
        llm_planning = 0.22 if lang == "English" else (0.23 if lang == "Hindi" else 0.25)
        llm_rendering = 0.0 if lang == "English" else (0.02 if lang == "Hindi" else 0.03)
        stt_inr = 0.25  # ~30s retailer speech @ ₹0.49/min
        tts_bulbul_v3 = round((est_chars / 1000.0) * 3.00, 2)
        tts_bulbul_v3_cached = round(tts_bulbul_v3 * 0.85, 2)
        tts_bulbul_v4 = round((est_chars / 1000.0) * 2.00, 2)
        tts_indicf5_local = compute_local_gpu_cost_inr(est_gpu_sec, "local_electricity")
        tts_indicf5_active_gpu = compute_local_gpu_cost_inr(est_gpu_sec, mode)
        tts_indicf5_cloud = compute_local_gpu_cost_inr(est_gpu_sec, "serverless_gpu")
        base_non_tts = llm_planning + llm_rendering + stt_inr
        rows.append({
            "language": lang,
            "char_ratio_vs_en": ratio,
            "est_tts_chars": est_chars,
            "llm_planning_inr": llm_planning,
            "llm_rendering_inr": llm_rendering,
            "stt_inr": stt_inr,
            "tts_bulbul_v3_inr": tts_bulbul_v3,
            "tts_indicf5_local_elec_inr": round(tts_indicf5_local, 4),
            "tts_indicf5_cloud_gpu_inr": round(tts_indicf5_cloud, 2),
            "total_bulbul_v3_inr": round(base_non_tts + tts_bulbul_v3, 2),
            "total_bulbul_v3_cached_inr": round(base_non_tts + tts_bulbul_v3_cached, 2),
            "total_bulbul_v4_flash_inr": round(base_non_tts + tts_bulbul_v4, 2),
            "total_indicf5_local_elec_inr": round(base_non_tts + tts_indicf5_local, 2),
            "total_indicf5_gpu_inr": round(base_non_tts + tts_indicf5_active_gpu, 2),
            "total_indicf5_cloud_gpu_inr": round(base_non_tts + tts_indicf5_cloud, 2),
        })
    return rows


def aggregate_sessions_cost_analytics(sessions: list[Any], local_gpu_mode: str | None = None) -> dict[str, Any]:
    """Aggregate live observed costs across all recorded sessions, grouped by language and category."""
    mode = resolve_local_gpu_mode(local_gpu_mode)
    per_lang: dict[str, dict[str, Any]] = {}
    all_events: list[dict[str, Any]] = []
    total_order_val = 0.0
    measured_calls = 0

    for sess in sessions:
        events = getattr(sess, "usage_events", None) or []
        if not events:
            continue
        measured_calls += 1
        all_events.extend(events)
        order_val = float(sess.cart_summary().get("total_order_value_inr") or 0.0) if sess.state == "ORDER_CONFIRMED" else 0.0
        total_order_val += order_val
        summary = summarize_session_costs(events, order_value_inr=order_val, local_gpu_mode=mode)
        lang = getattr(sess, "active_language", "Unknown") or "Unknown"
        row = per_lang.setdefault(lang, {
            "language": lang,
            "calls": 0,
            "total_cost_inr": 0.0,
            "llm_cost_inr": 0.0,
            "stt_cost_inr": 0.0,
            "tts_cost_inr": 0.0,
            "total_tokens": 0,
            "stt_seconds": 0.0,
            "tts_chars": 0,
            "local_gpu_seconds": 0.0,
        })
        row["calls"] += 1
        row["total_cost_inr"] = round(row["total_cost_inr"] + summary["total_cost_inr"], 6)
        row["llm_cost_inr"] = round(row["llm_cost_inr"] + summary["llm_cost_inr"], 6)
        row["stt_cost_inr"] = round(row["stt_cost_inr"] + summary["stt_cost_inr"], 6)
        row["tts_cost_inr"] = round(row["tts_cost_inr"] + summary["tts_cost_inr"], 6)
        row["total_tokens"] += summary["llm_tokens"]["total"]
        row["stt_seconds"] = round(row["stt_seconds"] + summary["stt_seconds"], 2)
        row["tts_chars"] += summary["tts_chars"]
        row["local_gpu_seconds"] = round(row["local_gpu_seconds"] + summary["local_gpu_seconds"], 2)

    observed_by_language = []
    for lang, row in sorted(per_lang.items(), key=lambda kv: -kv[1]["calls"]):
        avg_cost = round(row["total_cost_inr"] / row["calls"], 4) if row["calls"] else 0.0
        observed_by_language.append({**row, "avg_cost_per_call_inr": avg_cost})

    return {
        "measured_calls": measured_calls,
        "local_gpu_pricing_mode": mode,
        "local_gpu_pricing_modes": LOCAL_GPU_PRICING_MODES,
        "overall": summarize_session_costs(all_events, order_value_inr=total_order_val, local_gpu_mode=mode),
        "observed_by_language": observed_by_language,
        "reference_benchmarks_5turn": reference_language_benchmarks(local_gpu_mode=mode),
        "pricing_rates": {
            "llm_inr_per_1m_tokens": LLM_RATES_INR_PER_1M,
            "stt_inr_per_minute": STT_RATES_INR_PER_MIN,
            "tts_inr_per_1k_chars": TTS_RATES_INR_PER_1K_CHARS,
            "local_gpu_modes": LOCAL_GPU_PRICING_MODES,
        },
    }
