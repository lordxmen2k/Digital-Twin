# Twin v2.x — Look & Video Feature Spec

**Branch:** `feature/look-and-video`
**Status:** Draft, awaiting user approval
**Target version:** v2.1.0 (look) + v2.2.0 (video)
**Date:** 2026-09-06

---

## Core Judgment

The current twin (v1.2.0) has text, voice input, voice output, and ad-hoc image generation. What it lacks is **a persistent visual identity**. Every image it sends is a one-off — different face, different vibe, no continuity with the previous image. This breaks the "best friend you actually know what they look like" mental model the product is going for.

This spec adds two features in two versions:

- **v2.1.0 — Look.** User picks a face/look during onboarding (or any time in settings). The twin stores a canonical reference image. Every future image generation uses that reference as a `subject_reference`, so the twin looks like the same person across scenes, outfits, and days. No user-uploaded photos: the look is generated, not provided.
- **v2.2.0 — Video.** A second tier of output. No generative video model — we stitch 3-7 look-consistent stills into a short clip (10-30s) with crossfades + zoom-pan + voiceover narration. The "AI influencer" pattern: a day-in-the-life, scheduled at 8am, plus an on-demand `/video` command.

Everything is local-first, voice-first, opt-in, and reversible. The user can change their look, turn off video entirely, and wipe their canonical reference at any time.

---

## Decisions Locked

1. **Look = generated, not uploaded.** The user describes/picks the look, the model generates a canonical face, that becomes the reference for everything else. No photo upload. (User constraint, plus avoids the entire deepfake-consent surface.)
2. **Look persistence = MiniMax `subject_reference`.** MiniMax's image-01 model supports character-consistency via the `subject_reference` field with `type: "character"`. We already call the API; this is a parameter, not a new dependency.
3. **Video = still slideshow + ffmpeg, no GPU.** Photos with crossfade + zoom-pan + voiceover narration. Ships fast, runs anywhere, no extra model cost. Talking-head lip-sync is parked to v2.3+ as a known upgrade.
4. **Narration = scheduled + on-demand, both.** Scheduled "day in the life" at user's chosen time (default 8am local) + on-demand `/video <scene>` command. Both honor the same look reference.
5. **Look is reversible.** The user can regenerate the look at any time. Old reference is archived, not deleted, for 30 days in case they want to revert.
6. **No image upload from user.** Per the user's explicit constraint. Future possibility noted, not in this spec.
7. **Twins look distinct per user.** Each user's canonical reference is private to that user. No shared/preset looks. The "preset look" feature (e.g., "give me a stock twin") is parked to v-endgame per the existing product principle that the twin is uniquely the user's.

---

## v2.1.0 — Look

### 1. Onboarding extension

A new step in the existing 5-step onboarding wizard:

**Step 6: "What do I look like?"**
- User picks from 3 short lists:
  - **Gender presentation:** woman, man, non-binary
  - **Age range:** 18-24, 25-34, 35-44, 45-54, 55+
  - **Style vibe:** 6 options (e.g., "casual and warm", "polished and professional", "creative and a little weird", "athletic and outdoorsy", "classic and understated", "bold and expressive")
- Optional: a free-text "anything else?" field (capped at 200 chars) for hair color, distinguishing features, etc.
- The wizard builds a natural-language prompt from these picks: *"a 28-year-old woman with a casual and warm style, natural brown hair, soft smile, real-person photograph, 3:4 portrait"*
- We call `image_gen.generate(prompt, n=4)` to produce 4 candidate faces
- The 4 candidates are sent to the user as a Telegram photo grid (2x2) with inline buttons: `Pick A / Pick B / Pick C / Pick D / Generate new set`
- On pick: the chosen image becomes the canonical reference, saved to `data/twin_looks/<user_id>/canonical.png`
- If user picks "Generate new set", we run again with `seed=` variation

**Acceptance criteria:**
- User can complete Step 6 in under 90 seconds
- All 4 candidates are visibly different people (verified by inspecting generation log)
- The chosen image is recognizable as the same person in the next 3 image generations (verified by visual inspection during dev)

### 2. Data model changes

New columns on the `twins` table (one Alembic migration):

```python
# v2.1: visual identity
look_canonical_path: Mapped[str | None] = mapped_column(String(500))  # path to canonical face image
look_style_prompt: Mapped[str | None] = mapped_column(Text)  # the prompt that generated it
look_generation_seed: Mapped[int | None] = mapped_column(BigInteger)  # for reproducibility
look_chosen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
look_archived_paths: Mapped[list[str]] = mapped_column(JSONB, default=list)  # prior looks, 30-day retention
```

