const state = {
  retailers: [],
  scenarios: [],
  selectedRetailerId: null,
  activeSessionRetailerId: null,
  activeDossier: null,
  sessionId: null,
  activeLanguage: "Hindi",
  speakingSpeed: 1.15,
  ttsModelOnly: false,
  currentAudio: null,
  bargeMonitor: null,
  currentStreamAbort: null,
  currentObjectUrl: null,
  isListening: false,
  recognition: null,
  mediaRecorder: null,
  audioChunks: [],
  hasSarvamKey: false,
  lastConfig: null,
  pendingVoiceSelections: {},
  records: [],
  inFlight: false,
  isStarting: false,
  isTranscribing: false,
  callFinished: false,
  pendingTurn: null,
  playbackEpoch: 0,
  readbackId: null,
  readbackDelivered: false,
  readbackAck: null,
  callbackTimerId: null,
};

const el = (id) => document.getElementById(id);

function applyTheme(preference, persist = false) {
  const theme = preference === "light" ? "light" : "dark";
  document.documentElement?.setAttribute("data-theme", theme);
  const button = el("themeToggleBtn");
  if (button) {
    const next = theme === "dark" ? "light" : "dark";
    button.setAttribute("aria-label", `Switch to ${next} theme`);
    button.setAttribute("title", `Switch to ${next} theme`);
    button.setAttribute("aria-pressed", String(theme === "dark"));
    button.innerHTML = theme === "dark"
      ? '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></svg>'
      : '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.9 13A9 9 0 0 1 11 3.1 9 9 0 1 0 20.9 13Z"/></svg>';
  }
  if (persist) { try { localStorage.setItem("marico.theme", theme); } catch (_) {} }
  return theme;
}
function initializeTheme() {
  let saved;
  try { saved = localStorage.getItem("marico.theme"); } catch (_) {}
  return applyTheme(saved);
}
initializeTheme();
el("themeToggleBtn")?.addEventListener("click", () => applyTheme(document.documentElement?.getAttribute("data-theme") === "dark" ? "light" : "dark", true));

function voiceDisplayLabel(value = "") {
  const label = String(value || "");
  if (!label || /hybrid|edge.*indic|indic.*edge/i.test(label)) return "IndicF5 + English voice";
  return label.replace(/Edge Indian[- ]English|Edge English|edge-expressive/gi, "English voice");
}


async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const error = new Error(data.message || data.detail || `HTTP ${res.status}`);
    error.status = res.status;
    throw error;
  }
  return data;
}

function activeSttEngine() {
  return state.lastConfig?.stt_provider || "sarvam";
}
function setActiveSttEngine(engine) {
  state.lastConfig = {...state.lastConfig, stt_provider: engine};
  if (el("cfgSttProvider")) el("cfgSttProvider").value = engine;
}
function syncSpeedPresets() {
  const selected = Number(el("cfgSpeakingSpeed").value);
  for (const [id, value] of [["speedPreset095", .95], ["speedPreset115", 1.15], ["speedPreset130", 1.30]]) {
    const active = Math.abs(selected - value) < .001;
    el(id)?.classList.toggle("active", active);
    el(id)?.setAttribute("aria-pressed", String(active));
  }
}

function callingWindowLabel(value) {
  const match = String(value || "").match(/^(\d{1,2}):(\d{2})\s*[–—-]\s*(\d{1,2}):(\d{2})$/);
  if (!match) return value || "Window not set";
  const clock = (h, m, withPeriod = true) => `${Number(h) % 12 || 12}${m === "00" ? "" : ":" + m}${withPeriod ? (Number(h) < 12 ? " AM" : " PM") : ""}`;
  const samePeriod = (Number(match[1]) < 12) === (Number(match[3]) < 12);
  return `${clock(match[1], match[2], !samePeriod)} – ${clock(match[3], match[4])}`;
}

function stopPlayback() {
  stopBargeInMonitor();
  state.playbackEpoch += 1;
  if (state.currentStreamAbort) {
    try { state.currentStreamAbort.abort(); } catch (_) {}
    state.currentStreamAbort = null;
  }
  if (state.currentAudio) {
    state.currentAudio.pause();
    if (typeof state.currentAudio.src === "string" && (state.currentAudio.src.includes("/api/tts/stream") || state.currentAudio.src.startsWith("blob:"))) {
      state.currentAudio.src = "";
    }
    state.currentAudio = null;
  }
  if (state.currentObjectUrl) {
    try { URL.revokeObjectURL(state.currentObjectUrl); } catch (_) {}
    state.currentObjectUrl = null;
  }
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
  el("voiceWave").classList.remove("active");
  el("stopAudioBtn").disabled = true;
  if (!state.isListening) {
    el("voiceStateLabel").textContent = state.sessionId ? "Call active — waiting" : "Idle";
  }
}

async function acknowledgeReadback(sessionId, readbackId, epoch) {
  if (!readbackId || state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
  if (state.readbackAck?.sessionId === sessionId && state.readbackAck?.readbackId === readbackId) return state.readbackAck.promise;
  const pending = { sessionId, readbackId, promise: null };
  state.readbackAck = pending;
  pending.promise = api("/api/call/readback-delivery", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, readback_id: readbackId, complete: true }),
  }).then(result => {
    if (state.sessionId === sessionId && state.readbackId === readbackId) {
      state.readbackDelivered = result.readback_delivered;
      if (state.readbackDelivered) {
        el("readbackBadge").textContent = "Ready to confirm";
        el("readbackBadge").className = "verify-badge verified";
      }
      syncTurnActionBar();
    }
    return result;
  }).finally(() => { if (state.readbackAck === pending) state.readbackAck = null; });
  return pending.promise;
}

function speakBrowserFallback(text, language, done, epoch) {
  if (state.ttsModelOnly) {
    el("voiceWave").classList.remove("active");
    el("stopAudioBtn").disabled = true;
    el("voiceStateLabel").textContent = `${language === "English" ? "English voice" : "IndicF5 audio"} unavailable. No substitute voice was used; check voice settings or read the reply on screen.`;
    return;
  }
  if (!("speechSynthesis" in window) || typeof SpeechSynthesisUtterance === "undefined") return;
  const utt = new SpeechSynthesisUtterance(text);
  utt.lang = state.languageLocales?.[language] || "en-IN";
  const voices = window.speechSynthesis.getVoices?.() || [];
  const matching = voices.find(v => v.lang.toLowerCase().replace("_", "-") === utt.lang.toLowerCase());
  if (!matching) {
    el("voiceStateLabel").textContent = `No ${language} browser voice is installed. Read the full reply on screen.`;
    return;
  }
  utt.voice = matching;
  utt.rate = state.speakingSpeed;
  el("voiceWave").classList.add("active");
  el("voiceStateLabel").textContent = `Agent Speaking (${language})`;
  el("stopAudioBtn").disabled = false;
  utt.onend = () => { if (state.playbackEpoch === epoch) done(); };
  utt.onerror = () => {
    if (state.playbackEpoch === epoch) el("voiceStateLabel").textContent = "Audio unavailable. Read the full order on screen before confirming.";
  };
  window.speechSynthesis.speak(utt);
  startBargeInMonitor(epoch, state.sessionId);
}

