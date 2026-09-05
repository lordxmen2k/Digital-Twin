# MiniMax Capability Audit — Digital Twin Project

Date: 2026-09-04
Author: Mavis (root session)
Goal: Confirm what MiniMax covers for the digital-twin-on-Telegram product, find substitutes for what's missing.

---

## TL;DR

| Capability | MiniMax? | Verdict | Tool |
|---|---|---|---|
| **LLM (persona reasoning, conversation)** | ❌ NOT exposed | **LOCAL: Qwen 2.5 7B via Ollama** | Ollama + llama.cpp |
| **TTS (voice output)** | ✅ YES | Use this, with brute-force F0 matching from past work | `connector__matrix__batch_text_to_audio` |
| **TTS (single-shot, low-latency)** | ✅ YES | Use this for real-time replies | `connector__matrix__synthesize_speech` |
| **Voice list** | ✅ YES | 332 voices across EN/ZH/JA/KO/ES/PT/FR/DE/RU/IT/etc. | `connector__matrix__get_voice_list` |
| **ASR (speech-to-text for user's voice messages)** | ✅ YES | Could use this, but going **LOCAL: faster-whisper** for privacy | `connector__matrix__listen_audio` OR local Whisper |
| **Audio Q&A / analysis** | ✅ YES | Useful for "how do I sound" type queries | `connector__matrix__audios_understand` |
| **Embeddings (vector search for memory)** | ❌ NOT exposed | **LOCAL: bge-large-en-v1.5 via Ollama** | Ollama |
| **Web search** | ❌ NOT exposed | **LOCAL: SearXNG self-hosted** | Docker container |
| **Image gen (twin avatar)** | ✅ YES | Optional, for the visual identity in web UI | `connector__matrix__generate_image` |
| **Image understanding** | ✅ YES | Not needed for v1 | `connector__matrix__describe_images` |
| **Video gen** | ✅ YES but not needed for v1 | Skip | n/a |

**Hardware target (user-confirmed 2026-09-04): Local RTX 4070 Super, 12GB VRAM**
**Decision: Go fully local for LLM/ASR/embeddings/search. Only TTS hits MiniMax API.**

---

## What MiniMax covers well (use these)

### 1. TTS — `connector__matrix__batch_text_to_audio` and `synthesize_speech`
- **Single-shot** for real-time twin replies (latency ~1-2s)
- **Batch** for onboarding greeting + sample pre-generation
- 332 voices, multilingual
- Supports `emotion` (happy/sad/angry/fearful/disgusted/surprised/neutral), `speed` (0.5-2.0), `pitch` (-12 to +12), `volume` (0-10)
- **Critical: NOT deterministic** — same voice_id + same text can render with different F0/pitch/timbre across calls
- **Fix already in our toolbox**: brute-force F0 matching (pick 5 takes, compute F0, select most consistent). This is the same approach used in your podcast pipeline (memory: "WSD podcast TTS: voice consistency requires brute-force matching")
- For the digital twin product, this means we pre-generate and LOCK a specific audio asset per response category during onboarding, rather than generating fresh each time. Reduces the determinism risk significantly.

### 2. ASR — `connector__matrix__listen_audio`
- Transcribes audio from an HTTPS URL
- Returns the transcript (no need to specify a prompt)
- The `prompt` field is optional, can be used to bias toward a specific vocabulary
- **Limitation**: only accepts HTTPS URLs, not raw bytes. For Telegram voice messages (which come as `file_id` → must download from Telegram's CDN first), we need a small helper to bridge: Telegram CDN URL → pass to listen_audio
- Alternative: we can also host the audio on a temp URL via `mcode-tools upload_temp_url` then pass that — but Telegram CDN URLs are already HTTPS so we can use them directly after authentication (Telegram bot tokens are appended to the file URL)

### 3. Voice list — `connector__matrix__get_voice_list`
- 332 voices returned
- English voices (the ones most likely to be picked for this product, given the user is "techie" and presumably English-speaking):
  - `English_Trustworth_Man` (M, F0 ~100-150 Hz, reliable)
  - `English_magnetic_voiced_man` (M, reliable)
  - `English_Deep-VoicedGentleman` (M, reliable)
  - `English_Gentle-voiced_man` (M, reliable)
  - `English_ReservedYoungMan` (M, reliable)
  - `English_Jovialman` (M, reliable)
  - `English_ManWithDeepVoice` (M, reliable)
  - `English_CalmWoman` (F, reliable)
  - `English_Upbeat_Woman` (F, reliable)
  - `English_LovelyLady` (F, reliable)
  - `English_Wiselady` (F, reliable)
  - `English_Graceful_Lady` (F, reliable)
  - `English_SentimentalLady` (F, reliable)
  - `English_SereneWoman` (F, sometimes renders M — risky)
  - `English_PlayfulGirl` (F, reliable)
  - `English_WhimsicalGirl` (F, reliable)
  - `English_CompellingLady1` (F, reliable)
  - `English_Kind-heartedGirl` (F, reliable)
- Avoid: `English_FriendlyPerson` (name says M, renders F), `English_Diligent_Man` (renders F), `English_PatientMan` (renders F), `English_PassionateWarrior` (renders F), `English_CaptivatingStoryteller` (renders M)

### 4. Image gen — `connector__matrix__generate_image` (optional)
- For generating a visual "face" for the twin
- Useful for the web onboarding UI (give the user something to look at)
- Skip for v1 if we want to ship faster

### 5. Audio Q&A — `connector__matrix__audios_understand`
- Not strictly needed for the twin product
- Could be used for "summarize this audio clip" features
- Skip for v1

---

## What MiniMax does NOT cover (need substitutes)

### 1. LLM (CRITICAL)
- **Status**: Not exposed as a connector tool. The available tools are all media generation/understanding, no chat completion API.
- **Substitute options**:
  - **Anthropic Claude Sonnet** (recommended) — best at long-context persona consistency, good at following system prompts
  - **OpenAI GPT-4o** — solid alternative
  - **Self-hosted open-source** (Llama 3.1 70B, Qwen 2.5 72B) — cheaper at scale, more control
- **Recommendation**: Start with Anthropic Claude Sonnet for v1, evaluate cost/quality at scale, consider self-hosting once we hit 1k+ users

### 2. Embeddings (for memory system)
- **Status**: Not exposed.
- **Substitute options**:
  - **OpenAI `text-embedding-3-small`** — $0.02/1M tokens, very cheap
  - **`bge-large-en-v1.5`** self-hosted — free, slightly lower quality
  - **`voyage-3`** — top quality, more expensive
- **Recommendation**: OpenAI embeddings for v1 (cost is negligible at our scale)

### 3. Web search
- **Status**: `search_images` exists, but no general web/text search
- **Substitute options**:
  - **Tavily** — designed for AI agents, clean API, $0.001/search
  - **SerpAPI** — Google search results, $50/mo for 5k searches
  - **Brave Search API** — privacy-focused, $0.003/search
- **Recommendation**: Tavily for v1 (cheap, fast, AI-friendly)

### 4. Reminders / scheduled messages
- **Status**: Not a model problem, just need a scheduler
- **Solution**: Use a job queue (Celery + Redis, or a simple cron + database) on our backend

---

## Voice stability plan (the hard part)

The brutal truth: even with brute-force F0 matching, real-time TTS for an AI companion will sometimes sound off. Two strategies to mitigate:

**Strategy A: Pre-generate and cache**
- For each "category" of response (greeting, agreement, question, recommendation), pre-generate 10-20 audio variants during onboarding
- The agent picks from the cache based on context, generates fresh only when the cache misses
- Result: 80%+ of replies use a pre-vetted, F0-stable voice
- Trade-off: less variety, slightly more "templated" feel

**Strategy B: Generate fresh, score and re-roll**
- Generate the response audio fresh each turn
- Run F0 analysis on the output
- If F0 drifts >15 Hz from the user's voice reference, re-roll (max 3 attempts)
- Result: more variety, but higher latency and cost
- Trade-off: 2-3x TTS cost, +1-2s latency on average

**Recommendation**: Start with Strategy A, monitor user feedback, switch to B (or hybrid) if users complain about repetition.

---

## Cost estimate (per user per month)

Assuming 30 voice conversations/day, avg 5 turns per conversation, avg 15s of audio per turn = 37.5 min of TTS/month

| Item | Provider | Unit | Monthly cost/user |
|---|---|---|---|
| TTS output (37.5 min) | MiniMax | ~$0.10/min | $3.75 |
| ASR (37.5 min of input) | MiniMax | ~$0.006/min | $0.23 |
| LLM (150 turns × ~500 tokens) | Anthropic Claude | $3/MTok in, $15/MTok out | ~$0.50 |
| Embeddings (memory writes) | OpenAI | $0.02/1M | $0.01 |
| Web search (~5/day) | Tavily | $0.001/search | $0.15 |
| **Total per user** | | | **~$4.64/mo** |
| Stripe/infra overhead | | | ~$0.50 |
| **All-in cost** | | | **~$5.14/user/mo** |

Pro tier at $9.99/mo = **$4.85 gross margin per user** at small scale.
Plus tier at $19.99/mo = **$14.85 gross margin per user** at small scale.

Margins improve significantly at scale (TTS and LLM volume discounts).

---

## Final stack recommendation (LOCAL-FIRST per user direction 2026-09-04)

```
LLM:          LOCAL — self-hosted via Ollama (model TBD: see below)
ASR:          LOCAL — faster-whisper (self-hosted Whisper large-v3)
TTS:          MiniMax batch_text_to_audio + synthesize_speech
Embeddings:   LOCAL — bge-large-en-v1.5 (or mxbai-embed-large) via Ollama
Web search:   LOCAL — SearXNG self-hosted instance (metasearch engine)
Image gen:    MiniMax generate_image (optional, for twin avatar)
Backend:      Python (FastAPI) + Postgres + Redis + pgvector
Frontend:     Next.js (web onboarding only)
Telegram:     python-telegram-bot
Hosting:      Single GPU box (or rented GPU: RunPod, Vast.ai, Lambda) running all local services
              + MiniMax API for media
```

### Local LLM options (must hold persona + handle long context)

| Model | Size | Context | Persona quality | VRAM needed | Notes |
|---|---|---|---|---|---|
| **Qwen 2.5 32B Instruct** | 32B | 128K | Excellent | ~24GB (Q4) | Best balance, recommended default |
| Llama 3.1 70B Instruct | 70B | 128K | Excellent | ~48GB (Q4) | Heavier, better at complex reasoning |
| Mistral Small 24B | 24B | 128K | Good | ~16GB (Q4) | Fastest, slightly weaker persona |
| Phi-3.5 Medium | 14B | 128K | Good | ~10GB (Q4) | Lightweight, decent quality |
| Command-R 35B | 35B | 128K | Good | ~24GB (Q4) | Tuned for conversational |

**Recommendation**: Qwen 2.5 32B Instruct Q4 quant on a single 24GB GPU (RTX 3090/4090 or A5000). Best persona consistency at this size. Run via Ollama for one-line deployment.

### Local ASR — faster-whisper

- `large-v3` model, int8 quantization
- Runs on CPU (slow, ~3-5s per 30s clip) or GPU (fast, <1s per 30s clip)
- CTranslate2 backend, ~4GB RAM
- Alternative: `WhisperX` for word-level timestamps (not needed for v1)
- Why local: Telegram voice messages contain personal data, we don't want them going to OpenAI

### Local embeddings — bge-large-en-v1.5

- 335M params, 1024-dim vectors
- Top-tier retrieval quality on MTEB benchmark
- Runs in ~2GB VRAM or on CPU
- Alternative: `mxbai-embed-large` (334M, similar quality) or `nomic-embed-text` (137M, lighter)
- Use pgvector (already in Postgres) for storage, no need for Pinecone

### Local web search — SearXNG

- Self-hosted metasearch engine (aggregates Google/Bing/DuckDuckGo/Brave)
- Free, no API limits, fully private
- One Docker container, ~512MB RAM
- Trade-off: slightly slower than paid APIs, occasional CAPTCHAs
- For v1 we can disable the most captcha-prone engines and stick to Brave/DDG

---

## Updated cost estimate (per user per month, LOCAL STACK on 4070 Super)

| Item | Provider | Unit | Monthly cost/user |
|---|---|---|---|
| TTS output (37.5 min) | MiniMax | ~$0.10/min | $3.75 |
| ASR (37.5 min of input) | LOCAL (faster-whisper on CPU) | $0 (just GPU time) | $0.00 |
| LLM (150 turns × ~500 tokens) | LOCAL (Qwen 7B on 4070 Super) | $0 (just GPU time) | $0.00 |
| Embeddings (memory writes) | LOCAL (bge on 4070 Super) | $0 (just GPU time) | $0.00 |
| Web search (~5/day) | LOCAL (SearXNG) | $0 (self-hosted) | $0.00 |
| **GPU compute (electricity)** | Self-hosted | $0.03/hr × 24/7 = $22/mo total, amortize | ~$0.10/user at 200 users |
| **Total per user** | | | **~$3.85/mo** |
| Stripe/infra overhead | | | ~$0.50 |
| **All-in cost** | | | **~$4.35/user/mo** |

Pro tier at $9.99/mo = **$5.64 gross margin per user** (best margin yet)
Plus tier at $19.99/mo = **$15.64 gross margin per user**

Margins scale even better with local because the marginal cost per user is essentially zero past the initial GPU investment.

### Solo/personal-use cost (just you, before any paying users)

- Electricity: ~$22/mo (24/7)
- MiniMax TTS API (your personal use, ~30 min/day): ~$9/mo
- **Total: ~$31/mo to run your personal digital twin**

This is the v1 budget. The plan: get the twin working for yourself first, validate it's actually a product you want to use daily, THEN start onboarding beta users and charging.

This is a real constraint. 12GB is enough for one or two models at a time, NOT all three simultaneously. Need to plan the model selection and serving strategy around this.

#### What fits on 12GB VRAM

| Model | Quant | VRAM | Notes |
|---|---|---|---|
| **Qwen 2.5 7B Instruct** | Q4_K_M | ~5GB | Recommended LLM, fits with headroom |
| Qwen 2.5 14B Instruct | Q4_K_M | ~9GB | Tight fit, slow but doable |
| Mistral 7B Instruct v0.3 | Q4_K_M | ~5GB | Alternative, slightly weaker |
| Llama 3.1 8B Instruct | Q4_K_M | ~5GB | Solid option |
| Phi-3.5 Mini (3.8B) | Q4_K_M | ~3GB | Lightweight fallback |
| **bge-large-en-v1.5** (embeddings) | FP16 | ~1.3GB | Always loaded |
| **faster-whisper large-v3** | int8 | ~3GB | Can run on CPU instead to save VRAM |
| faster-whisper medium | int8 | ~1.5GB | Lighter, good enough quality |

#### Serving strategy for 12GB

**Option A: Single model at a time (simplest)**
- Keep LLM loaded in VRAM (~5GB for Qwen 7B)
- Keep bge embeddings loaded (~1.3GB)
- Total VRAM used: ~6.3GB, leaves ~5.7GB headroom
- Run Whisper on CPU (3-5s latency for 30s clips, acceptable)
- Best for: single-user or low-concurrency

**Option B: LLM only in VRAM, others on CPU**
- Qwen 7B in VRAM (~5GB)
- bge on CPU (slower but works, ~200ms per embedding)
- Whisper on CPU
- Best for: when you want headroom for occasional 14B runs

**Option C: Use llama.cpp with --split-mode layer for partial GPU offload**
- Qwen 14B Q4 with 20 layers on GPU, rest on CPU
- ~9GB VRAM, slower inference (~10-15 tokens/s)
- Better quality than 7B, manageable speed
- Best for: when you need the quality bump and can tolerate latency

**Recommendation for the 4070 Super**: **Option A with Qwen 2.5 7B Instruct as default**. This is the most reliable setup that leaves headroom for batching and occasional 14B runs. Qwen 7B punches well above its weight on persona consistency.

#### Concurrent user capacity on a single 4070 Super

Assumptions: Qwen 7B Q4 at ~30 tokens/s, avg response is 150 tokens = 5s per response
- 1 user: snappy, no queue
- 5 concurrent users: 5-8s per response, acceptable
- 10 concurrent users: 10-15s per response, getting sluggish
- 20+ concurrent users: needs request queuing, consider upgrading GPU

**For v1 / beta (just you + ~20 friends)**: 4070 Super is plenty
**For public launch (100+ users)**: need to either rent more GPUs OR implement a queue + warn users about wait times

#### When to upgrade

When concurrent active users > 15 sustained, it's time to either:
- Rent a second 4070 Super (cheapest, ~$0.40/hr on Vast.ai spot)
- Move to a single A100 80GB (~$1.12/hr on RunPod) — fits everything comfortably + 5-10x more concurrent users
- Self-host a second 4070 Super at your place

#### Cost reality for solo/local use

- Electricity: 4070 Super draws ~220W under load = ~$0.03/hr at US avg rates
- 24/7 operation: ~$22/mo in electricity
- v1 (beta) cost: $22/mo + MiniMax TTS API costs (~$3-5/user)
- v1 break-even: 1-2 paying Pro users
- v1 (just you): $0 (electricity is on you anyway)

---

## Open questions for the user

1. ~~OK with substituting Anthropic Claude for the LLM?~~ **RESOLVED**: Use local Qwen 2.5 32B via Ollama
2. ~~OK with OpenAI for embeddings?~~ **RESOLVED**: Use local bge-large-en-v1.5 via Ollama
3. ~~OK with Tavily for web search?~~ **RESOLVED**: Use self-hosted SearXNG
4. v1 launches with 6-8 curated voices (the reliable ones from the list) or full 332-voice library?
5. v1 supports English only or multilingual from day 1?
6. **Hosting preference for the GPU box**: RunPod spot (cheapest to start), Lambda (most reliable), or self-host (best long-term)?
7. **Image gen (twin avatar) in v1 or skip for now?**
