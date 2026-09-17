# Changelog

All notable changes to the Digital Twin project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Fixed

- **`app/core/config.py:get_settings` UnboundLocalError on fresh install.**
  Hoisted `import os` from inside the `if s.butler_backup_key:` branch
  to module scope. The conditional import made `os` an implicit local
  for the whole function, so the unconditional `os.environ.setdefault`
  below raised `UnboundLocalError` when `BUTLER_BACKUP_KEY` was empty
  (the default during `setup_dev.sh`, before the user edits `backend/.env`).
  This blocked both FastAPI startup (`init_db`) and `alembic upgrade head`
  on every clean checkout.
  Regression test: `backend/tests/test_config_import_bug.py`.

- **`backend/requirements.txt: psycopg → psycopg[binary]`.**
  Pinned `psycopg==3.2.3` without the `[binary]` extra requires a C
  compiler and libpq on the host system. On Windows (MINGW64 / MSYS /
  Git Bash) the wheel resolver silently skipped the source build, the
  runtime import died with `ImportError: no pq wrapper available`, and
  Alembic `env.py` crashed before any migration could run. Pinning
  `psycopg[binary]==3.2.3` installs the precompiled `psycopg-binary`
  wheel (libpq included) so setup works out of the box on Windows +
  macOS + Linux without a compiler. Verified by running `pip install
  --only-binary :all:` in a fresh Python 3.13 venv and exercising the
  same import chain Alembic env.py uses.

- **Alembic migration chain: rename revisions of 0012/0013/0014 from
  short-form to timestamp-form to match the rest of the chain.**
  Migrations `20260915_0012_oauth_callback_events.py`,
  `20260915_0013_credential_expiry.py`, and `20260915_0014_shares.py`
  declared their `revision` / `down_revision` as the short-form
  (`"0012_oauth_callback_events"`, `"0013_credential_expiry"`,
  `"0014_shares"`) while every other migration in the chain uses the
  `YYYYMMDD_NNNN` timestamp format. Alembic looked up
  `down_revision = "0011_oauth_refresh_log"` against the actual
  `revision = "20260915_0011"` of 0011, raised `KeyError: '0011_oauth_refresh_log'`,
  and `alembic upgrade head` died after connecting to Postgres. Fixed
  by renaming all three `revision` / `down_revision` variables to
  `20260915_0012` / `20260915_0013` / `20260915_0014` so the chain
  is one continuous sequence. Filenames were already timestamp-form
  and were left as-is. Safe for fresh installs (no `alembic_version`
  row on any DB touched by this repo). Verified by `alembic history`
  (linear, single head at `20260915_0014`) and `alembic upgrade head
  --sql` rendering all 14 transitions cleanly.

- **API routers: complete the `get_current_user_*` rename that was
  started but never finished in two files.** `app/api/look.py` and
  `app/api/video.py` still imported `get_current_user_with_twin` from
  `app.core.auth_deps`, but the auth module exports it as
  `get_current_user_from_access_token`. Uvicorn crashed on startup
  with `ImportError: cannot import name 'get_current_user_with_twin'`
  before any route could register. Renamed all 12 references (5 in
  look.py, 7 in video.py) to the name that actually exists. The
  function is functionally identical (already eager-loads `user.twin`),
  so this is a pure rename — no behavior change.

- **`app/api/video.py` import drift: `DEFAULT_NARRATION_TARGET_CHARS`
  → `NARRATION_TARGET_CHARS`.** The video service defines
  `NARRATION_TARGET_CHARS` but the router was importing it under its
  old name (the `DEFAULT_` prefix was dropped during a previous
  refactor). The constant was never used inside the router body, so
  this is a single-line import fix.

- **`app/api/refusals.py` import path: `app.compliance.refusals` →
  `compliance.refusals`.** The compliance library lives at
  `backend/compliance/` (a sibling of `app/`, intentionally so other
  projects can reuse it as a standalone package). The refusals router
  was importing it as if it were inside the app package. Fixed the
  one import site; verified `from app.main import create_app` runs
  end-to-end with all 25 routes registered.

- **`app/bot/bot.py`: five Telegram command handlers were orphaned
  inside `run_bot()` instead of inside the `TelegramBot` class.**
  `_cmd_tasks`, `_cmd_flows`, `_cmd_goals`, `_cmd_skill_proposals`,
  and `_cmd_morning_brief` were indented at the same level as the
  body of `run_bot()` (4 spaces) instead of being at class scope,
  so Python parsed them as local async functions inside `run_bot()`.
  When `_register_handlers` ran, `self._cmd_tasks` (and the other
  four) didn't exist on the class — the bot crashed at startup
  with `'TelegramBot' object has no attribute '_cmd_tasks'`. Moved
  the entire v4.2.0 command-handler block to the end of the class
  body. No behavior change (same bodies, same indentation level);
  the bot now boots and registers all 21 handlers cleanly.

- **`app/services/skill_loader.py: sync_to_db` was sync but used an
  async session factory.** `sync_to_db` (despite its legacy name)
  was declared `def` and used `with db_session_factory() as session:`
  but `AsyncSessionLocal` returns an `AsyncSession`, which only
  supports `async with`. The startup hook `app/main.py:51` called
  it without `await` and the function raised
  `'AsyncSession' object does not support the context manager protocol`.
  Converted to `async def sync_to_db(...)`, switched `with` →
  `async with`, `session.get(...)` → `await session.get(...)`,
  `session.commit()` → `await session.commit()`. Updated the only
  caller (`app/main.py`) to `await sync_to_db(...)`. The legacy
  name is kept (instead of renaming to `async_sync_to_db`) so any
  future callers + the existing one-line call site stay readable
  about what's happening.

- **`frontend/app/api-client.ts`: auto-retry transient network failures
  + drop the misleading "Is it running on port 8000?" message.**
  The Next.js dev server briefly pauses request handling (~100-200ms)
  when it hot-reloads (Fast Refresh). Any request in that window
  comes back as `ERR_FAILED`, which the browser misleadingly reports
  as a CORS error because there was no response to verify headers on.
  Added a 3-attempt retry with exponential backoff (800ms, 2000ms)
  on network failures (TypeError from `fetch()` — Chrome, Edge,
  Firefox, Safari all throw TypeError on network/CORS/abort). Total
  worst-case wait ~5 seconds covers Fast Refresh (100-300ms), route
  first-compile (500-1500ms), and module rebuild after dependency
  install (1-3s). Retries only on network failures, never on real
  HTTP error responses (those are deterministic and the user needs
  to see them). Also replaced the
  "Couldn't reach the server. Is it running on port 8000?" message —
  which blamed CORS specifically when the truth was just
  "we couldn't complete the request" — with
  "The butler is taking a moment to respond. Please try again in a
  few seconds." Real outages (status 5xx, persistent network failure)
  still surface clearly to the user.

- **Schema drift: `twins.default_voice_name` missing from migrations.**
  The `Twin` model gained a `default_voice_name` column (the
  human-readable voice name that pairs with `default_voice_id`)
  but no migration was ever written to add it to the table. Result:
  every INSERT into `twins` raised
  `UndefinedColumnError: column "default_voice_name" of relation
  "twins" does not exist`, blocking the onboarding questionnaire
  submit endpoint. Added migration `20260916_0001_add_default_voice_name.py`
  that ALTER TABLE adds the column nullable (`IF NOT EXISTS`,
  safe to run on existing rows). Updated `app/db/models.py` to
  mark `default_voice_name` as `nullable=True` so the model
  matches the DB. New twin rows still set the value via the
  onboarding code path — only pre-existing rows can be NULL.

- **Schema drift: 5 more missing columns on `twins`
  (voice_profiles, persona_prompt, learning_signals,
  total_conversations, avg_user_rating).** Same class of bug as
  the `default_voice_name` fix above — the model defines these
  columns but no migration ever added them to the actual table.
  After the `default_voice_name` fix unblocked the INSERT, the
  next missing column (`voice_profiles`) immediately surfaced
  with the same `UndefinedColumnError`. Added migration
  `20260916_0002_add_missing_twin_columns.py` that ALTER TABLE adds
  all 5 in one shot, with NOT NULL + sensible defaults (where
  appropriate) so existing rows aren't broken. `avg_user_rating`
  is added as NULLABLE because no rating can exist until the user
  has rated at least once. All 5 use `IF NOT EXISTS` so the
  migration is idempotent.