function playStreamWithMSE(audioStreamUrl, language, done, fallback, epoch, sessionId) {
  const ms = new MediaSource();
  const objUrl = URL.createObjectURL(ms);
  state.currentObjectUrl = objUrl;
  const audio = new Audio(objUrl);
  audio.playbackRate = state.speakingSpeed;
  audio.preservesPitch = true;
  state.currentAudio = audio;
  el("voiceWave").classList.add("active");
  el("voiceStateLabel").textContent = `Starting voice (${language})...`;
  el("stopAudioBtn").disabled = false;

  const streamStartMs = typeof performance !== "undefined" ? performance.now() : null;
  let ttfaRecorded = false;
  audio.onplaying = () => {
    if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
    audio.playbackRate = state.speakingSpeed;
    if (!ttfaRecorded && streamStartMs !== null) {
      ttfaRecorded = true;
      const ttfaSec = ((performance.now() - streamStartMs) / 1000).toFixed(2);
      el("voiceStateLabel").textContent = `Agent Speaking (${language} · ${ttfaSec}s)`;
      const badge = el("providerBadge");
      if (badge && badge.textContent && !badge.textContent.includes("voice ")) {
        badge.textContent = `${badge.textContent} · voice ${ttfaSec}s`;
      }
    }
  };
  let streamCompletedCleanly = false;
  audio.onended = () => (streamCompletedCleanly ? done() : fallback());
  audio.onerror = fallback;

  const abortCtrl = typeof AbortController !== "undefined" ? new AbortController() : null;
  state.currentStreamAbort = abortCtrl;

  ms.addEventListener("sourceopen", async () => {
    if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
    try {
      const resp = await fetch(audioStreamUrl, abortCtrl ? { signal: abortCtrl.signal } : {});
      if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
      if (!resp.ok || !resp.body) {
        fallback();
        return;
      }
      const voiceHdr = resp.headers?.get?.("X-TTS-Voice");
      if (voiceHdr) el("ttsBadge").textContent = `Voice: ${voiceDisplayLabel(voiceHdr)}`;
      const ctype = (resp.headers?.get?.("Content-Type") || "audio/mpeg").toLowerCase();
      if (!ctype.includes("mpeg") && !ctype.includes("mp3")) {
        const blob = await resp.blob();
        if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
        if (!blob || blob.size === 0) {
          fallback();
          return;
        }
        streamCompletedCleanly = true;
        const blobUrl = URL.createObjectURL(blob);
        try { URL.revokeObjectURL(objUrl); } catch (_) {}
        state.currentObjectUrl = blobUrl;
        audio.src = blobUrl;
        audio.playbackRate = state.speakingSpeed;
        audio.play().catch(fallback);
        return;
      }

      const sb = ms.addSourceBuffer("audio/mpeg");
      try { sb.mode = "sequence"; } catch (_) {}
      const queue = [];
      let eof = false;
      let playStarted = false;
      let totalBytes = 0;

      const startIfReady = (force = false) => {
        if (playStarted || state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
        if (totalBytes >= 8192 || (force && totalBytes > 0)) {
          playStarted = true;
          audio.playbackRate = state.speakingSpeed;
          audio.play().catch(fallback);
        }
      };

      const flush = () => {
        if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
        if (ms.readyState !== "open" || sb.updating) return;
        if (queue.length > 0) {
          try {
            sb.appendBuffer(queue.shift());
          } catch (_) {
            fallback();
          }
          return;
        }
        if (eof) {
          try { ms.endOfStream(); } catch (_) {}
        }
      };

      sb.addEventListener("updateend", () => {
        if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
        startIfReady(eof);
        flush();
      });
      sb.addEventListener("error", () => {
        if (state.sessionId === sessionId && state.playbackEpoch === epoch) fallback();
      });

      const reader = resp.body.getReader();
      while (true) {
        const { value, done: streamFinished } = await reader.read();
        if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) {
          try { await reader.cancel(); } catch (_) {}
          return;
        }
        if (value && value.byteLength > 0) {
          totalBytes += value.byteLength;
          queue.push(value);
          flush();
        }
        if (streamFinished) {
          if (totalBytes === 0) {
            fallback();
            return;
          }
          streamCompletedCleanly = true;
          eof = true;
          startIfReady(true);
          flush();
          break;
        }
      }
    } catch (err) {
      if (err?.name === "AbortError" || state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
      fallback();
    }
  }, { once: true });
}

function playAgentAudio(audioBase64, text, language, audioMime = "audio/mpeg", isFullReadback = false, audioStreamUrl = null) {
  stopPlayback();
  const epoch = state.playbackEpoch;
  const sessionId = state.sessionId;
  const readbackId = isFullReadback && state.callState === "READBACK_PENDING" && !state.readbackDelivered ? state.readbackId : null;
  const done = async () => {
    if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
    try { await acknowledgeReadback(sessionId, readbackId, epoch); }
    catch (_) { el("voiceStateLabel").textContent = "Readback delivery was not saved. Read it on screen or ask to repeat it."; }
    if (state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
    stopPlayback();
    maybeAutoListen();
  };
  let fallbackStarted = false;
  const fallback = () => {
    if (fallbackStarted || state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
    fallbackStarted = true;
    speakBrowserFallback(text, language, done, epoch);
  };
  const useMSE = Boolean(
    audioStreamUrl && !audioBase64
    && typeof MediaSource !== "undefined"
    && typeof MediaSource.isTypeSupported === "function"
    && MediaSource.isTypeSupported("audio/mpeg")
    && typeof URL !== "undefined"
    && typeof URL.createObjectURL === "function"
  );
  if (useMSE) {
    playStreamWithMSE(audioStreamUrl, language, done, fallback, epoch, sessionId);
    startBargeInMonitor(epoch, sessionId);
    return;
  }
  const audioSrc = audioBase64
    ? `data:${audioMime || "audio/mpeg"};base64,${audioBase64}`
    : (audioStreamUrl || null);
  if (audioSrc) {
    const audio = new Audio(audioSrc);
    audio.playbackRate = state.speakingSpeed;
    audio.preservesPitch = true;
    state.currentAudio = audio;
    el("voiceWave").classList.add("active");
    const isStreaming = Boolean(audioStreamUrl && !audioBase64);
    el("voiceStateLabel").textContent = isStreaming
      ? `Starting voice (${language})...`
      : `Agent Speaking (${language})`;
    el("stopAudioBtn").disabled = false;
    const streamStartMs = (isStreaming && typeof performance !== "undefined") ? performance.now() : null;
    if (streamStartMs !== null) {
      let ttfaRecorded = false;
      audio.onplaying = () => {
        if (ttfaRecorded || state.sessionId !== sessionId || state.playbackEpoch !== epoch) return;
        ttfaRecorded = true;
        const ttfaSec = ((performance.now() - streamStartMs) / 1000).toFixed(2);
        el("voiceStateLabel").textContent = `Agent Speaking (${language} · ${ttfaSec}s)`;
        const badge = el("providerBadge");
        if (badge && badge.textContent && !badge.textContent.includes("voice ")) {
          badge.textContent = `${badge.textContent} · voice ${ttfaSec}s`;
        }
      };
    }
    audio.onended = done;
    audio.onerror = fallback;
    audio.play().catch(fallback);
    startBargeInMonitor(epoch, sessionId);
  } else {
    speakBrowserFallback(text, language, done, epoch);
  }
}


function stopBargeInMonitor() {
  const monitor = state.bargeMonitor;
  state.bargeMonitor = null;
  monitor?.close();
  if (monitor?.capturing) stopListeningUI();
}

function pcmWaveBlob(parts, sampleRate) {
  const count = parts.reduce((n, p) => n + p.length, 0);
  const data = new ArrayBuffer(44 + count * 2), view = new DataView(data);
  const ascii = (offset, value) => [...value].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  ascii(0, "RIFF"); view.setUint32(4, 36 + count * 2, true); ascii(8, "WAVE");
  ascii(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
  view.setUint16(22, 1, true); view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  ascii(36, "data"); view.setUint32(40, count * 2, true);
  let offset = 44;
  for (const part of parts) for (const v of part) {
    view.setInt16(offset, Math.round(Math.max(-1, Math.min(1, v)) * 32767), true); offset += 2;
  }
  return new Blob([data], {type: "audio/wav"});
}

async function startBargeInMonitor(epoch, sessionId) {
  if (!el("autoListenChk").checked || !sessionId || state.callFinished || state.isListening || state.bargeMonitor) return;
  if (!navigator.mediaDevices?.getUserMedia || !(window.AudioContext || window.webkitAudioContext)) return;
  const monitor = {close() {}};
  state.bargeMonitor = monitor;
  let stream, ctx, processor, source, closed = false;
  monitor.close = () => {
    closed = true;
    try { processor?.disconnect(); source?.disconnect(); } catch (_) {}
    stream?.getTracks().forEach(t => t.stop());
    ctx?.close().catch(() => {});
  };
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}});
    if (closed || state.sessionId !== sessionId || state.playbackEpoch !== epoch || !el("autoListenChk").checked) { monitor.close(); return; }
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    await ctx.resume();
    if (closed) return;
    source = ctx.createMediaStreamSource(stream);
    // PCM pre-roll avoids losing the beginning of a correction while detecting speech.
    processor = ctx.createScriptProcessor(2048, 1, 1);
    const mute = ctx.createGain(); mute.gain.value = 0;
    source.connect(processor); processor.connect(mute); mute.connect(ctx.destination);
    let preRoll = [], parts = [], speechMs = 0, silenceMs = 0, elapsedMs = 0, capturedMs = 0;
    let noiseFloor = Infinity, triggered = false;
    const ms = 2048 / ctx.sampleRate * 1000;
    const finish = async () => {
      if (closed) return;
      if (state.bargeMonitor === monitor) state.bargeMonitor = null;
      monitor.close();
      if (state.sessionId !== sessionId) return;
      stopListeningUI();
      await submitSpeechBlob(pcmWaveBlob(parts, ctx.sampleRate), "wav", state.activeLanguage, activeSttEngine() === "browser" ? "auto" : activeSttEngine(), sessionId);
    };
    monitor.finish = finish;
    processor.onaudioprocess = event => {
      if (closed) return;
      if (state.sessionId !== sessionId || state.callFinished || !el("autoListenChk").checked) { stopBargeInMonitor(); return; }
      const pcm = new Float32Array(event.inputBuffer.getChannelData(0));
      const rms = Math.sqrt(pcm.reduce((n, x) => n + x * x, 0) / pcm.length);
      elapsedMs += ms;
      if (!triggered) {
        if (state.playbackEpoch !== epoch) { stopBargeInMonitor(); return; }
        preRoll.push(pcm);
        while (preRoll.length * ms > 550) preRoll.shift();
        if (elapsedMs < 350) { noiseFloor = Math.min(noiseFloor, Math.max(0.002, rms)); return; }
        const voiced = rms > Math.max(0.012, noiseFloor * 3.5);
        speechMs = voiced ? speechMs + ms : 0;
        if (!voiced) noiseFloor = noiseFloor * 0.98 + rms * 0.02;
        if (speechMs < 220 || state.inFlight || state.isTranscribing || state.pendingTurn) return;
        triggered = true; monitor.capturing = true; parts = preRoll; preRoll = [];
        // Detach before cancelling playback: cancellation must not close this recording.
        state.bargeMonitor = null;
        stopPlayback();
        state.bargeMonitor = monitor;
        state.isListening = true;
        el("micBtn").classList.add("listening");
        el("voiceWave").classList.add("listening");
        el("micBtn").innerHTML = micMarkup(true, "Done speaking");
        el("voiceStateLabel").textContent = "Interrupted. Listening to your correction…";
        return;
      }
      parts.push(pcm); capturedMs += ms;
      silenceMs = rms > Math.max(0.008, noiseFloor * 2.5) ? 0 : silenceMs + ms;
      if (silenceMs >= 1600 || capturedMs >= 28000) finish();
    };
  } catch (_) {
    if (state.bargeMonitor === monitor) state.bargeMonitor = null;
    monitor.close();
    // The explicit microphone button remains available when automatic capture is unsupported.
  }
}

function maybeAutoListen() {
  if (el("autoListenChk").checked && state.sessionId && !state.callFinished && !state.inFlight && !state.isTranscribing && !state.pendingTurn && !state.isListening) startListening();
}

function syncTurnActionBar() {
  const bar = el("turnActionBar");
  if (!bar) return;
  const retryVisible = !el("retryTurnBtn").classList.contains?.("hidden");
  bar.classList.toggle("hidden", !retryVisible);
}

function setTelemetryTab(tab) {
  const isTools = tab === "tools";
  const isOms = tab === "oms";
  const isCost = tab === "cost";
  el("tabToolsBtn")?.classList.toggle("active", isTools);
  el("tabOmsBtn")?.classList.toggle("active", isOms);
  el("tabCostBtn")?.classList.toggle("active", isCost);
  el("panelTools")?.classList.toggle("hidden", !isTools);
  el("panelOms")?.classList.toggle("hidden", !isOms);
  el("panelCost")?.classList.toggle("hidden", !isCost);
  for (const [name, id] of [["tools", "tabToolsBtn"], ["oms", "tabOmsBtn"], ["cost", "tabCostBtn"]]) {
    el(id)?.setAttribute?.("aria-selected", String(name === tab));
    el(id)?.setAttribute?.("tabindex", name === tab ? "0" : "-1");
  }
  if (isCost) {
    loadCostAnalytics().catch(() => {});
  }
}

async function loadCostAnalytics() {
  try {
    const analytics = await api("/api/analytics/costs");
    state.costAnalytics = analytics;
    if (state.sessionId) {
      const live = await api(`/api/call/${state.sessionId}`).catch(() => null);
      if (live?.session?.cost_summary) {
        state.lastCostSummary = live.session.cost_summary;
      }
    }
    renderCostPanel(state.lastCostSummary || null, analytics);
  } catch (_) {}
}

async function setLocalGpuPricingMode(mode) {
  try {
    await api("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ local_gpu_pricing_mode: mode }),
    });
    await loadCostAnalytics();
  } catch (_) {}
}

function fmtInr(val) {
  const n = Number(val || 0);
  if (n > 0 && n < 0.01) return `₹${n.toFixed(4)}`;
  if (n > 0 && n < 0.1) return `₹${n.toFixed(3)}`;
  return `₹${n.toFixed(2)}`;
}

function renderCostPanel(costSummary, analytics = state.costAnalytics) {
  state.lastCostSummary = costSummary || state.lastCostSummary || null;
  const badge = el("costTotalBadge");
  if (badge) {
    badge.textContent = fmtInr(costSummary?.total_cost_inr || 0);
  }
  const body = el("costPanelBody");
  if (!body) return;

  const cs = costSummary || {
    total_cost_inr: 0,
    llm_cost_inr: 0,
    stt_cost_inr: 0,
    tts_cost_inr: 0,
    llm_tokens: { prompt: 0, cached: 0, completion: 0, total: 0 },
    stt_seconds: 0,
    tts_chars: 0,
    tts_billable_chars: 0,
    tts_cache_hits: 0,
    local_gpu_seconds: 0,
    has_local_inference: false,
    local_gpu_pricing_mode: analytics?.local_gpu_pricing_mode || "local_electricity",
    local_gpu_pricing_basis: "",
    cost_pct_of_order_value: null,
    by_category: [],
  };

  const activeGpuMode = cs.local_gpu_pricing_mode || analytics?.local_gpu_pricing_mode || "local_electricity";
  const gpuModes = analytics?.local_gpu_pricing_modes || {
    local_electricity: { label: "Local GPU · Electricity Only (₹0 API)" },
    serverless_gpu: { label: "Serverless GPU (₹0.020 / active sec)" },
    cloud_t4: { label: "Dedicated Cloud T4 (₹40/hr @ 50% util)" },
    cloud_l4: { label: "Dedicated Cloud L4 (₹72/hr @ 50% util)" },
  };
  const gpuModeOptions = Object.entries(gpuModes)
    .map(([k, v]) => `<option value="${escapeHtml(k)}" ${k === activeGpuMode ? "selected" : ""}>${escapeHtml(v.label)}</option>`)
    .join("");

  const catRows = (cs.by_category || [])
    .map((c) => {
      let metric = `${c.calls} calls`;
      if (c.category.startsWith("llm_")) {
        metric = `${c.calls}× · ${(c.prompt_tokens + c.completion_tokens).toLocaleString()} tok` + (c.cached_tokens ? ` (${c.cached_tokens} cached)` : "");
      } else if (c.category === "stt") {
        metric = `${c.calls}× · ${c.duration_seconds}s audio` + (c.is_local_inference ? ` · ${c.gpu_seconds}s GPU` : "");
      } else if (c.category === "tts") {
        metric = `${c.calls}× · ${c.billable_chars}/${c.chars} chars`
          + (c.is_local_inference ? ` · ${c.gpu_seconds}s GPU` : "")
          + (c.cache_hits ? ` (${c.cache_hits} cached)` : "");
      }
      const basisHtml = c.pricing_basis
        ? `<div class="cost-cat-basis ${c.is_local_inference ? "basis-local" : ""}">${escapeHtml(c.pricing_basis)}</div>`
        : "";
      return `
        <div class="cost-cat-row">
          <div class="cost-cat-head">
            <span class="cost-cat-name">${escapeHtml(c.label)}</span>
            <strong>${fmtInr(c.cost_inr)} <span class="cost-share">(${c.share_pct}%)</span></strong>
          </div>
          <div class="cost-cat-meta">${escapeHtml(metric)}</div>
          ${basisHtml}
          <div class="cost-bar-track"><div class="cost-bar-fill" style="width:${Math.min(100, c.share_pct || 0)}%"></div></div>
        </div>
      `;
    })
    .join("");

  const observed = analytics?.observed_by_language || [];
  const obsHtml = observed.length
    ? `<table class="cost-lang-table">
         <thead><tr><th>Language</th><th>Calls</th><th>Avg/Call</th><th>LLM</th><th>STT</th><th>TTS</th></tr></thead>
         <tbody>${observed
           .map(
             (r) =>
               `<tr><td>${escapeHtml(r.language)}</td><td>${r.calls}</td><td><strong>${fmtInr(r.avg_cost_per_call_inr)}</strong></td><td>${fmtInr(r.llm_cost_inr)}</td><td>${fmtInr(r.stt_cost_inr)}</td><td>${fmtInr(r.tts_cost_inr)}</td></tr>`
           )
           .join("")}</tbody>
       </table>`
    : '<p class="muted-text">Observed averages per language will populate as calls run.</p>';

  const bench = analytics?.reference_benchmarks_5turn || [];
  const benchHtml = bench.length
    ? `<details class="cost-bench-details">
         <summary>12-Language 5-Turn Cost Benchmark (Cloud vs Local GPU)</summary>
         <table class="cost-lang-table">
           <thead><tr><th>Language</th><th>Bulbul v3</th><th>v4 Flash</th><th>IndicF5 Local</th><th>IndicF5 Cloud</th></tr></thead>
           <tbody>${bench
             .map(
               (b) =>
                 `<tr><td>${escapeHtml(b.language)}</td><td>₹${b.total_bulbul_v3_inr.toFixed(2)}</td><td>₹${b.total_bulbul_v4_flash_inr.toFixed(2)}</td><td>₹${(b.total_indicf5_local_elec_inr ?? b.total_indicf5_gpu_inr).toFixed(2)}</td><td>₹${(b.total_indicf5_cloud_gpu_inr ?? b.total_indicf5_gpu_inr).toFixed(2)}</td></tr>`
             )
             .join("")}</tbody>
         </table>
       </details>`
    : "";

  body.innerHTML = `
    <div class="cost-gpu-mode-bar">
      <label for="localGpuModeSelect">Local GPU Basis</label>
      <select id="localGpuModeSelect" aria-label="Local GPU cost pricing basis">${gpuModeOptions}</select>
    </div>
    <div class="cost-kpi-grid">
      <div class="cost-kpi"><span class="cost-kpi-lbl">This Call AI</span><strong>${fmtInr(cs.total_cost_inr)}</strong></div>
      <div class="cost-kpi"><span class="cost-kpi-lbl">LLM Tokens</span><strong>${(cs.llm_tokens?.total || 0).toLocaleString()}</strong></div>
      <div class="cost-kpi"><span class="cost-kpi-lbl">STT Audio</span><strong>${cs.stt_seconds || 0}s</strong></div>
      <div class="cost-kpi"><span class="cost-kpi-lbl">${cs.has_local_inference ? "Local GPU" : "TTS Billable"}</span><strong>${cs.has_local_inference ? `${cs.local_gpu_seconds || 0}s` : `${cs.tts_billable_chars || 0} ch`}</strong></div>
    </div>
    ${
      cs.cost_pct_of_order_value != null
        ? `<div class="cost-order-ratio">AI cost is <strong>${cs.cost_pct_of_order_value}%</strong> of current draft/order value.</div>`
        : ""
    }
    <div class="cost-section-title">Current Call Breakdown (by Provider &amp; Basis)</div>
    <div class="cost-cat-list">${catRows || '<p class="muted-text">No billable events recorded on this call yet.</p>'}</div>
    <div class="cost-section-title">Observed Cost by Language (All Calls)</div>
    ${obsHtml}
    ${benchHtml}
  `;

  el("localGpuModeSelect")?.addEventListener("change", (e) => {
    setLocalGpuPricingMode(e.target.value);
  });
}

