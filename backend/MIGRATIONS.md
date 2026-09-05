# Database Migrations

The schema is managed by [Alembic](https://alembic.sqlalchemy.org/). Migrations run automatically on backend startup.

## Quick reference

| Command | What it does |
|---|---|
| `python -m app.db.migrate upgrade` | Apply all pending migrations |
| `python -m app.db.migrate downgrade` | Roll back the last migration |
| `python -m app.db.migrate downgrade -3` | Roll back the last 3 migrations |
| `python -m app.db.migrate current` | Show current revision |
| `python -m app.db.migrate history` | Show all revisions |
| `python -m app.db.migrate stamp` | Mark DB as up-to-date (no SQL run) |
| `python -m app.db.migrate revision "add X"` | Create a new empty migration |
| `python -m app.db.migrate revision "add X" --autogenerate` | Auto-generate from model diff |

## First-time setup (existing v0.5.x deployments)

If your DB was created by the old `init_db()` runtime path, you have two options:

1. **Stamp and continue** (preserves data):
   ```bash
   python -m app.db.migrate stamp
   ```
   Marks the DB as up-to-date with the current head revision. From now on, new changes are tracked.

2. **Wipe and start over** (loses data):
   ```bash
   bash scripts/start_dev.sh --reset
   ```
   Drops all user data, recreates the schema from migrations.

## Adding a new migration

1. Modify the SQLAlchemy models in `app/db/models.py`
2. Run `python -m app.db.migrate revision "describe your change" --autogenerate`
3. **Review the generated file** in `migrations/versions/` — autogenerate misses some things (renames, server defaults, pgvector types)
4. Test it: `python -m app.db.migrate upgrade` then `downgrade -1` to make sure both directions work
5. Commit the file with the model change

## Why Alembic

Before: schema changes were ad-hoc `ALTER TABLE ... IF NOT EXISTS` statements scattered through `init_db()`. This worked for adding new columns but made it impossible to:
- Rename a column (no history)
- Drop a column (would break old code)
- See what version of the schema a given deployment has

Alembic gives us a proper version-controlled schema that can move forward and back.
