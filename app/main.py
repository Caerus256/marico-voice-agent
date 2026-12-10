"""FastAPI server exposing the telecalling agent, live data overrides, STT/TTS, and demo UI."""

from __future__ import annotations

import asyncio
import json
import uuid
import base64
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from dotenv import set_key

from app.agent import TelecallingAgent, reset_llm_cooldown
from app.config import BASE_DIR, EXCEL_PATH, FRONTEND_DIR, LANGUAGE_VOICE_MAP, SARVAM_TTS_LOCALES, OPENROUTER_ALLOWED_MODELS, UPLOADED_DATASETS_DIR, runtime_config
from app.cost_tracker import LOCAL_GPU_PRICING_MODES, aggregate_sessions_cost_analytics, make_stt_usage_event, make_tts_usage_event
from app.data_loader import MaricoDataStore
from app.recommendation_engine import RecommendationEngine
from app.tools import OMSRecordSink
from app.budget import remaining, turn_budget
from app.call_lifecycle import active_callbacks
from app.tts_voices import ACTIVE_F5_MODELS, save_reference, validate_selections, voice_catalog, voice_selections
from app.state_machine import readback_complete
from app.voice import (
    clear_tts_cache,
    release_unused_local_tts,
    clean_text_for_tts,
    detect_audio_mime,
    expected_tts_voice_label,
    indicf5_status,
    is_tts_cached,
    open_speech_stream,
    reset_stt_cooldown,
    synthesize_speech,
    transcribe_audio,
    warmup_indicf5_async,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    provider = (runtime_config.tts_provider or "").lower()
    if provider in {"hybrid", "indicf5"}:
        warmup_indicf5_async()
    try:
        yield
    finally:
        release_unused_local_tts("none")


app = FastAPI(title="Marico AI General Trade Telecalling Agent", version="1.0.0", lifespan=lifespan)

store = MaricoDataStore()
sink = OMSRecordSink()
recommender = RecommendationEngine(store, sink)
agent = TelecallingAgent(store=store, sink=sink)

# One turn at a time per call: a double-click or overlapping mic upload must not interleave cart edits.
_session_locks: dict[str, threading.Lock] = {}
_session_locks_guard = threading.Lock()
_tts_stream_tickets: dict[str, dict[str, Any]] = {}
_tts_stream_guard = threading.Lock()
_TTS_TICKET_TTL_SEC = 120.0
_TTS_TICKET_MAX = 256


def _register_tts_stream(text: str, language: str, session_id: str | None = None) -> str:
    now = time.monotonic()
    ticket = uuid.uuid4().hex
    with _tts_stream_guard:
        if session_id and session_id not in agent.sessions:
            return 
        expired = [k for k, v in _tts_stream_tickets.items() if now - v["ts"] > _TTS_TICKET_TTL_SEC]
        for k in expired:
            _tts_stream_tickets.pop(k, None)
        while len(_tts_stream_tickets) >= _TTS_TICKET_MAX:
            oldest = next(iter(_tts_stream_tickets))
            _tts_stream_tickets.pop(oldest, None)
        _tts_stream_tickets[ticket] = {
            "ts": now,
            "text": text,
            "language": language,
            "session_id": session_id,
            "billed": False,
        }
    if session_id:
        sess = agent.sessions.get(session_id)
        if sess is not None:
            with agent.session_lock(session_id), agent.dataset_lock:
                if agent.sessions.get(session_id) is sess:
                    sess.tts_stream_tickets_issued += 1
    return ticket


def _lookup_tts_stream(ticket: str) -> dict[str, Any] | None:
    now = time.monotonic()
    with _tts_stream_guard:
        entry = _tts_stream_tickets.get(ticket)
        if not entry:
            return None
        if now - entry["ts"] > _TTS_TICKET_TTL_SEC:
            _tts_stream_tickets.pop(ticket, None)
            return None
        return entry


def _record_tts_usage(
    session_id: str | None,
    text: str,
    language: str,
    voice_label: str,
    cached: bool,
    gpu_seconds: float | None = None,
) -> dict[str, Any] | None:
    if not session_id or not text:
        return None
    session = agent.sessions.get(session_id)
    if session is None:
        return None
    clean = clean_text_for_tts(text, language)
    if not clean:
        return None
    with agent.session_lock(session_id), agent.dataset_lock:
        if agent.sessions.get(session_id) is not session:
            return None
        session.add_usage_event(make_tts_usage_event(
            provider=voice_label,
            language=language,
            chars=len(clean),
            cached=cached,
            gpu_seconds=gpu_seconds,
        ))
        sink.commit(store, session)
        return session.snapshot()


def _session_lock(session_id: str) -> threading.Lock:
    with _session_locks_guard:
        return _session_locks.setdefault(session_id, threading.Lock())


def _process_turn_locked(**kwargs: Any) -> dict[str, Any]:
    with _session_lock(kwargs["session_id"]):
        return agent.process_turn(**kwargs)


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class ConfigUpdate(BaseModel):
    llm_provider: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    groq_api_key: str | None = None
    openrouter_api_key: str | None = None
    openrouter_model: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    tts_provider: str | None = None
    indicf5_model: str | None = None
    tts_voices: dict[str, dict[str, str]] | None = None
    stt_provider: str | None = None
    speaking_speed: float | None = Field(default=None, ge=0.5, le=2.0)
    sarvam_api_key: str | None = None
    sarvam_model: str | None = None
    elevenlabs_api_key: str | None = None
    hf_token: str | None = None
    local_gpu_pricing_mode: str | None = None
    simulated_hour: int | None = None
    persist_env: bool = False


class SetCallLanguageRequest(BaseModel):
    session_id: str
    language: str


class ScenarioUtteranceRequest(BaseModel):
    session_id: str
    scenario_id: str


class StockOverrideRequest(BaseModel):
    distributor_id: str
    sku_id: str
    available_stock_units: int


class StartCallRequest(BaseModel):
    retailer_id: str
    allow_dnc_override: bool = False
    allow_window_override: bool = False
    scenario_id: str | None = None
    include_audio: bool = True
    stream_audio: bool = False
    simulated_hour: int | None = Field(default=None, ge=0, le=23)


class CallTurnRequest(BaseModel):
    session_id: str
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=8000)
    stt_confidence: float | None = Field(default=1.0, ge=0, le=1)
    stt_language: str | None = None
    stt_language_confidence: float = 0.0
    include_audio: bool = True
    stream_audio: bool = False