function setSettingsTab(tab) {
  const panes = {
    brain: ["settingsTabBrain", "settingsPaneBrain"],
    voice: ["settingsTabVoice", "settingsPaneVoice"],
    keys: ["settingsTabKeys", "settingsPaneKeys"],
  };
  for (const [key, [tabId, paneId]] of Object.entries(panes)) {
    const active = key === tab;
    el(tabId)?.classList.toggle("active", active);
    el(tabId)?.setAttribute?.("aria-selected", String(active));
    el(tabId)?.setAttribute?.("tabindex", active ? "0" : "-1");
    el(paneId)?.classList.toggle("hidden", !active);
  }
}

let settingsReturnFocus = null;

function openSettingsModal(tab = "brain") {
  if (el("configModal").classList.contains?.("hidden")) {
    settingsReturnFocus = document.activeElement;
    state.pendingVoiceSelections = JSON.parse(JSON.stringify(state.lastConfig?.tts_voices || {}));
    if (el("cfgVoiceLanguage")) el("cfgVoiceLanguage").value = state.activeLanguage;
    renderVoiceControls();
  }
  setSettingsTab(tab);
  if (el("cfgSaveFeedback")) el("cfgSaveFeedback").textContent = "";
  el("configModal").classList.remove("hidden");
  el("settingsModalTitle")?.focus?.({preventScroll: true});
}

function closeSettingsModal() {
  const cfg = state.lastConfig;
  if (cfg) {
    for (const [id, value] of Object.entries({cfgProvider: cfg.llm_provider, cfgGeminiModel: cfg.gemini_model, cfgOpenRouterModel: cfg.openrouter_model, cfgSarvamModel: cfg.sarvam_model, cfgOllamaUrl: cfg.ollama_base_url, cfgSttProvider: cfg.stt_provider, cfgSpeakingSpeed: cfg.speaking_speed || 1.15})) {
      if (el(id) && value !== undefined) el(id).value = String(value);
    }
    el("cfgSpeakingSpeedValue").textContent = `${Number(cfg.speaking_speed || 1.15).toFixed(2)}×`;
    syncSpeedPresets();
    for (const id of ["cfgSarvamKey", "cfgGeminiKey", "cfgGroqKey", "cfgOpenRouterKey", "cfgHfToken"]) el(id).value = "";
  }
  el("configModal").classList.add("hidden");
  settingsReturnFocus?.focus?.();
}

function updateSettingsHints(cfg = state.lastConfig) {
  if (!cfg) return;
  const prov = el("cfgProvider").value;
  const provHint = el("cfgProviderHint");
  if (provHint) {
    const hints = {
      sarvam: cfg.has_sarvam_key
        ? { cls: "ok", text: "✓ Sarvam API key is connected. Best choice for natural Hindi, Telugu, Tamil, Kannada, Malayalam, Marathi, Gujarati, Bengali, Odia, Assamese, and Punjabi calls." }
        : { cls: "warn", text: "⚠ Add your Sarvam API key in the API Keys tab before saving Sarvam as primary Brain." },
      auto: { cls: "ok", text: "Smart routing picks the first configured healthy cloud model (Sarvam → Gemini → Groq → OpenRouter) and falls back automatically on errors." },
      gemini: cfg.has_gemini_key
        ? { cls: "ok", text: "✓ Gemini API key is connected. Strong multilingual reasoning with automatic cloud fallback." }
        : { cls: "warn", text: "⚠ No Gemini API key saved yet. Add it in API Keys or choose another configured provider." },
      groq: cfg.has_groq_key
        ? { cls: "ok", text: "✓ Groq API key is connected. Ultra-low-latency inference on GPT-OSS 120B (free tier)." }
        : { cls: "warn", text: "⚠ No Groq API key saved yet. Add a free key from console.groq.com in the API Keys tab." },
      openrouter: cfg.has_openrouter_key
        ? { cls: "", text: "OpenRouter key connected. Note: if a model returns malformed JSON, the system automatically falls back to Sarvam/Groq/Gemini." }
        : { cls: "warn", text: "⚠ No OpenRouter API key saved yet. Add one in the API Keys tab." },
      ollama: { cls: "", text: "Runs 100% locally via your Ollama server (default http://localhost:11434/v1). Zero external API calls." },
      deterministic: { cls: "", text: "Rule-based offline engine only. Zero API calls; best for deterministic regression checks." },
    };
    const h = hints[prov] || { cls: "", text: "" };
    provHint.className = `info-callout ${h.cls}`.trim();
    provHint.textContent = h.text;
  }

  const f5 = cfg.indicf5 || {};
  const cached = f5.base_weights_cached ?? f5.weights_cached;
  const status = el("cfgF5Status");
  if (status) status.textContent = `${cached ? "IndicF5 assets cached." : "IndicF5 assets are not ready."} ${f5.venv_ready ? "GPU runtime found." : "Set up the local F5 GPU runtime."}`;
  el("cfgF5ModelSettings")?.classList.remove("hidden");
  const ready = f5.ready === true;
  const badge = el("cfgF5ReadyBadge");
  if (badge) { badge.textContent = ready ? "Ready" : "Setup needed"; badge.className = `key-status ${ready ? "saved" : "missing"}`; }
  const modelCards = [...(document.querySelectorAll?.(".model-config-card") || [])];
  modelCards.forEach(card => card.classList.toggle("hidden", !card.dataset.providers.split(" ").includes(prov)));
  const visibleCards = modelCards.filter(card => !card.classList.contains("hidden"));
  modelCards.forEach(card => card.classList.toggle("single-provider-card", visibleCards.length === 1));
  renderVoiceControls();
}

function renderVoiceControls() {
  const cfg = state.lastConfig || {};
  el("cfgLocalVoiceCard")?.classList.remove("hidden");
  const languageSelect = el("cfgVoiceLanguage"), speakerSelect = el("cfgVoiceSpeaker");
  if (!languageSelect || !speakerSelect) return;
  const languages = Object.keys(cfg.language_locales || cfg.tts_voice_catalog?.indicf5 || {});
  const language = languages.includes(languageSelect.value) ? languageSelect.value
    : languages.includes(state.activeLanguage) ? state.activeLanguage : languages[0];
  languageSelect.replaceChildren();
  for (const name of languages) languageSelect.add(new Option(name, name));
  languageSelect.value = language || "";
  const provider = language === "English" ? "edge-male" : "indicf5";
  const voices = cfg.tts_voice_catalog?.[provider]?.[language] || [];
  speakerSelect.replaceChildren();
  for (const voice of voices) speakerSelect.add(new Option(voice.name, voice.id));
  if (!voices.length) speakerSelect.add(new Option("No reference available", ""));
  const wanted = state.pendingVoiceSelections[provider]?.[language] || "default";
  speakerSelect.value = voices.some(v => v.id === wanted) ? wanted : voices[0]?.id || "";
  speakerSelect.disabled = !voices.length;
  el("cfgReferenceUpload")?.classList.toggle("hidden", language === "English");
  const help = el("cfgVoiceHelp");
  if (help) help.textContent = language === "English"
    ? "Selected Indian-English voice. Indian languages use local references."
    : "Uses this language’s reference recording.";
}

async function uploadReferenceVoice() {
  const language = el("cfgVoiceLanguage").value;
  const file = el("cfgReferenceAudio").files?.[0];
  const name = el("cfgReferenceName").value.trim();
  const transcript = el("cfgReferenceText").value.trim();
  const feedback = el("cfgReferenceFeedback"), button = el("cfgUploadReferenceBtn");
  if (!file || !name || !transcript) {
    feedback.textContent = "Add a name, reference audio and its exact transcript.";
    return;
  }
  if (file.size > 10_000_000) {
    feedback.textContent = "Choose a recording smaller than 10 MB.";
    return;
  }
  const form = new FormData();
  form.append("language", language); form.append("name", name);
  form.append("transcript", transcript); form.append("audio", file);
  button.disabled = true;
  feedback.textContent = "Checking and saving the recording…";
  try {
    const result = await api("/api/tts/indicf5/voices", { method: "POST", body: form });
    state.lastConfig.tts_voice_catalog = result.tts_voice_catalog;
    state.pendingVoiceSelections.indicf5 ||= {};
    state.pendingVoiceSelections.indicf5[language] = result.voice.id;
    renderVoiceControls();
    feedback.textContent = `Added ${result.voice.name} for ${language}. Save settings to use it.`;
    el("cfgReferenceAudio").value = "";
  } catch (err) {
    feedback.textContent = err.message;
  } finally {
    button.disabled = false;
  }
}

