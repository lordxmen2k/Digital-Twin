# Architecture

## High-level

```
┌────────────────────────────────────────────────────────────────────┐
│                          USER (you, in Telegram)                    │
│                     sends voice message → bot                      │
└─────────────────────────────┬──────────────────────────────────────┘
                              │
                              ▼
┌────────────────────────────────────────────────────────────────────┐
│                   Telegram Bot (python-telegram-bot)               │
│   - Polling or webhook                                              │
│   - Downloads voice file from Telegram CDN                          │
│   - Routes to TwinService                                           │
└─────────────────────────────┬──────────────────────────────────────┘
                              │
                              ▼
┌────────────────────────────────────────────────────────────────────┐
│                    TwinService (orchestrator)                      │
│                                                                     │
│  1. Transcribe audio (faster-whisper, local CPU)                   │
│  2. Recall relevant memories (pgvector cosine search)              │
│  3. Decide if web search needed (heuristic)                        │
│  4. Build LLM context: system prompt + memories + search + history │
│  5. Generate reply text (Qwen 2.5 7B via Ollama)                   │
│  6. Synthesize audio (MiniMax TTS, with F0 brute-force matching)   │
│  7. Send audio reply to Telegram                                   │
│  8. Persist turn + extract new memories (async)                    │
└─────────────────────────────┬──────────────────────────────────────┘
                              │
        ┌─────────────────────┼─────────────────────┐
        ▼                     ▼                     ▼
┌──────────────┐      ┌──────────────┐      ┌──────────────┐
│  Ollama      │      │  MiniMax     │      │  Postgres    │
│  (local)     │      │  TTS API     │      │  + pgvector  │
│              │      │              │      │              │
│  Qwen 7B     │      │  332 voices  │      │  users       │
│  bge-large   │      │              │      │  twins       │
│              │      │              │      │  turns       │
└──────────────┘      └──────────────┘      │  memories    │
                                             └──────────────┘
        ┌─────────────────────┐                ┌──────────────┐
        ▼                     ▼                │  Redis       │
┌──────────────┐      ┌──────────────┐         │              │
│  faster-     │      │  SearXNG     │         │  caching +   │
│  whisper     │      │  (local)     │         │  job queue   │
│  (local CPU) │      │              │         └──────────────┘
│              │      │  web search  │
└──────────────┘      └──────────────┘

┌────────────────────────────────────────────────────────────────────┐
│         Web Onboarding (Next.js, served on :3000)                  │
│                                                                     │
│   - 5-step wizard                                                  │
│   - Calls FastAPI endpoints at /api/onboarding/*                   │
│   - Questionnaire, voice picker, Telegram connect                  │
└────────────────────────────────────────────────────────────────────┘
```

## Data model

```
users (1) ───── (0..1) twins
  │
  ├── (0..N) conversations
  │       └── (0..N) turns (with pgvector embeddings)
  │
  └── (0..N) memories (with pgvector embeddings)
```

- **users**: end user (you)
- **twins**: the configuration for the user's twin (voice, persona prompt, traits)
- **conversations**: a chat session (one per /chat invocation or first message after 30min idle)
- **turns**: one user→twin exchange, with both texts embedded for semantic search
- **memories**: discrete facts about the user ("User's dog is named Max"), with embeddings

## The persona engine

The "brain" of the twin is a structured system prompt that encodes the persona. It's generated once from the questionnaire and updated over time.

### Initial generation (at onboarding)

1. User fills out 5-round questionnaire (basics, communication, personality, life, voice)
2. Answers are sent to Qwen 7B with a structured-output prompt
3. LLM extracts: tone, formality, humor style, interests, hot takes, pet peeves, emotional patterns, etc.
4. We build a 2-3KB system prompt from the structured persona
5. Stored on `twins.persona_prompt`

### Learning loop (after each turn)

1. Async: LLM extracts 0-3 new memories from the turn ("User mentioned they have a dog named Max")
2. Each memory is embedded with bge-large, stored in `memories` with pgvector
3. Before next turn, cosine search recalls top 5 relevant memories
4. Memories are injected into the LLM context

### Persona updates (from feedback)

When user rates a turn ≤ 2 stars with feedback:
1. LLM analyzes the feedback + the bad reply
2. Generates a JSON patch to the persona traits
3. System prompt is regenerated with the patch
4. Logged in `twins.learning_signals` for auditability

## TTS voice consistency (the hard part)

MiniMax TTS is not deterministic — same voice_id + same text can produce different F0/timbre across calls. We use the same brute-force F0 matching approach from the user's podcast pipeline (memory: "WSD podcast TTS: voice consistency requires brute-force matching"):

1. For each reply, generate 5 takes in one batch call
2. Download all 5 audio files
3. Measure F0 (median fundamental frequency) of each using librosa.pyin
4. Pick the take with F0 closest to the voice's target F0 (and same gender)
5. The selected take is used as the reply

For very long text (>500 chars), skip brute-force (cost vs latency tradeoff) and use single-shot synthesis.

## Why these specific model choices

### Qwen 2.5 7B Instruct (Q4_K_M)

- 7B params, 4-bit quant, ~5GB VRAM
- Best-in-class persona consistency at this size (Qwen 2.5 is tuned for instruction-following)
- Fits on 12GB VRAM with headroom for bge-large embeddings
- 32K context window handles long conversations
- 30+ tokens/s on a 4070 Super

**Alternatives considered**:
- Llama 3.1 8B: comparable quality, slightly worse at persona
- Mistral 7B v0.3: slightly weaker instruction following
- Qwen 2.5 14B: needs 9GB VRAM (tight fit), better quality if you have the headroom

### bge-large-en-v1.5

- 335M params, 1024-dim embeddings
- Top-tier MTEB retrieval quality
- Runs in ~1.3GB VRAM, leaves headroom
- Compatible with Ollama's `/api/embed` endpoint

**Alternatives considered**:
- mxbai-embed-large: similar quality
- nomic-embed-text: smaller, faster, slightly worse
- OpenAI text-embedding-3-small: paid, slightly worse for our use case

### faster-whisper large-v3 (int8, CPU)

- Best open-source ASR, near-OpenAI Whisper API quality
- int8 quantization, runs on CPU at ~3-5s per 30s clip
- Saves GPU VRAM for LLM

**Why not GPU?** Would use 3GB of our 12GB, leaving less for the LLM. CPU is fine for solo use.

### MiniMax TTS

- 332 voices, multilingual
- Best-in-class quality for the price
- The only paid service in the stack
- F0 brute-force matching solves the determinism problem

## Trade-offs and limits

**v1 limitations (intentional):**
- English-only
- No webhooks (polling mode)
- No paid tier enforcement
- No multi-voice profile switching (just permanent switch)
- No twin-initiated voice messages
- No image avatar for the twin
- Single-user per Postgres row (no family accounts)

**v2 ideas:**
- Voice profile switching ("/voice use Work mode")
- Twin-initiated voice messages (Plus tier)
- Daily "good morning" check-ins
- Calendar integration (when user asks "what's on my schedule today")
- Multilingual (Qwen 2.5 supports 29 languages; just swap system prompt)
- Image avatar (one-time gen at onboarding)
- Web search result rendering (links in the reply)