class ReadbackDeliveryRequest(BaseModel):
    session_id: str
    readback_id: str
    complete: bool


class EndCallRequest(BaseModel):
    session_id: str


class DropCallRequest(BaseModel):
    session_id: str
    reason: str = "network_disconnect"


class ResumeCallRequest(BaseModel):
    session_id: str
    allow_dnc_override: bool = False
    allow_window_override: bool = False
    include_audio: bool = True
    stream_audio: bool = False
    simulated_hour: int | None = Field(default=None, ge=0, le=23)


class TTSRequest(BaseModel):
    text: str
    language: str = "Hindi"


@app.get("/")
def serve_index() -> FileResponse:
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not built yet.")
    return FileResponse(index_path)


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "export_warning": sink.export_warning,
        "active_provider": runtime_config.active_provider_label(),
        "active_tts": runtime_config.active_tts_label(),
        "active_stt": runtime_config.active_stt_label(),
        "dataset_name": store.dataset_name,
        "available_languages": store.available_languages(),
        "languages_supported": list(LANGUAGE_VOICE_MAP.keys()),
        "dataset": store.dataset_summary(),
        "simulated_hour": runtime_config.simulated_hour,
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return {
        "language_locales": {name:cfg["locale"] for name,cfg in LANGUAGE_VOICE_MAP.items()},
        "sarvam_tts_languages": [name for name,cfg in LANGUAGE_VOICE_MAP.items() if cfg.get("sarvam_code",cfg["locale"]) in SARVAM_TTS_LOCALES],
        "llm_provider": runtime_config.llm_provider,
        "llm_provider_chain": runtime_config.llm_provider_chain(),
        "active_provider": runtime_config.active_provider_label(),
        "tts_provider": runtime_config.tts_provider,
        "tts_model_only": runtime_config.tts_provider.lower() in {"hybrid", "indicf5"},
        "tts_routing": {language: ("edge-male" if language == "English" else "indicf5") for language in LANGUAGE_VOICE_MAP},
        "indicf5_model": runtime_config.indicf5_model,
        "indicf5_models": list(ACTIVE_F5_MODELS),
        "tts_voices": voice_selections(),
        "tts_voice_catalog": voice_catalog(),
        "tts_voice_defaults": {},
        "speaking_speed": runtime_config.speaking_speed,
        "active_tts": runtime_config.active_tts_label(),
        "active_stt": runtime_config.active_stt_label(),
        "stt_provider": runtime_config.active_stt_label(),
        "has_gemini_key": bool(runtime_config.gemini_api_key),
        "has_groq_key": bool(runtime_config.groq_api_key),
        "has_openrouter_key": bool(runtime_config.openrouter_api_key),
        "has_sarvam_key": bool(runtime_config.sarvam_api_key),
        "has_elevenlabs_key": bool(runtime_config.elevenlabs_api_key),
        "has_hf_token": bool(runtime_config.hf_token),
        "indicf5": indicf5_status(),
        "gemini_model": runtime_config.gemini_model,
        "groq_model": runtime_config.groq_model,
        "groq_stt_model": runtime_config.groq_stt_model,
        "sarvam_model": runtime_config.sarvam_model,
        "openrouter_model": runtime_config.openrouter_model,
        "openrouter_allowed_models": list(OPENROUTER_ALLOWED_MODELS),
        "ollama_base_url": runtime_config.ollama_base_url,
        "ollama_model": runtime_config.ollama_model,
        "whisper_model": runtime_config.whisper_model,
        "local_gpu_pricing_mode": runtime_config.local_gpu_pricing_mode,
        "local_gpu_pricing_modes": LOCAL_GPU_PRICING_MODES,
        "simulated_hour": runtime_config.simulated_hour,
    }