async function loadConfig() {
  const cfg = await api("/api/config");
  state.lastConfig = cfg;
  state.ttsModelOnly = cfg.tts_model_only === true || ["hybrid", "indicf5"].includes(cfg.tts_provider);

  state.pendingVoiceSelections = JSON.parse(JSON.stringify(cfg.tts_voices || {}));
  state.hasSarvamKey = !!cfg.has_sarvam_key;
  state.speakingSpeed = cfg.speaking_speed || 1.15;
  el("cfgSpeakingSpeed").value = String(state.speakingSpeed);
  el("cfgSpeakingSpeedValue").textContent = `${state.speakingSpeed.toFixed(2)}×`;
  syncSpeedPresets();
  state.languageLocales = cfg.language_locales || {};
  el("providerBadge").textContent = `Brain: ${cfg.active_provider}`;
  el("ttsBadge").textContent = `Voice: ${voiceDisplayLabel(cfg.active_tts)}`;
  el("cfgProvider").value = cfg.llm_provider;
  if (el("cfgSarvamModel") && cfg.sarvam_model) el("cfgSarvamModel").value = cfg.sarvam_model;
  el("cfgGeminiModel").value = cfg.gemini_model;
  el("cfgFallbackChain").textContent = (cfg.llm_provider_chain || []).join(" → ");
  const openRouterModel = el("cfgOpenRouterModel");
  openRouterModel.replaceChildren();
  for (const model of cfg.openrouter_allowed_models || []) {
    openRouterModel.add(new Option(model, model));
  }
  openRouterModel.value = cfg.openrouter_model;
  el("cfgOllamaUrl").value = cfg.ollama_base_url;
  if (el("cfgSttProvider") && cfg.stt_provider) el("cfgSttProvider").value = cfg.stt_provider;
  el("simHourSelect").value = String(cfg.simulated_hour);

  // Live Settings Summary Strip & Key Status Badges
  const keyMap = [
    ["statusSarvamKey", "cfgSarvamKey", cfg.has_sarvam_key, "sk_... (dashboard.sarvam.ai)"],
    ["statusGeminiKey", "cfgGeminiKey", cfg.has_gemini_key, "AIza... or AQ... (aistudio.google.com)"],
    ["statusGroqKey", "cfgGroqKey", cfg.has_groq_key, "gsk_... (console.groq.com)"],
    ["statusOpenRouterKey", "cfgOpenRouterKey", cfg.has_openrouter_key, "sk-or-... (openrouter.ai)"],
    ["statusHfToken", "cfgHfToken", cfg.has_hf_token, "hf_... (huggingface.co/settings/tokens)"],
  ];
  let savedCount = 0;
  for (const [badgeId, inputId, hasKey, defaultPh] of keyMap) {
    if (hasKey) savedCount += 1;
    const badge = el(badgeId);
    if (badge) {
      badge.textContent = hasKey ? "● Saved" : "○ Not set";
      badge.className = `key-status ${hasKey ? "saved" : "missing"}`;
    }
    const inp = el(inputId);
    if (inp) {
      inp.value = "";
      inp.placeholder = hasKey ? "Saved — leave blank to keep current key" : defaultPh;
    }
  }
  if (el("cfgSummaryBrain")) el("cfgSummaryBrain").textContent = cfg.active_provider || "—";
  if (el("cfgSummaryTts")) el("cfgSummaryTts").textContent = `${voiceDisplayLabel(cfg.active_tts)} (${state.speakingSpeed.toFixed(2)}×)`;
  if (el("cfgSummaryStt")) el("cfgSummaryStt").textContent = cfg.active_stt || cfg.stt_provider || "—";
  if (el("cfgSummaryKeys")) el("cfgSummaryKeys").textContent = `${savedCount} / ${keyMap.length} configured`;
  updateSettingsHints(cfg);
}

async function loadRetailers() {
  const hour = el("simHourSelect").value;
  const data = await api(`/api/retailers?hour=${hour}`);
  state.retailers = data.retailers;
  state.queueHour = data.simulated_hour;
  el("queueHeaderTitle").textContent = "Retailer queue";
  el("queueDatasetLabel").textContent = `${data.count} outlets · ${data.dataset_name || "Prioritized by replenishment need"}`;

  const langSel = el("langFilter");
  const prevLang = langSel.value;
  langSel.innerHTML = '<option value="">All Languages</option>';
  for (const lang of data.available_languages || []) {
    const opt = document.createElement("option");
    opt.value = lang;
    opt.textContent = lang;
    langSel.appendChild(opt);
  }
  if ([...langSel.options].some((o) => o.value === prevLang)) {
    langSel.value = prevLang;
  }
  const callLang = el("callLanguageSelect");
  callLang.replaceChildren();
  const supportedLanguages = Object.keys(state.languageLocales || {});
  for (const lang of supportedLanguages.length ? supportedLanguages : data.available_languages || []) {
    callLang.add(new Option(lang, lang));
  }
  callLang.value = state.activeLanguage;

  renderRetailerList();
  if ((!state.selectedRetailerId || !state.retailers.some((r) => r.retailer_id === state.selectedRetailerId)) && state.retailers.length) {
    const firstOk = state.retailers.find((r) => r.eligible) || state.retailers[0];
    selectRetailer(firstOk.retailer_id);
  }
}

function activeCallback(callback, now = Date.now()) {
  return Boolean(callback && Number(callback.next_call_at_epoch_ms) > 0
    && now < Number(callback.expires_at_epoch_ms || Number(callback.next_call_at_epoch_ms) + 86400000));
}

function callbackDueLabel(callback) {
  const ms = Number(callback.next_call_at_epoch_ms);
  return ms ? new Intl.DateTimeFormat("en-IN", {timeZone:"Asia/Kolkata", day:"numeric", month:"short", year:"numeric", hour:"2-digit", minute:"2-digit"}).format(new Date(ms)) + " IST" : "Time unavailable";
}

function formatCallbackCountdown(epochMs) {
  if (!epochMs) return "";
  const diffSec = Math.round((epochMs - Date.now()) / 1000);
  if (diffSec <= 0) {
    const late = Math.floor(-diffSec / 60);
    return late ? `Overdue by ${late >= 60 ? Math.floor(late / 60) + "h " : ""}${late % 60}m` : "Due now";
  }
  const hrs = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  if (hrs >= 24) return `in ${Math.round(hrs / 24)}d ${hrs % 24}h`;
  if (hrs >= 1) return `in ${hrs}h ${String(mins).padStart(2, "0")}m`;
  return `in ${mins}m ${String(secs).padStart(2, "0")}s`;
}

function syncCallbackTimers() {
  const hasCallbacks = state.retailers.some((r) => r.callback_schedule?.next_call_at_epoch_ms)
    || Boolean(state.activeDossier?.callback_schedule?.next_call_at_epoch_ms);
  if (!hasCallbacks) {
    if (state.callbackTimerId) {
      clearInterval(state.callbackTimerId);
      state.callbackTimerId = null;
    }
    return;
  }
  if (!state.callbackTimerId && typeof setInterval === "function") {
    state.callbackTimerId = setInterval(() => {
      let expired = false;
      let dayChanged = false;
      const today = new Date(Date.now() + 19800000).toISOString().slice(0, 10);
      for (const retailer of state.retailers) {
        const callback = retailer.callback_schedule;
        if (callback?.attempt_day && callback.attempt_day !== today) {
          callback.attempt_number = 0;
          callback.max_attempts_reached = false;
          callback.attempt_day = today;
          dayChanged = true;
        }
        if (retailer.callback_schedule && !activeCallback(retailer.callback_schedule)) {
          retailer.callback_schedule = null;
          expired = true;
        }
      }
      if (dayChanged) {
        renderRetailerList();
        const label = document.querySelector?.(".intel-cb strong");
        if (label) label.textContent = "Scheduled callback";
        loadRetailers().then(() => state.selectedRetailerId ? selectRetailer(state.selectedRetailerId) : null).catch(() => {});
      }
      if (expired) {
        renderRetailerList();
        const banner = document.querySelector?.(".intel-cb");
        if (state.activeDossier?.callback_schedule && !activeCallback(state.activeDossier.callback_schedule)) {
          state.activeDossier.callback_schedule = null;
          banner?.remove();
        }
      }
      const nodes = document.querySelectorAll?.("[data-cb-epoch]") || [];
      for (const n of nodes) {
        const ms = Number(n.getAttribute("data-cb-epoch"));
        if (ms) n.textContent = formatCallbackCountdown(ms);
      }
    }, 1000);
  }
}

function renderRetailerList() {
  const q = el("searchInput").value.trim().toLowerCase();
  const lang = el("langFilter").value;
  const filtered = state.retailers.filter((r) => {
    if (lang && r.preferred_language !== lang) return false;
    if (!q) return true;
    return `${r.retailer_id} ${r.retailer_name} ${r.city} ${r.state}`.toLowerCase().includes(q);
  });

  el("queueCountBadge").textContent = String(filtered.length);
  const container = el("retailerList");
  container.innerHTML = "";

  for (const r of filtered) {
    const card = document.createElement("button");
    card.type = "button";
    card.className = `retailer-card ${r.retailer_id === state.selectedRetailerId ? "active" : ""} ${
      r.do_not_call ? "dnc" : ""
    }`;
    const cb = activeCallback(r.callback_schedule) ? r.callback_schedule : null;
    const cbHtml = cb
      ? `<div class="rc-callback ${cb.max_attempts_reached ? "cb-max" : ""}">
           ⏱ Callback <strong>${escapeHtml(callbackDueLabel(cb))}</strong>
           ${cb.next_call_at_epoch_ms ? `(<span data-cb-epoch="${cb.next_call_at_epoch_ms}">${escapeHtml(formatCallbackCountdown(cb.next_call_at_epoch_ms))}</span>)` : ""}
           ${cb.attempt_number ? `· Callback ${cb.attempt_number}/${cb.max_attempts || 3} today` : ""}
         </div>`
      : "";
    const drop = r.resumable_session;
    const dropHtml = drop
      ? `<div class="rc-dropped">
           ⚡ Interrupted ${drop.age_minutes < 1 ? "just now" : `${Math.round(drop.age_minutes)}m ago`} · ${drop.cart_item_count} item${drop.cart_item_count === 1 ? "" : "s"} in draft · ${Math.ceil(drop.remaining_minutes)}m to reconnect
         </div>`
      : "";
    card.setAttribute?.("aria-pressed", String(r.retailer_id === state.selectedRetailerId));
    card.innerHTML = `
      <div class="rc-top"><span class="rc-name" title="${escapeHtml(r.retailer_name)}">${escapeHtml(r.retailer_name)}</span><span class="rc-language">${escapeHtml(r.preferred_language)}</span></div>
      <div class="rc-meta"><span class="rc-location">${escapeHtml(r.city)} · ${escapeHtml(callingWindowLabel(r.preferred_calling_window))}</span><span class="rc-id">${escapeHtml(r.retailer_id)}</span></div>
      <div class="rc-status-row"><span title="Calling-window check uses the selected demo clock, ${String(state.queueHour ?? 11).padStart(2, '0')}:00. Callback timestamps use real IST." class="rc-availability ${r.do_not_call ? "blocked" : r.window_match ? "" : "off"}">${r.do_not_call ? "Do not call" : r.window_match ? "In calling window" : "Outside window"}</span></div>
      ${dropHtml}${cbHtml}
    `;
    card.onclick = () => selectRetailer(r.retailer_id);
    container.appendChild(card);
  }
  if (!filtered.length) {
    container.innerHTML = '<div class="empty-queue"><strong>No matching retailers</strong>Try another name, city, or language.</div>';
  }
  syncCallbackTimers();
}