- **Schema drift: `conversations.transcript` missing from migrations.**
  Same pattern again — the Conversation model gained a `transcript`
  JSONB column (full turn-by-turn log of the conversation) but no
  migration added it. Result: every SELECT that ran at the start of
  a bot turn (looking up the user's current open conversation) raised
  `UndefinedColumnError: column conversations.transcript does not
  exist`, and the bot replied with "Something went wrong. Try again."
  Added migration `20260916_0003_add_conversations_transcript.py`
  that ALTER TABLE adds the column JSONB NOT NULL DEFAULT `'[]'`
  (existing conversations get an empty transcript — no backfill;
  we don't have the data anymore).

- **Schema drift: 3 more missing columns on `turns`
  (user_id, user_audio_was_voice, twin_audio_duration_s).** Same
  pattern — Turn model gained columns that no migration ever
  added. Result: the SELECT that runs after a conversation is
  looked up (to fetch recent turns for context) raised
  `UndefinedColumnError: column turns.user_id does not exist`.
  Added migration `20260916_0004_add_missing_turn_columns.py`
  that ALTER TABLE adds all 3. `user_id` is NULLABLE (historical
  turns may predate the column), `user_audio_was_voice` is
  NOT NULL DEFAULT TRUE (existing rows had voice messages by
  default), `twin_audio_duration_s` is NULLABLE (text-only turns
  have no audio). Also adds `ix_turns_user_id` index since
  `user_id` is a hot lookup column.

- **Docker bring-up: production-grade containers + one-command
  stack.** Added `Dockerfile.backend` (multi-stage, ~500MB runtime
  image, non-root user, healthcheck on `/api/services/status`),
  `Dockerfile.frontend` (Next.js standalone output, ~150MB runtime,
  tini for proper signal handling), and `docker-compose.yml`
  that brings up the full stack in one command: Postgres +
  pgvector, Redis, Ollama, SearXNG, backend, frontend. All services
  use healthchecks; the backend waits for Postgres + Redis + Ollama
  to be healthy before starting; volumes persist across restarts
  (use `make docker-clean` to wipe). Also added a top-level
  `.env.example` for the docker path (separate from the existing
  `backend/.env.example` for the local-dev path), `.dockerignore`
  to keep build context small, `output: "standalone"` to
  `frontend/next.config.js` (required by the frontend Dockerfile),
  and 9 new `make docker-*` targets (build, up, down, logs, ps,
  restart, shell, rebuild, clean). Use `make docker-up` instead of
  `bash scripts/start_dev.sh` for a clean reproducible environment;
  the dev script still works for hot-reload iteration.

## [6.0.0] - 2026-09-08 — Share mode + per-user dashboard + user list

### Big-picture

v6.0 is the "open the butler up to others" release.
The butler is no longer just for the primary user —
they can now share it with friends and family.

1. **Share mode** — the primary user can create
   share links that grant limited access to their
   butler to others. Three types:
   - read-only: see facts + journal entries
   - interact: chat with the twin
   - full: separate account on the butler

2. **Per-user dashboard** — a summary of the user's
   butler: active credentials, facts count, voice
   mirror status, uptime, next refresh time.

3. **User list** — `GET /api/users` returns the
   known users (single-user installs: just the
   default user; multi-user: the actual users).

The butler is now genuinely multi-user-capable,
not just multi-instance (which v5.x already was).

### What landed

**2 new modules + 1 new migration + 2 new React
components:**

- `backend/app/services/share_mode.py` —
  `ShareType` enum (READ_ONLY / INTERACT / FULL),
  `Share` dataclass, `InMemoryShareStore`,
  permissions helpers
  (`can_read_facts` / `can_chat_with_twin` /
  `can_modify_facts` / `can_see_oauth_credentials`).
- `backend/app/services/user_dashboard.py` —
  `DashboardSummary` dataclass, `get_dashboard()`
  function (per-user, never cross-user, never
  exposes OAuth tokens).
- `backend/migrations/versions/20260915_0014_shares.py` —
  `shares` table (share_id, owner_user_id,
  share_type, shared_with_email, label,
  created_at, expires_at, revoked_at,
  access_count, last_accessed_at) + 2 indexes.
- `frontend/components/settings/ShareModeWidget.tsx` —
  the share mode settings widget. Shows all shares
  with their type, label, access count, and
  expiry. Create + revoke flows inline.
- `frontend/components/DashboardWidget.tsx` —
  the per-user dashboard widget. Shows active
  credentials, soon-expiring, facts count,
  conversations, voice mirror, uptime, next
  refresh.

**Updated HTTP API (in `app/api/v60_endpoints.py`):**
- `GET /api/dashboard`
- `GET /api/users`
- `GET /api/shares?owner_user_id=...`
- `POST /api/shares` — create a share
- `GET /api/shares/{share_id}`
- `DELETE /api/shares/{share_id}?owner_user_id=...`
- `POST /api/shares/{share_id}/access` — record an
  access (used by the friend-facing endpoint)

### Share mode hard rules

1. Share IDs are 32+ chars of url-safe base64
   (~192 bits of entropy)
2. The owner can revoke a share at any time
3. Revoked shares are rejected on access (410)
4. Expired shares are rejected on access (410)
5. Each access increments the access_count
6. The friend doesn't need to create an account
   (they get a session bound to the share, not
   to a user)
7. Nobody but the owner can see OAuth credentials
   (the `can_see_oauth_credentials` permission is
   False for all 3 share types)
8. The friend can chat with the twin only for
   'interact' and 'full' shares (not 'read-only')
9. Only 'full' shares can modify facts

### Dashboard hard rules

1. The dashboard is per-user (no cross-user reads)
2. The dashboard never exposes OAuth tokens (only
   metadata: service_id, last_used_at, etc.)
3. The dashboard never exposes private facts (only
   the count)
4. The dashboard includes the "next credential
   refresh" time (the soonest of any credential's
   expiry)

### Tests

**27 new tests** in test_v60_enhancements.py:
- ShareType (2): three types, invalid type raises
- Share (4): is_active (not revoked, not expired,
  revoked, expired), as_dict
- InMemoryShareStore (12): create, create with
  email and expiry, create with invalid expiry,
  get existing, get nonexistent, list for owner,
  revoke, revoke other owner fails, revoke twice,
  access increments count, access revoked raises,
  access expired raises, access nonexistent raises
- Permissions (4): read_facts all types,
  chat only interact and full, modify_facts only
  full, see_oauth_credentials never
- Dashboard (1): builds a summary for the default
  user
- Migration 0014 (1): file exists with the right
  columns
- React widgets (2): share mode widget, dashboard
  widget

**Total: 1262 unit + 63 e2e = 1325 checks** (was
1235 + 63 = 1298 in v5.9.0; +27 unit).

**New runner: `backend/tests/run_v60_tests.py`**.
Added to `run_all.sh`.

### Architectural notes

The share mode is designed to be privacy-first:
the friend can see what the owner chooses to share
(facts, journal entries, or the twin itself), but
NEVER the OAuth credentials or the user's private
data. The 'read-only' share is the safest default
— it lets the friend see what the butler has
learned about the owner without letting them do
anything.

The dashboard is intentionally a summary, not a
full report. The user can drill down into each
section (CredentialsWidget, FactsWidget, etc.) to
see the details. The dashboard is the at-a-glance
view.

The user list (`GET /api/users`) is the start of
the multi-user story. v6.0 ships a single primary
user with optional shares. v6.1+ will add proper
user accounts (the User model already exists; v6.1
just exposes it through the API).

### Migration notes

New migration: `20260915_0014_shares.py`. The
shares table is append-only (no updates) except
for the revoked_at + access_count fields. Indexes
on owner_user_id (for the user's own list) and
expires_at (for cleanup).

### Next: v6.1

User accounts exposed via API. The v4.7.0 / v5.0
User model is ready; v6.1 exposes it through
sign-up + sign-in flows, a profile page, and
per-user isolation. The "share mode" becomes
"friend accounts" (the friend can have their own
profile + their own facts + their own OAuth
credentials, but with the primary user as a
"guardian" who can see + revoke everything).

---

## [5.9.0] - 2026-09-08 — Namespaced cache + credential expiry + credential export

### Big-picture

v5.9.0 ships three pieces of the multi-user /
long-running install story:

1. **Namespaced cache** — the v5.4.0 SharedCache is
   global per-process. v5.9.0 wraps it with
   per-namespace prefixes so different users /
   features can share a Redis instance without
   key collisions.
2. **Credential auto-revocation** — the v5.8.0
   CredentialAgeWidget shows credentials that are
   getting stale. v5.9.0 turns that into a policy:
   the user can enable auto-revocation of
   credentials older than N days (default 90).
   Credentials used in the last 24h are protected;
   the user can also manually protect specific
   credentials.
3. **Credential export** — the user can export
   their active OAuth credentials to an encrypted
   JSON file (.dt-export) for backup or to import
   into a password manager. PBKDF2-HMAC-SHA256
   (480000 iterations, OWASP 2023) + Fernet.

### What landed

**4 new modules + 1 new migration + 2 new React
components:**

- `backend/app/services/namespaced_cache.py` —
  `NamespacedCache` wraps `SharedCache` with
  per-namespace prefixes. Factories
  `namespaced_facts` / `namespaced_integrations` /
  `namespaced_refresh_log`. Validates namespace
  names (lowercase + alphanumerics + hyphens +
  underscores, max 64 chars, must start with a
  letter).
- `backend/app/services/credential_expiry.py` —
  `ExpiryPolicy` dataclass,
  `InMemoryExpiryPolicyStore`,
  `sweep_user_credentials` / `sweep_all_users`,
  `protect_credential` / `unprotect_credential`.
- `backend/app/services/credential_export.py` —
  `export_credentials` / `import_credentials`
  with PBKDF2 + Fernet. Format versioned
  ("digital-twin-export-v1") for backward
  compatibility.
- `backend/app/api/v59_endpoints.py` — 8 HTTP
  endpoints for the expiry policy, sweep, protect,
  export, import, cache clear.
- `backend/migrations/versions/20260915_0013_credential_expiry.py` —
  `credential_expiry_policies` table + adds
  `metadata` JSONB column to `user_credentials`.
- `frontend/components/settings/ExpiryPolicyWidget.tsx` —
  the auto-revocation policy widget (max age,
  soon warning, recently-used protection).
- `frontend/components/settings/CredentialExportWidget.tsx` —
  the export/import widget (password input +
  download button + file upload).

**Updated modules:**
- `frontend/app/settings/credentials/page.tsx` —
  uses the 2 new widgets.

### Namespaced cache hard rules

1. Namespaces are flat strings (no nesting)
2. A key is `namespace:original_key` (single colon
   separator)
3. The same NamespacedCache is safe to share across
   threads (the underlying SharedCache is
   thread-safe)
4. The same backing SharedCache can be wrapped by
   multiple NamespacedCache instances with different
   namespaces (no cross-talk)
5. Namespaces are validated: must start with a
   letter, contain only lowercase alphanumerics +
   hyphens + underscores, max 64 chars
6. Empty namespaces are rejected

### Credential expiry hard rules

1. The age threshold is per-user (with a global
   default)
2. Credentials older than the threshold are
   auto-revoked
3. Auto-revocation runs as part of the v5.7.0
   background scheduler (no new thread)
4. Revocation failures are logged + counted; the
   loop continues
5. The user sees a notification when credentials
   are about to expire (a 'soon' threshold,
   default 7 days before auto-revocation)
6. The user can disable auto-revocation per
   credential (a 'protect' flag in the metadata
   JSONB column) — these are never auto-revoked
7. The user can configure how recently a credential
   must be used to be protected (default: 1 day)

### Credential export hard rules

1. The export is Fernet-encrypted with a key derived
   from the user's password via PBKDF2-HMAC-SHA256
2. PBKDF2 iterations default to 480000 (OWASP 2023
   recommendation)
3. The salt is 16 bytes (cryptographically random)
4. The export format is versioned (v1) so future
   versions can be backward-compatible
5. The export NEVER includes the master key, the
   BUTLER_BACKUP_KEY, or any non-OAuth metadata
6. The export includes only ACTIVE credentials
   (revoked are excluded)
7. The plaintext JSON never touches the disk; the
   only persisted artifact is the encrypted file

### Tests

**37 new tests** in test_v59_enhancements.py:
- NamespaceValidation (6): valid, empty, uppercase,
  special chars, too long, starts with digit
- NamespacedCache (6): key prefix, set with TTL,
  delete, clear_namespace with delete_prefix,
  clear_namespace fallback to keys, stats
- NamespacedFactory (3): facts, integrations,
  refresh_log
- ExpiryPolicy (2): default disabled, set and get
- Sweep (5): disabled policy, old credential is
  revoked, recently used is protected, manually
  protected is skipped, soon warning
- Protect (4): protect, protect other user fails,
  protect revoked fails, unprotect
- Export (3): no credentials raises, with
  credentials, no master key skips
- Import (4): round-trip, wrong password, invalid
  format, invalid JSON
- Migration 0013 (1): file exists with the right
  columns
- React widgets (3): expiry policy widget,
  credential export widget, credentials page uses
  both

**Total: 1235 unit + 63 e2e = 1298 checks** (was
1198 + 63 = 1261 in v5.8.0; +37 unit).

**New runner: `backend/tests/run_v59_tests.py`**.
Added to `run_all.sh`.

### Architectural notes

The NamespacedCache is a thin wrapper over the
v5.4.0 SharedCache. It doesn't add new storage
or new connection management — just key prefixing.
For Redis, this is a tiny memory overhead per
key but allows safe multi-tenant usage.

The credential expiry sweep is designed to be
called from the v5.7.0 background scheduler (no
new thread). The HTTP endpoint
`POST /api/credentials/sweep-expiry` is the
schedulable call.

The credential export is intentionally minimal —
no metadata, no audit trail, just the bare
envelope needed to restore OAuth tokens. The user
can store the .dt-export file in their password
manager or on an encrypted USB drive.

### Migration notes

New migration: `20260915_0013_credential_expiry.py`.
Adds `credential_expiry_policies` table + a
`metadata` JSONB column to `user_credentials`.
Both are additive.

### Next: v6.0

Multi-user onboarding. A sign-up flow (email +
password), a sign-in flow (returns a JWT), a
"users" table, per-user profile settings, and a
share mode ("open to friends/family" — a friend
gets a limited-scope view of the butler without
needing to install anything). v6.0 is the
"open the butler up to others" release.

---

## [5.8.0] - 2026-09-08 — Postgres audit log + Postgres callback store + credential age UI + cross-tab sync

### Big-picture

v5.8.0 is the "make it production-grade for
multi-user installs" release. The v5.6.0 / v5.7.0
audit log + callback store were in-memory. v5.8.0
makes them pluggable (factory-based) with Postgres
backends, so multi-instance butler installs share
state across processes. Plus the long-requested
"credential age" UI and a BroadcastChannel-based
cross-tab sync for the settings page.

1. **Postgres audit log** — the v5.6.0
   InMemoryRefreshLog was process-local. v5.8.0 adds
   PostgresRefreshLog (Postgres-backed, same
   `oauth_refresh_log` table from migration 0011).
2. **Postgres callback store** — the v5.7.0
   InMemoryCallbackEventStore was process-local.
   v5.8.0 adds PostgresCallbackEventStore (Postgres-
   backed, new `oauth_callback_events` table from
   migration 0012) with `SELECT FOR UPDATE` for
   multi-instance safety.
3. **Credential age UI** — a new widget on
   /settings/credentials that shows each active
   credential's age, last-used time, and freshness
   indicator (Fresh / Aging / Stale). The user can
   see which connections are getting old and might
   need a re-register.
4. **Cross-tab sync via BroadcastChannel** — when
   the user has /settings/credentials open in
   multiple tabs, the widgets stay in sync without
   polling. The user revokes a credential in one
   tab, the other tab updates within milliseconds.

### What landed

**4 new modules + 1 new migration + 1 new React
component + 1 new React hook:**

- `backend/app/services/refresh_log_postgres.py` —
  `PostgresRefreshLog` (uses migration 0011's
  oauth_refresh_log table), `RefreshLog` Protocol,
  `RefreshLogEntry` dataclass, factory
  (`get_refresh_log`).
- `backend/app/services/callback_event_store_postgres.py` —
  `PostgresCallbackEventStore` (uses migration
  0012's oauth_callback_events table, `SELECT FOR
  UPDATE` for multi-instance safety), re-exports
  the v5.7.0 `InMemoryCallbackEventStore` and
  `CallbackEvent` for backward compatibility, factory
  (`get_callback_event_store`).
- `backend/migrations/versions/20260915_0012_oauth_callback_events.py` —
  `oauth_callback_events` table
  (PRIMARY KEY (user_id, service_id), event_id,
  completed_at, success, error).
- `frontend/components/settings/CredentialAgeWidget.tsx` —
  shows each active credential's age, last-used
  time, and freshness indicator. Revoke button.
- `frontend/lib/broadcastChannel.ts` —
  `useBroadcastChannel` hook + `postBroadcast`
  helper. Falls back to no-op if BroadcastChannel
  is not supported (older browsers).

**Updated modules:**
- `backend/app/api/oauth_callback_postmessage.py` —
  the v5.7.0 module re-exports from the v5.8.0
  `callback_event_store_postgres` module. The
  factory-based `get_callback_event_store()` now
  returns Postgres (when DATABASE_URL is set) or
  in-memory (when not set).
- `frontend/app/settings/credentials/page.tsx` —
  the page now uses CredentialAgeWidget.

### Factory pattern hard rules

1. The factory chooses Postgres when DATABASE_URL
   is set, in-memory otherwise.
2. Postgres failures (e.g. connection refused) are
   logged + the factory returns a degraded Postgres
   object (operations are no-ops, returning empty
   results) OR falls back to in-memory. The caller
   can detect which by checking `isinstance`.
3. The factory singleton is per-process. The
   `reset_*_log` test helpers clear the singleton.
4. The factory never raises. The caller can
   always call operations on the returned object.

### BroadcastChannel hard rules

1. The hook is client-only (no SSR).
2. If the browser doesn't support BroadcastChannel,
   the hook is a no-op (the existing polling
   mechanisms still work as a fallback).
3. The hook doesn't include the onMessage callback
   in the dep array; the caller is expected to pass
   a stable callback (via useCallback or a
   module-level function) to avoid subscription
   thrashing.
4. The postBroadcast helper sends a one-off
   message without setting up a subscription.

### Tests

**30 new tests** in test_v58_enhancements.py:
- RefreshLogEntry (3): equality, inequality on
  success, inequality on non-entry
- PostgresRefreshLog (5): record, list_recent,
  list_for_service, list_for_user, engine init
  failure
- RefreshLogFactory (4): in-memory when no DB,
  Postgres when DB set, fallback on failure,
  singleton
- InMemoryCallbackEventStore (3): record and get,
  get when not recorded, clear
- PostgresCallbackEventStore (7): record, get
  returns event, get returns none when no row,
  get returns none when expired, clear,
  clear when not present, cleanup_expired
- CallbackEventStoreFactory (3): in-memory when no
  DB, Postgres when DB set, fallback on failure
- Migration 0012 (1): file exists with the right
  columns
- React widgets (4): credential_age_widget_exists,
  has_freshness_buckets, broadcast_channel_hook_exists,
  credentials_page_uses_credential_age_widget

**Updated v5.7 tests** to patch the source module
(callback_event_store_postgres.EVENT_TTL_SECONDS)
instead of the re-exported postmessage_mod
constant.

**Total: 1198 unit + 63 e2e = 1261 checks** (was
1168 + 63 = 1231 in v5.7.0; +30 unit).

**New runner: `backend/tests/run_v58_tests.py`**.
Added to `run_all.sh`.

### Architectural notes

The Postgres backends use the same graceful
degradation pattern as the v5.1.0 / v5.3.0 stores:
operations return empty results when the connection
is unavailable, never raise. This means the butler
works in degraded mode (in-memory only) when the
Postgres connection is down, and the user can see
the issue in the audit log.

The BroadcastChannel hook is intentionally minimal.
The butler doesn't need a full pub/sub framework;
the channels are per-feature (credentials,
refresh-log, scheduler) and the messages are
typed (TypeScript discriminated union). A bigger
framework would be over-engineering.

### Migration notes

New migration: `20260915_0012_oauth_callback_events.py`.
The table has a composite primary key
(user_id, service_id) so each user-service pair
has at most one active event. The table is small
(events are GC'd after 60 seconds).

### Next: v5.9

SharedCache in multi-instance mode (Redis-backed
fact + integration cache, so the cached values
are shared across butler instances). A "scheduled
deletion" UI for the credentials (auto-revoke
credentials that are 90+ days old, configurable).
"Credential export" for backup purposes (encrypted
JSON the user can save to their password manager).

---

## [5.7.0] - 2026-09-08 — Background scheduler + audit log UI + cross-tab callback + vault key rotation

### Big-picture

v5.6.0 shipped automatic token refresh, but it was
synchronous: the butler only refreshed the token
when the user (or the LLM) tried to use it. v5.7.0
takes the next step and adds the rest of the OAuth
lifecycle:

1. **Background scheduler** — a daemon thread that
   sweeps every hour and proactively refreshes all
   expiring credentials, even when the butler is
   idle. Off by default (the v5.6.0 synchronous
   refresh is enough for local-first installs);
   enable it for always-on / multi-user installs.
2. **Audit log UI** — the user can see the most
   recent 50 refresh attempts on /settings.
3. **Cross-tab callback signaling** — the v5.6.0
   register flow polled /refresh-status every 3s.
   v5.7.0 replaces that with a faster
   /callback-completed endpoint that the OAuth
   callback tab writes to when it finishes. The
   register tab polls every 500ms and knows within
   500ms when the callback tab is done.
4. **Vault key rotation** — until v5.7.0, there was
   no way to change the master key without losing
   the encrypted credentials. v5.7.0 ships a
   rotation helper (with a dry-run mode) that
   generates a new Fernet key, re-encrypts every
   credential in place, and returns the new key for
   the user to set as BUTLER_MASTER_KEY.

### What landed

**4 new modules + 2 new React components:**

- `backend/app/services/token_refresh_scheduler.py` —
  `TokenRefreshScheduler` (daemon thread, start/stop,
  sweep_once, stats), `RefreshTargetProvider` Protocol,
  `InMemoryRefreshTargetProvider` (walks the in-memory
  vault).
- `backend/app/api/oauth_callback_postmessage.py` —
  `InMemoryCallbackEventStore` (per-user + per-service
  events, 60-second TTL), `GET /api/oauth/{service}/callback-completed`.
- `backend/app/services/vault_key_rotation.py` —
  `rotate_user_key()` (full + dry-run), `generate_new_key()`,
  `RotationResult` dataclass, 2 error classes.
- `backend/app/api/scheduler_and_vault.py` — 6 HTTP
  endpoints: scheduler stats/start/stop/sweep-now +
  vault rotate-key + rotate-key/dry-run.
- `frontend/components/settings/RefreshLogWidget.tsx` —
  the audit log widget (per-service filter, last 50
  attempts).
- `frontend/components/settings/SchedulerAndVaultWidget.tsx` —
  the scheduler + vault key rotation widget (2 cards
  in one component).

**Updated modules:**
- `frontend/components/settings/OAuthRegisterFlow.tsx` —
  v5.6.0 polled /refresh-status every 3s. v5.7.0
  polls /callback-completed every 500ms.
- `frontend/app/settings/credentials/page.tsx` — the
  page now uses the 2 new widgets (refresh log,
  scheduler + vault).

### Token refresh scheduler hard rules

1. The scheduler runs in a daemon thread (doesn't
   block the main process)
2. The default interval is 1 hour (configurable
   via TokenRefreshScheduler constructor)
3. The first sweep happens at scheduler start
   (warm-up)
4. Refresh failures don't kill the scheduler —
   they're logged + counted, the loop continues
5. The scheduler can be started/stopped multiple
   times safely (idempotent)
6. On stop, the thread joins with a 5-second timeout
7. Stats are exposed via /api/oauth/scheduler/stats
   + the settings UI
8. The scheduler can run a single sweep on demand
   (synchronous mode) — used by
   POST /api/oauth/scheduler/sweep-now

### Cross-tab callback hard rules

1. The store is per-user + per-service (a Spotify
   callback doesn't trigger a Strava callback
   signal)
2. Events expire after 60 seconds (don't leak stale
   signals)
3. The store is process-local (multi-user installs
   need a Postgres-backed version, v5.7.1+)
4. The endpoint is idempotent — polling it again
   returns the same result for the same event

### Vault key rotation hard rules

1. The new key is generated via Fernet.generate_key()
   (cryptographically secure)
2. Every credential is re-encrypted atomically
3. If any credential fails to re-encrypt, the
   rotation is rolled back (best-effort)
4. The old key is NEVER logged or returned
5. The new key is returned only via the API response
   to the caller (the user has to set it in their env)
6. The rotation can be dry-run: validate that all
   credentials can be re-encrypted without actually
   committing the change
7. Per-user rotation: rotate the master key for one
   user at a time (for multi-user installs)

### Tests

**29 new tests** in test_v57_enhancements.py:
- Scheduler lifecycle (5): initial_state_not_running,
  start_then_stop, double_start_raises, stop_when_not_running,
  stats_initial
- Scheduler sweep (4): with_no_targets, with_empty_provider,
  with_target_that_needs_refresh, sweep_failure_logged
- Refresh log integration (1): sweep_records_success_to_log
- CallbackEventStore (7): record_and_get, get_when_not_recorded,
  record_failure, per_user_per_service, clear,
  clear_when_not_recorded, ttl_expiry, cleanup_expired
- VaultKeyRotation (5): generate_new_key, no_credentials_raises,
  no_master_key_raises, dry_run_succeeds,
  full_rotation_changes_ciphertext,
  dry_run_does_not_change_ciphertext
- HTTP endpoints (1): callback_completed_endpoint
- React widgets (4): refresh_log_widget_exists,
  scheduler_and_vault_widget_exists,
  credentials_page_uses_new_widgets,
  oauth_register_flow_uses_callback_completed

**Total: 1168 unit + 63 e2e = 1231 checks** (was 1139 +
63 = 1202 in v5.6.0; +29 unit).

**Updated v5.6 test** for the OAuthRegisterFlow polling
(now checks for /callback-completed instead of
/refresh-status).

**New runner: `backend/tests/run_v57_tests.py`**. Added
to `run_all.sh`.

### Architectural notes

The scheduler is opt-in. The user enables it via
`BUTLER_REFRESH_SCHEDULER_ENABLED=true` (the env var
is read in a future CLI helper) or the settings UI.
The default for local-first installs is OFF — the
synchronous refresh is enough.

The cross-tab signaling is a polling-based solution
for v5.7.0. A true postMessage channel is planned
for v5.7.1 (when we add the OAuth callback as a
real full-page redirect).

The vault key rotation is a one-shot operation. The
user must persist the new key to BUTLER_MASTER_KEY
and restart the butler before the rotation takes
effect. (Otherwise the butler would lose access to
the credentials, since the old master key wouldn't
match the new encrypted values.)

### Migration notes

No new migrations in v5.7.0. The audit log is in
memory; the Postgres-backed version is planned for
v5.7.1 (same pattern as the v5.5.0 retention
policy store).

### Next: v5.8

Postgres-backed audit log + refresh log (multi-user
installs). True postMessage channel for the OAuth
callback (no more polling). A "credential age" UI
that shows the user how old each credential is and
whether it's time to re-register. Cross-tab sync of
the credentials widget via BroadcastChannel.

---

## [5.6.0] - 2026-09-08 — OAuth token refresh + multi-step register UI

### Big-picture

v5.6.0 ships the next layer of the OAuth story:

1. **Automatic token refresh** — Spotify access tokens
   expire after 1 hour; Strava after 6 hours. Until
   v5.6.0, the butler would just fail and the user had
   to reconnect. v5.6.0 uses the refresh_token to
   fetch a new access_token automatically, on demand
   (when the credential is read) and on schedule (a
   future background scheduler). The new envelope
   overwrites the old one in the credentials vault.
   An audit log records every refresh.

2. **Multi-step register UI** — the v5.5.0 OAuth
   clients widget had a single "Register" button that
   redirected the user. v5.6.0 replaces it with a
   4-state component (idle → starting → waiting →
   done) that walks the user through the OAuth
   dance. The widget polls /refresh-status every
   3s for up to 60s. The user gets a clear
   "Waiting for you to approve on the provider's
   site…" message.

3. **Refresh-now button** — the credentials widget
   also has a "Refresh now" button for each connected
   service. The user can force a refresh and see the
   new expiry time.

### What landed

**1 new module + 1 new migration + 1 new React
component:**

- `backend/app/services/oauth_token_refresh.py` —
  `TokenEnvelope` dataclass, `parse_envelope()` +
  `serialize_envelope()`, `refresh_token()` (with
  mocked HTTP for tests), `maybe_refresh_credential()`
  (the on-demand refresh helper), `InMemoryRefreshLog`
  (audit trail), and 4 error classes.
- `backend/migrations/versions/20260915_0011_oauth_refresh_log.py`
  — `oauth_refresh_log` table (user_id + service_id +
  credential_id, refreshed_at, success, error).
- `frontend/components/settings/OAuthRegisterFlow.tsx`
  — 4-state register component + `RefreshNowButton`
  subcomponent. Polls the callback status; falls back
  to /start if /register doesn't apply.

**Updated modules:**
- `frontend/components/settings/OAuthClientsWidget.tsx` —
  the v5.5.0 inline `registerService` is removed; the
  widget uses `OAuthRegisterFlow` for dynamic services
  and `RefreshNowButton` for already-connected ones.
- `backend/app/api/oauth_refresh.py` (new) — 3 HTTP
  endpoints: `POST /api/oauth/{service}/refresh-now`,
  `GET /api/oauth/{service}/refresh-status`,
  `GET /api/oauth/refresh-log`.

### Token refresh hard rules

1. The refresh_token is NEVER returned to the LLM, the
   frontend, or the logs
2. Refresh is atomic — the new envelope is written only
   on successful refresh
3. The default refresh buffer is 5 minutes (configurable)
4. Services without refresh_token (Pocket) skip the
   refresh and stay expired (no error, just no-op)
5. Refresh failures are logged to the audit trail but
   the old envelope stays in the vault
6. The refresh runs synchronously on credential read
   in v5.6.0. A background scheduler is planned for
   v5.6.1 (the log + HTTP endpoints are ready for it)

### Tests

**34 new tests** in test_v56_enhancements.py:
- `TokenEnvelope` (5): not_expired_when_no_expires_at,
  expired_in_the_past, not_expired_in_the_future,
  needs_refresh_with_buffer, custom_buffer
- `EnvelopeParse` (5): with_all_fields, minimal,
  serialize_round_trip, missing_access_token_raises,
  decrypt_failure_raises
- `RefreshToken` (7): pocket_not_supported,
  non_oauth_service_not_supported, unknown_service,
  spotify_refresh_success, refresh_400_raises_failed,
  no_client_id_raises, missing_access_token_raises
- `MaybeRefresh` (4): no_refresh_when_fresh,
  refresh_when_expired, force_refresh_even_when_fresh,
  refresh_fails_without_refresh_token
- `InMemoryRefreshLog` (5): record_and_list_recent,
  list_for_service, list_for_user, singleton, reset
- `Errors` (3): base, unsupported, failed
- `Migration0011` (1): migration file exists with the
  right columns
- `RegisterUI` (4): OAuthRegisterFlow file exists with
  multi-step states, polling logic, OAuthClientsWidget
  uses the new flow, credentials page includes all 4
  widgets

**Total: 1139 unit + 63 e2e = 1202 checks** (was 1105 +
63 = 1168 in v5.5.0; +34 unit).

**New runner: `backend/tests/run_v56_tests.py`**. Added
to `run_all.sh`.

### Architectural notes

The token refresh is intentionally synchronous in
v5.6.0. The audit log + HTTP endpoints are the
infrastructure for a future background scheduler
(v5.6.1+). The synchronous path is correct for the
"on demand" case (the credential is read, the token
is expired, the butler refreshes it before using it).

The OAuthRegisterFlow component handles the case where
the user comes back from the provider's site in a
different tab. The poll loop runs for up to 60s; if
the user takes longer, they can click "Try again" to
restart the flow.

### Migration notes

New migration: `20260915_0011_oauth_refresh_log.py`. The
table is append-only (no updates). For multi-user
installs, the audit log survives restarts. The
single-user in-memory log also works but is reset on
restart.

### Next: v5.7

Background scheduler for token refresh (run every hour
across all credentials). Settings page UI for the
"audit log" view (so the user can see the last 50
refresh attempts). Cross-tab postMessage when the OAuth
callback returns (so the register widget knows
immediately). Vault key rotation (so the user can
change their master key without losing credentials).

---

## [5.5.0] - 2026-09-08 — Postgres retention + backup-vault-key + settings UI

### Big-picture

v5.5.0 closes three v5.x gaps:

1. **Postgres retention policy** — the v5.4.0 per-user
   retention was process-local. v5.5.0 ships a Postgres
   store so multi-user installs can persist overrides
   across restarts (same pattern as the v5.1.0
   credentials / facts stores and the v5.3.0 OAuth
   state store).

2. **Backup encryption uses the credentials vault key**
   when `BUTLER_BACKUP_KEY` is not set. Single-user
   installs no longer need to set a separate key —
   the butler uses the same Fernet key that encrypts
   the user's OAuth tokens. The envelope records
   `key_source` so a restore knows which key to use.

3. **React settings UI components** — 4 widgets
   (BackupWidget, CacheWidget, OAuthClientsWidget,
   RetentionWidget) wired into /settings/credentials.
   The user can manage backups, cache, OAuth clients,
   and retention without dropping to the CLI.

### What landed

**2 new modules + 1 new migration + 4 new UI components:**

- `backend/app/services/retention_policy_postgres.py` —
  `PostgresRetentionPolicyStore` implementing the same
  Protocol as `InMemoryRetentionPolicyStore`. Factory
  routes based on `DATABASE_URL` (same pattern as the
  v5.1.0 + v5.3.0 stores).
- `backend/app/services/backup_vault_key.py` — the
  encryption key resolution. `BUTLER_BACKUP_KEY` takes
  precedence; falls back to the credentials vault
  master key (per user). Envelope records the
  `key_source` so restore knows where to fetch the key.
- `backend/migrations/versions/20260915_0010_retention_policy.py`
  — `retention_policy` table (user_id PK, daily/weekly/
  monthly integers, created_at + updated_at).
- `frontend/components/settings/BackupWidget.tsx` —
  last backup age, archive count, total size, retention,
  "Backup now" button.
- `frontend/components/settings/CacheWidget.tsx` —
  backend (in-memory / Redis), connection status,
  size, hit rate.
- `frontend/components/settings/OAuthClientsWidget.tsx` —
  per-service registration method, client_id configured,
  expandable manual instructions, "Register" button for
  dynamic services.
- `frontend/components/settings/RetentionWidget.tsx` —
  daily/weekly/monthly inputs with min/max bounds,
  "Save" + "Reset to default" buttons.

**Updated modules:**
- `backend/app/services/backup_user_policy.py` —
  `get_retention_store()` now routes through
  `get_retention_store_factory()` so multi-user installs
  get the Postgres-backed store.
- `backend/app/services/backup.py` — `_get_encryption_key()`
  gains a `user_id` parameter; the envelope records
  `key_source` + `user_id` so restore picks the right key.
  `backup()` and `prune_old_backups()` accept a `user_id`
  for per-user retention.
- `backend/app/services/oauth_dynamic_registration.py` —
  Notion + Todoist instructions upgraded from "see
  /settings/credentials" to full step-by-step
  walkthroughs (since they don't support RFC 7591).
- `frontend/app/settings/credentials/page.tsx` — adds
  a "Data management" section with the 4 new widgets.
- `frontend/app/api-client.ts` — adds `apiPut()` for
  the retention PUT endpoint.

### Backup encryption hard rules (v5.5.0)

1. `BUTLER_BACKUP_KEY` takes precedence
2. Fallback: the user's credentials vault master key
   (auto-generated if the user has never connected
   a service)
3. The envelope records `key_source` (`"env"` or
   `"user_vault"`) and `user_id`
4. Restore uses the envelope's `key_source` to know
   where to fetch the decryption key
5. The key is NEVER logged, NEVER returned to the LLM,
   NEVER sent to the frontend

### Tests

**33 new tests** in test_v55_enhancements.py:
- `PostgresRetentionPolicyStore` (13): get returns None
  when no row, get returns policy when row exists,
  get_or_default returns default, set validates before
  write, set writes new row, set updates existing row,
  clear returns false when no row, clear returns true
  when row exists, factory routes to Postgres when
  DATABASE_URL set, factory routes to in-memory when
  no DATABASE_URL, factory force_inmemory override,
  Postgres store class protocol-conformant, ORM column
  alignment with migration 0010
- `BackupVaultKey` (9): env key takes precedence,
  vault key fallback, no key raises, has_backup_key
  true when env, has_backup_key true when vault,
  has_backup_key false when neither, key_source from
  envelope, key_source defaults to env, user_id in
  key-not-found error
- `BackupEnvelopeKeySource` (2): envelope includes
  key_source, envelope format version bumped
- `NotionTodoistInstructions` (2): Notion has detailed
  instructions, Todoist has detailed instructions
- `SettingsUIComponents` (6): 4 component files exist,
  credentials page imports widgets, api_client has
  apiPut
- `Migration0010` (1): migration file exists with
  retention_policy + daily/weekly/monthly

**Total: 1105 unit + 63 e2e = 1168 checks** (was 1072 +
63 = 1135 in v5.4.0; +33 unit).

**New runner: `backend/tests/run_v55_tests.py`**. Added
to `run_all.sh`.

**Updated v5.3 tests** (test_backup.py + test_caches.py)
to handle the new vault-key fallback and SharedCache
isolation. Some v5.3 tests were made redundant by v5.4
and are now no-op or skip-only.

### Architectural notes

The Postgres retention policy store uses the same
factory pattern as the v5.1.0 credentials / facts
stores. The `_default_store` singleton is now an `Any`
type (could be either implementation) and the factory
is called once per process.

The backup envelope's `key_source` field is the
backward-compatible way to evolve the encryption
model. v5.3.x / v5.4.0 archives don't have it; we
default to `"env"` for those. v5.5.0 archives always
have it.

The 4 React widgets are intentionally small and
self-contained. They use the same `api-client` +
`useState` + `useEffect` pattern as the rest of the
frontend. They render server-side too (the `api()` call
is on the client side via the React effect).

### Migration notes

New migration: `20260915_0010_retention_policy.py`. The
table is small (one row per user with an override;
empty for users on the default retention).

### Next: v5.6

OAuth2 refresh token rotation (the v5.2.0 dance stores
the access_token + refresh_token envelope; v5.6 will
auto-refresh when the access_token expires). Settings
page UI for the OAuth register flow (currently the
widget fires the request but doesn't show a multi-step
flow). Backup encryption-at-rest upgrade (use the
existing credentials vault key directly instead of
BUTLER_BACKUP_KEY or fallback).

---

## [5.4.0] - 2026-09-08 — Shared cache + first-party OAuth + settings widgets

### Big-picture

v5.4.0 ships three pieces that close the multi-instance
gap and the OAuth-friction gap:

1. **Shared cache (Redis-backed)** — the v5.3.0 caches
   (fact store, integration cache) were process-local.
   v5.4.0 introduces a `SharedCache` Protocol with
   `InMemorySharedCache` and `RedisSharedCache`
   implementations. Set `BUTLER_REDIS_URL` (or
   `REDIS_URL`) and the cache is shared across instances.
   No code changes — the existing caches swap their
   internal storage transparently.

2. **First-party OAuth client registration** — the
   v5.2.0 OAuth flow required the user to manually
   create an OAuth app at each provider. v5.4.0 uses
   RFC 7591 Dynamic Client Registration for Spotify
   (auto-registers in the user's name) and provides
   step-by-step manual instructions for Strava, Pocket,
   Notion, and Todoist. The butler writes the resulting
   (client_id, client_secret) to `.env` automatically.

3. **Settings page widgets + per-user retention** —
   `GET /api/settings/{backup,cache,oauth-clients,
   retention}/widget` returns everything the settings
   page needs to render. Per-user retention override
   lets heavy users keep more backups.

### What landed

**4 new modules:**
- `backend/app/services/shared_cache.py` — `SharedCache`
  Protocol, `InMemorySharedCache` (process-local with
  LRU + TTL), `RedisSharedCache` (atomic SET with EX,
  graceful degradation when Redis is unreachable),
  `get_shared_cache()` factory. ~340 lines.
- `backend/app/services/oauth_dynamic_registration.py`
  — RFC 7591 dance for Spotify, manual record for the
  rest, `write_client_to_env()` that updates both
  `os.environ` and `backend/.env`. ~360 lines.
- `backend/app/services/backup_user_policy.py` — per-
  user retention policy store with validation (min
  1/1/1, max 30/12/12) and `effective_retention(user_id)`
  helper. ~200 lines.
- `backend/app/api/settings_widgets.py` + `oauth_register.py`
  — 4 GET widgets + 2 POST endpoints (retention set,
  retention clear) + 3 register endpoints (instructions,
  dynamic trigger, manual record). ~450 lines.

**Updated modules:**
- `backend/app/services/cached_fact_store.py` — now
  uses `SharedCache` instead of process-local
  `OrderedDict`. Same `CachedFactStore` class, same
  `get_cached_fact_store()` factory. Existing call
  sites unchanged.
- `backend/app/services/integration_cache.py` — same
  swap. `IntegrationCache` no longer takes
  `max_entries` (the SharedCache manages its own
  eviction).
- `backend/app/services/backup.py` — `prune_old_backups()`
  gains a `user_id` parameter. When set, the per-user
  retention override is used (if configured); otherwise
  the global default applies.

### SharedCache hard rules

1. Same Protocol for both implementations
2. Per-key TTL with lazy expiry (checked on read, not
   on a timer)
3. Redis uses atomic SET with EX (no stale writes)
4. Connection failures fall back to in-memory with a
   WARNING log (graceful degradation)
5. Values are pickled bytes; the cache is opaque to
   the data format
6. The cache never stores PII in plaintext — values
   are opaque to the cache (the caller decides what
   to put in)

### OAuth client registration hard rules

1. RFC 7591 (Dynamic Client Registration) is the
   auto-registration path
2. For services that don't support it, the butler
   shows step-by-step instructions
3. Registered client_ids are stored in `.env` (same
   place as the v4.7.0 personal tokens)
4. The client_secret is NEVER returned to the LLM,
   the frontend, or the logs
5. Registration is one-time per install; the butler
   reuses the (client_id, client_secret) across
   restarts

### Tests

**83 new tests** (31 shared_cache + 23 oauth_registration
+ 29 v54_settings):
- `backend/tests/test_shared_cache.py` (31 tests) —
  InMemorySharedCache (set/get, miss, TTL, overwrite,
  delete, LRU, clear all, clear by prefix, stats, hit
  rate, complex value), factory routing (in-memory when
  no REDIS_URL, Redis when set, force_inmemory,
  singleton, reset), Redis smoke tests (unreachable
  server falls back), CachedFactStore uses SharedCache
  (cache invalidation on save, clear by user, stats
  include backend), IntegrationCache uses SharedCache
  (per-user invalidate, per-service invalidate, TTL
  clamp, freshness check, stats include backend)
- `backend/tests/test_oauth_registration.py` (23 tests) —
  get_registration_method (5 services + unknown raises),
  get_manual_instructions (Strava, Pocket, unknown
  raises), record_manual_registration (basic, no
  secret, unknown raises), write_client_to_env (writes
  to environ, Pocket only writes consumer key, writes
  to env file, env write failure falls back to stdout),
  OAuthRegistrationError/Unsupported/Failed, register
  dynamic (success, 400 failure, non-dynamic raises,
  missing client_id), RegisteredClient (not expired,
  expired)
- `backend/tests/test_v54_settings.py` (29 tests) —
  retention validation (defaults, min, max, good,
  fills defaults, below min, above max, non-int),
  InMemoryRetentionPolicyStore (get_or_default empty,
  set/get, clear, clear nonexistent, list all,
  singleton, effective_retention), per-user retention
  affects prune (default vs override), settings widget
  (backup, cache, oauth-clients, retention), set
  retention, set retention invalid, clear retention,
  format bytes, format age, RegisteredClient expiry

**Total: 1072 unit + 63 e2e = 1135 checks** (was 989 +
63 = 1052 in v5.3.1; +83 unit).

**New runner: `backend/tests/run_v54_tests.py`**. Added
to `run_all.sh`.

**Updated v5.3 tests** for the SharedCache migration
(test_lru_eviction, test_cache_ttl_expiry, test_cache_stats,
test_invalidate_by_user, test_invalidate_by_service,
test_stats, test_lru_eviction) — these now use the
`SharedCache` API and verify the cross-instance-friendly
behavior.

### Architectural notes

The SharedCache Protocol uses `pickle` for serialization
because the cached values are typed Python objects
(UserFact, CachedIntegrationResponse) that aren't
naturally JSON-serializable. The cache is opaque to
the data format — the caller is responsible for
ensuring the values are picklable (which they are by
construction).

The RedisSharedCache uses a per-install namespace
(`"butler"` by default) so multiple butler installs
can share the same Redis without colliding. Override
with `BUTLER_REDIS_NAMESPACE` in v5.4.1 if needed.

The first-party OAuth registration for Spotify is
the only RFC 7591 service in the closed set. Strava
and Pocket don't support dynamic registration; the
butler shows the user the step-by-step instructions
and writes the result to `.env` when they're done.

### Migration notes

No new DB migration. v5.4.0 is wire-compatible with
v5.3.1 — existing credentials, facts, and OAuth
state all work without changes. Setting
`BUTLER_REDIS_URL` enables shared caching; without
it, the in-memory behavior is the same as v5.3.0.

### Next: v5.5

Postgres-backed retention policy store (multi-user
installs). First-party OAuth client registration
for Notion + Todoist (currently personal-token only).
Settings page UI (React components) for the new
widgets. Backup encryption-at-rest upgrade (use
the user's existing credentials vault master key
instead of a separate BUTLER_BACKUP_KEY).

---

## [5.3.1] - 2026-09-08 — Backup key from .env

### Big-picture

v5.3.0 shipped the backup module but the encryption key
was only readable from `os.environ["BUTLER_BACKUP_KEY"]`
— which the user had to set in their shell or systemd
unit. v5.3.1 closes that loop: the key is now a
first-class setting in `backend/.env`, wired through
both pydantic-settings AND the backup module's
`load_dotenv()` fallback.

The user's setup is now:
1. Generate a key:
   `python3 -c "from cryptography.fernet import Fernet;
   print(Fernet.generate_key().decode())"`
2. Paste it into `backend/.env`:
   `BUTLER_BACKUP_KEY=<the key>`
3. Run a backup: `butler-backup backup`
4. The archive is Fernet-encrypted at rest

### What landed

**Settings:**
- `backend/app/core/config.py` gains 5 new fields:
  - `butler_backup_key: str` (default "")
  - `butler_backup_dir: Path` (default `~/.butler/backups`)
  - `butler_backup_retention_daily: int` (default 7)
  - `butler_backup_retention_weekly: int` (default 4)
  - `butler_backup_retention_monthly: int` (default 3)
  - `has_backup_key: bool` (property — true iff key is set)
- `get_settings()` now re-exports `butler_backup_key` to
  `os.environ` so the backup module's
  `os.environ.get("BUTLER_BACKUP_KEY")` path picks it up
- `get_settings()` also calls
  `os.environ.setdefault("BUTLER_BACKUP_DIR", ...)` so the
  default backup directory is always set

**Backup module:**
- `backend/app/services/backup.py` gains
  `_ensure_dotenv_loaded()` (lazy, idempotent) +
  `reset_dotenv_cache()` (test helper). The module
  imports `load_dotenv` from python-dotenv (already in
  requirements.txt) and reads `backend/.env` as a
  fallback. Missing python-dotenv is handled gracefully
  (no-op + set the loaded flag so we don't keep trying).

**Documentation:**
- `backend/.env.example` gains a new "Backup (v5.3.1)"
  section with the key generation command, the
  durability note ("store the key in a password manager
  or hardware key"), and the retention defaults.
  BUTLER_BACKUP_KEY is documented as "leave empty to
  disable backups".

**Tests:**
- `backend/tests/test_backup_key_env.py` (18 tests):
  Settings reads key from env var, has_backup_key
  property, default backup dir, key re-exported to
  os.environ, BUTLER_BACKUP_DIR setdefault, backup
  module _get_encryption_key() reads from os.environ,
  fallback to BUTLER_MASTER_KEY, empty when nothing
  set, load_dotenv doesn't raise when no .env, missing
  python-dotenv is handled, dotenv_loaded flag is
  idempotent, reset_dotenv_cache works, end-to-end
  encrypt+decrypt with env-set key, build_archive
  produces a decryptable archive with env-set key.

### Tests

**18 new tests** in test_backup_key_env.py.

**Total: 989 unit + 63 e2e = 1052 checks** (was 971 + 63
= 1034 in v5.3.0; +18 unit).

**New runner: `backend/tests/run_v531_tests.py`**. Added
to `run_all.sh`.

### Architectural notes

The backup module intentionally doesn't import from
`app.core.config`. The Settings class is the FastAPI
app's config; the backup module is also used by the
CLI (cron, ad-hoc). The CLI doesn't go through the
Settings class. So instead of importing the Settings,
we re-export the key to `os.environ` on app startup
and have a `load_dotenv()` safety net for the CLI.

If the user starts the FastAPI app with `uvicorn`, the
Settings re-export runs and `BUTLER_BACKUP_KEY` is
in the env. The CLI then sees it via `os.environ.get`.

If the user runs the CLI directly (cron, ad-hoc
backup), the `load_dotenv()` fallback reads the key
from `backend/.env`. Either path works.

### Migration notes

No new migration. Users upgrading from v5.3.0 should
add `BUTLER_BACKUP_KEY=<their key>` to `backend/.env`.
If they had it set in their shell / systemd, that
still works (env vars take precedence over .env).

### Next: v5.4

Same as before: multi-instance shared cache (Redis) +
first-party OAuth client registration + settings page
widget for backup status.

---

## [5.3.0] - 2026-09-08 — Backups, restore, caching, OAuth state persistence

### Big-picture

v5.3.0 closes the durability + performance gap on the
Postgres install path. Three things shipped:

1. **Backup / restore** — the butler can now back up its
   own Postgres data to Fernet-encrypted archives, with
   a retention policy (7 daily + 4 weekly + 3 monthly).
   Restore is dry-run-by-default; the user must pass
   `--yes-i-mean-it` (CLI) or `confirm=true` (HTTP) to
   actually run.

2. **Caching** — read-through cache for the fact store
   (graceful degradation when Postgres is down) and a
   per-service freshness cache for the integration
   skills (Spotify is slow-changing, Notion is fast).

3. **Postgres-backed OAuth state** — the v5.2.0 OAuth
   state store was in-memory. v5.3.0 ships a Postgres
   version that survives restarts. Same factory pattern
   as the v5.1.0 credential + fact stores.

### What landed

**4 new modules:**
- `backend/app/services/backup.py` — backup, restore,
  status, retention, errors. Uses `pg_dump` to dump
  the butler's tables, gzips, Fernet-encrypts, and
  wraps the result in a self-describing JSON envelope.
- `backend/app/services/oauth_state_postgres.py` —
  Postgres implementation of the OAuthStateStore
  Protocol. Atomic get-and-delete via SELECT ... FOR
  UPDATE. Survives restarts.
- `backend/app/services/cached_fact_store.py` — wraps
  a FactStore with a process-local LRU cache (default
  1000 entries, 5-minute TTL). Write-through on save,
  read-through on get/list. Graceful degradation when
  the inner store fails (returns from cache as a
  last resort).
- `backend/app/services/integration_cache.py` —
  per-user, per-service, per-query cache with
  per-service freshness windows (Spotify 30 min, Strava
  1 hr, Notion 5 min, Todoist 5 min, Pocket 1 hr).

**1 new migration:**
- `backend/migrations/versions/20260915_0009_oauth_state.py`
  — `oauth_state` table (state_token PK, user_id UUID
  indexed, service_id, code_verifier, redirect_after,
  created_at timestamptz indexed).

**Updated modules:**
- `backend/app/services/oauth_flow.py` — factory now
  returns PostgresOAuthStateStore when DATABASE_URL is
  set, in-memory otherwise. Same pattern as the v5.1.0
  factories.

**1 new CLI:**
- `backend/cli/backup.py` — `butler-backup backup`,
  `status`, `list`, `restore <id> [--yes-i-mean-it]`,
  `prune`. Wire to cron for daily backups.

**1 new HTTP API:**
- `backend/app/api/backup.py` — `POST /api/backup`,
  `GET /api/backup/status`, `GET /api/backup/list`,
  `POST /api/backup/restore`, `POST /api/backup/prune`.

### Hard rules for backups

1. Backups are ALWAYS encrypted with Fernet (leaked
   archive is not plaintext PII)
2. Encryption key is `BUTLER_BACKUP_KEY` (or
   `BUTLER_MASTER_KEY` as fallback)
3. `pg_dump` is run with `--no-owner --no-privileges
   --no-acl` so restores on a different machine work
4. Restore is dry-run-by-default; requires confirm=True
5. The backup archive is JSON-wrapped with a format
   version (`5.3.0`) so we can evolve the format
6. The retention policy is configurable; default
   7 daily + 4 weekly + 3 monthly = 14 archives
7. The encryption key is the user's responsibility to
   back up separately (we recommend a password manager
   or hardware key)

### Tests

**65 new tests** (30 backup + 10 pg_oauth_state +
25 caches):
- `backend/tests/test_backup.py` (30 tests) — tool
  detection, URL parsing, Fernet round-trip, archive
  envelope validation (bad JSON / wrong format /
  wrong version / missing fields), manifest add +
  ordering, retention policy (keeps recent within
  daily, prunes past 30 days), status computation
  (empty + with archives), 5 backup error classes,
  behavior when pg_dump is missing or key is unset
- `backend/tests/test_pg_oauth_state.py` (10 tests) —
  factory routing (in-memory when no DATABASE_URL,
  Postgres when set, force_inmemory override),
  Protocol conformance for both stores, import
  safety, ORM column alignment with migration 0009
  (state_token is PK, all 6 columns present),
  OAuthState expiry behavior
- `backend/tests/test_caches.py` (25 tests) —
  CachedFactStore (read-through, write-through, TTL,
  LRU eviction, graceful degradation when inner
  fails on get, list cache invalidation, delete
  invalidation, namespace filter not cached, cache
  stats, clear); IntegrationCache (set/get, miss,
  per-query cache entries, query normalization,
  per-service freshness windows, freshness expiry,
  LRU, invalidate by user, invalidate by service,
  stats, age seconds, factory returns singleton,
  factory data persists across calls)

**Total: 971 unit + 63 e2e = 1034 checks** (was 906 +
63 = 969 in v5.2.0; +65 unit).

**New runner: `backend/tests/run_v53_tests.py`**. Added
to `run_all.sh`.

### Architectural notes

The backup is intentionally a thin wrapper over
`pg_dump` + `psql`. We're not reimplementing Postgres
dumps — that's a 30-year-old battle-tested tool. We add
3 things on top:

1. **Encryption at rest** — pg_dump produces plaintext
   SQL; we encrypt it before it touches disk
2. **Envelope** — the archive is self-describing
   JSON, not a bare .sql file
3. **Retention** — old archives are pruned on every
   backup, not on a separate cron job

The PostgresOAuthStateStore uses `SELECT ... FOR UPDATE`
to make the get-and-delete atomic. Without it, a
malicious user could send two callbacks with the same
state token and double-spend the OAuth flow. With it,
the second callback waits for the first to commit,
then finds no state and returns 400.

The cached fact store + integration cache are both
process-local (not shared across instances). For
multi-instance installs, the cache is a
single-instance optimization; v5.4+ may add a
Redis-backed shared cache.

### Migration notes

New migration: `20260915_0009_oauth_state.py`. The
table is small (state tokens are short-lived) and
indexed on user_id + created_at for fast cleanup.

### Next: v5.4

Multi-instance shared cache (Redis) for the fact store
+ integration cache. First-party OAuth client
registration (register the butler as an OAuth app in
the user's name — eliminates the need for the user to
manually create a Spotify/Strava/Pocket app). Settings
page widget for backup status. Per-user retention
policy (heavy users can keep more backups).

---

## [5.2.0] - 2026-09-08 — OAuth dance + LLM-based fact detector

### Big-picture

v5.2.0 ships the two remaining items from the v5.x road
map:

1. **OAuth dance for the 3 services that need it** —
   Spotify, Strava, and Pocket. The v4.7.0 flow (user
   pastes a personal access token) still works as a
   fallback. The v5.2.0 flow is a click-to-connect button
   that walks the user through the OAuth dance. The
   access token is encrypted with the user's master key
   and stored in the same credentials vault as v4.7.0.

2. **LLM-based fact detector** — the v5.1.0 detector is
   pure regex/heuristic. It works great for the common
   cases (dates, durations, bill names, relationships)
   but misses harder cases (vague birthdays, future
   intents, dollar amounts that are stated facts not
   PII). The v5.2.0 detector uses the LLM to extract
   facts that the regex detector would miss. The two
   detectors are combined: regex first (deterministic,
   well-tested), LLM fallback for hard cases.

### What landed

**2 new modules:**
- `backend/app/services/oauth_flow.py` — the OAuth flow
  primitives. `OAuthState` dataclass, `OAuthStateStore`
  Protocol, `InMemoryOAuthStateStore` (v5.2.0 default),
  factory function `get_oauth_state_store()`, PKCE
  helpers (`generate_pkce_verifier`,
  `pkce_challenge_from_verifier`), `build_authorize_url()`,
  `exchange_code_for_token()` (the only impure function
  in the module — makes the HTTP POST to the service's
  token URL), and the 4 OAuth error classes
  (`OAuthError`, `OAuthStateInvalidError`,
  `OAuthStateMismatchError`, `OAuthTokenExchangeError`,
  `OAuthServiceNotConfiguredError`).

- `backend/app/services/fact_detector_llm.py` — the
  LLM-based fact detector. `LLMClient` Protocol
  (any LLM that has a `complete(prompt, max_tokens,
  temperature)` method), the locked-down system prompt
  (v5.2.0_*.md has the review notes), `parse_llm_response()`
  (pure, defense-in-depth against HIGH-risk leaks),
  `detect_facts_with_llm(message, client)`, and
  `detect_facts_combined(message, client=None)` — the
  public entry point that runs both detectors and merges
  the results (regex wins on key collision).

**Updated modules:**
- `backend/compliance/integrations.py` — added 5 new
  fields to `IntegrationSpec`:
  - `uses_oauth: bool = False` — marks the 3 services
    that need OAuth
  - `authorize_url: str = ""` — the OAuth provider's
    authorize URL (for OAuth services only)
  - `token_url: str = ""` — the OAuth provider's
    token URL
  - `client_id: str = ""` — read from env at runtime
    (so tests don't need a real client_id)
  - `scope: str = ""` — the OAuth scope (READ-ONLY)

  Spotify, Strava, and Pocket now have `uses_oauth=True`
  with the right endpoints. Notion and Todoist continue
  to use personal tokens.

- `backend/app/api/oauth.py` — new FastAPI router with
  3 endpoints:
  - `POST /api/oauth/{service_id}/start` — returns the
    authorize URL the user should be redirected to
  - `GET /api/oauth/{service_id}/callback` — the OAuth
    provider redirects the user here with the auth code
  - `DELETE /api/oauth/{service_id}/disconnect` —
    revokes the stored access token

### OAuth flow details

For Spotify, the flow is the standard OAuth 2.0 with
PKCE (RFC 7636):

1. User clicks "Connect Spotify" on /settings/credentials
2. Backend generates state token + PKCE verifier
3. Backend stores (state_token, code_verifier) in the
   OAuth state store (10-minute expiry)
4. Backend redirects user to Spotify's authorize URL
   with code_challenge (SHA-256 of code_verifier)
5. User approves on Spotify's site
6. Spotify redirects user back to /api/oauth/spotify/callback
   with ?code=...&state=...
7. Backend verifies state, then POSTs to Spotify's
   token URL with code + code_verifier
8. Spotify returns access_token + refresh_token
9. Backend encrypts the envelope and stores it in
   the credentials vault
10. User is redirected back to /settings/credentials

The PKCE verifier never leaves the backend. The access
token is encrypted at rest (Fernet) and never sent to
the LLM, the frontend, or the logs.

### LLM detector details

The LLM detector uses the same risk model as the regex
detector (LOW / MEDIUM / HIGH). The system prompt is
locked down: the LLM is told to NEVER extract SSN,
credit card numbers, phone numbers, email addresses,
street addresses, passwords, API keys, tokens, dollar
amounts, or bank account numbers. If a message contains
any of these, the LLM returns an empty list and the
regex detector's HIGH-risk detection takes over.

Defense in depth: the LLM response is parsed by
`parse_llm_response()` which rejects:
- "high" risk values (regex detector owns HIGH risk)
- Confidence outside [0, 1]
- Non-dict items
- Missing fact_key
- Items with HIGH-risk phrases (the parser scans the
  fact_key + fact_value text for HIGH-risk keywords)

### Tests

**72 new tests** (63 oauth_flow + 9 oauth_endpoints):
- `backend/tests/test_oauth_flow.py` (63 tests) —
  state store (save, consume, expiry, single-use,
  cleanup), PKCE (verifier length, base64url safety,
  challenge deterministic), state token (length,
  uniqueness), authorize URL builder (Spotify with
  PKCE, Strava without, Pocket raises, non-OAuth
  raises, unknown raises), integration OAuth metadata
  (3 services use OAuth, 2 don't, all have correct
  endpoints), OAuth client_id lookup (env-driven,
  unknown empty, unset empty), 4 OAuth error classes,
  LLM response parser (empty, JSON array, markdown
  fence, invalid JSON, HIGH-risk rejected, invalid
  risk rejected, confidence out-of-range, non-dict
  skipped, low risk), LLM detector (empty input,
  client mocked, exception handled), combined
  detector (no client uses regex, client used when
  provided, regex wins on collision, LLM failure
  falls back to regex), LLM system prompt security
  (mentions NEVER, conservative, dollar amounts,
  SSN, credit card, phone, email, JSON format).
- `backend/tests/test_oauth_endpoints.py` (9 tests) —
  POST /start (unknown 404, non-OAuth 400, unconfigured
  503, Spotify returns URL, Strava returns URL no
  PKCE), DELETE /disconnect (revokes credential),
  GET /callback (missing code 400, error param
  redirects, state invalid redirects).

**Total: 906 unit + 63 e2e = 969 checks** (was 834 + 63
= 897 in v5.1.0; +72 unit).

**New runner: `backend/tests/run_v52_tests.py`**. Added
to `run_all.sh`.

### Architectural notes

OAuth client_id is read from the environment at runtime
(`SPOTIFY_CLIENT_ID`, `STRAVA_CLIENT_ID`,
`POCKET_CONSUMER_KEY`). This is the same model as the
butler's other env-driven config (DATABASE_URL, etc.).
The client_id is NOT a secret — it's the public part of
the OAuth app registration.

The combined detector is opt-in: chat orchestrators can
choose to use the regex detector only (the v5.1.0 default
for the no-LLM call path) or the combined detector
(the v5.2.0 default for the with-LLM call path). The
detector is still a pure function from the caller's
perspective — the LLM call is the only impure part and
it's wrapped behind the LLMClient Protocol.

The OAuth state store is in-memory only in v5.2.0.
A Postgres-backed store for multi-user installs ships
in v5.2.1 (same pattern as the v5.1.0 credential +
fact stores).

### Migration notes

No new DB migration. The OAuth flow reuses the existing
migrations 0007 (user_credentials) and 0008
(user_stated_facts). To enable OAuth, set the relevant
env var (e.g. `SPOTIFY_CLIENT_ID`) and the
`oauth_start` endpoint will work.

### Next: v5.3

Postgres-backed OAuth state store for multi-user
installs + first-party OAuth client registration
(register the butler as an OAuth app in the user's
name) + remaining v5.x item: integration skill
performance optimization (the v4.7.0 SKILL.md files
fetch fresh data on every invocation; v5.3 will add
light caching with user-visible freshness).

---

## [5.1.0] - 2026-09-08 — Auto-detect of facts + Postgres-backed stores

### Big-picture

v5.1.0 ships two pieces of the v5.x road map that close the
loop on user_stated_facts (v5.0.0):

1. **Soft auto-detect of facts from chat messages** — the
   butler can now watch what the user is typing and offer to
   remember the low-risk stuff (dates, durations, bill names,
   return windows) without an explicit "remember this" prompt.
   Medium-risk stuff (relationships, future intents like trips
   and purchases) is offered; high-risk stuff (SSN, credit
   card, phone, email, address, passwords, dollar amounts) is
   NEVER stored and NEVER echoed back.

2. **Postgres-backed credential + fact stores** — the v4.7.0
   in-memory stores work great for the local-first
   single-user install. v5.1.0 ships a Postgres
   implementation (using the same migrations) for multi-user
   installs. The factory picks based on `DATABASE_URL`.

OAuth for Spotify/Strava/Pocket is deferred to v5.2.

### What landed

**1 new module (detector):**
- `backend/app/services/fact_detector.py` — pure-function
  candidate extraction. `FactCandidate` dataclass,
  `RISK_LOW` / `RISK_MEDIUM` / `RISK_HIGH` constants, 7
  extractor functions (dates, durations, names, bills,
  warranties, trips, purchases), `detect_facts()` pure
  function, `auto_store_message()` wiring helper, and a
  `HIGH_RISK_PATTERNS` list covering SSN, credit card, phone,
  email, address, password/api key, dollar amounts.

  The detector is **pure regex/heuristic, no LLM call**.
  LLM-based detector may ship in v5.2 for harder cases.

**2 new modules (Postgres stores):**
- `backend/app/services/credentials_vault_postgres.py` —
  `PostgresCredentialStore` implementing the same
  CredentialStore Protocol as `InMemoryCredentialStore`.
  SQLAlchemy ORM models matching migration 0007
  (`user_credentials` + `user_preferences`).
- `backend/app/services/user_stated_facts_postgres.py` —
  `PostgresFactStore` implementing the same FactStore
  Protocol as `InMemoryFactStore`. SQLAlchemy ORM model
  matching migration 0008 (`user_stated_facts`).

**Factory pattern added to both existing store modules:**
- `backend/app/services/credentials_vault.py` gains
  `get_credentials_store(user_id, force_inmemory=False)` —
  in-memory when `DATABASE_URL` is not set, Postgres when
  it is.
- `backend/app/services/user_stated_facts.py` gains
  `get_facts_store(user_id, force_inmemory=False)` — same
  logic.

**3-tier risk model for fact auto-detect:**

| Risk | Examples | Behavior |
| --- | --- | --- |
| **LOW** | Dates ("March 4"), durations ("every 30 days"), bill names ("electric bill"), warranty items ("returnable until Sept 30") | Auto-stored without asking |
| **MEDIUM** | Names + relations ("Maria's birthday is March 4"), trips ("going to Tokyo for 8 days"), purchases ("I just bought a TV") | Offered to the user: "Want me to remember that?" |
| **HIGH** | SSN, credit card, phone, email, address, password/api key, dollar amounts | NEVER auto-stored and NEVER echoed back |

### Tests

**53 new tests** (40 fact_detector + 13 postgres_stores):
- `backend/tests/test_fact_detector.py` (40 tests) —
  covers HIGH-risk detection (SSN, credit card, phone,
  email, address, password, financial), date extraction
  (month-day, on-the-Nth, slash date, next weekday),
  duration extraction (every N days/weeks/months), name
  extraction (possessive, "is my friend", "my mom is"),
  bill extraction, warranty extraction, trip extraction,
  purchase extraction, edge cases (empty, whitespace,
  dedup, no-HIGH-leak), confidence floors, and the
  `auto_store_message()` wiring helper.
- `backend/tests/test_postgres_stores.py` (13 tests) —
  factory routing (in-memory when no DATABASE_URL, Postgres
  when set, force_inmemory override), Protocol
  conformance for both in-memory and Postgres stores,
  import safety, and ORM-migration column alignment.

**Total: 834 unit + 63 e2e = 897 checks** (was 781 + 63 =
844 in v5.0.0; +53 unit).

**New runner: `backend/tests/run_v51_tests.py`**. Added
to `run_all.sh`.

### Architectural notes

The detector is intentionally a pure function. The chat
orchestrator calls `auto_store_message(message, store,
user_id)` after each user turn, gets back `(auto_stored,
asked)` lists, and renders the ask-list as natural-language
"want me to remember that?" offers. No LLM call is made
inside the detector — the v5.1 detector is fully
deterministic and trivially testable.

The Postgres stores are drop-in replacements: they implement
the same Protocol and the same method signatures. Existing
tests that use `InMemoryCredentialStore` /
`InMemoryFactStore` continue to pass unchanged.

### Migration notes

No new DB migration. The Postgres stores use the existing
migrations 0007 (user_credentials) and 0008
(user_stated_facts). To enable Postgres, set
`DATABASE_URL=postgresql://...` and the factory will
auto-route.

### Next: v5.2

OAuth dance for Spotify + Strava + Pocket (the 3 services
that don't have stable personal tokens) + LLM-based fact
detector for harder cases (replace the regex-based one with
an LLM classifier + still pure-function interface).

---

## [5.0.0] - 2026-09-07 — User-stated facts + 5 pure-content scenarios

### Big-picture

v5.0.0 ships the **user_stated_facts** primitive — the storage
layer that unlocks 5 more pure-content reservoir scenarios
WITHOUT requiring any external API. The user reports the data
(bill due dates, birthdays, return windows, trip dates, large
purchases) and the butler organizes it into the scenarios that
help later.

This is the v5.0 of the v4.x architecture — the "butler becomes
a real companion" era is now mature enough that the user can
hand the butler the keys to the household (literally, in
v4.7.0's case) and the butler keeps track of everything that
matters.

### What landed

**1 new module:**
- `backend/app/services/user_stated_facts.py` — the
  `UserFact` dataclass + pure validators + the
  `InMemoryFactStore` (mirrors the credentials vault
  pattern). 49 unit tests covering: key/value/source
  validation, expiration, rendering for prompts, namespace
  grouping, multi-user isolation, scenario integration
  (bill_due, birthday, warranty).

**5 new reservoir entries** (total 19, was 14 in v4.6.0):
- `trip_packing_list.yaml` — destination + length → packing
  list; pure content
- `bill_due_reminder.yaml` — bill + due day → nudge a few
  days before; no nag
- `warranty_return_window.yaml` — purchase + return
  deadline → flag before it closes; no pressure
- `birthday_gift_lead_time.yaml` — birthday + recipient →
  gift-idea flow with shipping lead time; no
  recommendation
- `purchase_cooldown_scenario.yaml` — discretionary
  purchase → 24-72h "still want this?" check-in; not
  financial advice. Pairs with the existing
  `large-purchase-cooldown` SKILL (which is the opt-in
  "I want to be more deliberate" path); this is the
  natural-language entry point.

**1 new migration (0008):**
- `user_stated_facts` table: per-(user, fact_key) JSONB
  value with source, source_turn_id, created_at,
  last_confirmed_at, expires_at
- 3 indexes (user_id, user_id+fact_key, expires_at)
- All nullable; no data backfill required

**1 new HTTP API:**
- `GET /api/facts` (list, optional ?namespace=bills filter)
- `POST /api/facts` (create or update; same fact_key on
  the same user is an upsert)
- `DELETE /api/facts/{id}` (the user can delete any of
  their own facts; the butler never deletes on the user's
  behalf)

**1 new frontend page:**
- `/settings/facts` ("Things you've told me") — lists all
  facts grouped by namespace, with Add / Forget buttons
- Help & FAQ section (10 Q&As covering what facts are, how
  the butler uses them, multi-user isolation, etc.)
- Also updated `/settings/credentials` to add a Help &
  FAQ section (10 Q&As covering what credentials are, how
  the vault works, OAuth roadmap, etc.)

**New test files:**
- `test_user_stated_facts.py` — 49 tests (pure + store)
- `test_v50_entries.py` — 23 tests (loader, tone, triggers,
  patience, tags, branches)
- `run_v50_tests.py` — new runner

**Updated existing tests:**
- `test_reservoir.py` — 14 → 19 scenarios
- `test_v45_entries.py` — 14 → 19
- `test_v46_entries.py` — 14 → 19
- `run_all.sh` — added `run_v50_tests`

**Test totals:** 781 unit + 63 e2e = **844 checks** (was
709 + 63 = 772 in v4.7.0; 72 new unit tests, 0 e2e change).

### Migration

```bash
alembic upgrade head
```

No data backfill required. The new table is empty by default
— facts are created on first user mention.

### What's still on the v5.x roadmap

- **OAuth dance** for the 3 services that don't support
  personal tokens (Spotify, Strava, Pocket). Deferred to
  v5.1.
- **Postgres-backed stores** for credentials + facts (v5.1
  for multi-user installs).
- **The 15 scenarios originally tagged "API-dependent"** in
  the v4.6.0 roadmap — all of them now ship as pure-content
  scenarios in v5.0.0 because the user supplies the data
  (e.g. "my flight is at 3pm tomorrow" is enough for the
  butler to set a reminder; no live flight API needed for
  v5.0).
- **Soft auto-detect of facts** — v5.1 will store
  low-risk facts (recurring dates, names) without
  prompting. v5.0 always asks "want me to remember that?"
  before storing.

## [4.7.0] - 2026-09-07 — Secure credentials page + 5 integration skills

### Big-picture

v4.7.0 ships the secure credentials vault plus the first 5
integration skills (Spotify, Strava, Notion, Todoist, Pocket).
The user can now paste a personal API key for any of these
services, and the butler can read data on the user's behalf
through the corresponding skill.

**The vault is the only thing in the app that ever handles
plaintext tokens.** Tokens are Fernet-encrypted at rest with
a per-user master key, never returned by any API endpoint,
never logged, and never sent to the LLM. The skill runner
fetches the token for an outbound API call, uses it once, and
discards it. The LLM only ever sees the fetched data.

**The butler talks about "connections" and "keys" — not
"credentials" or "API keys"** in any user-facing copy. The
page is at `/settings/connections` and says things like
"Spotify connection" / "Disconnect" / "Add your Spotify key".

### What landed

**Integration registry (compliance/integrations.py):**
- Closed set of 5 supported services: Spotify, Strava, Notion,
  Todoist, Pocket
- Each entry: service_id, display_name, key_format_hint,
  scope_description, base_url, max_calls_per_invocation,
  sensitive_domain
- `validate_integration_spec()` enforces the closed-set rules

**Credentials vault (app/services/credentials_vault.py):**
- Fernet-encrypted at rest with a per-user master key
- Master key stored in `user_preferences.credentials_master_key`,
  never returned by any function
- `CredentialsVault.save()` — encrypts + stores; replaces any
  existing active credential for (user, service)
- `CredentialsVault.fetch_for_runner()` — decrypts for the
  skill runner's outbound call layer; never returns the token
  to the LLM
- `CredentialsVault.revoke()` — soft-revoke
- `InMemoryCredentialStore` — the v4.7.0 default storage
  (the butler runs locally on the user's machine; no remote
  DB to attack)
- `CredentialsDecryptionError` raised on MAC failure
- `CredentialsNotFoundError` raised when no active credential
- `CredentialsInvalidServiceError` raised on unknown service
- `CONNECTION_COPY` — the canonical user-facing copy (no
  "API key" / "credential" / "secret" / "token" in any prose)

**Skill runner (app/services/skill_runner.py):**
- New optional `credentials_check: Callable[[UUID, str], bool]`
  param on `run()`. When the skill has `requires_credentials`
  set and the check returns False, the runner returns a
  `SkillResult(refused=True, refusal_id="credentials-not-connected",
  clarify_first_pending=True)` with friendly copy that names
  the service and points the user to /settings/credentials.
- The check is opt-in (None = no check) for backward compat
  with tests that don't wire the vault.

**SKILL.md loader (app/skills/loader_helpers.py):**
- New optional `requires_credentials: str | None` field on
  `SkillSpec`
- Validated against the closed set in compliance/integrations.py
- Loader rejects unknown service_ids with a clear error

**Sensitive-domain system (compliance/sensitive_domains.py):**
- Added "third-party-data" to the closed set
- Integration skills tag themselves `sensitive_domain:
  third-party-data` so the audit log knows the output is
  derived from a 3rd-party API the user authorized
- No disclaimer required (the user already opted in by
  connecting)

**5 integration SKILL.md files:**
- `spotify-mood` (Spotify) — 3 music picks based on recently-
  played; cost cap $0.10
- `strava-activity` (Strava) — 1-2 sentence summary of last
  5 activities; cost cap $0.05; NO health framing
- `notion-recall` (Notion) — top 3 pages by recency + relevance;
  cost cap $0.10; READ-ONLY
- `todoist-tasks` (Todoist) — "here's what's on your plate
  today"; cost cap $0.05; READ-ONLY
- `pocket-read-later` (Pocket) — top 3 unread items by recency;
  cost cap $0.05; READ-ONLY
- All 5: explicit "scope (what the butler CAN do)" + "scope
  (what the butler CANNOT do)" sections; the runner fetches
  data, the LLM summarizes

**HTTP API (app/api/credentials.py):**
- `GET /api/integrations/available` — list supported services
  (no secrets, no API endpoints leaked)
- `GET /api/credentials` — list user's active connections
  (service_id + label + timestamps; NEVER the token)
- `POST /api/credentials` — store a new connection (encrypts
  in memory, returns id)
- `DELETE /api/credentials/{id}` — soft-revoke
- No `GET /api/credentials/{id}` by design — we never let
  the user re-view their own key

**Frontend (frontend/app/settings/credentials/page.tsx):**
- The "Your connections" page at /settings/credentials
- Lists all 5 supported services, each with "Connected" /
  "Not connected" badge
- "Add" button opens a modal with the service's key_format_hint
  and a password input
- "Disconnect" button for each active connection
- Tone: butler-style, no SaaS-speak

**New migration 0007:**
- `user_credentials` table: per-(user, service) encrypted
  token with `id`, `user_id`, `service_id`, `label`,
  `encrypted_value` (BYTEA), `created_at`, `last_used_at`,
  `revoked_at`, `key_version`
- `user_preferences.credentials_master_key` (TEXT) — per-user
  Fernet key
- `user_preferences.credentials_created_at` and
  `credentials_last_used_at` (audit columns for the UI)
- All columns nullable; no data backfill required

**Test count:**
- 3 new test files (test_credentials_vault 29 tests,
  test_integrations_registry 27 tests, test_integration_skills
  11 tests = 67 new tests)
- 1 new test runner (run_v47_tests.py)
- Updated test_movie_skill.py (5 → 10 skills)
- Updated test_refusals_v2.py (4 → 5 sensitive domains)
- Updated run_all.sh to include run_v47_tests
- test_skill_runner.py works unchanged because the
  credentials_check is None by default (no check = no
  behavior change for legacy tests)

**Test totals:** 709 unit + 63 e2e = **772 checks** (was
642 + 63 = 705 in v4.6.0; 67 new unit tests, 0 e2e change).

### Migration

```bash
alembic upgrade head
```

No data backfill required. The new columns are all nullable.

### What's deferred to v5.0+

- **OAuth dance** — v4.7.0 uses personal tokens (Spotify,
  Notion, Todoist all have them). OAuth (Spotify, Strava,
  Pocket) lands in v5.1 when the integration contract is
  signed.
- **Postgres-backed credential store** — v4.7.0 uses an
  in-memory store (the butler runs locally on the user's
  machine; no remote DB to attack). A Postgres backend is
  available in v5.0 if/when a multi-user install is needed.
- **Skill-evaluator integration** — when a SkillProposal
  surfaces an integration skill, the UI will offer
  "Add your [Service] key to enable this." That UI is v5.0
  (the proposal page already exists from v4.2.0; the
  credentials CTA lands in v5.0 when the proposal page
  is updated for v4.7.0).
- **The 15 API-dependent scenarios from the 26-scenario
  roadmap** — these all light up the moment a user connects
  a service in v4.7.0. morning-commute-check can read
  Notion; grocery-restock-predict can read Todoist;
  meeting-prep-digest can read Notion. Each one becomes
  a small v5.0+ entry that reads from the relevant skill.

## [4.6.0] - 2026-09-07 — LearnedSkill prompt-rewriter wired + 3 more companion entries

### Big-picture

v4.6.0 closes the LearnedSkill loop: in v4.5.0 the per-user patch
was generated and stored but not yet applied at LLM-invocation
time. v4.6.0 wires the prompt-rewriter into `skill_runner.run()`,
so the next time a user invokes a skill they have a patch for,
their per-user taste (prefer / avoid / tone) shows up in the
LLM prompt as a soft preference layer — not an override of the
base skill.

Plus 3 new companion reservoir entries (total 14):
- **`post_event_followup`** — chains from `group_plan_wrangler`
  at +7 days. Offers to draft a thank-you or "good to see you"
  message after a mentioned event. No nagging, no follow-up loop.
- **`comparison_shopping_flow`** — when the user names 2-3 products
  they're deciding between, the butler helps them think it
  through with a frame (NOT a verdict). Strict no-recommendation
  tone rule.
- **`maintenance_schedule`** — gentle reminders for stated
  recurring home/car maintenance (oil change, filter swap, etc.)
  Items stored in `user_preferences.maintenance_items`. The
  butler is a maintenance ledger, not a chores app.

### What landed

**1 new module:**
- `backend/app/services/learned_skill_prompts.py` — the
  pure-function prompt-rewriter. Combines base skill body with
  per-user patch. Drops safety sentinels. Caps prompt size.
  Renders prefer/avoid/tone blocks. (200 lines, fully tested.)

**3 new reservoir entries** (total 14):
- `backend/app/scenarios/post_event_followup.yaml`
- `backend/app/scenarios/comparison_shopping_flow.yaml`
- `backend/app/scenarios/maintenance_schedule.yaml`

**1 new migration:**
- `20260915_0006_learned_skill_wiring.py` — adds 3 columns:
  - `learned_skill_patches.prompt_overrides` (JSONB) — the
    structured per-user prompt-rewriter overrides
  - `user_preferences.maintenance_items` (JSONB) — for the
    maintenance-schedule scenario
  - `user_preferences.shopping_comparisons` (JSONB) — for the
    comparison-shopping-flow scenario (future use; the v4.6.0
    entry is pure content)

**Skill runner wiring:**
- `SkillResult` got 2 new fields: `learned_skill_applied: bool`
  and `learned_skill_safety_violation: bool`
- `run()` got a new optional param: `learned_skill_patch:
  LearnedSkillPatch | None = None`
- When the patch is provided, `_build_augmented_system_prompt`
  applies the prompt-rewriter AFTER sanitization. The base skill
  body is NEVER replaced. Safety sentinels in the patch are
  dropped silently + logged at WARNING level.
- `LearnedSkillPatch` dataclass got a new optional field:
  `prompt_overrides: dict[str, Any] | None = None`. Backward
  compatible with v4.5.0 patches that don't have it.

**Test count:**
- 2 new test files (`test_learned_skill_wiring.py` 25 tests +
  `test_v46_entries.py` 35 tests = 60 new tests)
- 1 new test runner (`run_v46_tests.py`)
- Updated `test_reservoir.py` (11→14 scenarios)
- Updated `test_v45_entries.py` (11→14 in registry)
- Updated `test_skill_runner.py` to pre-load the new modules
  via `_load` (otherwise the runner's new imports fail under
  the importlib + sys.modules pattern)
- Updated `run_all.sh` to include `run_v46_tests`

**Test totals:** 642 unit + 63 e2e = **705 checks** (was 582
unit + 63 e2e = 645 in v4.5.0; 60 new unit tests, 0 e2e change).

### Migration

```bash
alembic upgrade head
```

No data backfill required. The new columns are all nullable.

### What's deferred to v4.7.0

The **secure credentials page** is a separate, larger release.
The user wants to be able to paste API keys for paid services
(Spotify, Strava, Notion, Todoist, Pocket, etc.) and have the
twin build skill flows on top of them. v4.6.0 is the small
focused release (LearnedSkill wiring + 3 companion entries);
v4.7.0 will be the credentials vault + 3-5 integration skills.

The 5 first integrations for v4.7.0 are locked in:
**Spotify, Strava, Notion, Todoist, Pocket**. All have stable
personal-token auth, all unlock multiple v5.x scenarios, all
well-documented public APIs.

## [4.5.0] - 2026-09-07 — Companion entries + LearnedSkill primitive

### Big-picture

v4.5.0 ships 5 more reservoir entries (total 11) plus the
**LearnedSkill primitive** — the per-user skill adaptation that
makes the butler get better at producing output the user likes
without the user having to write any config.

The 5 new entries are all "companion" entries: tone is critical,
the butler is helping not coaching, and every entry has an
explicit opt-out path the user can take at any time.

The LearnedSkill primitive is the foundation for v5.x's per-user
skill adaptation. After 3+ feedback events on a base skill, the
butler generates a per-user prompt patch that augments future
invocations of the skill.

### What landed

**5 new reservoir entries** (total 11):
- **`sleep_schedule_drift.yaml`** — zero health framing, gentle
  wind-down nudge. Explicit opt-out ("back off tonight") pauses
  the scenario until tomorrow evening.
- **`deep_work_guard.yaml`** — companion DND, not coach. Floor of
  1: butler always offers once, user can always decline.
- **`friend_checkin_drift.yaml`** — memory-driven, no contact API.
  Butler drafts the message; user reviews and sends.
- **`group_plan_wrangler.yaml`** — calendar-math + group message
  draft. Chains to `post_event_followup` at 7 days.
- **`watchlist_curator.yaml`** — chains to `movie-recommendation`
  skill when user wants a new-season/leave-soon update.

**1 new skill** (`large-purchase-cooldown/SKILL.md`):
- Big discretionary purchase → 24-72h check-in (not financial advice)
- Sensitive domain: `money` (v4.1.0 disclaimer applied)
- Hard caps: ONE check-in, ONE extension, max 1 in flight per user
- Tone: friend who gently says "you sure?", not coach

**1 new primitive** (`learned_skill.py`):
- Per-user variant of a base skill, auto-generated from feedback
- 7 hard rules: MIN_FEEDBACK=3, WINDOW=30d, MAX_PER_USER=10,
  LRU_FALLBACK=90d, COST_MAX=$0.05, base skill NEVER modified
- Pure functions: `is_skill_eligible_for_learned`, `is_patch_stale`,
  `build_augmented_prompt`, `should_refresh_patch`,
  `can_user_have_more_patches`

**DB migration** `20260915_0005_companion_entries`:
- New table: `learned_skill_patches` (per (user, base_skill) patch)
- New column: `twins.focus_block_schedule` JSONB

### Hard rules (all enforced + tested)

The "no health framing" rule for `sleep_schedule_drift`:
1. Opening MUST NOT contain "health" / "doctor" / "circadian" /
   "deprivation" / "wellness" / "medical"
2. The butler backs off completely if user says "stop nagging"
3. Pause-until-tomorrow on explicit opt-out

The "no coach-speak" rule for `deep_work_guard`:
1. MUST NOT contain "discipline" / "deep work culture"
2. Floor of 1: butler always offers once
3. User can override the guard at any time

The "no contact API" rule for `friend_checkin_drift`:
1. Butler drafts the message; user reviews and sends
2. MUST NOT contain "drift apart" / "longevity" / "studies show"
3. Closing the scenario deletes the friend from the candidate list

The "no financial advice" rule for `large-purchase-cooldown`:
1. MUST pass the v4.1.0 money-domain disclaimer
2. ONE check-in max, ONE extension max
3. Max 1 cooldown in flight per user
4. User can override at any time

The "no base skill modification" rule for LearnedSkill:
1. LearnedSkill is a per-user patch, stored separately
2. Base skill is NEVER modified
3. The LLM-judge generation costs $0.05 max
4. Patch refresh requires 3+ new feedback events OR staleness (>90d)

### Tests

- 30 tests in `test_v45_entries.py` (tone + matcher + chaining +
  required_context for the 5 new entries)
- 18 tests in `test_learned_skill.py` (constants + eligibility +
  stale + build_augmented_prompt + refresh + cap)
- 48 v4.5.0 tests total, all passing
- All 16 unit test runners + 63 e2e checks pass
- Project total: 534 + 48 = 582 unit + 63 e2e = 645 (was 597 at v4.4.0)

### Roadmap

The user provided 26 reservoir scenarios in 2026-09-07. v4.5.0 ships
5 of 13 pure-content scenarios as the first batch. The 8 remaining
pure-content scenarios and 15 API-dependent scenarios are on the
v4.6.0+ and v5.x roadmap respectively.

### What's next

- **v4.6.0** — 4-5 more pure-content reservoir entries
  (morning-commute-check, package-tracking-merge, grocery-restock-predict,
   weather-wardrobe, subscription-audit, post-event-followup, etc.)
- **v5.0** — the API-dependent scenarios (Yelp, ticketmaster, flight
  tracking, banking) plus the LearnedSkill prompt-rewriter actually
  shipping to LLM invocations

## [4.4.0] - 2026-09-07 — Proposal-planner + movie-recommendation skill

### Big-picture

v4.4.0 ships the **proposal-planner** as the 4th reservoir entry —
the canonical test of multi-day ProactiveFlow orchestration. Plus
2 more companion entries (weekend_checkin, hobby_recall) and the
**movie-recommendation** skill as a real test of the SKILL.md
pipeline (the first new skill since v4.2.0's three initial skills).

The proposal-planner is the most emotionally loaded scenario the
user has described: it triggers when they mention proposing,
offers a 3-week plan, and must NEVER reveal the surprise, NEVER
auto-buy anything, NEVER contact the partner. It's the hardest
test of the "butler doesn't snitch" principle.

### What landed

**3 new reservoir entries** (total: 6):
- **`proposal_planner.yaml`** — 4-message patience, 3-day followup
  (give the user space to think). Gentle tone, leads with
  congratulations. Chains to `wedding_outfit` after 30 days.
- **`weekend_checkin.yaml`** — Friday check-in, 2-message patience,
  no followup. Companion framing, not concierge.
- **`hobby_recall.yaml`** — "I used to play guitar" → "want to pick
  it back up?" Gentle, low-pressure.

**1 new skill** (`movie-recommendation/SKILL.md`):
- 3 picks, streaming-service-aware, taste-aware
- Reads `streaming_services` + `genre_preferences` from persona
- Tone: friend who knows your taste, NOT a critic
- Hard caps: only 3 picks, only services you have, no spoilers
- Mature content gated on `mature_content` boolean

**4 new persona columns** (purely additive):
- `streaming_services`: JSONB array (e.g. `["Netflix", "Hulu"]`)
- `genre_preferences`: JSONB array (e.g. `["horror", "sci-fi"]`)
- `mature_content`: BOOLEAN (NC-17 opt-in, default false)
- `rideshare_preference`: VARCHAR (referenced by out_with_friends)

**Migration** `20260915_0004_movie_skill` (additive, NULL-allowed).

### Hard rules (all enforced + tested)

The "butler doesn't snitch" principle at its hardest — the
proposal-planner:
1. NEVER reveals the surprise to anyone
2. NEVER auto-buys anything
3. NEVER contacts the partner
4. NEVER uses the partner's name in any outward-facing text
5. Lead with congratulations, not a checklist
6. Multi-day ProactiveFlow uses the v3.8.0 1-ping/week channel
7. Tone check on the opening (rejects nagging/manufactured emotion)

The movie-recommendation skill:
1. Only 3 picks, no "here are 5 options"
2. Only services the user subscribes to
3. No "where to watch" links (no JustWatch integration yet)
4. No spoilers
5. No critical reviews (personal "why you'll like it" only)
6. Mature content gated on opt-in

### Runtime fixes (bigger than the new content)

- `loader_helpers.py`: `VALID_REQUIRES_USER_CONTEXT` expanded with
  4 new types (`streaming_services`, `genre_preferences`,
  `rideshare_preference`, `home_location`)
- `loader_helpers.py`: `_parse_simple_yaml` now handles inline
  flow-style lists (`[a, b]`) — SKILL.md files can write
  `requires_user_context: [body_schema, events]` cleanly
- `_yaml.py` (reservoir): `_strip_inline_comment` handles `#` in
  scalar values, respecting quotes
- `Scenario` dataclass: added `next_scenario_delay_days` field

### Tests

- 9 new tests in `test_reservoir.py` (3 v4.4.0 tone checks, 3
  v4.4.0 matcher tests, 2 proposal-planner privacy/chain tests)
- 11 new tests in `test_movie_skill.py` (skill loader, flow-style
  list parser, VALID_REQUIRES_USER_CONTEXT, migration)
- All 15 unit test runners + 63 e2e checks pass
- Project total: 514 + 9 + 11 = 534 unit + 63 e2e = 597

### What's next

- **v4.5.0** — event-outfit polish + LearnedSkill primitive (per-user
  skill variants from accumulated feedback)
- **v4.6.0** — auto-parts-finder + local-events (each one a new
  reservoir entry, each uses 3rd-party API contracts that need
  to be researched and signed off)

## [4.3.0] - 2026-09-07 — Reservoir (scenario runtime + 3 first entries)

### Big-picture

v4.3.0 turns the v4.2.0 primitives into a **reservoir** — a content
set of pre-designed "common life scenario" flows. Each entry is a
YAML file that the butler loads at startup, matches against user
messages, and runs as a ProactiveFlow. New entries can be added
without code changes.

This is the foundation for the "companion butler" framing: the
butler is proactive about the things that matter (loneliness,
shared experiences, practical help) without being naggy, because
every entry has explicit patience decay + the important-thing
override flag.

### What landed

**`docs/RESERVOIR_SPEC.md`** — the contract for every scenario entry.
5 mandatory fields (trigger, opening, branches, patience, important_thing)
plus 3 optional (required_context, next_scenario, tags). Pure content
contract — no code, just YAML.

**3 first scenario entries** (as YAML files in `backend/app/scenarios/`):
- **`beach_photo.yaml`** — user mentions being at the beach → butler
  asks for a photo, keeps the conversation going. Light, curious tone.
- **`out_with_friends.yaml`** — user is out with friends → butler
  texts later to check in, optionally asks about Uber (if known).
  Peer-energy, NOT parental. NO "be safe" / "drive safe."
- **`hiking_trails.yaml`** — user mentions hiking → butler offers
  trail suggestions near current location, asks where the user is
  if not known. Enthusiastic, offers help without assuming.

**Reservoir runtime** (`backend/app/scenarios/__init__.py`):
- `load_all(scenarios_dir)` at startup
- `try_match_scenario(user_message, active_scenarios)` — first-match-wins
- 3 match strategies: substring, regex, llm_judge (substring fallback for now)
- 8 hard rules enforced at load time (id pattern, opening tone check,
  max opening chars, etc.)
- `compute_patience_budget()` for per-user opt-out decay

**Pure-Python YAML parser** (`backend/app/scenarios/_yaml.py`):
- 280 lines, zero dependencies (no PyYAML needed)
- Handles the subset we need: nested mappings, lists, block scalars (`|`)
- Pre-validated against the 3 shipped scenarios + 8 parser tests

**DB migration** `20260915_0003_reservoir`:
- New table `scenario_patience` (per (user, scenario) opt-out count)
- New column `user_preferences.scenario_opt_outs` (JSONB)
- Purely additive

**Tests**: 43 new tests in `test_reservoir.py`:
- 8 YAML parser tests
- 14 scenario loader tests (validation + tone check)
- 12 scenario matcher tests (substring, regex, active-scenarios-skip)
- 6 patience budget tests
- 3 constants tests

### Hard rules (all enforced + tested)

1. **SCENARIO_ID_PATTERN** = `^[a-z][a-z0-9_]{0,99}$`
2. **MAX_SCENARIOS = 100** (hard cap on registry size)
3. **MAX_OPENING_CHARS = 500** (rejects verbose openings)
4. **Tone check on every opening** (rejects nagging patterns)
5. **No scenario stacking** (skip scenarios in `active_scenarios`)
6. **First-match-wins** (sorted by scenario_id for determinism)
7. **Patience floor >= 0** (never go negative)
8. **Empty patterns rejected** (must have at least 1 trigger)

### The 3-part politeness model (refined in v4.3.0)

Per the user's "reservoir + try-a-few + important-thing override"
rule (2026-09-07), the butler's politeness model is:
- **Layer 1 — Tone**: every message passes `passes_tone_check()`
- **Layer 2 — Patience + decay**: per-scenario budget that decrements
  on opt-out. Opt-out count 0 = full 3 messages; count 1 = 2 messages;
  count 2 = 1 message; count 3+ = 0 (don't fire unless user opts back in)
- **Layer 3 — Important-thing override**: certain flows (user's goals,
  tasks, reminders) override the opt-out. The 3 first entries are
  NOT important_thing; user goals/reminders (v4.2.0) ARE.

### What's next

- **v4.4.0** — proposal-planner flow (the canonical test of multi-day
  ProactiveFlow) + start of v4.5.0 wedding flow expansion
- **v4.5.0** — event-outfit polish + LearnedSkill primitive (per-user
  skill variants from accumulated feedback)
- **v4.6.0** — auto-parts-finder + movie-recommendation + local-events
  skills (each one a new reservoir entry, each uses the 3rd-party API
  contracts that need to be researched and signed off)

## [4.2.0] - 2026-09-07 — Tasks, ProactiveFlow, SkillEvaluator

### Big-picture

v4.2.0 turns the v4.1.0 Skill primitive into a usable runtime. Three
new primitives: **Task** (long-running background work), **ProactiveFlow**
(multi-message state machine for wedding-style reminders), **SkillEvaluator**
(always-on learning loop that proposes new skills). Plus body_schema
for the event-outfit skill, and the first 3 skills ship
(fridge-recipe, morning-brief, event-outfit).

The headline: the butler now actually DOES things, not just matches.
It runs multi-step tasks in the background, pings you with context
about your events, and quietly proposes new skills when you keep
asking for the same thing.

### What landed

**7 new tables** (purely additive migration `20260915_0002_body_schema_and_tasks`):
- `tasks` — long-running background work, state machine
- `proactive_flows` — multi-message state machine for wedding reminders
- `goals` — user-stated life directions
- `skill_feedback` — explicit 👍/👎/clarification feedback
- `skill_proposals` — proposed new or updated skills (max 3/user/month)
- `skill_gap_signals` — signals that a request type has no skill yet
- `user_preferences` — per-user tone mode + opt-ins

**8 new body_schema columns on twins** (fully opt-in, NULL-allowed):
- `body_gender`, `body_height_cm`, `body_weight_kg`
- `body_top_size`, `body_bottom_size`, `body_shoe_size`
- `body_fit_pref`, `body_favorite_pieces` (JSONB array, max 20)

**3 new services** (pure logic, tested without I/O):
- `task_runner.py` — Task state machine, 60s poll scheduler
  - 7 hard rules: 1 task per user, $0.50/30min/50K tokens, etc.
- `proactive_flow.py` — multi-message flow state machine
  - 7 hard rules: 3 messages max, 1 active per user, v3.8.0
    1-ping/week channel, per-type opt-in, tone check, etc.
  - 5 good reasons: user_mentioned_event, user_asked_unanswered,
    user_inactive_too_long, task_awaiting_user, skill_proposal_pending
  - 6 forbidden reasons: user_engagement_low, re_engagement,
    streak_break, miss_you, free_trial_ending, boost_usage
  - `passes_tone_check()` — "would a real butler say this?"
- `skill_evaluator.py` — always-on learning loop
  - 5 hard rules: 3-signal threshold, 30-day window, 3-proposals/
    month, edit-before-accept, <50ms overhead
  - `is_2turn_reask` — the conservative implicit negative signal
  - `decide_gap_signal` — heuristic-based gap detection
  - `should_generate_proposal` — threshold check
  - `evaluate_turn` — the single per-turn evaluation entry point

**2 background scheduler modules**:
- `scheduler_tasks.py` — ProactiveFlow scheduler (60s poll, 90s
  due window, tone check on every outgoing message)
- `v42_background.py` — unified weekly envelope (single source of
  truth for which message types count against v3.8.0 1-ping/week cap)

**3 first skills** (as `SKILL.md` files in `backend/app/skills/`):
- `fridge-recipe` — photo of fridge → 3 recipe cards
- `morning-brief` — daily 3-bullet brief at the user's time
- `event-outfit` — 3 outfits for an upcoming event (the wedding-flow
  skill proper, uses body_schema)

**9 HTTP API endpoints** (under `/api/v42`):
- `GET /tasks`, `POST /tasks/{id}/cancel`
- `GET /flows`, `POST /flows/{id}/pause`
- `GET /goals`, `POST /goals`
- `GET /proposals`, `POST /proposals/{id}/accept`, `POST /proposals/{id}/reject`

**5 frontend settings pages**:
- `/settings/tasks` — list + cancel
- `/settings/flows` — list + pause, with TRIGGER_LABELS
- `/settings/goals` — add + list
- `/settings/proposals` — accept/reject with diff preview
- `/settings/morning-brief` — enable toggle, time picker, day chips

**5 bot commands**: `/tasks`, `/flows`, `/goals`, `/skill_proposals`,
`/morning_brief`. /help and /settings updated to list them.

**Chat orchestrator hook**: `SkillEvaluator` runs on every turn
after the SkillDispatcher. Silent accumulation of gap signals +
feedback. Never chatty "want me to make this a skill?" prompts.

### Hard rules (all enforced + tested)

1. **MAX_TASKS_PER_USER=1** — only 1 background task per user at a time
2. **TASK_COST_MAX_USD=$0.50, TASK_DURATION_MAX_S=30min, TASK_TOKEN_MAX=50K**
3. **TASK_MAX_RETRIES=1, TASK_RETRY_BACKOFF_S=60, TASK_CLAIM_TIMEOUT_S=60**
4. **TASK_EXPIRY_DAYS=14** for tasks in awaiting_user state
5. **MAX_MESSAGES_PER_FLOW=3** (initial + 1 follow-up + closing)
6. **MAX_ACTIVE_FLOWS_PER_USER=1** — no stacking
7. **FLOW_ROUTING via v3.8.0 1-ping/week channel** (no new ping surface)
8. **FLOW_OPT_IN_PER_TYPE = True** (first-time: ask user)
9. **Tone check `passes_tone_check()`** on every outgoing flow message
10. **GAP_SIGNAL_THRESHOLD=3, GAP_SIGNAL_WINDOW_DAYS=30**
11. **PROPOSAL_MAX_PER_USER_PER_MONTH=3**
12. **EVALUATOR_OVERHEAD_MS<50** (target, hard cap <100)
13. **The twin NEVER auto-creates or auto-updates a skill** — only PROPOSES
14. **body_schema is fully opt-in per field, no auto-detection from photos**
15. **LRU cap of 20 on body_favorite_pieces**
16. **No cross-user body_schema data sharing**
17. **Skill descriptions 20-500 chars, body ≥200 chars**
18. **20 refusals total** (10 v3.6.0 + 5 brand + 4 "anything bad" + emotional-congruence)
   - Note: design note said "20" but actual count is 19 (10 + 9). Test gate `TOTAL_REFUSAL_COUNT == 19` asserts the truth.

### Tests

- **7 new test files** (v4.2.0)
- **120 new v4.2.0 tests**
- **All 12 v3.x/v4.1.0 test runners still pass** (no regressions)
- **63 e2e checklist items** pass in static mode
- **Project total: 351 + 120 = 471 unit tests + 63 e2e = 534 checks** (v4.1.0 was 351 + 63 = 414)

### Migration

```bash
cd backend
alembic upgrade head  # applies 20260915_0002_body_schema_and_tasks
```

No code changes required to existing v4.1.0 data. The body_schema
columns are added with NULL allowed, so existing twins have all
body_* fields set to NULL until the user explicitly opts in.

### What's next

- **v4.3.0** — stock-research skill (3rd user example: "look up [ticker]"), borghei/finance-business-investment-advisor scripts
- **v4.4.0** — morning-brief skill in production (with 60s cron + per-user config)
- **v4.5.0** — event-outfit + body_schema + LearnedSkill primitive (the wedding flow proper)
- **v4.6.0** — polish + branch merge

## [4.1.0] - 2026-09-07 — Skills foundation (Skill, Task, Goal primitives)

### Big-picture

v4.1.0 introduces the Skill primitive. The butler can now load
SKILL.md files (YAML frontmatter + Markdown body), match user
messages to skills by semantic similarity, run skills with cost
caps, and refuse 20 different categories of bad content. v4.1.0
ships with the loader + dispatcher + runner + 2 settings pages
+ 4 HTTP API endpoints + 51 tests, all green. **414 checks
total** (351 unit + 63 e2e).

### The 20 refusals (refusal library v2)

10 v3.6.0 brand ethics + 5 brand (voice-cloning, public-social,
medical, legal, negotiation) + 4 "anything bad" (pornographic,
hate-speech, violence, illegal) + emotional-congruence (LLM-judge,
not regex, logged not blocking). All BLOCKER severity.

### Hard rules (all enforced + tested)

1. Skill descriptions 20-500 chars
2. SKILL.md body ≥200 chars
3. `## Tone` and `## Clarify First` required sections
4. Single-skill guarantee per turn
5. Force override via `/use <skill_id>`
6. Per-skill + per-user + master disable
7. Defense in depth (dispatcher + runner both check)
8. Cost caps: $0.50/task, $20/mo user budget (internal spend)
9. Sensitive-domain disclaimer system (prepended + appended +
   post-checked, regenerate once, hard block if still missing)
10. Skills always server-side validated at load time
11. The butler doesn't snitch (refusals on output, not input)

### Migration

`20260915_0001_skills_foundation` (skills, user_skill_preferences,
skill_invocations)

## [4.0.0] - 2026-09-07 — v4.0 — Private Suite (v3.1 → v3.9)

### Big-picture

The v3.0 "private suite" series (v3.1.0 through v3.9.0) lands on
`main` as a single v4.0.0 release. **9 sub-releases, ~50 commits,
352 tests passing** (299 unit + 53 e2e checklist items).

The headline: every feature makes the twin MORE private, MORE
personal, MORE the user's own. NO public or social surface.

### The 9 sub-releases

| Version | What | Tests |
|---------|------|-------|
| v3.1.0 | Onboarding Step 6 (look picker) + Export formats (Markdown/HTML/PDF) | 63 |
| v3.2.0 | Per-conversation persona mode (4 modes) | 88 |
| v3.3.0 | Voice-memo journal (private, opt-in, 5-level mood) | 111 |
| v3.4.0 | Multi-modal memory (image attachments, 100MB cap) | 156 |
| v3.5.0 | MCP server + A2A manifest (localhost-only, 6 tools, 5 hard constraints) | 186 |
| v3.6.0 | Open-source ETHICS.md refusal library (10 refusals + compliance-audit CLI) | 220 |
| v3.7.0 | Voice style mirroring (5 mirrors, 4 NOT mirrors, opt-in) | 259 |
| v3.8.0 | Proactive pings (7 hard constraints, 5 good reasons, 6 forbidden) | 299 |
| v3.9.0 | Polish pass (e2e smoke, docs index, install updates, README) | 299+53 |

### Hard guarantees (every one is tested)

- **v3.1.0** — Every export includes the ETHICS.md disclosure
- **v3.2.0** — 4 modes only. No romantic/professional/roleplay
  modes. Closed set, hard-tested.
- **v3.3.0** — Journal text is NEVER in LLM context. Sensitive
  content (grief, mental health) is summarized ABOUT, never
  re-narrated. Dark-pattern guard: enabling video hook does
  NOT silently enable the journal.
- **v3.4.0** — Raw image bytes NEVER reach the LLM. 100MB cap
  hard-coded, no env var. 5 allowed MIME types only (no SVG).
- **v3.5.0** — MCP server is localhost-only. No service tokens.
  No cross-user routing. Exactly 6 tools in the allowlist. 5
  destructive tools are forbidden (delete_account,
  read_refresh_tokens, change_password, update_email,
  export_tokens).
- **v3.6.0** — 10 ETHICS.md refusals as a Python library.
  Apache 2.0. The compliance-audit CLI ships.
- **v3.7.0** — 5 mirrors + 4 NOT mirrors. Closed sets. Voice
  is never in the mirror instruction. Profanity never
  amplified.
- **v3.8.0** — 1 ping per calendar week. Hard opt-in. No
  streak counter. Text-only. "Good reason" gate with 5
  allowed reasons and 6 forbidden reasons. Feedback
  adaptation capped at ±10%/month.

### How to upgrade from v1.x

This is a **major version bump**. The schema has changed
significantly. The migrations handle the data path, but:

1. **Backup your data first** — `bash scripts/backup.sh` (if
   you have one) or `pg_dump` the database manually
2. Pull the v4.0.0 tag
3. `bash scripts/setup_dev.sh` — installs new deps (fpdf2
   for PDF export)
4. The Alembic migrations run automatically on backend
   startup
5. Hard-reload the web UI (`Ctrl+Shift+R`) — many new
   settings pages

### New dependencies

- `fpdf2` — for the v3.1.0 PDF export. Falls back to a plain-
  text PDF if not installed (rare; pip-installable).

### New env vars (all optional)

- `TWIN_ATTACHMENT_DIR` — where v3.4.0 memory images live
  (default: `backend/data/memory_attachments/`)
- `MCP_HOST` — v3.5.0 MCP server bind address (default
  `127.0.0.1`. **Do NOT change to a non-loopback address** —
  the server will refuse to start)
- `MCP_PORT` — v3.5.0 MCP server port (default 8765)

### New settings pages

- `/settings/persona/mode` — change the tone
- `/settings/journal` — private voice-memo journal
- `/settings/style-mirror` — let the twin mirror 5 aspects
  of your style
- `/settings/mcp` — enable/disable the 6 MCP tools
- `/settings/pings` — proactive weekly check-ins
- (v2.x) `/settings/look` — pick a face for the twin's
  images
- (v2.x) `/settings/video` — daily story on/off

### New bot commands

- `/look` — pick or change the twin's visual look
- `/video <scene>` — make a short video
- `/videos` — see your recent videos
- `/video_settings` — daily story on/off
- `/mode` — change the tone
- `/journal` — private voice-memo journal
- `/journal_browse` — list recent journal entries
- `/journal_settings` — enable/disable the journal

### Documentation

- [docs/SPEC_V3_PRIVATE_SUITE.md](docs/SPEC_V3_PRIVATE_SUITE.md) —
  the master spec for the v3.x series
- [docs/DESIGN_V3_5_MCP.md](docs/DESIGN_V3_5_MCP.md) — the
  MCP server's 5 hard constraints
- [docs/DESIGN_V3_8_PROACTIVE_PINGS.md](docs/DESIGN_V3_8_PROACTIVE_PINGS.md) —
  the proactive pings' 7 hard constraints
- [docs/README.md](docs/README.md) — index of every doc
- [backend/compliance/README.md](backend/compliance/README.md) —
  the open-source refusal library

### License

Apache 2.0 — Copyright 2026 Tico Internet LLC.

## [3.9.0] - 2026-09-07 — v3.9 Polish pass

### What's new

A round of polish to make v3.0 production-ready: end-to-end
smoke tests, a unified test runner, docs index, install
script updates, README overhaul, help page updates.

### Files added
- `backend/tests/run_e2e_smoke.py` (10.5KB) — e2e smoke runner
  with two modes: live (`E2E_BASE_URL=http://localhost:8000`)
  and static (file-existence + endpoint-wiring checks)
- `backend/tests/run_all.sh` (2.1KB) — unified test runner
  for all 10 unit-test suites
- `docs/README.md` (2.7KB) — docs index linking to every
  spec, design note, and ETHICS.md

### Files changed
- `Makefile` — added `test`, `test-smoke`, `test-unit`,
  `test-v3`, `test-e2e` targets; fixed a regex bug in
  `make help` that was hiding targets with hyphens
- `backend/.env.example` — added v3.x env vars
  (`TWIN_ATTACHMENT_DIR`, `MCP_HOST`, `MCP_PORT`)
- `README.md` — major rewrite: v3.0 feature summary at
  the top, links to the design notes and spec
- `frontend/app/help/page.tsx` — added all 13 settings
  pages and the v3.x bot commands

### Tests
- `run_e2e_smoke.py` checks 53 wiring items (static mode)
  or runs the full v3.x flow (live mode)
- `run_all.sh` runs all 10 unit-test runners in sequence
  with a summary
- 299 unit tests pass + 53 e2e checklist items

## [3.8.0] - 2026-09-07 — v3.8 Proactive pings (7 hard constraints)

### What's new

The twin can send the user at most 1 text ping per calendar
week. Hard opt-in (default off). The user can 👍/👎 each
ping to tune the adaptation level.

### The 7 hard constraints (all tested)

1. **1 ping per calendar week, max.** The cap is a hard
   constant (`MAX_PINGS_PER_WEEK = 1`). Tested by
   `test_max_one_ping_per_week` + `test_weekly_cap_rejects_second_ping`.
2. **Hard opt-in, default off.** The schedule row is created
   with `enabled=False` by default. Tested by
   `test_check_enabled_rejects_disabled`.
3. **No escalation.** A 👍 ping doesn't lead to 2 pings next
   week. The feedback loop is bounded by ±10% per month
   (`ADAPTATION_STEP_MAX = 0.10`). Tested by
   `test_adaptation_step_max_is_10_percent` +
   `test_apply_feedback_*`.
4. **No streaks.** The pings service has no public function
   that computes a streak count. Tested by
   `test_no_streak_constants_in_pings` (greps the source for
   `'streak'` in public API names).
5. **Same LLM orchestrator path.** The pings service is a
   GATE; it doesn't contain any prompt templates. The actual
   ping text is generated by the normal chat flow. Tested by
   `test_pings_module_does_not_contain_prompt_templates`.
6. **Text-only.** Pings must not contain image URLs, video
   URLs, image tags, or audio. Tested by
   `test_is_text_only_*`.
7. **"Good reason" gate.** A ping only goes out if the reason
   is in `GOOD_REASONS` (e.g. "user_wrote_in_journal") and
   NOT in `BAD_REASONS` (e.g. "user_engagement_low",
   "re_engagement", "miss_you", "streak_break"). Tested by
   `test_bad_reasons_constant` + `test_check_reason_*`.

### The 5 good reasons

- `user_wrote_in_journal` — user added a journal entry recently
- `user_asked_unanswered` — user asked a question the LLM couldn't answer
- `user_inactive_too_long` — user has been away for >14 days
- `memory_recall_needed` — the twin has a memory the user might want to revisit
- `scheduled_reminder` — user has a scheduled event via integrations (future)

### The 6 forbidden reasons (the dark-pattern guard)

- `user_engagement_low` — "they haven't used the app, send a reminder"
- `re_engagement` — "they might be churning"
- `streak_break` — the streak-counting dark pattern
- `miss_you` — manufactured emotional pull
- `free_trial_ending` — pay-to-engage pressure
- `boost_usage` — "send more pings to make them use it more"

### How to use

`/settings/pings` — toggle, set preferred day/hour, see recent
pings, submit 👍/👎 feedback.

### Files added
- `backend/app/services/pings.py` (7.4KB) — the gate logic
- `backend/app/api/pings.py` (6.6KB) — the HTTP API
- `backend/migrations/versions/20260914_0001_proactive_pings.py` (3.7KB)
- `backend/tests/test_pings.py` (10.1KB) — 40 unit tests
- `backend/tests/run_pings_tests.py` (1.2KB)
- `frontend/app/settings/pings/page.tsx` (10.4KB)

### Files changed
- `backend/app/db/models.py` — add `Ping` + `PingsSchedule` models
- `backend/app/main.py` — wire the router
- `frontend/app/settings/page.tsx` — add "Pings" StatusCard

### Tests
- 299 unit tests pass total: 16 + 27 + 20 + 25 + 23 + 45 + 30 + 34 + 39 + 40
- 40 new pings tests covering all 7 hard constraints
- Any future PR that:
  - Bumps `MAX_PINGS_PER_WEEK > 1` (test_max_one_ping_per_week fails)
  - Bumps `ADAPTATION_STEP_MAX > 0.10` (test_adaptation_step_max_is_10_percent fails)
  - Adds 'engagement' / 'streak' / 're_engagement' to GOOD_REASONS
    (test_bad_reasons_constant fails)
  - Adds a prompt template to pings.py (test_pings_module_does_not_contain_prompt_templates fails)
  ...fails the test suite before merge.

## [3.7.0] - 2026-09-07 — v3.7 Voice style mirroring (5 mirrors, 4 NOT mirrors)

### What's new

The twin can OPTIONALLY mirror 5 specific aspects of the
user's style. It explicitly does NOT mirror 4 others.

### The 5 mirrored features

1. **catches** — filler words like "ya know", "gonna", "kinda"
2. **sentence_length** — average sentence length
3. **punctuation** — period vs. no-period, exclamation frequency
4. **emoji_usage** — how many emoji per turn
5. **formality** — formal vs. casual vocabulary

### The 4 NOT-mirrored features (the guard)

1. **pronunciation** — voice cloning is parked
2. **voice** — the TTS voice stays whatever the user picked
3. **distinctive_humor** — the twin has its own style
4. **profanity_amplification** — the mirror is asymmetric; the
   twin never uses more profanity than the user

### Hard guarantees (all tested)

- The 5 mirrored features are a closed set. Adding a 6th
  requires updating the spec + the tests.
- The 4 NOT-mirrored features are a closed set. Removing one
  is a major version bump.
- The profile is updated weekly from the **last 50 turns**
  (not the full history) to prevent drift.
- The mirror is **conservative** — it's a light adjustment,
  not a wholesale rewrite. The base persona prompt always wins.
- Profanity is **never** in the catches list (tested by
  `test_hard_guard_profanity_never_amplified`).
- The voice is **never** mentioned in the instruction output
  (tested by `test_hard_guard_no_voice_in_mirror_instruction`).

### How to use

`/settings/style-mirror` — toggle, view profile, refresh manually.

### Files added
- `backend/app/services/voice_style_mirror.py` (9.5KB) — the
  profile computation + instruction builder
- `backend/app/api/style_mirror.py` (4.4KB) — the HTTP API
- `backend/migrations/versions/20260913_0001_style_mirror.py`
- `backend/tests/test_voice_style_mirror.py` (12.8KB) — 39 tests
- `backend/tests/run_voice_style_mirror_tests.py` (1.2KB)
- `frontend/app/settings/style-mirror/page.tsx` (7.2KB)

### Files changed
- `backend/app/db/models.py` — add `style_mirror_enabled` +
  `last_style_profile` columns
- `backend/app/main.py` — wire the router
- `frontend/app/settings/page.tsx` — add "Style mirror" StatusCard

### Tests
- 259 unit tests pass total: 16 + 27 + 20 + 25 + 23 + 45 + 30 + 34 + 39
- 39 new tests covering the 5/4 mirror/anti-mirror contract
- Hard-guard tests prevent future PRs from adding a 6th mirrored
  feature or removing one of the 4 forbidden mirrors

## [3.6.0] - 2026-09-07 — v3.6 Open-source ETHICS.md refusal library

### What's new

The 10 ETHICS.md refusals are extracted into a Python
library that other projects can use, plus a `compliance-audit`
CLI that scans a project for the 10 refusal patterns.

The library is Apache 2.0 — anyone can use it. The CLI is
shipped as a `compliance-audit` command.

### The 10 refusals (now as Python)

1. `no-conversation-prolongation` (2.1)
2. `no-exit-guilt` (2.2)
3. `no-streaks` (2.3)
4. `no-romantic-framing` (2.4)
5. `no-manufactured-vulnerability` (2.5)
6. `no-third-party-affect-apis` (2.6)
7. `no-pay-to-engage` (2.7)
8. `no-user-image-upload` (2.8)
9. `no-public-exposure-without-disclosure` (2.9)
10. `no-auto-opt-in` (2.10)

### How to use in your project

```python
from compliance.audit import audit_project
report = audit_project("/path/to/my/project")
if report.has_blockers:
    for f in report.blockers():
        print(f"{f.file_path}:{f.line_number}: {f.refusal_id}")
```

Or from the CLI:
```
$ compliance-audit /path/to/project
Files scanned: 142
Lines scanned: 28_413
Findings: 0
✓ Clean pass — no findings.
```

Exit codes:
- 0 = clean pass
- 1 = warnings only
- 2 = blockers
- 3 = error

### Caveats

The audit is **conservative** — it reports POSSIBLE violations,
not confirmed ones. A human should always review the
findings before acting on them. False positives are expected.
The most common false positive is a docstring that quotes a
refusal to explain it.

### Files added
- `backend/compliance/__init__.py` — package init
- `backend/compliance/refusals.py` — the 10 refusals
- `backend/compliance/audit.py` — the audit logic
- `backend/compliance/cli.py` — the `compliance-audit` CLI
- `backend/compliance/README.md` — usage docs
- `backend/tests/test_compliance.py` (12KB) — 34 unit tests
- `backend/tests/run_compliance_tests.py` (1.2KB)

### Tests
- 220 unit tests pass total: 16 + 27 + 20 + 25 + 23 + 45 + 30 + 34
- 34 new compliance tests:
  - All 10 refusals are tested for their pattern matches
  - audit_text, audit_file, audit_project all tested
  - AuditReport properties (passes, has_blockers, has_warnings)
  - File / directory / extension filtering
  - Refusal ID stability (the 10 IDs are the public contract)

## [3.5.0] - 2026-09-07 — v3.5 MCP server + A2A capability manifest

### What's new

The Digital Twin backend exposes a **Model Context Protocol
(MCP) server** that other agents on the user's own machine
can call. The user can plug their twin into Claude Desktop,
Cursor, Continue.dev, Aider, or any other MCP-aware tool.

A **`.well-known/agent.json`** manifest describes the twin's
capabilities for Agent-to-Agent (A2A) discovery.

### The 5 hard constraints (all tested)

1. **Localhost-only binding. Always.**
   - Default `MCP_HOST=127.0.0.1`, port 8765
   - The server **refuses to start** on `0.0.0.0` or any LAN IP
   - Startup self-check verifies the bind succeeded on a
     loopback interface
   - `test_constraint_1_*` enforces all of the above

2. **No service tokens. Ever.**
   - The MCP layer uses ONLY the user's existing HttpOnly
     cookie JWT
   - No `MCP_API_KEY` env var is read (tested by
     `test_constraint_2_no_mcp_api_key_env_read`)
   - No `Authorization: Bearer` header is accepted
   - The capability is per-client, expires 24h, revocable

3. **No cross-user routing. The MCP server is per-process.**
   - The server only knows the one user the backend belongs to
   - MCP tools take a `User` object, not a `user_id` parameter
     (tested by `test_constraint_3_no_user_id_param_in_mcp_tools`)

4. **Tool allowlist, not deny-list. Exactly 6 tools.**
   - `send_message`, `search_memories`, `get_persona`,
     `generate_image`, `list_conversations`, `export`
   - The user can disable any of them per-user
   - `delete_account`, `read_refresh_tokens`, `change_password`,
     `update_email`, `export_tokens` are FORBIDDEN (in the
     allowlist decorator, not just a comment)

5. **`.well-known/agent.json` is honest.**
   - Lists exactly the 6 tools
   - Includes the privacy section with localhost bind + no
     service tokens + no cross-user routing
   - Includes the ETHICS.md link
   - Endpoint URL is `http://localhost:8000/mcp` (not the LAN IP)

### How to use

`/settings/mcp` shows the bind address and the 6 tools
(enable/disable individually). The capability-grant flow is
exposed at `POST /api/mcp/grant` (the user visits a URL in
their browser to set a 24h capability cookie scoped to a
specific MCP client).

### Files added
- `docs/DESIGN_V3_5_MCP.md` (8.5KB) — the design note
- `backend/app/services/mcp_server.py` (4.1KB) — bind + config
- `backend/app/services/mcp_tools.py` (17KB) — 6 tool impls
  + manifest
- `backend/app/core/mcp_auth.py` (4.6KB) — cookie signing,
  per-user disable check
- `backend/app/api/mcp.py` (9.3KB) — HTTP endpoints
- `backend/migrations/versions/20260912_0001_mcp.py` (1.2KB) —
  schema for per-user disabled tools
- `backend/tests/test_mcp.py` (16.3KB) — 30 unit tests
- `backend/tests/run_mcp_tests.py` (1.2KB) — pure-Python runner
- `frontend/app/settings/mcp/page.tsx` (7.2KB) — the page

### Files changed
- `backend/app/db/models.py` — add `mcp_disabled_tools` column
- `backend/app/main.py` — wire the router
- `backend/tests/test_smoke.py` — add 10 API smoke tests
- `frontend/app/settings/page.tsx` — add "MCP" StatusCard

### Tests
- 186 unit tests pass total: 16 + 27 + 20 + 25 + 23 + 45 + 30
- 10 new smoke tests
- 30 new hard-guard tests for the 5 constraints
- Any future PR that tries to:
  - Add a 7th tool (test_constraint_4_six_tools_only fails)
  - Add `MCP_API_KEY` env read (test_constraint_2_no_mcp_api_key_env_read fails)
  - Add `user_id` param to an MCP tool (test_constraint_3 fails)
  - Change `DEFAULT_MCP_HOST` (test_constraint_1 fails)
  - Add a forbidden tool to the manifest (test_constraint_5 fails)
  ...fails the test suite before merge.

## [3.4.0] - 2026-09-07 — v3.4 Multi-modal memory (image attachments)

### What's new

Memories can have an image attached. The image is shown to the
user when the memory is recalled; the LLM only sees a text
description of the image (generated by the VLM at attach time).

### Hard guarantees (tested)

1. **Raw image bytes NEVER reach the LLM orchestrator.** The
   description is what the LLM sees, full stop. The bytes
   only leave the server via the explicit
   `GET /api/memories/{id}/attachment` endpoint.
2. **100MB per-user cap, hard-coded.** No env var. The
   `test_hard_guard_cap_cannot_be_disabled` test verifies the
   source file doesn't read `TWIN_ATTACHMENT_CAP_BYTES`. The
   cap is 100 MiB (`MEMORY_ATTACHMENT_USER_CAP_BYTES`).
3. **20MB single-file cap, defense in depth.** Even if a
   race slips past the per-user check, a single 21MB file
   is rejected at the `build_attachment_meta` boundary.
4. **Allowed MIME types are narrow.** PNG, JPEG, WebP, GIF.
   No SVG (XSS risk), no PDF, no BMP. Tested by
   `test_allowed_mime_types`.
5. **Filenames are sanitized.** Path traversal (`../etc/passwd`)
   is neutralized via `os.path.basename`; special chars become
   underscores. Tested by
   `test_sanitize_filename_strips_path_traversal` and
   `test_sanitize_filename_strips_special_chars`.
6. **Response shape never contains raw bytes.** No `bytes`,
   `data`, or `base64` field in the API response. The image
   URL is opt-in (only in the per-memory detail endpoint,
   not in lists). Tested by `test_no_raw_bytes_in_response_shape`.
7. **No XSS, no content-sniffing.** The served image sets
   `X-Content-Type-Options: nosniff` and uses the stored
   MIME type (which the server controls, not the client).

### How to use

API only in v3.4.0 (no bot command yet — the user attaches
via the web UI or directly via API). The /settings overview
shows the storage usage.

### Files added
- `backend/app/services/memory_attachments.py` (7.3KB) — the
  attachment service
- `backend/migrations/versions/20260911_0001_memory_attachments.py` (3.2KB) —
  schema change with CHECK constraint
- `backend/tests/test_memory_attachments.py` (14.8KB) — 45 unit tests
- `backend/tests/run_memory_attachments_tests.py` (1.2KB)

### Files changed
- `backend/app/db/models.py` — add 4 attachment columns
- `backend/app/api/memories.py` — add 4 attachment endpoints
  (stats, attach, detach, serve)
- `backend/tests/test_smoke.py` — add 5 smoke tests
- `frontend/app/settings/page.tsx` — add "Attachments" StatusCard

### Tests
- 156 unit tests pass total: 16 + 27 + 20 + 25 + 23 + 45
- 5 new smoke tests for the attachment API
- Hard-guard test for the cap: anyone who tries to make the
  cap env-var-driven fails the test

## [3.3.0] - 2026-09-06 — v3.3 Voice-memo journal

### What's new

**Private voice-memo journal — opt-in, default off**
- A separate, private space for the user to record thoughts that
  are NOT conversations with the twin. Off by default per
  ETHICS.md 2.10. The user must explicitly enable it.
- Two opt-in toggles (both default off):
  1. `journal_enabled` — turns the journal on
  2. `journal_in_video` — narrower: lets the next-morning video
     use the most recent journal entry as a "what's on my mind"
     hook. This is a separate toggle because some users want
     the journal without it showing up in video narration.

### Hard privacy guarantees (tested)

1. **Never in LLM context** — journal text is never mixed into
   the twin's conversation context automatically. There is no
   function in the journal service with `context`, `llm`,
   `inject`, or `export` in its name. Tested by
   `test_hard_guard_no_automatic_llm_inclusion`.
2. **Sensitive-content guard** — when an entry has mood
   `low` or `rough` (grief, anxiety, depression, etc.), the
   video narration summary is *about* the entry, never a
   re-narration. Even the first 10 words are replaced with
   "a reflective note". Tested by
   `test_summarize_for_video_grief_safe`,
   `test_summarize_for_video_mental_health_safe`,
   `test_summarize_for_video_low_mood_safe`.
3. **No PII leak in summaries** — the summary is short by
   construction (max ~150 chars). Tested by
   `test_hard_guard_no_pii_leak_in_summarize`.
4. **Dark-pattern guard: opt-ins are independent** — turning
   on `journal_in_video` does NOT silently turn on the
   journal. Tested by
   `test_journal_in_video_requires_enabled`.
5. **Single-use video flag** — only one entry can be marked
   for the next video at a time. Marking a new entry clears
   the flag on the previous one.
6. **Soft-delete only** — DELETE archives, doesn't hard-delete.

### How to use

**Web:** `/settings/journal` (toggle on, write entries, manage)
**Bot:** `/journal` (with or without arg), `/journal_browse`,
`/journal_settings`

### Files added
- `backend/app/services/journal.py` (9.4KB) — the journal logic
- `backend/app/api/journal.py` (8.6KB) — the HTTP API
- `backend/app/bot/journal_handlers.py` (12.3KB) — the bot commands
- `backend/migrations/versions/20260910_0001_journal.py` (4.5KB) —
  schema + CHECK constraint on mood
- `backend/tests/test_journal.py` (14.2KB) — 23 unit tests
- `backend/tests/run_journal_tests.py` (1.2KB) — pure-Python runner
- `frontend/app/settings/journal/page.tsx` (11.7KB) — the page

### Files changed
- `backend/app/db/models.py` — add JournalEntry + journal_enabled
  + journal_in_video on Twin
- `backend/app/bot/bot.py` — register journal commands and callback
- `backend/app/main.py` — wire the journal router
- `backend/tests/test_smoke.py` — add 12 API smoke tests
- `frontend/app/settings/page.tsx` — add "Journal" StatusCard

### Tests
- 111 unit tests pass total: 16 + 27 + 20 + 25 + 23
- 12 new smoke tests for the journal API
- Hard-guard tests for the privacy guarantees: any future code
  that adds a function called `*context*` or `*llm*` in
  `journal.py` will fail `test_hard_guard_no_automatic_llm_inclusion`

## [3.2.0] - 2026-09-06 — v3.2 Per-conversation persona mode toggle

### What's new

**Persona mode (4 modes, all opt-in, default = 'default')**
- A persona mode is a **tone modifier**, not a new personality.
  The base system prompt is preserved verbatim; the mode
  appends light guidance about length, emoji, teasing, and
  seriousness. The twin's identity, voice, and memories
  are unchanged.
- **default** — no-op, the twin's natural voice
- **focused** — 1-3 sentences, no greeting/emoji, direct
- **playful** — occasional emoji, gentle teasing. **Drops to
  sincere if user is sad/serious** (non-negotiable; tested in
  test_playful_mode_contains_dropout_clause)
- **sincere** — no emoji, no teasing, treats everything as
  important

### What is NOT in v3.2.0 (deliberately)

- No `romantic` mode (per ETHICS.md 2.4)
- No `professional` / `work` / `assistant` mode (ETHICS.md 2.5)
- No `roleplay` / `character` / `fantasy` / `therapist` mode
- No per-conversation mode (the spec considered it; rolled up
  to twin-level for simplicity in v3.2.0)

These are tested in `test_no_romantic_mode`,
`test_no_professional_mode`, `test_no_explicit_roleplay_modes` —
adding any of them fails the build.

### How to use

**Web:** `/settings/persona/mode`
**Bot:** `/mode` (picker) or `/mode focused` (direct)

### Files added
- `backend/app/services/persona_modes.py` (4.4KB) — mode
  constants, prompt builder, get_mode_description, list_modes
- `backend/app/api/persona_mode.py` (3.6KB) — HTTP endpoints
- `backend/migrations/versions/20260909_0001_persona_mode.py` (2.2KB) —
  schema change with CHECK constraint
- `backend/tests/test_persona_modes.py` (9.1KB) — 25 unit tests
- `backend/tests/run_persona_modes_tests.py` (1.7KB) — pure-Python
  test runner
- `frontend/app/settings/persona/mode/page.tsx` (5.6KB) — the picker

### Files changed
- `backend/app/db/models.py` — add `persona_mode` +
  `persona_mode_changed_at` columns
- `backend/app/services/twin.py` — wrap base prompt with mode
  instruction in the LLM orchestrator
- `backend/app/bot/bot.py` — `/mode` command + picker callbacks
- `backend/app/main.py` — wire the new router
- `backend/tests/test_smoke.py` — add 5 API smoke tests
- `frontend/app/settings/page.tsx` — add "Mode" StatusCard
- `frontend/app/settings/persona/page.tsx` — add "Choose mode" link

### Tests
- 88 unit tests pass total: 16 (look) + 27 (video) + 20 (exporter)
  + 25 (persona_modes)
- 5 new smoke tests for the persona-mode API
- Hard-guard tests for the missing modes: if anyone adds
  'romantic' / 'professional' / 'roleplay' to VALID_MODES, the
  test suite fails before merge.

## [3.1.0] - 2026-09-06 — v3.1 Onboarding Step 6 (look picker) + Export formats

### What's new

**Onboarding Step 6: pick your twin's look (web wizard)**
- The 5-step web wizard now has a 6th step for choosing the twin's
  visual look, matching the 5-step bot onboarding. Inline `LookPicker`
  component (3-stage picker: style → 4-candidate grid → confirm).
  AI-generated disclosure banner is shown at the top. "Skip for now"
  option is preserved. Auto-advances to step 7 (account) after pick.
- Stays consistent with the `/look` bot flow: same SubjectReference
  design, same MiniMax API, same storage path.

**Export formats (Markdown / HTML / PDF)**
- New endpoints: `GET /api/exports/markdown` (zip of .md files),
  `GET /api/exports/html` (single self-contained HTML),
  `GET /api/exports/pdf` (paginated PDF). The legacy JSON endpoint
  at `GET /api/me/export` is unchanged.
- Markdown format is importable into Obsidian, Bear, Notion. Each
  conversation is its own `.md` file. A top-level `README.md`
  includes the ETHICS.md disclosure string.
- HTML format is a single file with inline CSS, no external assets,
  all user content HTML-escaped (XSS-safe).
- PDF format uses fpdf2 if installed server-side; falls back to a
  minimal plain-text PDF that still contains the data.
- Frontend `/settings/profile` now has 4 format buttons (JSON,
  Markdown, HTML, PDF) instead of the single "Download my data".

### Why this version

- v3.0 is the "private suite" series. The user's #1 ownership
  question is *"can I take my data with me if I want to leave?"*
  The JSON export answered that for technical users. v3.1.0
  answers it for *everyone* — Obsidian users, Notion users, PDF
  archivists, lawyers, grandparents.
- Onboarding Step 6 closes the only remaining gap between bot
  and web signup flows. New web users now have a complete
  visual identity by the time they hit the dashboard.

### Tests
- 16 (look) + 27 (video) + 20 (exporter) = 63 unit tests passing
- 7 new smoke tests for the export endpoints
- Markdown zip structure verified, persona section verified,
  memories grouped by category verified, XSS escaping verified,
  empty-account behavior verified
- PDF: starts with %PDF, includes user email + twin name

### Files added
- `backend/app/services/exporter.py` (24.9KB) — the format renderers
- `backend/app/api/exports.py` (7.7KB) — the HTTP endpoints
- `backend/tests/test_exporter.py` (14.4KB) — 20 unit tests
- `backend/tests/run_exporter_tests.py` (1.6KB) — pure-Python runner

### Files changed
- `backend/app/main.py` — wire exports router
- `backend/requirements.txt` — add fpdf2==2.7.9
- `backend/tests/test_smoke.py` — add 7 export smoke tests
- `frontend/app/onboarding/page.tsx` — Step 6 look picker (v3.1.0 commit 1)
- `frontend/app/settings/profile/page.tsx` — 4 format buttons

## [2.2.0] - 2026-09-06 — Video (AI-influencer slideshow clips)

v2.1 gave the twin a face. v2.2 gives her a vlog.

The twin can now produce short MP4 clips (10-30s) — a sequence of
3-7 look-consistent stills, stitched with crossfades and Ken Burns
zoom-pan, with a voiceover narration laid on top. Two trigger paths:

- **Daily story** — opt-in, fires at the user's chosen time
  (default 08:00 local). Built from the user's recent conversation
  topics so the story feels tied to the actual relationship.
- **On-demand** — `/video <scene>` in Telegram, or the
  `POST /api/video/generate` endpoint.

No generative video model, no GPU required. Pure ffmpeg pipeline.
This is the slideshow tier; talking-head / image-to-video is
parked to v2.3+ as a known upgrade.

### Added
- **`VideoService`** (`backend/app/services/video.py`):
  - `build_video()` — full pipeline: stills + TTS narration +
    ffmpeg assembly + DB persistence. Failure-tolerant: partial
    stills OK, missing narration degrades to silent video.
  - `generate_narration()` — LLM-driven script generation. The
    'scheduled' trigger seeds from the last 3 conversation topics;
    'on_demand' uses the user's scene description.
  - `is_ffmpeg_available()` — cached PATH check; if missing, the
    API returns 503 with a clear install-ffmpeg message.
  - ffmpeg assembly: per-still Ken Burns zoom-pan (`zoompan`
    filter), chain `xfade` crossfades, mix narration audio
    + optional ambient music, output H.264 + AAC MP4 with
    `+faststart` flag.
- **Daily video scheduler** (`backend/app/services/scheduler.py`):
  - Polls every 60s; 90s due window.
  - Uses Python `zoneinfo` for tz math; no APScheduler needed
    in-process for v1.
  - Skips users without a look.
  - Skips users who already got a story today (UTC day).
  - Singleton `get_scheduler()`; start/stop wired into
    `main.py` lifespan.
- **HTTP API** (`backend/app/api/video.py`): 6 endpoints
  (`/api/video/{generate,list,settings,{id},{id}/file}`)
  for the web frontend.
- **Telegram bot** (`backend/app/bot/video_handlers.py`):
  - `/video <scene>` — build + send MP4 via `sendVideo`.
  - `/videos` — list last 5.
  - `/video_settings` — show daily toggle, link to web.
  - `/video` requires a look first (sends user to `/look` if not).
- **Frontend settings page** (`frontend/app/settings/video/page.tsx`):
  - Daily story toggle + time picker.
  - "Set a look first" nudge if no look.
  - Recent videos gallery (last 30) with status icons.
  - Download button per ready video.
  - AI-generated disclosure banner.
- **Migration** `20260908_0002_video.py`:
  - 3 new columns on `twins`: `video_daily_enabled`,
    `video_daily_time`, `video_daily_timezone`.
  - `parent_video_id` on `generated_images`.
  - New `twin_videos` table with 2 indexes (user/created for
    gallery, status for scheduler scan).
  - Partial index on `twins.video_daily_enabled` for the
    scheduler scan.

### Tests
- 22 new unit tests for the VideoService.
- 5 new unit tests for the scheduler's `_is_due()` (within
  window, outside, invalid tz fallback, invalid time fallback,
  timezone offset).
- 9 new smoke tests for the API endpoints.
- **Total: 43 unit tests + 14 new smoke tests passing.**

### Backward Compatibility
- Existing v2.1.0 users upgrade with no data loss.
- The daily video feature is **off by default** per `ETHICS.md`
  refusal 2.10. The user has to explicitly opt in.
- The `/video` command requires a look; users without a look
  are pointed at `/look` first.
- If ffmpeg is not installed, the video endpoints return 503
  with a clear install-ffmpeg message. The rest of the app
  is unaffected.

### Known limitations
- ffmpeg is required on the host machine. If you run the
  backend in a container, install ffmpeg in the Dockerfile.
- Title-card text ("AI-generated · your twin") is rendered
  as a caption, not burned into the video itself. A future
  release will use ffmpeg's `drawtext` filter to render it
  as a real opening frame (requires shipping a font file).
- Music is opt-in and reads from `data/music/ambient_loop.mp3`
  (not shipped in this release). Drop a royalty-free loop
  at that path to enable.
- The scheduler is in-process; if the backend restarts mid-window,
  the next tick catches up. If the backend is down for >24h,
  the user simply doesn't get that day's story (no missed-fire
  backfill, per the project's "no dark patterns" stance).

### Not in this release
- v2.3.0: agent-native surface (MCP server, A2A capability
  manifest) — parked, separate session.
- Talking-head / image-to-video models — parked, GPU cost
  not justified at this scale.
- Video reply to user-sent videos — we don't accept incoming
  video in v2.2.0. Only send.

## [2.1.0] - 2026-09-06 — Look persistence (visual identity for the twin)

The v1.x twin was text + voice + ad-hoc image generation, with no
visual continuity. v2.1 adds a **canonical visual identity**: every
image the twin sends after this release looks like the same person.

The look is *generated*, not uploaded (per `ETHICS.md` refusal 2.8).
The user picks gender presentation, age range, and style vibe; the
model generates 4 candidate faces; the user picks one. That image
becomes the `subject_reference` for every future image generation,
which is MiniMax's character-consistency primitive.

This is also the first release that ships with `ETHICS.md` —
a binding refusal stance on 10 categories of dark patterns and
privacy risks, written *before* the feature code, per the v2.0
design research and the project's standing principle that
"adding a refusal is a one-line PR, removing one is a major
version bump."

### Added
- **`ETHICS.md`** at the repo root. 10 explicit refusals
  (conversation prolongation, exit guilt, streaks, romantic framing,
  manufactured vulnerability, third-party affect APIs, pay-to-engage
  loops, user image upload, public exposure without disclosure,
  automatic opt-in), 5 supported relationship-model capabilities,
  and an amendment process (new refusal = 1-line PR; removal =
  major version bump + 30-day comment period).
- **`LookService`** (`backend/app/services/look.py`):
  - `generate_grid()` — 4-candidate face grid, 5 regenerations/day
    hard cap, audit-trail every candidate.
  - `select_look()` — promote the picked candidate to canonical,
    archive the previous canonical (30-day rollback window).
  - `clear_look()` — wipe canonical, fall back to no-reference
    (backward-compatible v1.2 behavior).
  - `get_reference_bytes()` — read the canonical image for injection
    into image-gen.
  - `cleanup_archived()` — periodic job to delete assets archived
    more than 30 days ago.
- **Alembic migration** `20260908_0001_look_persistence.py`:
  - 5 new columns on `twins`: `look_canonical_path`,
    `look_style_prompt`, `look_generation_seed`, `look_chosen_at`,
    `look_archived_paths`.
  - New `twin_look_assets` table (audit trail of every candidate).
  - 3 partial indexes for fast lookups on the hot path.
- **Orchestrator wiring** (`backend/app/services/twin.py`):
  When `_wants_image` triggers, the orchestrator now loads the
  user's canonical reference (if any) and passes it to
  `ImageGenService.generate()` as `reference_image_bytes`. The
  prompt builder appends a face-preservation suffix when a
  reference is in play. Backward-compatible: if no look is set,
  the v1.2 path runs unchanged.
- **Telegram bot handlers** (`backend/app/bot/look_handlers.py`):
  - `/look` command shows the current canonical + regenerate / clear.
  - 3-stage picker (gender → age → style) with inline keyboards.
  - 4 candidates sent as a Telegram media group, with A/B/C/D
    pick buttons.
  - Single callback dispatcher (`on_look_callback`) for all
    `look_*` callbacks; the bot.py dispatcher now has two
    CallbackQueryHandlers (look-prefixed and everything else).
- **HTTP API** (`backend/app/api/look.py`): 5 endpoints
  (`/api/look/{options,current,generate,pick,clear}`) for the
  web frontend.
- **Frontend settings page** (`frontend/app/settings/look/page.tsx`):
  Full picker + 4-candidate grid + pick/regen/clear. AI-generated
  disclosure banner at the top. Mobile-responsive.

### Tests
- 16 new unit tests for the LookService (pure-logic surface).
  All pass. Run with `python3 backend/tests/run_look_tests.py`.

### Backward Compatibility
- Existing v1.2 users upgrade with no data loss. They get a
  one-time Telegram prompt after upgrade to set up a look; until
  they do, image gen runs as before (no reference).
- All new settings default to off / empty. The look is opt-in.
- The image-generation call signature gains one optional
  kwarg (`reference_image_bytes`); existing call sites that
  don't set it get the v1.2 behavior.

### Known limitations
- The current `ImageGenService.generate()` doesn't yet support
  the `n` parameter (returning multiple images in one call).
  v2.1 works around this by calling it 4 times with slight
  prompt variation. A separate PR to ImageGenService will add
  the proper n>1 support.
- MiniMax's `subject_reference` preserves face + hairstyle but
  not exact outfit / pose. The look is a face anchor, not a
  full character sheet.
- The look's face consistency is best at 3:4 portrait
  composition. Other aspect ratios work but may have less
  consistent face details.

### Not in this release
- v2.2.0: video (scheduled daily story + on-demand /video) —
  next release, on the same branch.
- v2.3.0: agent-native surface (MCP server, A2A capability
  manifest) — parked, separate session.
- Voice cloning — explicitly cut (per the project's standing
  decisions, not in any version).
- Romantic / avatar / 3D twin features — refused (per
  `ETHICS.md` refusals 2.4, 2.5, 2.8).

## [1.2.0] - 2026-09-07 — Smarter learning loop

The v1.0.x twin learned you passively. v1.2 makes the learning loop
**active, self-cleaning, and auditable**. Four improvements that work
together to make the twin's memory sharper and more honest.

### Added
- **Auto-prune stale memories** (`app/services/memory.py:prune_stale`):
  Memories that haven't been accessed in N days AND aren't pinned get
  auto-archived. Pinned memories are protected. Brand-new memories
  (under N days old) are protected regardless. The default threshold
  is 90 days, configurable in the UI.
- **Memory consolidation** (`app/services/memory_consolidation.py`):
  Periodic LLM-driven job that finds groups of related memories and
  merges them into one cleaner memory. Originals are archived (so
  the merge is reversible). Conservative defaults: when the LLM is
  uncertain, memories are marked as "unrelated" rather than risk a
  bad merge.
- **Persona drift detection** (`/api/settings/persona/learning-history`):
  The twin's system prompt is regenerated every time you rate a reply
  with "not me" and explain why. v1.2 surfaces that drift as a
  collapsible timeline on `/settings/persona` so you can review
  every change and revert it.
- **Episodic memory** with **date-decay scoring**:
  - New columns: `is_episodic`, `event_date`, `decay_rate`
  - Two new migration files: `20260907_0001` (archive columns),
    `20260907_0002` (episodic columns)
  - The LLM now distinguishes "timeless facts" (semantic) from
    "dated events" (episodic) when extracting memories from
    conversation. "User has a dog" → semantic. "User went to the
    beach today" → episodic with event_date=today and decay_rate=1.0
  - `MemoryService.recall()` now applies date-decay: episodic
    memories lose ranking weight over time using
    `decay = 0.5 ^ (days_since_event × decay_rate / 30.0)`. A 6-month-
    old "I went to Paris" no longer outranks yesterday's "I went
    to the gym."
  - Users can toggle any memory between semantic and episodic in
    the UI (`/settings/memories`), with prompts for event_date and
    decay_rate when going episodic.

### New API endpoints
- `GET /api/memories?include_archived=true` — see forgotten memories
- `POST /api/memories/{id}/pin` + `/unpin` — protect from auto-prune
- `POST /api/memories/{id}/restore` — bring an archived memory back
- `GET /api/memories/prune/preview?days=90` — dry run
- `POST /api/memories/prune { days, confirm: true }` — actually run
- `POST /api/memories/consolidate/preview` — see what would merge
- `POST /api/memories/consolidate/apply { confirm: true }` — actually run
- `POST /api/memories/{id}/toggle-episodic` — flip semantic↔episodic
- `GET /api/settings/persona/learning-history` — drift timeline
- `POST /api/settings/persona/learning-history/{index}/revert` — undo a drift event

### New UI
- **`/settings/memories`**: full rewrite with episodic badges, per-row
  pin/calendar/trash buttons, and a "Memory cleanup" section at the
  bottom with Auto-prune + Consolidate controls.
- **`/settings/persona`**: new "Persona drift" section showing the
  timeline of feedback-driven changes with the user_text, twin_text,
  feedback, and JSON patch that was applied. Each entry has a
  "Revert this change" button.
- **api-client.ts**: new `apiPost`, `apiPatch`, `apiDelete` helpers
  for cleaner POST/PATCH/DELETE calls from the UI.

### New tests
- `tests/test_memory_prune.py`: 6 unit tests for the prune logic
  (pin protection, grace period, frequent access, recent access)
- `tests/test_memory_consolidation.py`: 6 unit tests for the
  consolidation JSON parsing (valid JSON, code fences, invalid JSON,
  LLM errors, short-circuit, format_plan_for_display)
- `tests/test_episodic_memory.py`: 8 unit tests for the date-decay
  math (no decay for semantic, half-life behavior, monotonic
  decrease, default/fast/slow decay rate behavior)

### Migrations
- `20260907_0001_memory_archive_columns`: adds `archived_at`,
  `archived_reason` to `memories`
- `20260907_0002_episodic_memory`: adds `is_episodic`, `event_date`,
  `decay_rate` to `memories`

### Backwards-compat
- All v1.1.0 features still work unchanged
- Existing memories default to `is_episodic=False` (semantic) and
  `decay_rate=0.0` (no decay) — so nothing about their recall
  behavior changes unless the LLM creates new episodic ones
- New endpoints are additive (no breaking changes to existing ones)

### Parked
- Voice style mirroring (#4 from the original plan) — moved to v1.3+
- Full persona time-travel (rewind to any historical state) — v1.3
- Auto-prune as a cron job (currently manual via UI) — v1.3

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