@app.post("/api/config")
def update_config(req: ConfigUpdate) -> dict[str, Any]:
    if req.indicf5_model is not None and req.indicf5_model not in ACTIVE_F5_MODELS:
        raise HTTPException(status_code=400, detail="Only base IndicF5 is active. Other model files are retained but disabled.")
    if req.tts_provider is not None and req.tts_provider not in {"hybrid", "indicf5"}:
        raise HTTPException(status_code=400, detail="Use Edge for English and IndicF5 for Indian languages.")
    if req.tts_provider in {"hybrid", "indicf5"}:
        req.tts_provider = "hybrid"
    validated_voices = None
    if req.tts_voices is not None:
        try:
            validated_voices = validate_selections(req.tts_voices)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if req.openrouter_model is not None and req.openrouter_model not in OPENROUTER_ALLOWED_MODELS:
        raise HTTPException(status_code=400, detail="OpenRouter model is not allowed for this challenge key.")
    sarvam_key = runtime_config.sarvam_api_key if req.sarvam_api_key is None else req.sarvam_api_key.strip()
    if req.tts_provider == "sarvam" and not sarvam_key:
        raise HTTPException(status_code=400, detail="Add a Sarvam API key before selecting Sarvam TTS.")
    if req.llm_provider is not None and req.llm_provider not in {"auto", "gemini", "sarvam", "groq", "openrouter", "ollama", "deterministic"}:
        raise HTTPException(status_code=400, detail="Unsupported LLM provider.")
    if req.llm_provider == "sarvam" and not sarvam_key:
        raise HTTPException(status_code=400, detail="Add a Sarvam API key before selecting Sarvam LLM.")
    if req.sarvam_model is not None and req.sarvam_model not in {"sarvam-105b", "sarvam-105b-conversations"}:
        raise HTTPException(status_code=400, detail="Unsupported Sarvam chat model.")
    if req.gemini_model is not None and not req.gemini_model.strip():
        raise HTTPException(status_code=400, detail="Gemini model must not be empty.")
    reset_llm_cooldown()
    if req.llm_provider is not None:
        runtime_config.llm_provider = req.llm_provider
    if req.gemini_model is not None:
        runtime_config.gemini_model = req.gemini_model.strip()
    if req.sarvam_model is not None:
        runtime_config.sarvam_model = req.sarvam_model
    if req.gemini_api_key is not None:
        runtime_config.gemini_api_key = req.gemini_api_key.strip()
        reset_llm_cooldown()
        reset_stt_cooldown()
    if req.groq_api_key is not None:
        runtime_config.groq_api_key = req.groq_api_key.strip()
    if req.openrouter_api_key is not None:
        runtime_config.openrouter_api_key = req.openrouter_api_key.strip()
    if req.openrouter_model is not None:
        runtime_config.openrouter_model = req.openrouter_model
    if req.ollama_base_url is not None:
        runtime_config.ollama_base_url = req.ollama_base_url.strip()
    if req.ollama_model is not None:
        runtime_config.ollama_model = req.ollama_model.strip()
    if validated_voices is not None:
        runtime_config.tts_voices_json = json.dumps(validated_voices, ensure_ascii=False)
    if req.indicf5_model is not None:
        runtime_config.indicf5_model = req.indicf5_model
    if req.tts_provider is not None:
        runtime_config.tts_provider = req.tts_provider.strip()
        release_unused_local_tts(runtime_config.tts_provider.lower())
        if runtime_config.tts_provider.lower() in {"hybrid", "indicf5"}:
            warmup_indicf5_async()
    if req.sarvam_api_key is not None:
        runtime_config.sarvam_api_key = req.sarvam_api_key.strip()
    if req.speaking_speed is not None:
        runtime_config.speaking_speed = req.speaking_speed
    if req.stt_provider is not None:
        runtime_config.stt_provider = req.stt_provider.strip().lower()
    if req.elevenlabs_api_key is not None:
        runtime_config.elevenlabs_api_key = req.elevenlabs_api_key.strip()
    if req.hf_token is not None:
        runtime_config.hf_token = req.hf_token.strip()
    if req.local_gpu_pricing_mode is not None:
        mode = req.local_gpu_pricing_mode.strip().lower()
        if mode not in LOCAL_GPU_PRICING_MODES:
            raise HTTPException(status_code=400, detail="Unsupported local_gpu_pricing_mode.")
        runtime_config.local_gpu_pricing_mode = mode
    if req.simulated_hour is not None:
        runtime_config.simulated_hour = max(8, min(21, int(req.simulated_hour)))

    if req.persist_env:
        env_path = Path(BASE_DIR) / ".env"
        lines = [
            f"LLM_PROVIDER={runtime_config.llm_provider}",
            f"GEMINI_API_KEY={runtime_config.gemini_api_key}",
            f"GEMINI_MODEL={runtime_config.gemini_model}",
            f"GROQ_API_KEY={runtime_config.groq_api_key}",
            f"GROQ_MODEL={runtime_config.groq_model}",
            f"GROQ_STT_MODEL={runtime_config.groq_stt_model}",
            f"GROQ_FALLBACK_MODELS={runtime_config.groq_fallback_models}",
            f"OPENROUTER_API_KEY={runtime_config.openrouter_api_key}",
            f"OPENROUTER_MODEL={runtime_config.openrouter_model}",
            f"SARVAM_API_KEY={runtime_config.sarvam_api_key}",
            f"SARVAM_MODEL={runtime_config.sarvam_model}",
            f"ELEVENLABS_API_KEY={runtime_config.elevenlabs_api_key}",
            f"HF_TOKEN={runtime_config.hf_token}",
            f"TTS_PROVIDER={runtime_config.tts_provider}",
            f"TTS_VOICES_JSON={runtime_config.tts_voices_json}",
            f"INDICF5_PYTHON={runtime_config.indicf5_python}",
            f"INDICF5_MODEL={runtime_config.indicf5_model}",
            f"STT_PROVIDER={runtime_config.stt_provider}",
            f"SPEAKING_SPEED={runtime_config.speaking_speed}",
            f"OLLAMA_BASE_URL={runtime_config.ollama_base_url}",
            f"OLLAMA_MODEL={runtime_config.ollama_model}",
            f"WHISPER_MODEL={runtime_config.whisper_model}",
            f"DATASET_PATH={store.excel_path.relative_to(BASE_DIR) if store.excel_path.is_relative_to(BASE_DIR) else store.excel_path}",
        ]
        # Preserve existing runtime overrides and correctly quote structured voice settings.
        for line in lines:
            key, value = line.split("=", 1)
            set_key(env_path, key, value)

    return get_config()


