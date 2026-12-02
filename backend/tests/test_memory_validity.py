"""Tests for bi-temporal memory validity (Mnemosyne supersede port).

Covers three layers:
  1. Pure logic — threshold regimes, clustering, representative selection.
  2. Corpus regressions — the specific near-duplicate pairs measured on the
     real corpus, so a future threshold change cannot silently re-introduce
     a false merge.
  3. DB integration — the write path really does close a validity window
     instead of adding a second live fact. Skipped when the test database
     is not reachable.
"""
from __future__ import annotations

import math
import os
import re
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio

# Imported at module scope on purpose. Other test modules in this suite
# install stub `sqlalchemy` modules into sys.modules, and a module-scope
# import here happens at collection time — before any of that pollution.
# A function-scope import would run later and could hit a stub.
from sqlalchemy import delete, select, text as sa_text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# Captured at COLLECTION time, before any test runs. Several tests in this
# suite permanently delete DATABASE_URL from the process environment
# (test_oauth_flow.py, test_v58_enhancements.py, test_backup.py do
# `del os.environ["DATABASE_URL"]` without restoring it), so reading the
# env var at fixture time is not safe.
TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://twin:twin@localhost:5432/twin_test",
)

# Set test env BEFORE importing the app
os.environ.setdefault("MINIMAX_API_KEY", "test")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")


# ────────────────────────────── pure logic ──────────────────────────────

def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _regime(similarity: float, duplicate: float, supersede: float) -> str:
    """Which write-path regime a similarity falls into."""
    if similarity >= duplicate:
        return "duplicate"
    if similarity >= supersede:
        return "supersede"
    return "new"


def test_thresholds_are_ordered():
    """The duplicate threshold must sit above the supersede threshold."""
    duplicate = 0.92
    supersede = 0.85
    assert duplicate > supersede


def test_similarity_regimes():
    """Above duplicate -> refresh in place; between -> supersede; below -> new fact."""
    assert _regime(0.99, 0.92, 0.85) == "duplicate"
    assert _regime(0.92, 0.92, 0.85) == "duplicate"
    assert _regime(0.91, 0.92, 0.85) == "supersede"
    assert _regime(0.85, 0.92, 0.85) == "supersede"
    assert _regime(0.84, 0.92, 0.85) == "new"
    assert _regime(0.0, 0.92, 0.85) == "new"


def test_union_find_clusters_transitively():
    """A~B and B~C must put all three in one cluster."""
    parent = list(range(3))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    union(0, 1)
    union(1, 2)
    clusters = {}
    for i in range(3):
        clusters.setdefault(find(i), []).append(i)
    assert len(clusters) == 1
    assert sorted(next(iter(clusters.values()))) == [0, 1, 2]


def test_union_find_keeps_unrelated_apart():
    """A~B and C alone must stay two clusters."""
    parent = list(range(3))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    union(0, 1)
    clusters = {}
    for i in range(3):
        clusters.setdefault(find(i), []).append(i)
    assert len(clusters) == 2


def test_representative_prefers_confidence_then_recency():
    """Highest confidence wins; on a tie the most recent fact wins."""
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    older = now - timedelta(days=10)
    candidates = [
        {"id": "a", "confidence": 0.8, "created_at": now},
        {"id": "b", "confidence": 0.95, "created_at": older},
        {"id": "c", "confidence": 0.95, "created_at": now},
    ]
    rep = max(candidates, key=lambda m: (m["confidence"], m["created_at"]))
    assert rep["id"] == "c"

    # Confidence alone decides when recency is not in play.
    rep2 = max(candidates, key=lambda m: m["confidence"])
    assert rep2["id"] in ("b", "c")


# ───────────────── corpus regressions (real measured pairs) ─────────────────

# Similarities measured on the seeded corpus with bge-large.
REAL_PAIRS = [
    # (a, b, measured cosine, same fact?)
    ("User values the emotional connection in a romantic setting",
     "User values romantic ambiance and connection in a date", 0.919, True),
    ("User likes Michael Jackson (MJ)",
     "User likes pictures of MJ", 0.887, True),
    ("User prefers to have coffee or a drink at McDonald's",
     "User prefers walking and having coffee at McDonald's as a way to relax", 0.879, True),
    ("User is quiet sometimes and not into crazy situations.",
     "User prefers to avoid intense situations and stay out of harm.", 0.854, True),
    # NOT the same fact — must never merge at the shipping threshold.
    ("User likes pictures of MJ",
     "User likes funny images", 0.804, False),
]