async function selectRetailer(retailerId) {
  // End previous session cleanly when switching to a different retailer so previous language never bleeds over
  if (state.sessionId && state.activeSessionRetailerId !== retailerId) {
    await endActiveCall();
  }

  state.selectedRetailerId = retailerId;
  renderRetailerList();
  const dossier = await api(`/api/retailers/${retailerId}?hour=${el("simHourSelect").value || state.queueHour || 11}`);
  state.activeDossier = dossier;
  const r = dossier.retailer;
  const p = dossier.preferences;

  if (!state.sessionId) {
    state.activeLanguage = r.preferred_language;
    if (document.body) document.body.dataset.callActive = "false";
    el("callLanguageSelect").value = r.preferred_language;
    el("callStateBadge").textContent = "Ready";
    el("callStateBadge").className = "state-pill";
    el("readbackBadge").textContent = "No items";
    el("readbackBadge").className = "verify-badge pending";
    el("orderStatusText").textContent = "Start the call, then ask what the retailer needs.";
    el("cartTableWrap").innerHTML = emptyCartMarkup();
    el("toolCountBadge").textContent = "0";
    el("toolEventsFeed").innerHTML = '<p class="muted-text">Stock checks and draft updates will appear here.</p>';
    if (el("omsCountBadge")) el("omsCountBadge").textContent = "0";
    el("omsJsonViewer").textContent = "[]";
    renderCostPanel(null);
    el("voiceStateLabel").textContent = `Ready to dial (${r.preferred_language})`;
    el("transcriptBox").innerHTML = `
      <div class="empty-state">
        <div class="empty-visual" aria-hidden="true">${micMarkup(false, "")}</div>
        <span class="eyebrow">YOUR CALL IS READY</span>
        <h3>Ready to start a call</h3>
        <p>Connect with <strong>${escapeHtml(r.retailer_name)}</strong> in ${escapeHtml(r.preferred_language)}. Capture their stock needs, review the draft, and confirm together.</p>
        <div class="empty-steps"><span>Speak naturally</span><i></i><span>Review together</span><i></i><span>Confirm confidently</span></div>
      </div>
    `;
  }

  el("activeRetailerTitle").textContent = r.retailer_name;
  el("retailerEyebrow").textContent = `${r.retailer_id} · ${r.outlet_type}`.toUpperCase();
  el("activeRetailerMeta").textContent =
    `${[r.city, r.state].filter((name, index, names) => name && !names.slice(0, index).some(previous => previous.trim().toLowerCase() === name.trim().toLowerCase())).join(", ")} · ${callingWindowLabel(p.preferred_calling_window)} · Distributor ${r.distributor_id}` +
    (p.do_not_call_flag ? " · ⚠ DO NOT CALL" : "");

  syncStartCallButton();
  const resumable = dossier.resumable_session;
  state.resumableSession = resumable || null;
  const resumeBtn = el("resumeCallBtn");
  if (resumeBtn) {
    resumeBtn.classList.toggle("hidden", !resumable || Boolean(state.sessionId));
    resumeBtn.disabled = !resumable || Boolean(state.sessionId);
    if (resumable) {
      resumeBtn.title = `Reconnect ${resumable.session_id} (${resumable.cart_item_count} draft items · ${Math.ceil(resumable.remaining_minutes)}m left)`;
    }
  }

  // Pre-call intelligence cards
  const recs = dossier.recommendations;
  // The same three due lines Aarav reads back in the opening: one row per product, with the
  // numbers behind each suggestion kept apart so they can be scanned at a glance.
  const metric = (label, value, tone = "") =>
    `<span class="brief-metric ${tone}"><span class="brief-metric-label">${label}</span>${value}</span>`;
  const productName = (x) =>
    `<div class="brief-name">${escapeHtml(x.product_name)} <span class="brief-pack">${escapeHtml(x.pack_size)}</span></div>`;
  const topRep = recs.top_replenishment.slice(0, 3).map((x) => `
      <div class="brief-item">
        ${productName(x)}
        <div class="brief-metrics">
          ${metric("Last order", x.last_order_qty)}
          ${metric("Suggest", x.recommended_qty, "is-key")}
          ${metric("In stock", x.available_stock_units, x.stock_capped ? "is-warn" : "")}
        </div>
      </div>`).join("") || `<div class="brief-empty">No repeat purchases to suggest.</div>`;
  const oosTxt = recs.oos_history_alerts.length
    ? recs.oos_history_alerts.slice(0, 2).map((a) => {
        const alt = (a.in_stock_substitutes || [])[0];
        return `
      <div class="brief-item">
        ${productName(a)}
        <div class="brief-metrics">
          ${metric("Usually orders", a.last_order_qty)}
          ${metric("In stock", 0, "is-warn")}
        </div>
        ${alt ? `<div class="brief-note">Offer instead: ${escapeHtml(alt.product_name)} ${escapeHtml(alt.pack_size)}</div>` : ""}
      </div>`;
      }).join("")
    : `<div class="brief-empty">Everything this shop usually buys is in stock.</div>`;
  const cs = recs.cross_sell;
  const csReason = cs ? ({
    lapsed_sku: "Bought before, not recently",
    new_to_store: cs.pitch_type === "trade_up" ? "Bigger pack of a product it buys" : "New for this shop",
  }[cs.cross_sell_type] || "Suggested add-on") : "";
  const csTxt = cs
    ? `
      <div class="brief-item">
        ${productName(cs)}
        <div class="brief-metrics">
          ${metric("Price", `₹${cs.distributor_billing_price_inr}`)}
          ${metric("In stock", cs.available_stock_units)}
        </div>
        <div class="brief-note">${escapeHtml(csReason)}</div>
      </div>`
    : `<div class="brief-empty">No clear add-on for this shop.</div>`;

  const cb = activeCallback(dossier.callback_schedule) ? dossier.callback_schedule : null;
  const cbCard = cb
    ? `<div class="intel-box intel-cb ${cb.max_attempts_reached ? "cb-max" : ""}">
         <strong>⏱ Scheduled callback${cb.attempt_number ? ` (${cb.attempt_number}/${cb.max_attempts || 3} today)` : ""}</strong>
         <div>
           <b>${escapeHtml(callbackDueLabel(cb))}</b>
           ${cb.next_call_at_epoch_ms ? ` · <span class="cb-countdown" data-cb-epoch="${cb.next_call_at_epoch_ms}">${escapeHtml(formatCallbackCountdown(cb.next_call_at_epoch_ms))}</span>` : ""}
         </div>
         <div class="cb-note">${escapeHtml(cb.buffer_note || `15m cutoff before ${p.preferred_calling_window} ends`)}</div>
       </div>`
    : "";

  const dropCard = resumable
    ? `<div class="intel-box intel-drop">
         <strong>Interrupted call</strong>
         <div>${resumable.cart_item_count} item${resumable.cart_item_count === 1 ? "" : "s"} saved (₹${resumable.cart_total_inr}) · ${Math.ceil(resumable.remaining_minutes)}m to reconnect</div>
         <div class="cb-note">Click <b>Resume call</b> to reconnect with a privacy check, or <b>Start Call</b> to begin fresh.</div>
       </div>`
    : "";

  const prior = dossier.prior_call_context;
  const priorParts = [];
  if (prior?.has_recent_interaction) {
    if (prior.open_escalations?.length) {
      priorParts.push(`⚠ Open ticket (${prior.open_escalations[0].category}, ${prior.open_escalations[0].minutes_ago}m ago)`);
    }
    if (prior.most_recent_call?.saved_draft_items?.length) {
      priorParts.push(`Prior draft: ${prior.most_recent_call.saved_draft_items.length} items (₹${prior.most_recent_call.saved_draft_total_inr})`);
    }
    if (prior.recent_orders?.length) {
      priorParts.push(`Ordered today: ${prior.recent_orders[0].order_id} (₹${prior.recent_orders[0].total_inr})`);
    }
  }
  const priorCard = priorParts.length
    ? `<div class="intel-box intel-cb">
         <strong>Earlier today</strong>
         <div>${priorParts.map(escapeHtml).join("<br>")}</div>
       </div>`
    : "";

  el("preCallIntel").innerHTML = `
    <div class="intel-box intel-rep"><strong>Reorder suggestions</strong>${topRep}</div>
    <div class="intel-box intel-oos"><strong>Out of stock</strong>${oosTxt}</div>
    <div class="intel-box intel-cs"><strong>Add-on to offer</strong>${csTxt}</div>
    ${dropCard}
    ${priorCard}
    ${cbCard}
  `;
  syncCallbackTimers();

  // Populate live stock mutator SKU dropdown
  const skuSel = el("mutatorSkuSelect");
  skuSel.innerHTML = "";
  for (const item of dossier.distributor_stock) {
    const opt = document.createElement("option");
    opt.value = item.sku_id;
    opt.textContent = `${item.sku_id} ${item.product_name} (${item.pack_size}) [${item.available_stock_units}]`;
    skuSel.appendChild(opt);
  }
  if (el("callBrief") && window.matchMedia?.("(max-width: 700px)")?.matches) el("callBrief").open = false;
  setWorkspaceView("conversation");
}

async function loadScenarios() {
  const data = await api("/api/scenarios");
  state.scenarios = data.scenarios;
  const sel = el("scenarioSelect");
  sel.innerHTML = "";
  for (const sc of state.scenarios) {
    const opt = document.createElement("option");
    opt.value = sc.scenario_id;
    opt.textContent = `${sc.scenario_id}: ${sc.scenario_name}`;
    sel.appendChild(opt);
  }
  updateScenarioDesc();
}

function updateScenarioDesc() {
  const sc = state.scenarios.find((s) => s.scenario_id === el("scenarioSelect").value);
  if (sc) {
    el("scenarioDesc").textContent = `${sc.retailer_statement_or_setup} → Pass: ${sc.pass_criteria}`;
  }
}

async function startCall() {
  if (!state.selectedRetailerId || state.inFlight || state.isStarting) return;
  state.isStarting = true;
  const startLabel = el("startCallBtn").innerHTML;
  el("startCallBtn").textContent = "Connecting…";
  syncStartCallButton();
  if (state.sessionId) await endActiveCall();
  const retailerId = state.selectedRetailerId;
  stopPlayback();
  const allowOverride = el("dncOverrideChk").checked;
  try {
    const res = await api("/api/call/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        retailer_id: retailerId,
        allow_window_override: el("windowOverrideChk").checked,
        allow_dnc_override: allowOverride,
        scenario_id: el("scenarioSelect").value,
        include_audio: false,
        stream_audio: true,
        simulated_hour: Number(el("simHourSelect").value),
      }),
    });
    if (state.selectedRetailerId !== retailerId) return;
    state.sessionId = res.session_id;
    localStorage.setItem("marico.active_call", res.session_id);
    state.activeSessionRetailerId = state.selectedRetailerId;
    state.activeLanguage = res.active_language;
    if (res.tts_voice) el("ttsBadge").textContent = `Voice: ${voiceDisplayLabel(res.tts_voice)}`;
    const providerNotice = el("providerWarningBanner");
    if (res.provider_used === "deterministic-fallback") {
      providerNotice.textContent = "Scripted conversation is active. Add a Groq key in AI settings for more natural replies.";
      providerNotice.classList.remove("hidden");
    } else {
      providerNotice.classList.add("hidden");
    }
    setCallControlsActive(true);
    renderSession(res.session);
    el("callBrief").open = false;
    if (["CALLBACK_SCHEDULED", "CLOSED_NO_ORDER", "ORDER_CONFIRMED"].includes(res.session?.state)) {
      loadRetailers().catch(() => {});
    }
    playAgentAudio(res.audio_base64, res.assistant_text, res.active_language, res.audio_mime, res.is_full_readback === true, res.audio_stream_url || null);
  } catch (err) {
    alert(err.message);
  } finally {
    state.isStarting = false;
    el("startCallBtn").innerHTML = startLabel;
    syncStartCallButton();
  }
}

function syncStartCallButton() {
  el("startCallBtn").disabled = !state.selectedRetailerId || state.isStarting || state.inFlight || Boolean(state.sessionId && !state.callFinished);
}

function setCallControlsActive(active) {
  syncStartCallButton();
  el("endCallBtn").disabled = !active;
  if (el("dropCallBtn")) el("dropCallBtn").disabled = !active;
  if (el("resumeCallBtn") && active) el("resumeCallBtn").classList.add("hidden");
  el("micBtn").disabled = !active;
  el("textInput").disabled = !active;
  el("sendTextBtn").disabled = !active;
  el("unclearBtn").disabled = !active;
  el("sendScenarioBtn").disabled = !active;
  el("callLanguageSelect").disabled = !active;
}

async function dropActiveCall() {
  const sessionId = state.sessionId;
  if (!sessionId || state.inFlight) return;
  stopPlayback();
  state.inFlight = false;
  state.isTranscribing = false;
  state.pendingTurn = null;
  localStorage.removeItem("marico.active_call");
  localStorage.removeItem("marico.pending_turn");
  el("retryTurnBtn").classList.add("hidden");
  syncTurnActionBar();
  if (state.recognition) state.recognition.abort();
  if (state.mediaRecorder?.state === "recording") state.mediaRecorder.stop();
  try {
    const res = await api("/api/call/drop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, reason: "simulated_network_drop" }),
    });
    if (res.session) renderSession(res.session);
  } catch (err) {
    el("voiceStateLabel").textContent = err.message;
  }
  state.sessionId = null;
  if (document.body) document.body.dataset.callActive = "false";
  state.callFinished = true;
  setCallControlsActive(false);
  el("voiceStateLabel").textContent = "Call disconnected — draft preserved for 30 min. Click Resume Call to reconnect.";
  await loadRetailers().catch(() => {});
  if (state.selectedRetailerId) await selectRetailer(state.selectedRetailerId).catch(() => {});
}

async function resumeDroppedCall() {
  const resumable = state.resumableSession;
  if (!resumable || !resumable.session_id || state.inFlight) return;
  if (state.sessionId) await endActiveCall();
  stopPlayback();
  const retailerId = state.selectedRetailerId;
  try {
    const res = await api("/api/call/resume", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: resumable.session_id,
        allow_window_override: el("windowOverrideChk").checked,
        allow_dnc_override: el("dncOverrideChk").checked,
        include_audio: false,
        stream_audio: true,
        simulated_hour: Number(el("simHourSelect").value),
      }),
    });
    if (state.selectedRetailerId !== retailerId) return;
    state.sessionId = res.session_id;
    state.resumableSession = null;
    localStorage.setItem("marico.active_call", res.session_id);
    state.activeSessionRetailerId = retailerId;
    state.activeLanguage = res.active_language;
    if (res.tts_voice) el("ttsBadge").textContent = `Voice: ${voiceDisplayLabel(res.tts_voice)}`;
    setCallControlsActive(true);
    renderSession(res.session);
    el("callBrief").open = false;
    loadRetailers().catch(() => {});
    playAgentAudio(res.audio_base64, res.assistant_text, res.active_language, res.audio_mime, false, res.audio_stream_url || null);
  } catch (err) {
    alert(err.message);
  }
}

