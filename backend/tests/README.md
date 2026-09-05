# Tests

Two kinds of tests live here:

## `test_smoke.py` — End-to-end happy path
The most important test file. Runs the full user flow:
- Sign up
- Log in
- /me
- Onboarding (questionnaire + voice)
- Settings (profile, persona, voice)
- Data export
- Account deletion

This is what should NEVER fail in a working v1.0.0 deployment. Catches
"missing import", "router not mounted", "wrong schema" classes of bug.

## `test_config.py` — Unit tests
Quick checks that the configuration and prompt-building logic work as
expected. Catches regressions in:
- Voice F0 → gender threshold
- Persona → system prompt conversion
- Search heuristic

## Running the tests

```bash
# All tests
cd backend
python -m pytest -v

# Just the smoke test
python -m pytest tests/test_smoke.py -v

# Just the unit tests
python -m pytest tests/test_config.py -v
```

## Requirements

- Postgres + pgvector running (same as the app)
- A test JWT secret in env (the smoke test sets one if missing)
- The other env vars can be dummy — the test doesn't call MiniMax or Telegram

## What if a test fails?

Look at the test name. Most failures are one of:
- Schema mismatch (run `alembic upgrade head` to fix)
- 401/403 in an endpoint that should work (auth dep broken)
- Missing field in a response (model change without API change)
- 500 in a happy path (crash — read the traceback)