New table `twin_look_assets` (separate from the canonical image for cleanup/auditing):

```python
class TwinLookAsset(Base):
    """Every face image ever considered the user's twin's look.
    Used for rollback (30-day window) and audit."""
    __tablename__ = "twin_look_assets"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    is_canonical: Mapped[bool] = mapped_column(Boolean, default=False)
    file_path: Mapped[str] = mapped_column(String(500))
    style_prompt: Mapped[str] = mapped_column(Text)
    generation_seed: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 30-day soft delete
    chosen_from_grid: Mapped[bool] = mapped_column(Boolean, default=False)  # was this the one the user picked?
```

### 3. Image generation pipeline change

The current `image_gen.generate()` already supports `reference_image_bytes`. The change is upstream of it:

In `twin.py:_wants_image()` and the image-trigger paths:
- After deciding we want an image, before calling `image_gen.generate()`:
  1. Look up `twin.look_canonical_path` for the user
  2. If it exists, read the bytes
  3. Pass them as `reference_image_bytes` to `image_gen.generate()`
- The aspect-ratio picker and prompt builder get one extra line: "preserve the subject's face and identity exactly" (only added when a reference is present)

**Settings page:** `/settings/look` shows the current canonical image + a "Regenerate" button that re-runs the 4-candidate grid flow. Archives the old canonical (soft delete, 30 days).

### 4. Telegram bot changes

- New inline keyboard handler `look_pick:<a|b|c|d>`, `look_regen`
- New command `/look` — shows current canonical + regenerate button (alias of settings page on Telegram)
- New onboarding wizard step (front-end change in `frontend/app/onboarding/page.tsx`)
- Existing image flow (text triggers, `/image` command) gets the look automatically with no user-facing change

### 5. Settings page changes

- New page `/settings/look`
- Shows the current canonical at large size
- "Generate new look" button → triggers the same 4-candidate grid flow as onboarding
- "Reset to default" → archives current, leaves canonical empty (twin becomes voice-only-without-visual until they pick again)
- Ethics disclosure at the top: "The images are AI-generated and do not depict a real person. The look you choose is private to your account."

### 6. What does NOT change

- Voice pipeline (TTS, ASR) — untouched
- Memory, persona, learning loop — untouched
- Image understanding (analyzing photos the user sends) — untouched
- The text-to-image call signature is unchanged: same prompt, same aspect ratio, same response handling. The only delta is a new optional `reference_image_bytes` arg we now populate.

### 7. Ethical / disclosure requirements

- Every image the twin sends in v2.1+ includes a small caption tag: "_AI-generated image of your twin's look_" — this is rendered in the existing caption footer where the aspect-ratio/duration already shows.
- `ETHICS.md` (new file in repo root) states:
  - The twin's images are AI-generated. They do not depict a real person.
  - The "look" the user picks is a visual style anchor for image generation, not a representation of a real individual.
  - All canonical reference images are stored locally on the user's machine. They are never sent to third parties except the image-generation API call (MiniMax).
  - The user can wipe their canonical look at any time, which immediately stops using it in future generations.

---

## v2.2.0 — Video

### 1. What "video" means in v2.2.0

A short clip (10-30s) composed of:
- 3-7 still images of the twin in different scenes / moments, generated via `image_gen.generate()` with the look reference
- 1 audio narration track, generated via the existing TTS service
- 1 background music track (optional, very subtle — a single ambient track from a small library)
- Stitched with ffmpeg:
  - Each still gets a 2-4 second duration
  - Crossfade transitions (0.5s)
  - Slow zoom-pan (Ken Burns effect) on each still
  - Audio narration laid on top at -3dB
  - Optional music at -18dB
- Output: MP4, 9:16 vertical (matches Instagram/TikTok format), 720x1280

This is the "AI influencer slideshow" pattern. It works because the look-reference keeps the same face across all the stills, so the result feels like a continuous person, not 7 random photos.

### 2. Two trigger paths

**Path A: Scheduled daily story ("day in the life")**
- User sets a time in settings (default 08:00 local)
- Every day at that time, a cron-like task wakes up and:
  1. Generates a short narration script via the twin's LLM context (what she's been "doing", what she's "thinking about", what the user mentioned recently)
  2. Generates 4-6 stills matching scenes described in the script
  3. Synthesizes narration audio
  4. Stitches video
  5. Sends to the user via Telegram with a caption like "☀️ Good morning! Here's your daily story."
- If the user is offline / has notifications off, the video is generated and saved, surfaced next time they message
- **User can disable** in settings: "Daily video stories" → off