async function sendTurn(text, sttConfidence = 1.0, sttLanguage = null, sttLanguageConfidence = 0, requestId = null) {
  if (!state.sessionId || !text.trim() || state.inFlight || state.isTranscribing || state.callFinished) return;
  if (state.pendingTurn && !requestId) {
    el("voiceStateLabel").textContent = "Retry the pending turn before sending another response.";
    return;
  }
  const sessionId = state.sessionId;
  const id = requestId || crypto.randomUUID();
  state.pendingTurn = { text, sttConfidence, sttLanguage, sttLanguageConfidence, requestId: id };
  localStorage.setItem("marico.pending_turn", JSON.stringify({ ...state.pendingTurn, sessionId }));
  state.inFlight = true;
  setCallControlsActive(false);
  el("endCallBtn").disabled = false;
  stopPlayback();
  el("voiceStateLabel").textContent = "Thinking & verifying tools...";
  try {
    const ack = state.readbackAck;
    if (ack?.sessionId === sessionId && ack?.readbackId === state.readbackId) {
      try { await ack.promise; } catch (_) { /* The server will explain the still-pending delivery. */ }
    }
    if (state.sessionId !== sessionId) return;
    const res = await api("/api/call/turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: sessionId,
        request_id: id,
        text: text.trim(),
        stt_confidence: sttConfidence,
        stt_language: sttLanguage,
        stt_language_confidence: sttLanguageConfidence,
        include_audio: false,
        stream_audio: true,
      }),
    });
    if (state.sessionId !== sessionId) return;
    state.pendingTurn = null;
    localStorage.removeItem("marico.pending_turn");
    el("retryTurnBtn").classList.add("hidden");
    syncTurnActionBar();
    state.activeLanguage = res.active_language;
    if (res.tts_voice) el("ttsBadge").textContent = `Voice: ${voiceDisplayLabel(res.tts_voice)}`;
    if (res.provider_used) {
      const parts = [];
      if (state.lastSttMs) parts.push(`STT ${(state.lastSttMs / 1000).toFixed(1)}s`);
      if (res.brain_ms != null) parts.push(`brain ${(res.brain_ms / 1000).toFixed(1)}s`);
      if (res.tts_ms != null) parts.push(`voice ${(res.tts_ms / 1000).toFixed(1)}s`);
      el("providerBadge").textContent = `Brain: ${(res.llm_providers_used || [res.provider_used]).join(" + ")}${parts.length ? " · " + parts.join(" · ") : ""}`;
      el("providerBadge").title = "Per-turn latency measured on the server";
      state.lastSttMs = null;
    }
    const warnEl = el("providerWarningBanner");
    if (res.provider_warning) {
      warnEl.textContent = `⚠ ${res.provider_warning}`;
      warnEl.classList.remove("hidden");
    } else if (res.provider_used === "deterministic-fallback") {
      warnEl.textContent = "Scripted conversation is active. Add a Groq key in AI settings for more natural replies.";
      warnEl.classList.remove("hidden");
    } else {
      warnEl.classList.add("hidden");
    }
    renderSession(res.session);
    if (["CALLBACK_SCHEDULED", "CLOSED_NO_ORDER", "ORDER_CONFIRMED"].includes(res.session?.state)) {
      loadRetailers().catch(() => {});
    }
    playAgentAudio(res.audio_base64, res.assistant_text, res.active_language, res.audio_mime, res.is_full_readback === true, res.audio_stream_url || null);
  } catch (err) {
    if (state.sessionId !== sessionId) return;
    el("voiceStateLabel").textContent = `${err.message} Retry this turn to check its saved result.`;
    el("retryTurnBtn").classList.remove("hidden");
    syncTurnActionBar();
  } finally {
    if (state.sessionId === sessionId) {
      state.inFlight = false;
      syncStartCallButton();
      if (!state.callFinished && !state.pendingTurn) setCallControlsActive(true);
    }
  }
}

function renderSession(sess) {
  if (!sess || sess.session_id !== state.sessionId) return;
  const terminalStates = new Set(["ORDER_CONFIRMED", "CLOSED_NO_ORDER", "CALLBACK_SCHEDULED", "ESCALATED"]);
  const curTranscriptLen = Number(state.lastRenderedTranscriptLen || 0);
  const nextTranscriptLen = Array.isArray(sess.transcript) ? sess.transcript.length : 0;
  // Never let a stale replayed snapshot regress a confirmed/closed call or rewind the transcript.
  if (state.lastRenderedSessionId === sess.session_id) {
    if (terminalStates.has(state.callState) && !terminalStates.has(sess.state)) return;
    if (nextTranscriptLen < curTranscriptLen) return;
  }
  state.lastRenderedSessionId = sess.session_id;
  state.lastRenderedTranscriptLen = nextTranscriptLen;
  state.callState = sess.state;
  state.waitingForRetailer = sess.waiting_for_retailer === true;
  state.readbackId = sess.readback_id;
  state.readbackDelivered = sess.readback_delivered;
  syncTurnActionBar();
  const callState = el("callStateBadge");
  callState.textContent = ({ORDER_BUILDING: "Building draft", READBACK_PENDING: "Awaiting approval", ORDER_CONFIRMED: "Confirmed", CALL_DROPPED: "Interrupted", CALLBACK_SCHEDULED: "Callback booked", CLOSED_NO_ORDER: "Call closed", ESCALATED: "Escalated"})[sess.state] || sess.state.replaceAll("_", " ").toLowerCase();
  if (state.waitingForRetailer && !terminalStates.has(sess.state)) callState.textContent = "Checking stock";
  callState.className = `state-pill ${sess.state === "ORDER_CONFIRMED" ? "confirmed" : ["READBACK_PENDING", "CALLBACK_SCHEDULED", "CALL_DROPPED", "ESCALATED"].includes(sess.state) ? "awaiting" : ""}`;
  el("callLanguageSelect").value = sess.active_language;

  // Transcript
  const box = el("transcriptBox");
  box.innerHTML = "";
  for (const t of sess.transcript) {
    const div = document.createElement("div");
    div.className = `bubble ${t.role}`;
    div.lang = state.languageLocales?.[t.language] || "en";
    div.innerHTML = `
      <div class="bubble-meta">
        <span>${t.role === "assistant" ? "Aarav · Marico AI" : escapeHtml(sess.retailer_name)}</span>
        <span class="bubble-lang-chip">${escapeHtml(t.language)}</span>
      </div>
      <div>${escapeHtml(t.text)}</div>
    `;
    box.appendChild(div);
  }
  box.scrollTop = box.scrollHeight;

  // Cart
  const cart = sess.cart;
  const rbBadge = el("readbackBadge");
  if (cart.readback_verified && (!sess.audio_delivery_required || sess.readback_delivered)) {
    rbBadge.textContent = sess.state === "ORDER_CONFIRMED" ? "Retailer confirmed" : "Readback sent";
    rbBadge.className = "verify-badge verified";
  } else {
    rbBadge.textContent = cart.items.length ? (sess.audio_delivery_required && sess.state === "READBACK_PENDING" ? "Finish full readback first" : "Readback needed") : "No items";
    rbBadge.className = "verify-badge pending";
  }

  const orderStatus = el("orderStatusText");
  if (sess.state === "ORDER_CONFIRMED") {
    orderStatus.textContent = "Order placed. The structured record is ready below.";
  } else if (state.waitingForRetailer) {
    orderStatus.textContent = "The retailer is checking stock. The draft and current question are saved; continue when they are ready.";
  } else if (sess.state === "READBACK_PENDING") {
    orderStatus.textContent = "Waiting for the retailer to approve the full readback. Any change requires a new readback.";
  } else if (cart.items.length) {
    orderStatus.textContent = "Review every item and the total with the retailer before placing the order.";
  } else {
    orderStatus.textContent = "Ask what the retailer needs, then add items to the order.";
  }
  const finished = ["ORDER_CONFIRMED", "CALLBACK_SCHEDULED", "ESCALATED", "CLOSED_NO_ORDER", "CALL_DROPPED"].includes(sess.state);
  state.callFinished = finished;
  if (document.body) document.body.dataset.callActive = String(!finished && Boolean(state.sessionId));
  syncStartCallButton();
  if (el("dropCallBtn")) el("dropCallBtn").disabled = finished || state.inFlight;
  for (const id of ["micBtn", "textInput", "sendTextBtn", "unclearBtn", "sendScenarioBtn", "callLanguageSelect"]) {
    el(id).disabled = finished || state.inFlight;
  }

  const cartWrap = el("cartTableWrap");
  if (!cart.items.length) {
    cartWrap.innerHTML = emptyCartMarkup();
  } else {
    const rows = cart.items.map((item, index) => `
      <div class="cart-line">
        <div class="product-mark" aria-hidden="true">${String(index + 1).padStart(2, "0")}</div>
        <div class="cart-product">${escapeHtml(item.product_name)}<small>${escapeHtml(item.pack_size)} · ${fmtInr(item.unit_billing_price_inr)} each</small></div>
        <div class="cart-line-price">${fmtInr(item.line_value_inr)}<small>Qty ${item.quantity_units}</small></div>
      </div>`).join("");
    cartWrap.innerHTML = `<div class="cart-items" aria-label="Draft order items">${rows}</div>
      <div class="cart-total-bar"><div class="cart-total-label">Order total<small>${cart.total_units} units · ${cart.items.length} ${cart.items.length === 1 ? "product" : "products"}</small></div><strong class="cart-total-value">${fmtInr(cart.total_order_value_inr)}</strong></div>
      <div class="cart-margin"><span>Estimated retailer margin</span><span>${fmtInr(cart.estimated_retailer_margin_inr)}</span></div>`;
  }

  // Tool events
  el("toolCountBadge").textContent = String(sess.tool_events.length);
  const feed = el("toolEventsFeed");
  if (!sess.tool_events.length) {
    feed.innerHTML = '<p class="muted-text">Stock checks and draft updates will appear here.</p>';
  } else {
    feed.innerHTML = sess.tool_events
      .slice()
      .reverse()
      .map((ev) => {
        const isOk = ev.result && ev.result.ok !== false;
        const detail = ev.result?.error_code || (ev.result?.oms_order ? ev.result.oms_order.order_id : "OK");
        return `
          <div class="tool-item ${isOk ? "ok" : "err"}">
            <div class="tool-item-head">
              <strong>${escapeHtml(ev.tool)}</strong>
              <span class="tag ${isOk ? "tag-window" : "tag-dnc"}">${escapeHtml(detail)}</span>
            </div>
            <div class="tool-item-args">${escapeHtml(JSON.stringify(ev.args))}</div>
          </div>
        `;
      })
      .join("");
  }

  // OMS Records
  state.records = sess.generated_records || [];
  if (el("omsCountBadge")) el("omsCountBadge").textContent = String(state.records.length);
  el("omsJsonViewer").textContent = JSON.stringify(state.records, null, 2);

  // Live Call Cost Telemetry
  renderCostPanel(sess.cost_summary || null);
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

// Voice Input (AI Mic via Gemini 3.5 Audio / Local Whisper, with Browser WebSpeech fallback)
function startListening() {
  if (state.isListening && state.bargeMonitor?.finish) { state.bargeMonitor.finish(); return; }
  if (!state.sessionId || state.inFlight || state.isTranscribing || state.pendingTurn || state.callFinished) return;
  const sessionId = state.sessionId;
  if (state.isListening && state.mediaRecorder && state.mediaRecorder.state === "recording") {
    state.mediaRecorder.stop();
    return;
  }
  stopPlayback(); // Barge-in!
  const mode = activeSttEngine();
  if (mode === "sarvam" && !state.hasSarvamKey) {
    el("voiceStateLabel").textContent = "Add a Sarvam API key in AI settings to use Sarvam STT.";
    openSettingsModal("keys");
    return;
  }
  if (mode === "browser") {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      setActiveSttEngine("whisper");
      startServerAudioRecording("whisper");
      return;
    }
    const rec = new SR();
    const localeMap = {
      Hindi: "hi-IN",
      English: "en-IN",
      Tamil: "ta-IN",
      Gujarati: "gu-IN",
      Marathi: "mr-IN",
      Telugu: "te-IN",
      Kannada: "kn-IN",
      Malayalam: "ml-IN",
      Bengali: "bn-IN",
      Odia: "or-IN",
      Assamese: "as-IN",
      Punjabi: "pa-IN",
    };
    rec.lang = state.languageLocales?.[state.activeLanguage] || localeMap[state.activeLanguage] || "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    state.isListening = true;
    state.recognition = rec;
    el("micBtn").classList.add("listening");
    el("micBtn").innerHTML = micMarkup(true, "Listening…");
    el("micBtn").setAttribute?.("aria-label", "Stop listening");
    el("voiceWave").classList.add("listening");
    el("voiceStateLabel").textContent = `Listening (${rec.lang})...`;

    let handled = false;
    rec.onresult = (evt) => {
      if (state.sessionId !== sessionId || state.recognition !== rec) return;
      handled = true;
      const res = evt.results[0][0];
      stopListeningUI();
      if (el("reviewSpeechChk").checked) {
        el("textInput").value = res.transcript;
        el("voiceStateLabel").textContent = "Check what was heard, edit any names or quantities, then Send.";
      } else {
        sendTurn(res.transcript, res.confidence > 0 ? res.confidence : null);
      }
    };
    rec.onerror = (evt) => {
      if (state.sessionId !== sessionId || state.recognition !== rec) return;
      stopListeningUI();
      state.recognition = null;
      if (!handled && ["network", "service-not-allowed", "language-not-supported", "not-allowed"].includes(evt.error)) {
        setActiveSttEngine("whisper");
        el("voiceStateLabel").textContent = "Browser STT unavailable — switching to local Whisper...";
        startServerAudioRecording("whisper");
      }
    };
    rec.onend = () => {
      if (state.sessionId !== sessionId || state.recognition !== rec) return;
      state.recognition = null;
      stopListeningUI();
    };
    rec.start();
  } else {
    startServerAudioRecording(mode);
  }
}