@app.post("/api/tts/indicf5/voices")
async def upload_indicf5_voice(
    language: str = Form(...), name: str = Form(...), transcript: str = Form(...),
    audio: UploadFile = File(...),
) -> dict[str, Any]:
    try:
        raw = await audio.read(10_000_001)
        saved = await run_in_threadpool(save_reference, raw, language, name, transcript)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"voice": saved, "tts_voice_catalog": voice_catalog()}


@app.post("/api/dataset/upload")
async def upload_dataset(file: UploadFile = File(...)) -> dict[str, Any]:
    """Hot-reload the entire system from any uploaded .xlsx dataset."""
    filename = Path(file.filename or "uploaded_dataset.xlsx").name
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx Excel workbooks are supported.")

    UPLOADED_DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    target_path = UPLOADED_DATASETS_DIR / (uuid.uuid4().hex + "-" + filename)
    raw = await file.read()
    if len(raw) > 20_000_000:
        raise HTTPException(status_code=400, detail="Workbook must be smaller than 20 MB.")
    if agent.in_flight:
        raise HTTPException(status_code=409, detail="Wait for the current call turn before replacing the dataset.")
    target_path.write_bytes(raw)

    try:
        if any(s.state not in {"ORDER_CONFIRMED", "CLOSED_NO_ORDER", "CALLBACK_SCHEDULED", "ESCALATED"} for s in agent.sessions.values()):
            raise HTTPException(status_code=409, detail="End active calls before replacing the dataset.")
        info = agent.replace_dataset(target_path, filename)
    except HTTPException:
        target_path.unlink(missing_ok=True)
        raise
    except RuntimeError as exc:
        target_path.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        target_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Failed to parse Excel workbook: {exc}") from exc

    if not store.retailers or not store.products:
        store.load_workbook_path(EXCEL_PATH)
        raise HTTPException(
            status_code=400,
            detail="Workbook must contain non-empty Retailer_Master (or Retailers) and Product_Master (or Products) sheets.",
        )

    return {
        "ok": True,
        "dataset_name": info["dataset_name"],
        "summary": info["summary"],
        "available_languages": store.available_languages(),
    }


@app.post("/api/dataset/reset")
def reset_dataset() -> dict[str, Any]:
    """Restore default dataset from EXCEL_PATH."""
    if agent.in_flight or any(s.state not in {"ORDER_CONFIRMED", "CLOSED_NO_ORDER", "CALLBACK_SCHEDULED", "ESCALATED"} for s in agent.sessions.values()):
        raise HTTPException(status_code=409, detail="End active calls before replacing the dataset.")
    info = agent.replace_dataset(EXCEL_PATH)
    return {
        "ok": True,
        "dataset_name": info["dataset_name"],
        "summary": info["summary"],
        "available_languages": store.available_languages(),
    }


def _latest_callbacks_by_retailer() -> dict[str, dict[str, Any]]:
    """Only active, unexpired and unresolved callbacks belong in the queue."""
    return active_callbacks(sink.records_for_dataset(store.dataset_key), list(agent.sessions.values()), store, time.time() * 1000)


@app.get("/api/call-outcomes")
def call_outcomes() -> dict[str, Any]:
    return {"call_outcomes": sink.call_outcomes_for_dataset(store.dataset_key)}


@app.get("/api/retailers")
def list_retailers(hour: int | None = None) -> dict[str, Any]:
    if hour is not None and 0 <= hour <= 23:
        runtime_config.simulated_hour = hour
    h = runtime_config.simulated_hour
    queue = recommender.get_prioritized_call_queue(simulated_hour=h)
    callbacks = _latest_callbacks_by_retailer()
    for row in queue:
        row["callback_schedule"] = callbacks.get(row["retailer_id"])
        row["resumable_session"] = agent.resumable_session_summary(row["retailer_id"])
    return {
        "simulated_hour": h,
        "dataset_name": store.dataset_name,
        "available_languages": store.available_languages(),
        "count": len(queue),
        "retailers": queue,
    }


@app.get("/api/retailers/{retailer_id}")
def get_retailer_dossier(retailer_id: str, hour: int | None = Query(None, ge=0, le=23)) -> dict[str, Any]:
    ret = store.retailers.get(retailer_id)
    if not ret:
        raise HTTPException(status_code=404, detail="Retailer not found")

    pref = store.preferences.get(retailer_id)
    elig = recommender.evaluate_call_eligibility(
        retailer_id, simulated_hour=hour if isinstance(hour, int) else runtime_config.simulated_hour, allow_dnc_override=False
    )
    recs = recommender.build_retailer_recommendations(retailer_id)

    distributor_stock = []
    for sku_id, sku in store.products.items():
        qty = store.get_stock(ret.distributor_id, sku_id)
        distributor_stock.append(
            {
                "sku_id": sku_id,
                "brand": sku.brand,
                "product_name": sku.product_name,
                "pack_size": sku.pack_size,
                "selling_unit": sku.selling_unit,
                "mrp_inr": sku.mrp_inr,
                "distributor_billing_price_inr": sku.distributor_billing_price_inr,
                "available_stock_units": qty,
                "stock_status": store.get_stock_status(ret.distributor_id, sku_id),
            }
        )

    return {
        "retailer": {
            "retailer_id": ret.retailer_id,
            "retailer_name": ret.retailer_name,
            "city": ret.city,
            "state": ret.state,
            "preferred_language": ret.preferred_language,
            "outlet_type": ret.outlet_type,
            "retailer_segment": ret.retailer_segment,
            "distributor_id": ret.distributor_id,
            "synthetic_contact_id": ret.synthetic_contact_id,
            "estimated_monthly_sales_inr": ret.estimated_monthly_sales_inr,
        },
        "preferences": {
            "preferred_calling_window": pref.preferred_calling_window if pref else "",
            "preferred_language": pref.preferred_language if pref else ret.preferred_language,
            "preferred_brands": pref.preferred_brands if pref else [],
            "purchase_frequency_days": pref.purchase_frequency_days if pref else 0,
            "typical_order_value_inr": pref.typical_order_value_inr if pref else 0,
            "cross_sell_opportunity": pref.cross_sell_opportunity if pref else "",
            "do_not_call_flag": store.is_do_not_call(retailer_id),
        },
        "eligibility": elig,
        "recommendations": recs,
        "distributor_stock": distributor_stock,
        "callback_schedule": _latest_callbacks_by_retailer().get(retailer_id),
        "resumable_session": agent.resumable_session_summary(retailer_id),
        "prior_call_context": agent.recent_retailer_context_summary(retailer_id),
    }