**Path B: On-demand `/video`**
- `/video <scene description>` — same as `/image` but the output is a video clip
- `/video beach day` → 4 stills of the twin at the beach, narrated in her voice
- If no scene is given, `/video` shows the same help as `/image`

### 3. Data model

No new tables. Reuses:
- `generated_images` (each still is a `GeneratedImage` row, with a new nullable `parent_video_id` column to group stills that belong to the same video)
- Add `videos` table for the assembled output:

```python
class TwinVideo(Base):
    """A short video clip assembled from generated stills + narration."""
    __tablename__ = "twin_videos"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(20))  # "scheduled" | "on_demand"
    narration_text: Mapped[str] = mapped_column(Text)
    narration_audio_path: Mapped[str] = mapped_column(String(500))
    video_path: Mapped[str] = mapped_column(String(500))  # the final MP4
    duration_s: Mapped[float] = mapped_column(Float)
    aspect_ratio: Mapped[str] = mapped_column(String(10), default="9:16")
    file_size_bytes: Mapped[int] = mapped_column(Integer)
    # Still images that compose this video (FK to generated_images)
    still_image_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # Telegram delivery
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    # Status
    status: Mapped[str] = mapped_column(String(20), default="generating")  # generating | ready | failed
    error: Mapped[str | None] = mapped_column(Text)
```

### 4. Video service

New service `backend/app/services/video.py`:

```python
class VideoService:
    """Assemble a video from stills + narration."""

    async def create_video(
        self,
        stills: list[GeneratedImage],       # 3-7 GeneratedImage objects (already on disk)
        narration_text: str,
        narration_audio: bytes,             # MP3 from TTS
        output_path: Path,
        aspect_ratio: str = "9:16",
        music_path: Path | None = None,
        still_duration_s: float = 3.0,
    ) -> Path:
        # Use ffmpeg to:
        # 1. Create individual still clips (each still, with Ken Burns zoom-pan)
        # 2. Crossfade them together
        # 3. Mix narration audio (+ optional music)
        # 4. Output MP4
        ...
```

The ffmpeg invocation is a single command pipeline (one `subprocess.run`, async via `asyncio.to_thread`). Skeleton:

```bash
ffmpeg \
  -loop 1 -t 3 -i still_01.png \
  -loop 1 -t 3 -i still_02.png \
  -loop 1 -t 3 -i still_03.png \
  -loop 1 -t 3 -i still_04.png \
  -i narration.mp3 \
  -filter_complex "
    [0:v]zoompan=z='min(zoom+0.0015,1.15)':d=90:s=720x1280,format=yuv420p[v0];
    [1:v]zoompan=z='min(zoom+0.0015,1.15)':d=90:s=720x1280,format=yuv420p[v1];
    [2:v]zoompan=z='min(zoom+0.0015,1.15)':d=90:s=720x128p[v2];
    [3:v]zoompan=z='min(zoom+0.0015,1.15)':d=90:s=720x1280,format=yuv420p[v3];
    [v0][v1][v2][v3]xfade=transition=fade:duration=0.5:offset=2.5,xfade=...,
    [4:a]volume=0.7[a]
  " \
  -map "[v]" -map "[a]" -c:v libx264 -c:a aac -shortest output.mp4
```

Music: 1 royalty-free ambient track in `data/music/ambient_loop.mp3`, mixed at -18dB. Optional, user-toggleable in settings.

### 5. Narration script

The narration is generated by the LLM in the twin's voice. The prompt template:

```
You're making a 30-second video diary entry. The viewer is your friend. 
Talk like you're narrating a slice of your day. Mention 1-2 specific things
you've been doing or thinking. Keep it under 80 words. Don't open with "hey 
guys" or "what's up" — open with where you are or what just happened.
```

For the scheduled daily story, the script is seeded with the last 3 conversation topics so the "day in the life" feels tied to the actual relationship. For on-demand, the script is the user's scene description rewritten in the twin's voice.

### 6. Settings changes

- `Settings → Twin → Daily video` toggle (on by default, default time 08:00)
- `Settings → Twin → Daily video time` (time picker)
- `Settings → Look` page also gets a "Preview as video" button that runs an ad-hoc 3-still / 12s video so the user can see what their look looks like in motion before committing

### 7. Ethics / cost / failure

- Video generation is more expensive (4-6 image calls + 1 TTS call + ffmpeg). Estimated cost: ~$0.30 per minute of output.
- Free tier: 4 videos / month. Pro: 30 / month. Plus: unlimited.
- If image generation fails partway through (e.g., 2 of 4 stills fail), we ship the partial video with 2 stills and tell the user, rather than failing the whole thing.
- All videos include a 1s opening title card: "AI-generated · your twin" — so anyone seeing the video in a Telegram preview knows it's synthetic.

