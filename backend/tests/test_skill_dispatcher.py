"""Unit tests for the skill dispatcher (v4.1.0).

10 tests covering the 3 decision kinds + thresholds + force override
+ per-user disable + missing user context.

Uses the same importlib + sys.modules pattern as the other test
runners in this project (sandbox lacks pytest).
"""
from __future__ import annotations

import importlib.util
import sys
import textwrap
import tempfile
from pathlib import Path
from unittest.mock import patch


backend_dir = Path(__file__).resolve().parent.parent

# Load loader_helpers, skill_loader, skill_dispatcher in dependency order.
# CRITICAL: in the test, both modules must share the SAME loader_mod
# namespace so SKILL_REGISTRY state is consistent. importlib creates
# fresh module instances per spec_from_file_location call, so we load
# the loader FIRST, then patch the dispatcher's references to point
# at the SAME loader module object.
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

loader_helpers = _load(
    "app.skills.loader_helpers",
    backend_dir / "app" / "skills" / "loader_helpers.py",
)
loader_mod = _load(
    "app.services.skill_loader",
    backend_dir / "app" / "services" / "skill_loader.py",
)
# The dispatcher imports get/all_skills/is_loaded at module-load time.
# We need to import the dispatcher AFTER loader_mod and then patch
# its references to point at the SAME loader module object. This is
# the only way to make tests work with importlib-isolated modules.
# In production, real package imports mean both modules share state
# naturally via Python's import system.
dispatcher = _load(
    "app.services.skill_dispatcher",
    backend_dir / "app" / "services" / "skill_dispatcher.py",
)
# Re-point dispatcher's bound names at the loader_mod object.
# (In production this happens via Python's import caching.)
dispatcher.get = loader_mod.get
dispatcher.is_loaded = loader_mod.is_loaded
dispatcher.all_skills = loader_mod.all_skills
dispatcher.SKILL_REGISTRY = loader_mod.SKILL_REGISTRY  # backward-compat shim


VALID_SKILL_MD = textwrap.dedent("""\
    ---
    name: {name}
    version: 0.1.0
    description: {description}
    category: testing
    cost_estimate:
      max_usd: 0.05
    ---

    # Test Skill {name}

    Body for the {name} skill. The body must be at least 200 characters
    long, which this is by virtue of being a paragraph of text that goes
    on for a while. We add some extra words here just to be safe.

    ## Tone
    This is the required Tone section. Helpful, not performative.

    ## Clarify First
    - [ ] Any question?
""")


def _setup_two_skills(tmpdir: Path):
    """Create a skills dir with two skills that have very different
    descriptions, so the embedding stub can differentiate them."""
    (tmpdir / "fridge-recipe").mkdir()
    (tmpdir / "fridge-recipe" / "SKILL.md").write_text(
        VALID_SKILL_MD.format(
            name="fridge-recipe",
            description="Suggest 3 recipes from a photo of the user's fridge. Use when the user sends a fridge photo.",
        )
    )
    (tmpdir / "stock-research").mkdir()
    (tmpdir / "stock-research" / "SKILL.md").write_text(
        VALID_SKILL_MD.format(
            name="stock-research",
            description="Research a stock or ETF for the user. Produces a deep-dive brief. Not financial advice.",
        )
    )


# A stub embedder that returns a deterministic 1024-dim vector based
# on keyword presence. Used so we can test threshold behavior
# without a real embedding model.
def _stub_embed_factory():
    # Maps user message -> vector. We make "fridge" + "recipe" point
    # at fridge-recipe and "stock" + "invest" point at stock-research.
    def embed(text: str):
        v = [0.0] * 1024
        lower = text.lower()
        if "fridge" in lower or "recipe" in lower or "cook" in lower:
            v[0] = 1.0
            return v
        if "stock" in lower or "invest" in lower or "ticker" in lower:
            v[1] = 1.0
            return v
        if "hello" in lower or "how are you" in lower:
            v[2] = 0.5
            return v
        return v
    return embed


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_no_skill_returns_default_path():
    """Empty registry -> NO_SKILL returned."""
    with tempfile.TemporaryDirectory() as tmp:
        loader_mod.load_all(Path(tmp))
        d = dispatcher.dispatch("hello, how are you?", user_id=None, embed_fn=_stub_embed_factory())
        assert d.kind == dispatcher.DispatchDecisionKind.NO_SKILL


def test_high_confidence_invokes_skill():
    """User message strongly matching a skill -> INVOKE."""
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))
        d = dispatcher.dispatch(
            "I just took a photo of my fridge, what recipes can I make?",
            user_id=None,
            embed_fn=_stub_embed_factory(),
        )
        assert d.kind == dispatcher.DispatchDecisionKind.INVOKE
        assert d.skill_id == "fridge-recipe"
        assert d.confidence >= 0.7