@app.get("/api/scenarios")
def list_scenarios() -> dict[str, Any]:
    return {
        "scenarios": [
            {
                "scenario_id": s.scenario_id,
                "scenario_name": s.scenario_name,
                "retailer_statement_or_setup": s.retailer_statement_or_setup,
                "expected_agent_behaviour": s.expected_agent_behaviour,
                "pass_criteria": s.pass_criteria,
            }
            for s in store.scenarios
        ]
    }


@app.post("/api/scenarios/generate")
def generate_scenario_utterance(req: ScenarioUtteranceRequest) -> dict[str, Any]:
    with turn_budget(20):
        return agent.generate_scenario_utterance(req.session_id, req.scenario_id)


@app.post("/api/overrides/stock")
def override_stock(req: StockOverrideRequest) -> dict[str, Any]:
    if req.sku_id not in store.products:
        raise HTTPException(status_code=404, detail="Unknown SKU_ID")
    updated = store.set_stock_override(req.distributor_id, req.sku_id, req.available_stock_units)
    return {
        "ok": True,
        "distributor_id": req.distributor_id,
        "sku_id": req.sku_id,
        "available_stock_units": updated,
        "stock_status": store.get_stock_status(req.distributor_id, req.sku_id),
    }


class ResetDemoRequest(BaseModel):
    confirmation: str


@app.post("/api/testing/reset")
def reset_demo(req: ResetDemoRequest):
    if req.confirmation != "reset_demo_state":
        raise HTTPException(status_code=400, detail="Explicit demo-reset confirmation is required.")
    with agent.dataset_lock:
        if agent.in_flight:
            raise HTTPException(status_code=409, detail="Wait for the current call turn to finish before resetting test data.")
        result = sink.reset_demo(store)
        agent.sessions.clear()
        agent.toolboxes.clear()
        agent._reply_templates.clear()
        agent._number_evidence.clear()
        with _tts_stream_guard:
            _tts_stream_tickets.clear()
        clear_tts_cache()
        return {"ok": True, **result, "message": "Fresh demo ready. Generated calls and outcomes cleared; workbook history and configuration retained."}


@app.post("/api/overrides/reset")
def reset_overrides() -> dict[str, Any]:
    store.reset_overrides()
    return {"ok": True, "message": "All stock and DNC overrides reset to Marico_Synthetic_Data.xlsx baseline."}


@app.post("/api/call/start")
async def start_call(req: StartCallRequest) -> JSONResponse:
    # Finding 8: Never mutate global runtime_config.simulated_hour from a per-call request;
    # keep each call's clock isolated inside its own CallSession.
    res = agent.start_call(
        retailer_id=req.retailer_id,
        allow_dnc_override=req.allow_dnc_override,
        allow_window_override=req.allow_window_override,
        audio_delivery_required=bool(req.include_audio or req.stream_audio),
        scenario_id=req.scenario_id,
        simulated_hour=req.simulated_hour,
    )
    if not res.get("ok"):
        status_code = 403 if res.get("error_code") in {"DO_NOT_CALL_FLAG", "OUTSIDE_CALLING_WINDOW"} else 404
        return JSONResponse(status_code=status_code, content=res)

    if req.stream_audio:
        if (runtime_config.tts_provider or "").lower() in {"hybrid", "indicf5"}:
            warmup_indicf5_async()
        was_cached = is_tts_cached(res["assistant_text"], res["active_language"])
        # Finding 10: Issue stream ticket without prematurely billing unused audio;
        # TTS usage is recorded in GET /api/tts/stream only when synthesis/streaming actually occurs.
        ticket = _register_tts_stream(res["assistant_text"], res["active_language"], session_id=res.get("session_id"))
        voice_label = expected_tts_voice_label(res["active_language"])
        res["tts_voice"] = f"{voice_label}:cached" if was_cached else voice_label
        res["audio_mime"] = "audio/mpeg"
        res["audio_base64"] = None
        res["audio_stream_url"] = f"/api/tts/stream?id={ticket}"
        sess_obj = agent.sessions.get(res.get("session_id"))
        if sess_obj is not None:
            res["session"] = sess_obj.snapshot()
    elif req.include_audio:
        if (runtime_config.tts_provider or "").lower() in {"hybrid", "indicf5"}:
            warmup_indicf5_async()
        was_cached = is_tts_cached(res["assistant_text"], res["active_language"])
        audio_bytes, voice_used = await synthesize_speech(
            res["assistant_text"], res["active_language"]
        )
        res["tts_voice"] = voice_used
        res["audio_mime"] = detect_audio_mime(audio_bytes)
        res["audio_base64"] = base64.b64encode(audio_bytes).decode("ascii") if audio_bytes else None
        if audio_bytes:
            snap = _record_tts_usage(res.get("session_id"), res["assistant_text"], res["active_language"], voice_used, was_cached)
            if snap is not None:
                res["session"] = snap

    return JSONResponse(content=res)