### 8. Scheduled task infrastructure

The daily story needs a scheduler. Two options:

- **APScheduler in-process** (the backend process is always running; just register a job per user). Pro: simple. Con: depends on the process not being restarted by a cron or the user.
- **Separate cron worker** (a small `cron_worker.py` that polls for "due" videos and runs them). Pro: robust to restarts. Con: more moving parts.

I recommend APScheduler in-process for v2.2.0, with a flag to swap to a worker if the user runs into scheduling issues. Defer the worker until we have evidence we need it.

---

## Backwards Compatibility

- Users on v1.2.0 who upgrade: no breaking changes. They get a new "Set up your twin's look" prompt in Telegram on next message. Optional.
- Existing `generated_images` rows (no look reference) continue to work — they were generated without a reference and the display is unchanged.
- The image-generation call signature gains a new optional kwarg; existing call sites are untouched.
- The orchestrator gains a new path; existing text/voice/photo paths are untouched.

---

## Out of Scope (Explicit)

- No avatar in real-time video (3D / talking-head) — that's a v2.3+ feature. v2.2 is slideshows.
- No music generation — we use a single royalty-free ambient track. v2.3+ could add per-video music gen.
- No video reply to user-sent videos — we don't accept incoming video in v2.2. Only send.
- No shared looks / preset twin library — every user's look is private.
- No image upload from user — explicitly cut, per user constraint.
- No multi-face reference (group shots with the twin + others) — v2.3+.

---

## Acceptance Criteria (v2.1.0)

- Onboarding completes with a chosen look in <90s
- The chosen look is recognizable as the same person across 5 different scene prompts ("at the beach", "at a coffee shop", "in the office", "hiking", "at a party")
- The same look is used automatically in the existing `/image` and text-trigger image flows without any user action
- Settings → Look page works: regenerate, reset, view
- ETHICS.md exists in the repo with the four required disclosures
- All existing tests pass; new tests cover: look generation, look selection persistence, reference-image injection into image gen, image gen output consistency (same prompt + same reference → visually similar)
- Discord-dark-pattern refusal list in `ETHICS.md` cross-references the v2.0 research

## Acceptance Criteria (v2.2.0)

- `/video beach day` returns a 10-30s MP4 with 3-7 stills, narration, crossfades, in under 60 seconds end-to-end
- Scheduled daily story fires at the user's chosen time without manual intervention
- Daily story honors the same look reference (visually consistent face across all stills)
- ffmpeg is in the system path; missing ffmpeg → clear error message + graceful degradation (still send the stills as a photo grid)
- All videos open with a 1s title card
- ETHICS.md updated with the video-specific disclosures (synthetic, on-device, deletable)

---

## Open Questions for User

1. **Telegram upload limit.** Telegram bot API caps outgoing video at 50MB. Our 720x1280 30s clips at moderate bitrate will land at 5-15MB. OK. But if the user requests "long video" (60s+), we may need to split. Confirm: cap at 30s for now, allow 60s in v2.3?
2. **Music track.** Can I include a single royalty-free ambient loop in the repo (or a configurable path in `.env`)? Or do you want zero music for v2.2?
3. **Video caption / disclosure.** "AI-generated · your twin" title card, plus a one-line caption under the video. Is the wording right? The Character.AI / Replika disclosure debate is ongoing — I want a label that's truthful without being scary.
4. **Look regeneration cooldown.** If the user hates the look and wants to regenerate, should we cap it (e.g., max 3 regenerations per day, to limit API spend)? Or unlimited?
5. **Onboarding default.** Should new users see the look step, or should the twin default to no-look (voice-only) until they visit `/settings/look`? I lean toward "show it in onboarding, optional" but I want your call.

---

## Next Steps

Once you approve:
1. Branch already created: `feature/look-and-video`
2. Write Alembic migration `20260907_0003_look_and_video.py` for `twin_look_assets` + `twin_videos` + the new columns on `twins`
3. Build `services/look.py` (canonical image generation + grid selection flow)
4. Build `services/video.py` (ffmpeg assembly)
5. Wire the orchestrator: `_wants_image` paths now also load the look reference
6. Frontend: Step 6 in onboarding, `/settings/look` page
7. Bot: new commands (`/look`, `/video`), new callback handlers
8. ETHICS.md (write this FIRST so we don't ship the feature without it)
9. Tests: unit tests for look service, integration test for image-gen-with-reference, smoke test for video assembly
10. Tag v2.1.0 + v2.2.0, push to GitHub, build zip

Tell me your answers to the 5 open questions and I'll start cutting.