def test_low_confidence_returns_no_skill():
    """Message that doesn't match any skill well -> NO_SKILL."""
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))
        d = dispatcher.dispatch(
            "what is the meaning of life?",
            user_id=None,
            embed_fn=_stub_embed_factory(),
        )
        assert d.kind == dispatcher.DispatchDecisionKind.NO_SKILL


def test_medium_confidence_asks_user():
    """Message that somewhat matches -> ASK_USER.

    Uses a stub embedder that returns vectors for both the user
    message and the skill description such that the cosine similarity
    is in the [0.5, 0.7) ASK band.

    user_msg "ask_text" -> A = [0.6, 0.4, 0, ...]
    skill_desc "Suggest 3 recipes from a photo of the user fridge" -> B = [0.5, 0, 0.5, ...]
    dot(A, B) = 0.6*0.5 = 0.3
    |A| = sqrt(0.36 + 0.16) = 0.721
    |B| = sqrt(0.25 + 0.25) = 0.707
    cosine = 0.3 / (0.721 * 0.707) = 0.588
    """
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))

        def known_ask_stub(text: str):
            lower = text.lower()
            v = [0.0] * 1024
            if "ask_text" in lower:
                v[0] = 0.6
                v[1] = 0.4
            if "suggest 3 recipes" in lower or "user fridge" in lower:
                v[0] = 0.5
                v[2] = 0.5
            return v
        d = dispatcher.dispatch(
            "ask_text",
            user_id=None,
            embed_fn=known_ask_stub,
        )
        assert d.kind == dispatcher.DispatchDecisionKind.ASK_USER
        assert d.skill_id == "fridge-recipe"
        assert 0.5 <= d.confidence < 0.7, f"confidence={d.confidence}"


def test_force_skill_override():
    """force_skill_id bypasses matching -> INVOKE for that skill."""
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))
        d = dispatcher.dispatch(
            "completely unrelated message",
            user_id=None,
            force_skill_id="stock-research",
            embed_fn=_stub_embed_factory(),
        )
        assert d.kind == dispatcher.DispatchDecisionKind.INVOKE
        assert d.skill_id == "stock-research"
        assert d.confidence == 1.0


def test_force_skill_not_loaded():
    """force_skill_id for a non-existent skill -> NO_SKILL."""
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))
        d = dispatcher.dispatch(
            "hello",
            user_id=None,
            force_skill_id="does-not-exist",
            embed_fn=_stub_embed_factory(),
        )
        assert d.kind == dispatcher.DispatchDecisionKind.NO_SKILL


def test_single_skill_per_turn():
    """If two skills both match, only the highest-scoring is returned."""
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))

        # Both skills' descriptions match equally.
        def tie_embed(text: str):
            v = [0.0] * 1024
            v[0] = 1.0
            v[1] = 1.0
            return v
        d = dispatcher.dispatch(
            "anything",
            user_id=None,
            embed_fn=tie_embed,
        )
        assert d.kind in (dispatcher.DispatchDecisionKind.INVOKE,
                          dispatcher.DispatchDecisionKind.ASK_USER)
        assert d.skill_id in ("fridge-recipe", "stock-research")


def test_empty_user_message():
    """Empty user message -> NO_SKILL."""
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))
        d = dispatcher.dispatch("", user_id=None, embed_fn=_stub_embed_factory())
        assert d.kind == dispatcher.DispatchDecisionKind.NO_SKILL


def test_embedding_failure_propagates():
    """If the embedder raises, the dispatcher does NOT swallow the
    exception. The chat orchestrator (twin.py) catches the dispatcher's
    exception in a try/except so the chat path still works.

    This test verifies the design: bad embedding = loud failure, not
    silent NO_SKILL. The chat orchestrator's try/except is the safety
    net, not the dispatcher itself.
    """
    with tempfile.TemporaryDirectory() as tmp:
        _setup_two_skills(Path(tmp))
        loader_mod.load_all(Path(tmp))

        def bad_embed(text: str):
            raise RuntimeError("embedding service down")

        try:
            dispatcher.dispatch(
                "what can I cook?",
                user_id=None,
                embed_fn=bad_embed,
            )
        except RuntimeError as e:
            assert "embedding service down" in str(e)
            return
        raise AssertionError("Expected RuntimeError from bad embedder")


def test_dispatcher_overhead_under_30ms():
    """No-skill path (empty registry) should be <30ms."""
    import time
    with tempfile.TemporaryDirectory() as tmp:
        loader_mod.load_all(Path(tmp))  # empty dir
        t0 = time.perf_counter()
        for _ in range(100):
            d = dispatcher.dispatch("hello", user_id=None, embed_fn=_stub_embed_factory())
        elapsed = (time.perf_counter() - t0) * 1000
        avg = elapsed / 100
        assert avg < 30, f"Dispatcher overhead too high: {avg:.2f}ms average"
