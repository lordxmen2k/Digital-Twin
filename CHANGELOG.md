# Changelog

All notable changes to the Digital Twin project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.1.0] - 2026-09-06 — Image features

Adds image generation (text-to-image) and image understanding (vision)
to the twin. Same MiniMax API key as TTS, no extra local models, no
extra VRAM.

### Added
- **Image generation** via MiniMax image-01 (`app/services/image_gen.py`):
  Send a photo request to the bot ("send me a picture of the beach" or
  `/image a sunset`) and the twin generates and sends back an image.
  Aspect ratio auto-picked from request (portrait → 3:4, landscape → 16:9,
  default 1:1). LLM rewrites your casual request into a detailed image
  prompt for better results.
- **Image understanding** via MiniMax-VL-01 (`app/services/image_understand.py`):
  Send a photo to the bot. The VLM describes it in a natural,
  conversational way, and the twin reacts in character with text
  (no voice TTS for photo replies — keeps it snappy and free).
- **`/image <description>` command**: explicit image generation. Useful
  when you want a picture but the auto-trigger doesn't catch it.
- **Image gallery** (`GET /api/images`, `GET /api/images/{id}/file`,
  `DELETE /api/images/{id}`): every generated image is saved to
  `data/generated_images/` and indexed in the new `generated_images`
  table. Browse, re-download, or delete from the web UI.
- **`GeneratedImage` model + migration** (`20260906_0001`): tracks prompt,
  user request, aspect ratio, size, file path, generation duration,
  optional reference image (for future I2I), and Telegram message ID.
- **Image trigger detection** (regex heuristic in `twin.py`): catches
  obvious image requests like "send me a pic" / "draw me a sunset" /
  "/image a cat" without burning an LLM call. 12 true positives, 8 true
  negatives verified offline.
- **Smart aspect ratio picker** (`TwinService._pick_aspect_ratio`):
  "selfie" → 3:4, "beach/scene/view" → 16:9, "story" → 9:16, else 1:1.
- **LLM-powered prompt builder** (`TwinService._build_image_prompt`):
  rewrites "send me a picture of the beach" into a 60-word image
  prompt with subject, lighting, style, and composition. Falls back to
  the raw request if the LLM call fails.
- **Image service status** in `/api/services/status` and `/status` page:
  reports "image_generation" and "image_understanding" health alongside
  TTS.
- **Smoke tests** for image services (`tests/test_image_services.py`):
  13 unit tests covering prompt validation, aspect ratio validation,
  API key checks, success paths (mocked), and trigger heuristics. All
  run offline — no real API calls.

### Changed
- **`/help` text in bot** now documents the image features
- **`TwinService` constructor** accepts optional `image_gen` and
  `image_understand` services (backwards-compatible — if None, image
  features gracefully degrade to "feature unavailable")
- **`TwinReply` dataclass** now has `generated_image`, `image_description`,
  and `user_image_bytes` fields (all optional)
- **Bot text handler** now sends a photo reply if the turn included a
  generated image (instead of voice)
- **Bot photo handler** added — `_on_photo()` handles inbound images
- **`start_dev.sh`** no changes — image services auto-initialize on
  app startup, log a warning if API key is missing
- **`.env.example`** documents new image env vars (all optional,
  defaults work)

### Cost
- Image generation: ~$0.04 per image (1024x1024)
- Image understanding: ~$0.01-0.03 per call
- Daily limits: 20 image-gen, 100 vision (configurable)
- Solo use (~5 images/day): ~$5-6/month added

### Known limits
- Generated images are NOT consistent across calls (MiniMax image-01
  doesn't support character consistency yet — that's the I2I reference
  feature, parked for v1.2)
- Vision is cloud-only (MiniMax-VL-01) — no local fallback. If the
  MiniMax API is down, photo messages get a "couldn't process" error
- Generated images aren't auto-added to memory yet (parked for v1.2)

### Backwards-compat
- Existing users keep all their v1.0.0 data
- New migration adds a single table (`generated_images`) — non-destructive
- Bot can be deployed without `MINIMAX_API_KEY` configured for image
  features; voice still works (the v1.0.0 TTS path)

## [1.0.0] - 2026-09-05 — MVP

The first production-quality release. A user can install, run, complete
onboarding, talk to their twin, and manage settings without any
code-level debugging.

### Added
- **Authentication**: Email + password signup/login with JWT in HttpOnly cookies
  (1-day access, 30-day refresh). `GET /api/auth/me` for current user info.
- **Onboarding-first flow**: 5-round questionnaire → voice picker → optional
  Telegram linking → "Save your twin" account creation → dashboard.
- **Settings dashboard** (`/settings`): Overview cards for twin status, account,
  and data export. Replaces direct deep-linking.
- **Profile settings** (`/settings/profile`): Edit display name, link Telegram
  with onboarding instructions, view account details, danger zone for account
  deletion.