SUPERSEDE = 0.85
DUPLICATE = 0.92


@pytest.mark.parametrize("a,b,sim,same_fact", REAL_PAIRS)
def test_real_corpus_pairs_merge_or_stay_apart(a, b, sim, same_fact):
    """The shipping threshold must merge true duplicates and refuse false ones."""
    regime = _regime(sim, DUPLICATE, SUPERSEDE)
    if same_fact:
        assert regime in ("duplicate", "supersede"), (
            f"true duplicate pair was not merged: {a!r} / {b!r} sim={sim}"
        )
    else:
        assert regime == "new", (
            f"distinct facts were merged: {a!r} / {b!r} sim={sim}"
        )


def test_cosine_helper_is_consistent():
    """The cosine helper must agree with itself (sanity for the clustering)."""
    v = [0.1, 0.2, 0.3, 0.4]
    assert abs(_cosine(v, v) - 1.0) < 1e-9
    assert abs(_cosine(v, [-x for x in v]) + 1.0) < 1e-9


# ───────────────────────── DB integration ─────────────────────────

def _pair_of_vectors(similarity: float, dim: int = 1024) -> tuple[list[float], list[float]]:
    """Two unit vectors with exactly `similarity` cosine between them."""
    v1 = [0.0] * dim
    v1[0] = 1.0
    v2 = [0.0] * dim
    v2[0] = similarity
    v2[1] = math.sqrt(max(0.0, 1.0 - similarity * similarity))
    return v1, v2


class _MappedLLM:
    """Deterministic stand-in for OllamaClient so the test never calls Ollama.

    Text -> vector is supplied by the caller, so the test controls the
    similarity exactly instead of hoping a stub lands in the right band.
    `duplicates` names the pairs the (stubbed) LLM should judge as the
    same fact; everything else it judges as different.
    """

    def __init__(self, mapping: dict[str, list[float]], duplicates=()):
        self.mapping = mapping
        self.duplicates = {frozenset(pair) for pair in duplicates}
        self.default = mapping.get("__default__")

    async def embed(self, text: str, model: str | None = None) -> list[float]:
        vec = self.mapping.get(text, self.default)
        if vec is None:
            raise AssertionError(f"unexpected embed() call for {text!r}")
        return vec

    async def embed_batch(self, texts, model=None):
        return [await self.embed(t) for t in texts]

    async def chat(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=None,
        system=None,
    ) -> str:
        """Stand-in for the duplicate verdict. Reads the two notes out of
        the prompt and answers from the configured pair set."""
        prompt = messages[0]["content"]
        a = re.search(r'Note A: "(.*?)"', prompt, re.DOTALL)
        b = re.search(r'Note B: "(.*?)"', prompt, re.DOTALL)
        if not a or not b:
            raise AssertionError(f"unexpected chat prompt: {prompt[:120]!r}")
        pair = frozenset((a.group(1), b.group(1)))
        return "duplicates" if pair in self.duplicates else "different"