@app.post("/api/call/drop")
def drop_call(req: DropCallRequest) -> JSONResponse:
    res = agent.drop_call(req.session_id, reason=req.reason)
    if not res.get("ok"):
        status = 404 if res.get("error_code") == "UNKNOWN_SESSION" else 409
        return JSONResponse(status_code=status, content=res)
    return JSONResponse(content=res)


@app.post("/api/call/resume")
async def resume_call(req: ResumeCallRequest) -> JSONResponse:
    res = await asyncio.to_thread(
        agent.resume_call,
        session_id=req.session_id,
        allow_dnc_override=req.allow_dnc_override,
        allow_window_override=req.allow_window_override,
        audio_delivery_required=bool(req.include_audio or req.stream_audio),
        simulated_hour=req.simulated_hour,
    )
    if not res.get("ok"):
        code = res.get("error_code")
        status = 404 if code == "UNKNOWN_SESSION" else 403 if code in {"DO_NOT_CALL_FLAG", "OUTSIDE_CALLING_WINDOW"} else 409
        return JSONResponse(status_code=status, content=res)

    if req.stream_audio:
        if (runtime_config.tts_provider or "").lower() in {"hybrid", "indicf5"}:
            warmup_indicf5_async()
        was_cached = is_tts_cached(res["assistant_text"], res["active_language"])
        ticket = _register_tts_stream(res["assistant_text"], res["active_language"], session_id=res.get("session_id"))
        voice_label = expected_tts_voice_label(res["active_language"])
        res["tts_voice"] = f"{voice_label}:cached" if was_cached else voice_label
        res["audio_mime"] = "audio/mpeg"
        res["audio_base64"] = None
        res["audio_stream_url"] = f"/api/tts/stream?id={ticket}"
        sess_obj = agent.sessions.get(res.get("session_id"))
        if sess_obj is not None:
            res["session"] = sess_obj.snapshot()
    elif req.include_audio:
        if (runtime_config.tts_provider or "").lower() in {"hybrid", "indicf5"}:
            warmup_indicf5_async()
        was_cached = is_tts_cached(res["assistant_text"], res["active_language"])
        audio_bytes, voice_used = await synthesize_speech(res["assistant_text"], res["active_language"])
        res["tts_voice"] = voice_used
        res["audio_mime"] = detect_audio_mime(audio_bytes)
        res["audio_base64"] = base64.b64encode(audio_bytes).decode("ascii") if audio_bytes else None
        if audio_bytes:
            snap = _record_tts_usage(res.get("session_id"), res["assistant_text"], res["active_language"], voice_used, was_cached)
            if snap is not None:
                res["session"] = snap

    return JSONResponse(content=res)


@app.post("/api/call/language")
def set_call_language(req: SetCallLanguageRequest) -> dict[str, Any]:
    toolbox = agent.toolboxes.get(req.session_id)
    if not toolbox:
        raise HTTPException(status_code=404, detail="Call session not found")
    with agent.session_lock(req.session_id), agent.dataset_lock:
        result = toolbox.set_call_language(req.language)
        sink.commit(store, toolbox.session)
        return {
            **result,
            "session": toolbox.session.snapshot(),
            "tts_voice": expected_tts_voice_label(toolbox.session.active_language) if result.get("ok") else None,
        }


@app.get("/api/call/{session_id}")
def get_call(session_id: str):
    session = agent.sessions.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Call session not found")
    return {"ok": True, "session": session.snapshot()}