- **Persona settings** (`/settings/persona`): Editable summary (textarea) +
  editable traits (label + value pills, including complex object traits as
  JSON). Manual "Regenerate" button with confirmation dialog. Dirty-answers
  banner when answers change.
- **Voice settings** (`/settings/voice`): Voice picker with sample playback,
  shows current voice.
- **Memories settings** (`/settings/memories`): List with category filters,
  delete (forget) any memory.
- **Conversations settings** (`/settings/conversations`): List of past chats,
  view transcripts, delete conversations.
- **Telegram bot integration**: Voice and text messages in, voice replies
  out. Polling mode for local dev, webhook mode for production.
- **Help page** (`/help`): Comprehensive step-by-step setup guide including
  how to install Telegram, find your user ID, link your bot, and use the
  web dashboard. Aimed at non-technical users.
- **Privacy page** (`/privacy`): Plain-English explanation of what data is
  stored, what leaves your computer (only MiniMax TTS), and your rights.
- **Status page** (`/status`): Live health check of all services
  (Ollama, SearXNG, MiniMax TTS, Whisper, Telegram). Auto-refreshes every 30s.
- **Data export** (`GET /api/me/export`): JSON snapshot of all user data
  including user, twin, conversations, turns, memories, voice profiles.
- **Account deletion** (`DELETE /api/me`): Hard delete with CASCADE. Double
  confirmation in UI.
- **Alembic migrations**: Schema is now version-tracked. `python -m app.db.migrate`
  CLI for upgrade/downgrade/stamp/revision. Old v0.5.x DBs use `stamp` to
  adopt migrations.
- **Friendly API errors** (`frontend/app/api-client.ts`): `ApiError` class
  with human-readable messages per HTTP status. Replaces "Failed to Fetch"
  with "Couldn't reach the server. Is it running on port 8000?".
- **Mobile responsive**: Settings sidebar becomes horizontal scroll on
  mobile. Touch-friendly tap targets. iOS zoom prevention.
- **End-to-end smoke test** (`tests/test_smoke.py`): 10 tests covering the
  full happy path. Catches the "missing import" class of bug forever.
- **Apache 2.0 license file** (`LICENSE`): Standard Apache boilerplate,
  Copyright 2026 Tico Internet LLC.
- **MVP spec** (`docs/MVP_SPEC.md`): 17 phases of build order, definition
  of done, cut list of features NOT in MVP.
- **Migration runbook** (`backend/MIGRATIONS.md`): How to use Alembic,
  common workflows for adding migrations.
- **Versioned zips**: Every release is a `twin_project-vX.Y.Z.zip`. UI shows
  the version in the top nav. `bash /workspace/scripts/build_zip.sh` to
  build.

### Changed
- Database schema is now Alembic-managed. Old `init_db()` runtime schema
  creation is deprecated (still runs at startup to enable pgvector, but
  doesn't touch tables).
- All `api()` calls in frontend now go through the shared `api-client.ts`
  for consistent error handling.
- Frontend settings pages use manual save buttons (no autosave on
  answers) to prevent the dirty-answers banner from spamming on every
  keystroke.
- `POST /api/auth/login` and `POST /api/auth/signup` use a single shared
  cookie set helper.
- Backend `init_db()` no longer creates tables. Tables are managed by
  Alembic.
- `JWT_SECRET` is now a hard requirement in production (no `CHANGE_ME`
  placeholder accepted; env loader logs a warning if it's the default).

### Security
- All API endpoints (except `/api/auth/*`, `/api/onboarding/*`, `/health`,
  `/api/services/status`, `/privacy`, `/status`) require a valid JWT cookie.
- Refresh tokens are stored hashed in the DB. Logging out revokes the
  specific refresh token used.
- Passwords are hashed with bcrypt (12 rounds). 72-byte password limit
  handled defensively (truncate, not error).
- SQLAlchemy `selectinload` used for `user.twin` to avoid lazy-load
  errors in async context.

### Removed
- passlib (had incompatibility with bcrypt 4.x). Replaced with direct
  bcrypt usage.
- Schema-creating `init_db()` body (moved to Alembic).
- "Test a real conversation" CLI script (was a hack; not needed in MVP).

## [0.5.x] - 2026-08/09 - Pre-MVP

Initial prototype. Working but with many rough edges. See git history
for the full progression. Key milestones:

- 0.4.0: Initial auth + settings (with bugs)
- 0.5.0: Auth fixes, /help page, editable persona
- 0.5.1: Removed personal info from shipped files
- 0.5.2-0.5.9: Persona editor refinements (pills, dirty-answers banner,
  manual save button)

Pre-0.4.0 versions are not tracked.

---

## Versioning

This project uses [Semantic Versioning](https://semver.org/):
- MAJOR: breaking changes
- MINOR: new features, backwards-compatible
- PATCH: bug fixes

## How to upgrade

Within the 1.x line, all upgrades are backwards-compatible. To upgrade
from any previous 1.x:

```bash
cd /path/to/twin_project
git pull
bash scripts/start_dev.sh
```

The Alembic migration will run automatically on backend startup.