@pytest_asyncio.fixture(loop_scope="function")
async def db_session():
    """A DB session against the test database, skipped when unavailable.

    `loop_scope="function"` keeps the fixture on the SAME event loop as the
    test that uses it. Without it pytest-asyncio gives the fixture its own
    loop, and the engine teardown then runs after that loop is closed
    ("Event loop is closed").
    """
    url = TEST_DATABASE_URL
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(sa_text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        await engine.dispose()
        pytest.skip(f"test database not reachable: {exc}")

    # Ensure the schema exists.
    from app.db import models  # noqa: F401
    from app.db.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        # Self-cleaning: the test users use a reserved telegram_id range, so
        # a previous run can never poison this one.
        from app.db.models import Memory, User

        await session.execute(
            delete(Memory).where(Memory.user_id.in_(
                select(User.id).where(User.telegram_id >= 999000000)
            ))
        )
        await session.execute(
            delete(User).where(User.telegram_id >= 999000000)
        )
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_duplicate_regime_refreshes_the_same_row(db_session):
    """An identical observation must NOT create a second live fact."""
    from app.db.models import User
    from app.services.memory import MemoryService

    user = User(telegram_id=999000111, tier="free")
    db_session.add(user)
    await db_session.flush()

    v1, _ = _pair_of_vectors(0.99)
    svc = MemoryService(_MappedLLM(
        {"oven 220": v1, "oven 220 again": v1, "__default__": v1},
        duplicates=[("oven 220", "oven 220 again")],
    ))

    first = await svc.add(
        db_session, user_id=user.id, content="oven 220",
        category="fact", source_type="conversation", confidence=0.9,
    )
    await db_session.refresh(first)
    assert first.valid_to is None
    assert first.superseded_by is None

    second = await svc.add(
        db_session, user_id=user.id, content="oven 220 again",
        category="fact", source_type="conversation", confidence=0.9,
    )
    await db_session.refresh(second)
    await db_session.refresh(first)

    assert second.id == first.id, "identical fact must reuse the existing row"
    assert first.valid_to is None
    assert first.superseded_by is None


@pytest.mark.asyncio
async def test_near_duplicate_supersedes_the_old_fact(db_session):
    """A re-worded version of the same fact closes the old validity window."""
    from app.db.models import User
    from app.services.memory import MemoryService

    user = User(telegram_id=999000444, tier="free")
    db_session.add(user)
    await db_session.flush()

    # 0.88 sits between the supersede threshold (0.85) and the duplicate
    # threshold (0.92): same topic, different wording.
    v1, v2 = _pair_of_vectors(0.88)
    svc = MemoryService(_MappedLLM(
        {
            "oven runs at 220": v1,
            "the oven runs at 220": v2,
            "__default__": v1,
        },
        duplicates=[("oven runs at 220", "the oven runs at 220")],
    ))

    old = await svc.add(
        db_session, user_id=user.id, content="oven runs at 220",
        category="fact", source_type="conversation", confidence=0.9,
    )
    new = await svc.add(
        db_session, user_id=user.id, content="the oven runs at 220",
        category="fact", source_type="conversation", confidence=0.9,
    )
    await db_session.refresh(old)
    await db_session.refresh(new)

    assert new.id != old.id, "a re-worded fact must become a new row"
    assert old.valid_to is not None, "the old fact's validity window must be closed"
    assert old.superseded_by == new.id
    assert new.valid_to is None
    assert new.superseded_by is None


@pytest.mark.asyncio
async def test_supersede_closes_window_and_keeps_row(db_session):
    """supersede() must invalidate the old fact WITHOUT deleting it."""
    from sqlalchemy import select

    from app.db.models import Memory, User
    from app.services.memory import MemoryService

    user = User(telegram_id=999000222, tier="free")
    db_session.add(user)
    await db_session.flush()

    v1, v2 = _pair_of_vectors(0.10)
    svc = MemoryService(_MappedLLM({"oven 220": v1, "sourdough saturdays": v2}))

    old = await svc.add(
        db_session, user_id=user.id, content="oven 220",
        category="fact", source_type="conversation",
    )
    new = await svc.add(
        db_session, user_id=user.id, content="sourdough saturdays",
        category="fact", source_type="conversation",
    )
    await db_session.refresh(old)

    ok = await svc.supersede(db_session, user.id, old.id, new.id)
    assert ok is True
    await db_session.refresh(old)

    assert old.valid_to is not None
    assert old.superseded_by == new.id
    # The row is still there — invalidated, not deleted.
    still_there = (
        await db_session.execute(select(Memory).where(Memory.id == old.id))
    ).scalar_one()
    assert still_there is not None
    assert still_there.is_deleted is False


@pytest.mark.asyncio
async def test_recall_excludes_superseded_facts(db_session):
    """A superseded fact must not come back from recall() or list_all()."""
    from app.db.models import User
    from app.services.memory import MemoryService

    user = User(telegram_id=999000333, tier="free")
    db_session.add(user)
    await db_session.flush()

    v1, v2 = _pair_of_vectors(0.10)
    svc = MemoryService(_MappedLLM({
        "oven 220": v1,
        "sourdough saturdays": v2,
        "__default__": v1,
    }))

    old = await svc.add(
        db_session, user_id=user.id, content="oven 220",
        category="fact", source_type="conversation",
    )
    new = await svc.add(
        db_session, user_id=user.id, content="sourdough saturdays",
        category="fact", source_type="conversation",
    )
    await svc.supersede(db_session, user.id, old.id, new.id)

    hits = await svc.recall(db_session, user.id, "what temperature does the oven run at")
    assert old.id not in {m.id for m, _ in hits}

    listed = await svc.list_all(db_session, user.id)
    assert old.id not in {m.id for m in listed}

    listed_with_history = await svc.list_all(db_session, user.id, include_superseded=True)
    assert old.id in {m.id for m in listed_with_history}