@app.post("/api/call/end")
def end_call(req: EndCallRequest):
    with agent.session_lock(req.session_id), agent.dataset_lock:
        session = agent.sessions.get(req.session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Call session not found")
        if session.state not in {"ORDER_CONFIRMED", "CLOSED_NO_ORDER", "CALLBACK_SCHEDULED", "ESCALATED"}:
            session.state = "CLOSED_NO_ORDER"
        sink.commit(store, session)
        return {"ok": True, "session": session.snapshot()}


@app.post("/api/call/readback-delivery")
def readback_delivery(req: ReadbackDeliveryRequest):
    with agent.session_lock(req.session_id), agent.dataset_lock:
        session = agent.sessions.get(req.session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Call session not found")
        if (session.readback_id != req.readback_id or session.state != "READBACK_PENDING"
                or session.last_readback_version != session.cart_version):
            raise HTTPException(status_code=409, detail="This readback is no longer current")
        session.readback_delivered = session.readback_delivered or bool(req.complete and session.readback_text and readback_complete(session.readback_text, session.cart_summary()))
        session.add_tool_event("readback_delivery", {"readback_id": req.readback_id, "complete": req.complete},
            {"delivered": session.readback_delivered, "cart_version": session.cart_version})
        sink.commit(store, session)
        return {"ok": True, "readback_delivered": session.readback_delivered}


@app.post("/api/call/turn")
async def call_turn(req: CallTurnRequest) -> JSONResponse:
    budget_sec = 65 if (runtime_config.tts_provider or "").lower() in {"hybrid", "indicf5"} else 40
    with turn_budget(budget_sec):
        try:
            async with asyncio.timeout(remaining(budget_sec)):
                res = await asyncio.to_thread(
                    _process_turn_locked, session_id=req.session_id, user_text=req.text,
                    stt_confidence=req.stt_confidence, stt_language=req.stt_language,
                    stt_language_confidence=req.stt_language_confidence, request_id=req.request_id,
                )
                if not res.get("ok"):
                    return JSONResponse(status_code=404 if res.get("error_code") == "UNKNOWN_SESSION" else 503, content=res)
                res["is_full_readback"] = bool(res.get("session", {}).get("state") == "READBACK_PENDING"
                    and readback_complete(res.get("assistant_text", ""), res["session"]["cart"]))
                if req.stream_audio:
                    was_cached = is_tts_cached(res["assistant_text"], res["active_language"])
                    ticket = _register_tts_stream(res["assistant_text"], res["active_language"], session_id=req.session_id)
                    voice_label = expected_tts_voice_label(res["active_language"])
                    res["tts_voice"] = f"{voice_label}:cached" if was_cached else voice_label
                    res["audio_mime"] = "audio/mpeg"
                    res["audio_base64"] = None
                    res["audio_stream_url"] = f"/api/tts/stream?id={ticket}"
                    sess_obj = agent.sessions.get(req.session_id)
                    if sess_obj is not None:
                        res["session"] = sess_obj.snapshot()
                elif req.include_audio:
                    tts_started = time.monotonic()
                    was_cached = is_tts_cached(res["assistant_text"], res["active_language"])
                    audio_bytes, voice_used = await synthesize_speech(res["assistant_text"], res["active_language"])
                    res["tts_ms"] = round((time.monotonic()-tts_started)*1000)
                    res["tts_voice"] = voice_used
                    res["audio_mime"] = detect_audio_mime(audio_bytes)
                    res["audio_base64"] = base64.b64encode(audio_bytes).decode("ascii") if audio_bytes else None
                    if audio_bytes:
                        tts_sec = (res.get("tts_ms") or 0) / 1000.0 if res.get("tts_ms") else None
                        snap = _record_tts_usage(req.session_id, res["assistant_text"], res["active_language"], voice_used, was_cached, gpu_seconds=tts_sec)
                        if snap is not None:
                            res["session"] = snap
                res["request_id"] = req.request_id
                return JSONResponse(content=res)
        except TimeoutError:
            return JSONResponse(status_code=503, content={"ok": False, "error_code": "TURN_DEADLINE",
                "request_id": req.request_id, "message": "The turn timed out. Retry with the same request ID to retrieve its saved outcome; do not submit it as a new order."})

def _stt_keyterms(session_id: str | None = None) -> list[str]:
    """Compact brand/candidate bias list for Sarvam STT, scoped to the dialogue stage.

    Never sends pack sizes or the full 25-SKU alphabetical catalog (which causes Sarvam
    saaras:v4 to hallucinate comma-separated catalog dumps on pauses/noise). Sends at most
    3 focused candidate product names during product clarifications, or only the compact
    unique brand names (5–6 terms) during open ordering turns.
    """
    session = agent.sessions.get(session_id)
    if session:
        last_q = session.last_question or {}
        last_kind = last_q.get("kind")
        if session.state in {"CALL_INITIATED", "READBACK_PENDING"} or last_kind in {
            "intro", "confirmation", "offer", "handoff", "quantity", "quantity_change", "callback",
        }:
            return []
        if last_kind == "request":
            req = session.pending_requests.get(last_q.get("target")) or {}
            status = req.get("status")
            if status in {
                "quantity", "INSUFFICIENT_STOCK", "BELOW_MOQ",
                "CLARIFY_SELLING_UNIT", "UNIT_MISMATCH", "CLARIFY_QUANTITY",
            } or req.get("resolved_candidate_sku_id"):
                return []
            candidate_ids = list(req.get("offered_alternative_ids") or []) + list(req.get("candidate_sku_ids") or [])
            if req.get("sku_id"):
                candidate_ids.append(req["sku_id"])
            focused = [store.products[sid].product_name for sid in candidate_ids if sid in store.products]
            return list(dict.fromkeys(focused))[:4]
    brands = [b for b in store.available_brands() if b.split()[0].lower() not in EVERYDAY_FIRST_WORDS]
    names = sorted({p.product_name for p in store.products.values()}) + brands
    return list(dict.fromkeys(names))[:50]


EVERYDAY_FIRST_WORDS = {"set", "ok", "fine", "good", "best", "super", "first"}


@app.post("/api/stt")
async def speech_to_text(
    audio: UploadFile = File(...),
    language_hint: str = Form("Hindi"),
    stt_engine: str | None = Form(None),
    session_id: str | None = Form(None),
) -> dict[str, Any]:
    raw = await audio.read()
    if len(raw) > 8_000_000:
        raise HTTPException(status_code=400, detail="Audio upload must be smaller than 8 MB.")
    started = time.monotonic()
    # Whisper inference is CPU/GPU-bound; run it in the threadpool so other requests keep flowing.
    try:
        result = await asyncio.wait_for(asyncio.to_thread(
            transcribe_audio,
            raw,
            filename=audio.filename or "audio.webm",
            language_hint=language_hint,
            stt_engine=stt_engine,
            keyterms=_stt_keyterms(session_id),
        ), timeout=30.0)
    except TimeoutError:
        result = {"text": "", "unclear": True, "confidence": None, "device": "timeout",
                  "error": "Transcription timed out. No order was changed; please repeat a shorter response."}
    result["stt_ms"] = round((time.monotonic() - started) * 1000)
    session = agent.sessions.get(session_id)
    if session and not result.get("silence") and result.get("duration_seconds"):
        with agent.session_lock(session_id), agent.dataset_lock:
            if agent.sessions.get(session_id) is not session:
                return result
            session.add_usage_event(make_stt_usage_event(
                provider=str(result.get("device") or stt_engine or runtime_config.active_stt_label()),
                language=session.active_language,
                duration_seconds=float(result["duration_seconds"]),
                compute_seconds=(result.get("stt_ms") or 0) / 1000.0 if result.get("stt_ms") else None,
            ))
            sink.commit(store, session)
            result["cost_summary"] = session.snapshot()["cost_summary"]
    if session and result.get("text") and not result.get("unclear"):
        words = result["text"].casefold()
        matched_products = {p.product_name for p in store.products.values() if p.product_name.casefold() in words}
        unexpected_product = bool(matched_products) or any(p.brand.casefold() in words for p in store.products.values())
        last_q = session.last_question or {}
        last_kind = last_q.get("kind")
        expected_short_answer = session.state == "READBACK_PENDING" or last_kind in {"intro", "confirmation", "offer", "handoff"}
        comma_parts = [p.strip() for p in words.split(",") if p.strip()]
        bare_product_parts = [
            p for p in comma_parts
            if not any(ch.isdigit() for ch in p)
            and any(
                prod.product_name.casefold() in p or prod.brand.casefold() == p
                for prod in store.products.values()
            )
        ]
        catalog_dump_without_qty = (
            (len(matched_products) >= 3 and not any(ch.isdigit() for ch in words))
            or len(bare_product_parts) >= 3
        )
        unrelated_cart_echo = False
        if last_kind == "request" and len(words.split()) <= 7 and matched_products:
            req = session.pending_requests.get(last_q.get("target")) or {}
            rel_ids = set(req.get("candidate_sku_ids") or []) | set(req.get("offered_alternative_ids") or [])
            if req.get("sku_id"):
                rel_ids.add(req["sku_id"])
            rel_names = {store.products[sid].product_name for sid in rel_ids if sid in store.products}
            cart_names = {item.product_name for item in session.cart.values()}
            if matched_products <= (cart_names - rel_names):
                unrelated_cart_echo = True
        result["needs_review"] = bool(
            (expected_short_answer and unexpected_product and len(words.split()) <= 7)
            or catalog_dump_without_qty
            or unrelated_cart_echo
        )
        result["expected_answer"] = last_kind
    return result


@app.post("/api/tts")
async def text_to_speech(req: TTSRequest) -> Response:
    audio_bytes, voice_used = await synthesize_speech(req.text, req.language)
    if not audio_bytes:
        return JSONResponse(
            status_code=503,
            content={"ok": False, "fallback": None if runtime_config.tts_provider.lower() in {"hybrid", "indicf5"} else "browser-speech-synthesis", "voice": voice_used},
        )
    return Response(
        content=audio_bytes,
        media_type=detect_audio_mime(audio_bytes),
        headers={"X-TTS-Voice": voice_used},
    )


@app.get("/api/tts/stream")
async def stream_text_to_speech(id: str = Query(..., min_length=8, max_length=64)) -> Response:
    entry = _lookup_tts_stream(id)
    if not entry:
        raise HTTPException(status_code=404, detail="Audio stream ticket expired or not found")
    text = entry["text"]
    language = entry["language"]
    session_id = entry.get("session_id")
    was_cached = is_tts_cached(text, language)
    started = time.monotonic()
    stream_iter, media_type, voice_used = await open_speech_stream(text, language)
    if stream_iter is None:
        return JSONResponse(
            status_code=503,
            content={"ok": False, "fallback": None if runtime_config.tts_provider.lower() in {"hybrid", "indicf5"} else "browser-speech-synthesis", "voice": voice_used},
        )

    async def _metered_stream():
        sent_any = False
        try:
            async for chunk in stream_iter:
                if chunk:
                    sent_any = True
                    yield chunk
        finally:
            if sent_any:
                should_bill = False
                with _tts_stream_guard:
                    if not entry.get("billed"):
                        entry["billed"] = True
                        should_bill = True
                if should_bill and session_id:
                    sess = agent.sessions.get(session_id)
                    if sess is not None:
                        with agent.session_lock(session_id), agent.dataset_lock:
                            sess.tts_stream_tickets_fetched += 1
                            if was_cached or ":cached" in voice_used:
                                sess.tts_stream_cache_hits += 1
                    elapsed = round(time.monotonic() - started, 3)
                    _record_tts_usage(
                        session_id,
                        text,
                        language,
                        voice_used,
                        cached=(was_cached or ":cached" in voice_used),
                        gpu_seconds=elapsed if not (was_cached or ":cached" in voice_used) else None,
                    )

    return StreamingResponse(
        _metered_stream(),
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "Accept-Ranges": "none",
            "X-TTS-Voice": voice_used,
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/records")
def list_oms_records() -> dict[str, Any]:
    recs = sink.records_for_dataset(getattr(store, "dataset_key", None))
    return {"count": len(recs), "records": recs}


@app.get("/api/analytics/costs")
def get_cost_analytics(local_gpu_mode: str | None = None) -> dict[str, Any]:
    return aggregate_sessions_cost_analytics(list(agent.sessions.values()), local_gpu_mode=local_gpu_mode)
