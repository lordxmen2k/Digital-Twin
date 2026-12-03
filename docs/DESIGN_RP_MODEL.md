# The local role-play model — Rocinante-X-12B

**Status:** shipped
**Date:** 2026-12-03

---

## 1. The problem

The bot's role-play came from `qwen2.5:7b-instruct-q4_K_M`. It was serviceable
and it was fast, but it was not a role-play model — it was a general
instruct model being asked to be Spider-Man, and the seams showed.

The brief was a specific model: `TheDrummer/Rocinante-X-12B-v1` (Apache 2.0),
a Nemo-12B fine-tune built for role-play, quantised to Q5_K_M by bartowski.

Everything below was measured on this machine (RTX 4070 Super, 12 GB), not
estimated. The first estimate turned out to be wrong in a way that changed
the design, so the numbers come first.

## 2. The VRAM budget, measured

The card is 12,282 MiB (11.99 GiB) total.

| | |
|---|---|
| role-play model resident | **~9.6 GiB** (weights 7,876 MiB + KV cache + CUDA context) |
| SDXL resident in ComfyUI | **6.34 GiB** (Juggernaut XL fp16 + 2 text encoders + VAE) |
| desktop, WDDM, browsers, Docker | ~1.3 GiB |
| free with SDXL released | 10.71 GiB |
| free with SDXL resident | 4.66 GiB |

**9.6 + 6.34 does not fit.** The two have to be swapped. This is the single
fact that shapes the whole design.

ComfyUI holds SDXL indefinitely — it does not evict on idle. Until it is told
to release, the card has only 4.66 GiB to give.

### The KV cache is what makes it fit at all

Rocinante-X-12B is a Nemo-12B: 40 layers, 32 heads, 8 KV heads, head_dim 128,
131,072-token ceiling. Its KV cache is **160 KB/token at f16** (40 × 8 × 128 ×
2 bytes × K+V), so an 8k context costs 1.25 GiB of VRAM on its own.

`OLLAMA_KV_CACHE_TYPE=q8_0` halves that to 0.63 GiB. That is the difference
between the model fitting on the GPU and spilling half its layers to system
RAM.

### What was rejected

**Per-sentence re-rendering.** The first design rendered each sentence
separately so each could get its own pace and loudness. Measured, it made the
voice *flatter* — pitch std fell 41.7 → 22.6 Hz — because Kokoro draws a
flatter style row for a short sentence and re-rendering resets the intonation
arc at every stop. The continuous render is the expressive one; expression is
layered on top of it, never instead of it.

**A separate utility model.** See §5.