async function startServerAudioRecording(engineMode = "auto") {
  const sessionId = state.sessionId;
  if (!sessionId || state.inFlight || state.isTranscribing || state.callFinished) return;
  if (state.isListening && state.mediaRecorder && state.mediaRecorder.state === "recording") {
    state.mediaRecorder.stop();
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });

    if (state.sessionId !== sessionId) { stream.getTracks().forEach(t => t.stop()); return; }
    const preferredMimes = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/mp4",
    ];
    const mimeType = preferredMimes.find((m) => MediaRecorder.isTypeSupported(m)) || "";
    const ext = mimeType.includes("ogg") ? "ogg" : mimeType.includes("mp4") ? "mp4" : "webm";

    const mr = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    const chunks = [];
    const recordingLanguage = state.activeLanguage;
    state.mediaRecorder = mr;
    state.isListening = true;
    el("micBtn").classList.add("listening");
    el("micBtn").innerHTML = micMarkup(true, "Done speaking");
    el("micBtn").setAttribute?.("aria-label", "Finish recording");
    el("voiceWave").classList.add("listening");
    const engineName = { whisper: "Local Whisper", regional: "Google STT", sarvam: "Sarvam Saaras" }[engineMode] || "Cloud STT";
    el("voiceStateLabel").textContent = el("autoListenChk").checked
      ? `Listening (${state.activeLanguage} · ${engineName}) — sends after a 2 s pause`
      : `Recording (${state.activeLanguage} · ${engineName}) — click Done Speaking when finished`;

    // Push-to-talk (default): recording runs until "Done Speaking" is clicked; silence never stops it.
    // Hands-Free Loop: the turn ends after 2 s of silence, judged against this microphone's own
    // background level (measured in the first 400 ms), not a fixed threshold that cuts quiet voices.
    // Either way a clip stops at 29 s, because Sarvam's REST STT accepts at most 30 s per request.
    const handsFree = el("autoListenChk").checked;
    const MAX_MS = 29000;
    const startedAt = Date.now();
    let vadTimer = null;
    let audioCtx = null;
    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const src = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      const floor = [];
      let threshold = 0.012;
      let speechMs = 0;
      let silenceMs = 0;
      vadTimer = setInterval(() => {
        if (mr.state !== "recording") return;
        const elapsed = Date.now() - startedAt;
        if (elapsed >= MAX_MS) {
          el("voiceStateLabel").textContent = "30 s limit reached — sending what you said.";
          mr.stop();
          return;
        }
        if (elapsed >= MAX_MS - 5000) {
          el("voiceStateLabel").textContent = `Recording… sends in ${Math.ceil((MAX_MS - elapsed) / 1000)} s (30 s limit per turn)`;
        }
        if (!handsFree) return;
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const rms = Math.sqrt(sum / buf.length);
        if (floor.length < 4) {
          floor.push(rms);
          if (floor.length === 4) threshold = Math.min(0.03, Math.max(0.006, Math.min(...floor) * 3));
          return;
        }
        if (rms > threshold) {
          speechMs += 100;
          silenceMs = 0;
        } else if (speechMs >= 400) {
          silenceMs += 100;
          if (silenceMs >= 2000) mr.stop();
        } else if (elapsed > 10000) {
          mr.stop(); // hands-free and nobody spoke for 10 s
        }
      }, 100);
    } catch (_) {
      // Manual stop via the button still works
    }

    mr.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) chunks.push(e.data);
    };
    mr.onstop = async () => {
      if (vadTimer) clearInterval(vadTimer);
      if (audioCtx) audioCtx.close().catch(() => {});
      stream.getTracks().forEach((t) => t.stop());
      if (state.sessionId !== sessionId || state.mediaRecorder !== mr) return;
      stopListeningUI();
      const blob = new Blob(chunks, { type: mimeType || "audio/webm" });
      if (blob.size < 400) {
        el("voiceStateLabel").textContent = "Recording too short — hold/speak clearly and try again.";
        return;
      }

      await submitSpeechBlob(blob, ext, recordingLanguage, engineMode, sessionId);
    };
    mr.start(250);
  } catch (err) {
    stopListeningUI();
    alert("Microphone access denied or unavailable: " + err.message);
  }
}

async function submitSpeechBlob(blob, ext, recordingLanguage, engineMode, sessionId) {
      const recordingEpoch = state.playbackEpoch;
      let resumeAfterSilence = false;
      const fd = new FormData();
      fd.append("audio", blob, `speech.${ext}`);
      fd.append("language_hint", recordingLanguage);
      fd.append("stt_engine", engineMode);
      fd.append("session_id", sessionId);
      el("voiceStateLabel").textContent = "Transcribing speech...";
      state.isTranscribing = true;
      setCallControlsActive(false);
      el("endCallBtn").disabled = false;
      try {
        const stt = await api("/api/stt", { method: "POST", body: fd });
        if (state.sessionId !== sessionId) return;
        if (stt.silence) {
          resumeAfterSilence = el("autoListenChk").checked;
          el("voiceStateLabel").textContent = state.waitingForRetailer ? "Waiting while you check stock. Your draft is saved." : "No voice detected — check microphone input or speak closer.";
          return;
        }
        if (stt.error) {
          el("voiceStateLabel").textContent = stt.error;
          return;
        }
        state.isTranscribing = false;
        state.lastSttMs = stt.stt_ms || null;
        if (stt.cost_summary) renderCostPanel(stt.cost_summary);
        if (stt.text && !stt.unclear) {
          if (el("reviewSpeechChk").checked || stt.needs_review) {
            el("textInput").value = stt.text;
            el("voiceStateLabel").textContent = stt.needs_review ? "A product name was heard where a short reply was expected. Check the text, then Send." : "Check what was heard, edit any names or quantities, then Send.";
            return;
          }
          el("voiceStateLabel").textContent = `Heard (${stt.device || "STT"}): "${stt.text.slice(0, 42)}"`;
          sendTurn(stt.text, stt.confidence ?? null, stt.language, stt.language_confidence || 0);
        } else {
          sendTurn("[unclear audio]", 0.2);
        }
      } catch (err) {
        if (state.sessionId === sessionId) el("voiceStateLabel").textContent = `STT error: ${err.message}`;
      } finally {
        if (state.sessionId === sessionId) {
          state.isTranscribing = false;
          if (!state.inFlight && !state.callFinished && !state.pendingTurn) setCallControlsActive(true);
          if (resumeAfterSilence && state.playbackEpoch === recordingEpoch) maybeAutoListen();
        }
      }
}

function stopListeningUI() {
  state.isListening = false;
  el("micBtn").classList.remove("listening");
  el("micBtn").innerHTML = micMarkup(false, "Speak");
  el("micBtn").setAttribute?.("aria-label", "Speak retailer response");
  el("voiceWave").classList.remove("listening");
}

el("autoListenChk").addEventListener("change", () => {
  if (!el("autoListenChk").checked) {
    stopBargeInMonitor();
    if (!state.mediaRecorder || state.mediaRecorder.state !== "recording") stopListeningUI();
  } else if (state.currentAudio && !state.currentAudio.paused) {
    startBargeInMonitor(state.playbackEpoch, state.sessionId);
  } else { maybeAutoListen(); }
});

// Event bindings
el("searchInput").addEventListener("input", renderRetailerList);
el("langFilter").addEventListener("change", renderRetailerList);
el("simHourSelect").addEventListener("change", async () => {
  await api("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ simulated_hour: Number(el("simHourSelect").value) }),
  });
  await loadRetailers();
});

async function changeCallLanguage() {
  if (!state.sessionId || state.inFlight || state.isTranscribing || state.pendingTurn) {
    el("callLanguageSelect").value = state.activeLanguage;
    return;
  }
  const sessionId = state.sessionId;
  const language = el("callLanguageSelect").value;
  state.inFlight = true;
  stopPlayback();
  const recognition = state.recognition;
  state.recognition = null;
  try { recognition?.abort(); } catch (_) {}
  const recorder = state.mediaRecorder;
  state.mediaRecorder = null;
  try { if (recorder?.state === "recording") recorder.stop(); } catch (_) {}
  stopListeningUI();
  setCallControlsActive(false);
  el("endCallBtn").disabled = false;
  el("voiceStateLabel").textContent = `Switching to ${language}…`;
  try {
    const result = await api("/api/call/language", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, language }),
    });
    if (state.sessionId !== sessionId) return;
    if (!result.ok) throw new Error("Unsupported call language");
    state.activeLanguage = result.active_language;
    if (result.tts_voice) el("ttsBadge").textContent = `Voice: ${voiceDisplayLabel(result.tts_voice)}`;
    renderSession(result.session);
    el("voiceStateLabel").textContent = `Ready to listen (${result.active_language})`;
  } catch (err) {
    if (state.sessionId !== sessionId) return;
    el("callLanguageSelect").value = state.activeLanguage;
    el("voiceStateLabel").textContent = err.message;
  } finally {
    if (state.sessionId === sessionId) {
      state.inFlight = false;
      syncStartCallButton();
      if (!state.callFinished) setCallControlsActive(true);
    }
  }
}
el("callLanguageSelect").addEventListener("change", changeCallLanguage);

el("scenarioSelect").addEventListener("change", updateScenarioDesc);
el("sendScenarioBtn").addEventListener("click", async () => {
  if (!state.sessionId) return;
  const sc = state.scenarios.find((s) => s.scenario_id === el("scenarioSelect").value);
  if (!sc) return;
  if (sc.scenario_id === "CS18") {
    sendTurn("[unclear audio]", 0.3);
    return;
  }
  try {
    el("voiceStateLabel").textContent = `Preparing ${state.activeLanguage} scenario...`;
    const generated = await api("/api/scenarios/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: state.sessionId, scenario_id: sc.scenario_id }),
    });
    if (!generated.ok) {
      el("voiceStateLabel").textContent = generated.message || "Speak or type this scenario in the call language.";
      el("textInput").focus();
      return;
    }
    sendTurn(generated.utterance);
  } catch (err) {
    el("voiceStateLabel").textContent = err.message;
  }
});

el("applyStockBtn").addEventListener("click", async () => {
  if (!state.activeDossier) return;
  const did = state.activeDossier.retailer.distributor_id;
  const sid = el("mutatorSkuSelect").value;
  const qty = Number(el("mutatorQtyInput").value);
  await api("/api/overrides/stock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ distributor_id: did, sku_id: sid, available_stock_units: qty }),
  });
  await selectRetailer(state.selectedRetailerId);
});

el("resetDemoBtn")?.addEventListener("click", async () => {
  if (state.inFlight || state.isTranscribing || state.isStarting) {
    el("voiceStateLabel").textContent = "Wait for the current response before resetting demo data.";
    return;
  }
  if (!window.confirm("Start fresh? This clears generated calls, drafts, orders, callbacks and test stock/DNC changes for this dataset. Workbook purchase history, API settings and models stay. A backup is saved first.")) return;
  const button = el("resetDemoBtn");
  button.disabled = true;
  try {
    await api("/api/testing/reset", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({confirmation:"reset_demo_state"})});
    stopPlayback();
    state.sessionId = null;
    state.activeSessionRetailerId = null;
    state.callState = "READY";
    state.callFinished = false;
    state.pendingTurn = null;
    state.waitingForRetailer = false;
    state.lastRenderedSessionId = null;
    state.lastRenderedTranscriptLen = 0;
    if (state.recognition) state.recognition.abort();
    if (state.mediaRecorder?.state === "recording") state.mediaRecorder.stop();
    localStorage.removeItem("marico.active_call");
    localStorage.removeItem("marico.pending_turn");
    el("retryTurnBtn").classList.add("hidden");
    syncTurnActionBar();
    setCallControlsActive(false);
    await loadRetailers();
    if (state.selectedRetailerId) await selectRetailer(state.selectedRetailerId);
    el("voiceStateLabel").textContent = "Fresh demo ready. Previous test data was backed up.";
  } catch (err) {
    el("voiceStateLabel").textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

el("resetOverridesBtn").addEventListener("click", async () => {
  await api("/api/overrides/reset", { method: "POST" });
  await loadRetailers();
  if (state.selectedRetailerId) await selectRetailer(state.selectedRetailerId);
});

el("startCallBtn").addEventListener("click", startCall);
el("dropCallBtn")?.addEventListener("click", dropActiveCall);
el("resumeCallBtn")?.addEventListener("click", resumeDroppedCall);
async function endActiveCall() {
  const sessionId = state.sessionId;
  stopPlayback();
  state.sessionId = null;
  if (document.body) document.body.dataset.callActive = "false";
  state.callFinished = true;
  state.inFlight = false;
  state.isTranscribing = false;
  state.pendingTurn = null;
  localStorage.removeItem("marico.active_call");
  localStorage.removeItem("marico.pending_turn");
  el("retryTurnBtn").classList.add("hidden");
  syncTurnActionBar();
  if (state.recognition) state.recognition.abort();
  if (state.mediaRecorder?.state === "recording") state.mediaRecorder.stop();
  setCallControlsActive(false);
  if (sessionId) {
    try { await api("/api/call/end", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: sessionId }) }); }
    catch (err) { el("voiceStateLabel").textContent = err.message; }
  }
  el("voiceStateLabel").textContent = "Call ended";
  if (!["ORDER_CONFIRMED", "CALLBACK_SCHEDULED", "ESCALATED", "CLOSED_NO_ORDER"].includes(state.callState)) {
    el("callStateBadge").textContent = "Call ended";
    el("callStateBadge").className = "state-pill";
    el("orderStatusText").textContent = "This call has ended. Any unconfirmed draft has not been placed.";
  }
}
el("endCallBtn").addEventListener("click", endActiveCall);
el("retryTurnBtn").addEventListener("click", () => {
  const p = state.pendingTurn;
  if (p) sendTurn(p.text, p.sttConfidence, p.sttLanguage, p.sttLanguageConfidence, p.requestId);
});
el("stopAudioBtn").addEventListener("click", stopPlayback);
el("micBtn").addEventListener("click", () => {
  if (state.isListening && state.recognition) {
    state.recognition.stop();
  } else {
    startListening();
  }
});

