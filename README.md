# Marico General Trade Voice Ordering

Konda Bhanu Sai Akhil

A multilingual voice sales agent for retailer replenishment and order capture. The prototype runs in a browser and uses retailer purchase history, distributor inventory and product data to guide each conversation.

## Run locally

Requires Python 3.12, FFmpeg and Chrome or Edge with microphone access.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# Set SARVAM_API_KEY in .env
./run.sh
```

The launcher prints the localhost URL and reuses an existing healthy server or chooses an available port from 8000–8010. Set `PORT=8002` to choose a port.

English voice uses Edge TTS. The eleven supported Indian languages use local IndicF5; a CUDA-capable NVIDIA GPU is recommended. Prepare the separate speech runtime before using those voices:

```sh
./scripts/setup_indicf5.sh
# Accept the model's Hugging Face access terms and set HF_TOKEN in .env
./scripts/setup_indicf5.sh --download
```

Model weights are downloaded separately. Existing reference clips and their matching transcripts are in `assets/indicf5_prompts/`. Settings provides language-specific voices, provider selection and speaking speed. English, Hindi, Telugu, Tamil, Kannada, Malayalam, Marathi, Gujarati, Bengali, Odia, Assamese and Punjabi are supported.

## Architecture and choices

| Component | Choice and purpose |
| --- | --- |
| Conversation console | Vanilla JavaScript and Web Audio for microphone capture, playback, interruption and a live draft |
| API | FastAPI with typed requests, per-session turn locks and retry identifiers |
| Speech recognition | Sarvam Saaras v4 for multilingual, mixed-language input; selectable alternatives |
| Language model | Sarvam 105B Conversations interprets each turn and writes replies from validated facts |
| Decision boundary | A shared turn plan separates proposed intent from SKU, quantity, stock and consent validation |
| Recommendations | Purchase history and replenishment frequency determine relevance and quantities; live stock caps suggestions |
| Persistence | SQLite journals sessions, outcomes, stock changes and confirmed orders; JSON export supports integration |
| Voice output | Edge for English and an isolated local IndicF5 worker for Indian-language speech |

The LLM proposes actions. Deterministic tools control inventory checks, quantity arithmetic, billing and order commits. Provider fallbacks retain that same tool boundary.

## Business flow

The calling queue respects opt-outs, preferred calling windows and replenishment urgency. Once the retailer is identified, the agent recalls relevant past purchases and suggests stock-available quantities. A named product or brand narrows the discussion to its history and packs.

Retailers can ask prices, change quantities, switch language and discuss several products in one turn. Unknown box sizes require a piece-count clarification. Clear items proceed while unresolved items remain pending. One relevant optional cross-sell follows the main order discussion.

Order placement requires a complete readback of the current draft and a later explicit confirmation. Every edit invalidates earlier consent. Audio interruptions prevent an unfinished readback from being marked delivered. The confirmed record contains retailer and distributor IDs, SKU quantities, billed value and confirmation status.

A previous-delivery complaint creates a follow-up ticket. With an open draft, the retailer chooses whether to continue or pause ordering. Explicit human requests, callbacks and do-not-call requests have separate outcomes.

## Dropped calls and retries

A dropped call retains its draft, language, pending clarifications and conversation state for a 30-minute resume window. The retailer queue exposes the resumable call. On resuming, the agent reviews the saved draft before seeking fresh consent. Persistent request identifiers and atomic order/stock writes prevent a retried request from creating a second order.

Records are stored in `outputs/oms_records.sqlite3` and exposed at `/api/records`. The supplied workbook is synthetic. This prototype simulates calls in the browser; production phone calling, distributor OMS/DMS and CRM connections are described in the scalability presentation.

## Presentations

- [Solution: PDF](deliverables/submission/Solution.pdf)
- [Scalability: PDF](deliverables/submission/Scalability.pdf)