**llama-server instead of Ollama.** `llama-server` does expose `/api/chat`
(PR #13659), so it was a real option, and it has `--models-memory-margin`
(native LRU handoff) and `--fit` for exact VRAM margin control. Ollama 0.40
runs llama-server underneath with the same engine and exposes the same
`OLLAMA_KV_CACHE_TYPE` / `OLLAMA_FLASH_ATTENTION` / `OLLAMA_KEEP_ALIVE`
controls, so Ollama was chosen to keep the existing client working unchanged.
If the model ever needs explicit per-layer offload control, llama-server is
the escalation.

## 3. The model

| | |
|---|---|
| file | `TheDrummer_Rocinante-X-12B-v1-Q5_K_M.gguf` |
| size | 8,727,634,592 bytes (8.13 GiB) |
| sha256 | `84a25f1d1c7eb00adf825702b57b8e0f57f32df0be6355e13fa7b03deebe98e2` (matches the LFS oid) |
| licence | Apache 2.0 |
| source | `bartowski/TheDrummer_Rocinante-X-12B-v1-GGUF` |

The GGUF lives on the host at `backend/.cache/llm/rocinnante/`, bind-mounted
read-only into the Ollama container at `/models`, and imported once by the
container entrypoint (`ollama create -f /modelrecipes/rocinnante.Modelfile`).
The recipe is tracked at `backend/models/rocinnante.Modelfile`; the 8 GB
weights are not in git.

## 4. Performance, measured

| | |
|---|---|
| generation | **47.6 tok/s** (median of 3 warm runs; 42.3–47.6) |
| prompt eval | ~7,000 tok/s |
| wall clock, 60-token voice reply | **1.28 s** |
| wall clock, 200-token reply | 2.26 s |
| model load, page cache warm | ~10 s |
| model load, first ever | 27 s |
| GPU utilisation during generation | 91–94 %, 168–187 W |
| llama.cpp load | `offloaded 41/41 layers to GPU`, `flash_attn = enabled`, `n_ctx = 8192` |

The first probe reported 11.9 tok/s. That was a cold-start artifact — the
first request ever paid the model load, the CUDA context creation and the
warmup. Every subsequent measurement is 4× faster. A number taken from the
very first request is not a throughput number.

## 5. The utility model — a measurement that changed the design

The plan was: role-play model for replies, small model for the bookkeeping
(memory extraction, dedupe, consolidation, persona generation, image prompts).
The bookkeeping runs on every turn, so it has to be fast.

**The two models cannot share the card.** The role-play model holds 9.6 GiB
and a 7B model needs 4.3 GiB; the card has ~10.7 GiB. Every call evicts the
other. Measured (`scripts/probe_model_coexistence.py`):

```
turn 1: role-play 0.40s | utility 6.57s | total  6.96s
turn 2: role-play 8.88s | utility 5.99s | total 14.87s
```

Almost all of that is model-load overhead, every single turn.

**So one model does everything.** `OLLAMA_UTILITY_MODEL` defaults to the same
model as the chat path. The knob still exists — pointing it at another model
is supported and correct — but it reintroduces the measured swap, and the
config says so.

### The dedupe verdict had to get better

The memory dedupe verdict decides whether two notes state the same fact. It
is destructive: a wrong "duplicates" merges two distinct memories and the
user silently loses one. It runs on the hot path (every time a memory is
added), so it could not live on a separate model.

Measured over the eight hard pairs (the six in the prompt, plus a dog's name
and tea-vs-coffee):

| prompt | role-play 12B | utility 7B |
|---|---|---|
| "an assistant would give the SAME guidance" | 5/8 | 6/8 |
| "same subject AND same attribute, and neither adds a fact the other lacks" | **8/8** | **8/8** |

The original wording let the model agree with the candidate too easily. It
failed the very example the prompt itself lists as NOT duplicates ("User
likes Michael Jackson" vs "User likes pictures of MJ"). The stricter wording
fixes it on both models. That is why the prompt changed.

### The extraction prompt, and the two defects that were invisible

Memory extraction is the other thing that runs on every turn, and it is the
one place a language model has to return machine-readable output. It is
where the role-play model is weakest, because it is a role-play model.

The shipped prompt asked for six keys. The model answered with a
well-formed `[]` for almost every input — on both the 12B and the 7B.

| extraction prompt | 12B | 7B |
|---|---|---|
| six keys (shipped before) | 1/5, usually the literal `[]` | 1/5 |
| four keys + explicit date rules | 6/6 | 6/6 |
| the same four keys at temperature 0.3 | 15/18 | 18/18 |
| the same four keys at temperature 0.0 | 18/18 | 18/18 |

So the model is asked for four keys — `content`, `category`, `is_episodic`,
`event_date` — and `confidence` and `decay_rate` are computed in Python
instead of asked for. Every extra key is another thing the model can get
wrong. The extractor also runs greedy (temperature 0.0): it is bookkeeping,
not writing, and at 0.3 the role-play model drops facts.

Two date rules were needed. The model resolves "last March" to **2023** when
the year is not spelled out, so the prompt now says "that month of *this*
year, for example 2026-03-01, NOT an earlier year". That fixed it on both
models.

Then the bake-off (14 cases × 5 repetitions, `scripts/probe_extraction_bakeoff.py`)
found two more defects. Both were silent — a well-formed `[]` and nothing
else, so nothing looked broken:

| prompt | 12B | 7B |
|---|---|---|
| the four keys, old rules, old example | 40/70 | 65/70 |
| **the four keys, new rules, new example** | **70/70** | **70/70** |
| one fact per line, with an empty sentinel | 30/70 | 55/70 |

**It skipped opinions.** "I think AI art is overrated" came back empty. Asked
why, it said the statement "didn't share any personal information". An
opinion the user states *is* a fact about them, so the rules now say so and
the example shows one.

**It skipped the user's people.** "my son Max is in 4th grade" came back
empty; "my son Leo is in 4th grade" came back with the fact. The only
difference was the name — and the prompt's own example used the name "Max",
so the example was acting as a lexical attractor. The example now uses a
different name, and the rules say family, pets, work and opinions are in
scope.

The plain "one fact per line" ask was measured too, because prose is what a
role-play model is good at. It scored 30/70 — it invents a fact for small
talk — so the structured ask is the one that ships.

The reply is additionally constrained with Ollama's JSON-schema mode
(`"format"`), so it always parses. That guarantees the *shape* of the
answer; the *content* is the model's job, and the measurements above are
about the content.

## 6. The strict chat template

The GGUF embeds a Mistral-style template that **raises an exception** unless
the conversation alternates user/assistant after an optional leading system
message, and it **silently drops the system prompt** if the conversation ends
on an assistant turn. Ollama surfaces the first as an HTTP 400.

Confirmed live, not assumed:

```
[FAIL] unsanitised  -> HTTP 400 "After the optional system message,
                              conversation roles must alternate user/assistant..."
[PASS] sanitised    -> a normal in-character reply
```

`app/services/chat_messages.py` normalises the history before it reaches the
server: one system message, first; consecutive same-role turns merged;
starts and ends on a user turn; `None` content coerced to `""`.

All of the app's current call sites already conform, so the sanitiser is a
no-op for them (there is a test asserting exactly that). It is insurance
against the shapes nobody has traced yet.

## 7. The context window — "Something went wrong on my end"

The symptom was the user sending a voice message and getting *"Something went
wrong on my end"* back. The log said:

```
llm_chat_http_error status=400
Jinja Exception: After the optional system message, conversation roles must
alternate user/assistant/...
```

The sanitiser above was present and correct. It was never the bug — the roles
alternated perfectly. The prompt was simply **too long**, and the error message
points at the symptom rather than the cause: Ollama truncates an over-long
prompt, and if it drops an odd number of messages from the front the list
starts on an *assistant* turn, and only then does the alternation check fail.

Measured (`scripts/probe_chat_template3.py`):

| prompt | tokens | result |
|---|---|---|
| history only, 50 turns, no system message | 7,831 | 200 ✓ |
| persona (6,651 chars) + 50 turns | 9,504 | **400 ✗** |
| persona + 40 turns | 7,973 | 200 ✓ |
| `'x' × 2,000` + 50 turns | ~9,100 | **400 ✗** |
| persona + 50 turns, `num_ctx 16384` | 9,504 | 200 ✓ |

The window is `num_ctx 8192` (`backend/models/rocinnante.Modelfile`). The
failing turn carried a 6,651-char persona prompt, a 961-char search context and
50 turns of history — 43,205 characters, 9,504 tokens.

Token density (`scripts/probe_token_estimate.py`):

| text | chars | tokens | chars/token |
|---|---|---|---|
| persona prompt | 6,651 | 1,673 | 3.975 |
| 50-turn history | 36,593 | 7,831 | 4.672 |

plus ~6 tokens per message for the template's `[INST]` / `[/INST]` / eos
markers.

### The fix

`app/services/context_budget.py` estimates the prompt and drops the oldest
**whole** turns until it fits. Whole turns only, so the alternation the
template insists on always survives.

Three numbers make it safe:

- **`CHARS_PER_TOKEN = 3.5`** — below the measured 3.975 for prose, so the
  estimate over-counts. Over-counting costs a few turns of history;
  under-counting costs the whole turn.
- **`SAFETY_MARGIN_TOKENS = 512`** — room for the 200-token reply and the
  template's markers.
- **The window is discovered, not hard-coded.** `OllamaClient.context_length()`
  reads `num_ctx` out of Ollama's own `/api/show`, so it always matches the
  model that is actually loaded. `ollama_context_tokens` is only the fallback
  for when Ollama cannot be reached.

The HTTP 400 is also translated into a `ContextWindowExceeded` exception, and
the chat path retries up to three times, dropping a quarter of the history each
time. If the estimate is ever wrong, a turn degrades into a shorter
conversation instead of dying.

### Verified against the real conversation

`scripts/probe_context_trim.py` replays the live persona prompt and the live
history from the database — the exact turn that failed:

```
persona = 6651 chars | history = 50 turns / 36559 chars | window = 8192 tokens

A) the UNTRIMMED prompt -- this is what the user hit:
   persona + all history                        -> HTTP 400
B) the TRIMMED prompt -- what the fix sends:
      kept 23/50 turns, estimated prompt = 7306 tokens (limit 8192)
   persona + trimmed history                    -> HTTP 200
      prompt_tokens=5182 eval_tokens=8
```

The estimate (7,306) sits above the measured prompt (5,182) — over-counting,
the safe direction, at the cost of roughly nine turns of history.

**Synthetic filler cannot prove this.** Repeated phrases tokenise at ~5.3
chars/token and quietly fit inside the window. The first version of the
standing check used filler text and reported a false failure — the untrimmed
prompt came in at 8,159 tokens and fit. The check now reads the real
conversation out of the database, so it fails for the real reason.

## 8. The GPU arbiter

`app/services/gpu_arbiter.py` owns the swap.

```
chat turn:   acquire_llm()   → ComfyUI releases SDXL (only if the model
                               is not already resident — a no-op otherwise)
image turn:  acquire_images() → Ollama drops the model
             release_images() → ComfyUI releases SDXL, and the model is
                               warmed back up in the background
```

Two details that are easy to get wrong:

**The release has to be waited for.** ComfyUI returns from `POST /free`
before PyTorch has released the memory, and Ollama returns from the unload
before the runner has dropped the weights. If the next load starts too early
it either fails with an out-of-memory error or silently offloads the model to
system RAM — which looks like a hardware problem rather than a race. So the
arbiter waits on observable state: ComfyUI's own `torch_vram_total` (6.34 GiB
→ 0.03 GiB) and Ollama's `/api/ps`.

**How long the release takes was measured, not guessed**
(`scripts/probe_comfyui_release.py`):

| release | pool actually drops after |
|---|---|
| `unload_models` + `free_memory`, SDXL warm | 2.6–3.5 s |
| `unload_models` + `free_memory`, SDXL cold from disk | up to 67 s |
| `free_memory` only | 1.7 s |
| already released | 0.3 s |

The first probe run measured 67 s and it looked like `unload_models` was
slow. It was not: that run's SDXL checkpoint had just been faulted in from
disk, and evicting it again was the slow part. With the checkpoint warm the
release is ~3 s in every configuration. The first photo request after a
container start is the cold one, so the arbiter's wait budget is 120 s — a
30 s budget expired in the middle of the cold release and left the arbiter
believing SDXL still held the card.

**The photo reply does not wait for the model to come back.** A photo request
swaps SDXL onto the card, and the role-play model has to be loaded again
(~15 s) before anything else can use it. Holding the reply for that is a
poor trade, so after a photo the memory extraction is deferred to a
background task with its own database session; without a photo the model is
already resident, the extraction costs about a second, and it stays inline so
the next turn sees the memory it just produced.

**ComfyUI's `vram_free` is not a usable signal.** On Windows/WDDM it
under-reports another container's allocation: it showed 9.3 GiB "free" at a
moment when `nvidia-smi` showed 1.2 GiB free. The host's `nvidia-smi` is the
ground truth and it is not reachable from inside the container.

**The lock covers the whole slot**, not just the acquire and the release.
Holding it only for those two lets a chat turn and an image generation run
at once, both trying to put a model on a card that cannot hold two. (A test
caught this.)

## 9. What ships

| file | what |
|---|---|
| `backend/app/services/gpu_arbiter.py` | the swap between the model and SDXL |
| `backend/app/services/chat_messages.py` | strict-template sanitiser |
| `backend/app/services/context_budget.py` | the prompt estimate and the history trim (§7) |
| `backend/models/rocinnante.Modelfile` | the model recipe (context, sampling) |
| `backend/app/services/llm.py` | `utility_model`, sanitising on every chat call, JSON-schema mode, `context_length()` |
| `backend/app/core/config.py` | `ollama_llm_model`, `ollama_utility_model`, `ollama_context_tokens` |
| `backend/app/services/memory_dedupe.py` | the stricter verdict prompt |
| `backend/app/services/persona.py` | the four-key extraction prompt, and the derived fields |
| `docker-compose.yml` | KV cache type, flash attention, keep-alive, the model import |

### Configuration

```
OLLAMA_LLM_MODEL=rocinnante          # the role-play model
OLLAMA_UTILITY_MODEL=rocinnante      # same model — see §5
GPU_ARBITER_STRATEGY=handoff         # handoff | keep
```

### Harnesses

| script | what it measures |
|---|---|
| `scripts/probe_rocinnante.py` | model presence, VRAM cost, throughput, the template failure, persona fidelity |
| `scripts/bench_rocinnante.py` | cold vs warm, prompt eval vs generation rate |
| `scripts/probe_model_coexistence.py` | whether the two models can share the card (§5) |
| `scripts/probe_dedupe_quality.py` | dedupe accuracy, both models, head to head |
| `scripts/probe_dedupe_prompt.py` | the prompt candidates, scored |
| `scripts/verify_rp_model.py` | the standing end-to-end check |
| `scripts/probe_utility_quality.py` | the utility tasks against the role-play model |
| `scripts/probe_extraction_bakeoff.py` | the extraction prompt candidates, 14 cases × 5 reps (§5) |
| `scripts/probe_extraction_shipped.py` | the same cases through the **shipped** service, not a copy |
| `scripts/probe_comfyui_release.py` | how long ComfyUI actually takes to release SDXL (§8) |
| `scripts/probe_chat_template3.py` | bisects the 400: is it the context window? (§7) |
| `scripts/probe_token_estimate.py` | the token density of the real prompt and history (§7) |
| `scripts/probe_context_trim.py` | replays the real failing turn, trimmed and untrimmed (§7) |

## 10. Open items

- **MiniMax is still out of credit** (error 1008), so the cloud voice is
  silent and the local Kokoro voice is what actually speaks. That is
  account-side, not code.
- The **chat-mode=raw** path deliberately sends no system prompt, so the model
  answers as itself — with this model, "Hello! I'm Claude, an AI assistant."
  That is the model's base behaviour, not a bug, but it is worth knowing
  before switching to raw mode.
- The role-play model **cannot be resident at the same time as SDXL**, so a
  photo request costs one model reload. The background warm-up overlaps it
  with the user's typing time, but it is not free.