el("sendTextBtn").addEventListener("click", () => {
  const txt = el("textInput").value;
  el("textInput").value = "";
  sendTurn(txt, 1.0);
});
el("textInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault?.();
    const txt = el("textInput").value;
    el("textInput").value = "";
    sendTurn(txt, 1.0);
  }
});
el("unclearBtn").addEventListener("click", () => sendTurn("[unclear audio]", 0.3));

el("copyJsonBtn").addEventListener("click", () => {
  navigator.clipboard?.writeText(JSON.stringify(state.records, null, 2));
  const btn = el("copyJsonBtn");
  const prev = btn.textContent;
  btn.textContent = "Copied ✓";
  setTimeout(() => { btn.textContent = prev; }, 1400);
});
el("downloadJsonBtn").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(state.records, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "marico_oms_records.json";
  a.click();
});

// Dataset upload
el("uploadDatasetBtn").addEventListener("click", () => el("datasetFileInput").click());
el("datasetFileInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  try {
    await api("/api/dataset/upload", { method: "POST", body: fd });
    state.selectedRetailerId = null;
    state.sessionId = null;
    setCallControlsActive(false);
    await loadScenarios();
    await loadRetailers();
    el("transcriptBox").innerHTML = '<div class="empty-state">New dataset loaded! Select an outlet and initiate outbound call.</div>';
  } catch (err) {
    alert("Dataset upload failed: " + err.message);
  } finally {
    e.target.value = "";
  }
});

el("reviewSpeechChk").checked = localStorage.getItem("marico.review_speech") === "true";
el("reviewSpeechChk").addEventListener("change", () => {
  localStorage.setItem("marico.review_speech", String(el("reviewSpeechChk").checked));
});

// Telemetry Tabs (Right Pane)
el("tabToolsBtn")?.addEventListener("click", () => setTelemetryTab("tools"));
el("tabOmsBtn")?.addEventListener("click", () => setTelemetryTab("oms"));
el("tabCostBtn")?.addEventListener("click", () => setTelemetryTab("cost"));

// Settings Modal & Tabs
el("cfgSpeakingSpeed").addEventListener("input", () => {
  el("cfgSpeakingSpeedValue").textContent = `${Number(el("cfgSpeakingSpeed").value).toFixed(2)}×`;
  syncSpeedPresets();
});
for (const [btnId, speedVal] of [["speedPreset095", "0.95"], ["speedPreset115", "1.15"], ["speedPreset130", "1.30"]]) {
  el(btnId)?.addEventListener("click", () => {
    el("cfgSpeakingSpeed").value = speedVal;
    el("cfgSpeakingSpeedValue").textContent = `${Number(speedVal).toFixed(2)}×`;
    syncSpeedPresets();
  });
}
el("cfgProvider").addEventListener("change", () => updateSettingsHints());
el("cfgCheckF5Btn")?.addEventListener("click", async () => {
  try {
    const cfg = await api("/api/config");
    state.lastConfig = { ...state.lastConfig, indicf5: cfg.indicf5 };
    updateSettingsHints();
  } catch (err) { el("cfgF5Status").textContent = err.message; }
});
el("cfgVoiceLanguage")?.addEventListener("change", () => {
  el("cfgReferenceAudio").value = "";
  el("cfgReferenceText").value = "";
  el("cfgReferenceFeedback").textContent = "";
  renderVoiceControls();
});
el("cfgVoiceSpeaker")?.addEventListener("change", () => {
  const language = el("cfgVoiceLanguage").value;
  const provider = language === "English" ? "edge-male" : "indicf5";
  if (!el("cfgVoiceSpeaker").value) return;
  state.pendingVoiceSelections[provider] ||= {};
  state.pendingVoiceSelections[provider][language] = el("cfgVoiceSpeaker").value;
});
el("cfgUploadReferenceBtn")?.addEventListener("click", uploadReferenceVoice);

el("settingsTabBrain")?.addEventListener("click", () => setSettingsTab("brain"));
el("settingsTabVoice")?.addEventListener("click", () => setSettingsTab("voice"));
el("settingsTabKeys")?.addEventListener("click", () => setSettingsTab("keys"));

for (const [toggleId, inputId] of [
  ["toggleSarvamKey", "cfgSarvamKey"],
  ["toggleGeminiKey", "cfgGeminiKey"],
  ["toggleGroqKey", "cfgGroqKey"],
  ["toggleOpenRouterKey", "cfgOpenRouterKey"],
  ["toggleHfToken", "cfgHfToken"],
]) {
  el(toggleId)?.addEventListener("click", () => {
    const inp = el(inputId);
    if (!inp) return;
    inp.type = inp.type === "password" ? "text" : "password";
    el(toggleId).setAttribute("aria-pressed", String(inp.type === "text"));
    el(toggleId).setAttribute("aria-label", `${inp.type === "text" ? "Hide" : "Show"} ${inp.getAttribute("aria-label") || "credential"}`);
  });
}

el("providerBadge")?.addEventListener("click", () => openSettingsModal("brain"));
el("ttsBadge")?.addEventListener("click", () => openSettingsModal("voice"));
el("openConfigBtn").addEventListener("click", () => openSettingsModal("brain"));
el("closeConfigBtn").addEventListener("click", closeSettingsModal);
el("cancelConfigBtn")?.addEventListener("click", closeSettingsModal);
el("configModal")?.addEventListener("click", (e) => {
  if (e.target === el("configModal")) closeSettingsModal();
});
window.addEventListener?.("keydown", (e) => {
  if (el("configModal").classList.contains("hidden")) {
    if (e.key === "Escape" && el("callOptions").open) {
      el("callOptions").open = false;
      el("callOptionsToggle")?.focus?.();
    }
    return;
  }
  if (e.key === "Escape") closeSettingsModal();
  if (e.key === "Tab") {
    const nodes = [...el("configModal").querySelectorAll("button, input, select, [tabindex='0']")].filter(n => !n.disabled && n.getClientRects().length);
    const first = nodes[0], last = nodes[nodes.length - 1];
    if (!nodes.includes(document.activeElement)) { e.preventDefault(); (e.shiftKey ? last : first)?.focus(); }
    else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
  }
});

el("saveConfigBtn").addEventListener("click", async () => {
  const payload = {
    llm_provider: el("cfgProvider").value,
    gemini_model: el("cfgGeminiModel").value.trim(),
    openrouter_model: el("cfgOpenRouterModel").value,
    ollama_base_url: el("cfgOllamaUrl").value,
    tts_provider: "hybrid",
    tts_voices: state.pendingVoiceSelections,
    indicf5_model: "ai4bharat/IndicF5",
    speaking_speed: Number(el("cfgSpeakingSpeed").value),
    persist_env: el("cfgPersistChk").checked,
  };
  if (el("cfgSarvamModel")?.value) payload.sarvam_model = el("cfgSarvamModel").value;
  if (el("cfgSttProvider")?.value) payload.stt_provider = el("cfgSttProvider").value;
  if (el("cfgGeminiKey").value.trim()) payload.gemini_api_key = el("cfgGeminiKey").value.trim();
  if (el("cfgGroqKey").value.trim()) payload.groq_api_key = el("cfgGroqKey").value.trim();
  if (el("cfgOpenRouterKey") && el("cfgOpenRouterKey").value.trim()) payload.openrouter_api_key = el("cfgOpenRouterKey").value.trim();
  if (el("cfgSarvamKey").value.trim()) payload.sarvam_api_key = el("cfgSarvamKey").value.trim();
  if ((payload.tts_provider === "sarvam" || payload.llm_provider === "sarvam") && !state.hasSarvamKey && !payload.sarvam_api_key) {
    openSettingsModal("keys");
    if (el("cfgSaveFeedback")) el("cfgSaveFeedback").textContent = "Add a Sarvam API key first.";
    alert("Add a Sarvam API key before selecting Sarvam TTS or LLM.");
    return;
  }
  if (el("cfgHfToken") && el("cfgHfToken").value.trim()) payload.hf_token = el("cfgHfToken").value.trim();
  try {
    await api("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    await loadConfig();
    closeSettingsModal();
  } catch (err) {
    if (el("cfgSaveFeedback")) el("cfgSaveFeedback").textContent = err.message;
    alert(err.message);
  }
});

function micMarkup(listening, label) {
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">${listening ? '<rect x="6" y="6" width="12" height="12" rx="2"/>' : '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8"/>'}</svg><span>${label}</span>`;
}

function emptyCartMarkup() {
  return '<div class="cart-empty"><svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true"><rect x="5" y="7" width="14" height="14" rx="3"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/></svg><h4>No items in draft</h4><p>Requested items appear here with live stock and billing prices.</p></div>';
}

function setWorkspaceView(view) {
  if (!["queue", "conversation", "order"].includes(view)) return;
  if (document.body) document.body.dataset.view = view;
  if (view === "conversation") el("transcriptBox").scrollTop = el("transcriptBox").scrollHeight;
  for (const name of ["Queue", "Conversation", "Order"]) {
    const active = name.toLowerCase() === view;
    el(`view${name}Btn`)?.classList.toggle("active", active);
    el(`view${name}Btn`)?.setAttribute?.("aria-pressed", String(active));
  }
}

for (const name of ["Queue", "Conversation", "Order"]) {
  el(`view${name}Btn`)?.addEventListener("click", () => {
    setWorkspaceView(name.toLowerCase());
    if (name === "Queue") el("searchInput")?.focus?.();
    else el(`${name.toLowerCase()}Pane`)?.focus?.();
  });
}
document.addEventListener?.("click", event => {
  if (el("callOptions").open && !el("callOptions").contains(event.target)) el("callOptions").open = false;
});
window.matchMedia?.("(max-width: 700px)")?.addEventListener?.("change", event => {
  if (event.matches) el("callBrief").open = false;
});
for (const [ids, activate, names] of [
  [["settingsTabBrain", "settingsTabVoice", "settingsTabKeys"], setSettingsTab, ["brain", "voice", "keys"]],
  [["tabToolsBtn", "tabOmsBtn", "tabCostBtn"], setTelemetryTab, ["tools", "oms", "cost"]],
]) ids.forEach((id, index) => el(id)?.addEventListener("keydown", event => {
  const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
  if (!step && !["Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const next = event.key === "Home" ? 0 : event.key === "End" ? ids.length - 1 : (index + step + ids.length) % ids.length;
  activate(names[next]);
  el(ids[next])?.focus?.();
}));

(async function init() {
  await loadConfig();
  await loadScenarios();
  await loadRetailers();
  const savedCall = localStorage.getItem("marico.active_call");
  if (savedCall) {
    try {
      const res = await api(`/api/call/${encodeURIComponent(savedCall)}`);
      state.sessionId = savedCall;
      state.activeSessionRetailerId = res.session.retailer_id;
      state.activeLanguage = res.session.active_language;
      setCallControlsActive(true);
      renderSession(res.session);
      const pending = JSON.parse(localStorage.getItem("marico.pending_turn") || "null");
      if (pending?.sessionId === savedCall) {
        state.pendingTurn = pending;
        el("retryTurnBtn").classList.remove("hidden");
        syncTurnActionBar();
      }
    } catch (error) {
      if (error.status === 404) {
        localStorage.removeItem("marico.active_call");
        localStorage.removeItem("marico.pending_turn");
      } else {
        el("voiceStateLabel").textContent = "The saved call could not be reloaded. Refresh to retry; its saved state is retained.";
      }
    }
  }
})();
