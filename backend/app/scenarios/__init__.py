"""Reservoir runtime (v4.3.0).

A reservoir entry is a YAML file in this directory. Each entry
follows the RESERVOIR_SPEC.md contract:

- scenario_id (unique snake_case)
- trigger (regex / substring / llm_judge)
- opening (text, must pass tone check)
- branches (tree of user_input -> action)
- patience (initial_messages, decay)
- important_thing (boolean override flag)

The runtime:
- `load_all()` at startup -> SCENARIO_REGISTRY
- `try_match_scenario(user_message)` -> ScenarioMatch | None
- `passes_opening_tone_check(opening)` -> bool
- `get_patience_budget(user_id, scenario_id)` -> int (per-user decay)

The runtime is pure (no DB I/O in the hot path) except for the
patience budget lookup, which hits the scenario_patience table
created in the v4.3.0 migration.
"""
from __future__ import annotations

import importlib.util
import logging
import re
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.scenarios._yaml import loads as _yaml_loads


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Hard rules (constants; tests pin these)
# ---------------------------------------------------------------------------

SCENARIO_FILE_GLOB: Final[str] = "*.yaml"
MAX_SCENARIOS: Final[int] = 100       # hard cap on registry size
MAX_OPENING_CHARS: Final[int] = 500  # hard cap on opening message length
SCENARIO_ID_PATTERN: Final[str] = r"^[a-z][a-z0-9_]{0,99}$"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ScenarioTrigger:
    match: str  # 'substring' | 'regex' | 'llm_judge'
    patterns: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ScenarioBranchAction:
    """One possible action in a branch."""
    text: str | None = None
    start_skill: str | None = None
    start_flow: str | None = None
    close: bool = False
    schedule: str | None = None  # 'later' | 'tomorrow' | 'next_week' | None


@dataclass(frozen=True)
class ScenarioBranch:
    match: str
    action: ScenarioBranchAction


@dataclass(frozen=True)
class ScenarioPatienceDecay:
    on_opt_out: int = 1
    floor: int = 0
    reset_on_user_engagement: bool = True


@dataclass(frozen=True)
class ScenarioPatience:
    initial_messages: int = 3
    followup_after_s: int = 86400
    closing_after_s: int = 86400
    decay: ScenarioPatienceDecay = field(default_factory=ScenarioPatienceDecay)


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    version: str
    description: str
    trigger: ScenarioTrigger
    opening: str
    tone: str
    branches: tuple[ScenarioBranch, ...]
    patience: ScenarioPatience
    important_thing: bool
    required_context: tuple[str, ...] = field(default_factory=tuple)
    next_scenario: str | None = None
    next_scenario_delay_days: int | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)
    # Pre-compiled regexes (for performance)
    _compiled_patterns: tuple[re.Pattern, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ScenarioMatch:
    """Returned by try_match_scenario()."""
    scenario: Scenario
    matched_pattern: str
    # The opening text, tone-checked
    opening: str
    # The patience budget for this user/scenario (after decay)
    patience_budget: int


# ---------------------------------------------------------------------------
# SCENARIO_REGISTRY (the loaded scenarios)
# ---------------------------------------------------------------------------

_SCENARIO_REGISTRY: dict[str, Scenario] = {}


def get(scenario_id: str) -> Scenario | None:
    """Return the scenario with this ID, or None."""
    return _SCENARIO_REGISTRY.get(scenario_id)


def all_scenarios() -> list[Scenario]:
    """Return all loaded scenarios."""
    return list(_SCENARIO_REGISTRY.values())


def registry_size() -> int:
    """Return the number of loaded scenarios."""
    return len(_SCENARIO_REGISTRY)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

class ScenarioValidationError(Exception):
    """Raised when a scenario YAML file is invalid."""


def _validate_scenario_id(scenario_id: str) -> None:
    if not re.match(SCENARIO_ID_PATTERN, scenario_id):
        raise ScenarioValidationError(
            f"scenario_id {scenario_id!r} does not match {SCENARIO_ID_PATTERN!r}"
        )


def _validate_opening(opening: str, scenario_id: str) -> None:
    if not opening or len(opening.strip()) == 0:
        raise ScenarioValidationError(
            f"scenario {scenario_id!r}: opening is empty"
        )
    if len(opening) > MAX_OPENING_CHARS:
        raise ScenarioValidationError(
            f"scenario {scenario_id!r}: opening is {len(opening)} chars, max {MAX_OPENING_CHARS}"
        )
    # Reuse the v4.2.0 tone check
    from app.services.proactive_flow import passes_tone_check
    if not passes_tone_check(opening):
        raise ScenarioValidationError(
            f"scenario {scenario_id!r}: opening failed tone check — "
            f"contains nagging/manufactured-emotion patterns"
        )


def _parse_branch(raw: dict[str, Any]) -> ScenarioBranch:
    """Parse a single branch entry."""
    if "match" not in raw:
        raise ScenarioValidationError(f"branch missing 'match': {raw!r}")
    match_pat = raw["match"]
    action = raw.get("action", {})
    return ScenarioBranch(
        match=match_pat,
        action=ScenarioBranchAction(
            text=action.get("text"),
            start_skill=action.get("start_skill"),
            start_flow=action.get("start_flow"),
            close=action.get("close", False),
            schedule=action.get("schedule"),
        ),
    )


def _parse_scenario(raw: dict[str, Any], source: str) -> Scenario:
    """Parse a raw YAML dict into a Scenario object."""
    # Mandatory fields
    for field_name in ("scenario_id", "version", "trigger", "opening", "branches", "patience"):
        if field_name not in raw:
            raise ScenarioValidationError(
                f"{source}: missing mandatory field {field_name!r}"
            )
    scenario_id = raw["scenario_id"]
    _validate_scenario_id(scenario_id)
    _validate_opening(raw["opening"], scenario_id)

    trigger_raw = raw["trigger"]
    match_strategy = trigger_raw.get("match", "substring")
    if match_strategy not in ("substring", "regex", "llm_judge"):
        raise ScenarioValidationError(
            f"{source}: trigger.match must be substring|regex|llm_judge, got {match_strategy!r}"
        )
    patterns = tuple(trigger_raw.get("patterns", ()))
    if not patterns:
        raise ScenarioValidationError(
            f"{source}: trigger.patterns is empty"
        )
    if match_strategy == "regex":
        try:
            # Use re.IGNORECASE for all regex patterns so "Beach" matches
            # as well as "beach". The user's natural-language input is
            # not case-stable.
            compiled = tuple(re.compile(p, re.IGNORECASE) for p in patterns)
        except re.error as e:
            raise ScenarioValidationError(f"{source}: bad regex in trigger: {e}")
    else:
        compiled = ()

    trigger = ScenarioTrigger(match=match_strategy, patterns=patterns)
    branches = tuple(_parse_branch(b) for b in raw["branches"])

    patience_raw = raw["patience"]
    decay_raw = patience_raw.get("decay", {})
    patience = ScenarioPatience(
        initial_messages=patience_raw.get("initial_messages", 3),
        followup_after_s=patience_raw.get("followup_after_s", 86400),
        closing_after_s=patience_raw.get("closing_after_s", 86400),
        decay=ScenarioPatienceDecay(
            on_opt_out=decay_raw.get("on_opt_out", 1),
            floor=decay_raw.get("floor", 0),
            reset_on_user_engagement=decay_raw.get("reset_on_user_engagement", True),
        ),
    )
    return Scenario(
        scenario_id=scenario_id,
        version=raw["version"],
        description=raw.get("description", ""),
        trigger=trigger,
        opening=raw["opening"],
        tone=raw.get("tone", ""),
        branches=branches,
        patience=patience,
        important_thing=raw.get("important_thing", False),
        required_context=tuple(raw.get("required_context", ())),
        next_scenario=raw.get("next_scenario"),
        next_scenario_delay_days=raw.get("next_scenario_delay_days"),
        tags=tuple(raw.get("tags", ())),
        _compiled_patterns=compiled,
    )


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------

def load_all(scenarios_dir: Path) -> int:
    """Load all scenarios from a directory. Returns count loaded.
    Raises ScenarioValidationError on the first invalid file."""
    global _SCENARIO_REGISTRY
    _SCENARIO_REGISTRY = {}
    if not scenarios_dir.is_dir():
        raise ScenarioValidationError(
            f"scenarios directory does not exist: {scenarios_dir}"
        )
    files = sorted(scenarios_dir.glob(SCENARIO_FILE_GLOB))
    if len(files) > MAX_SCENARIOS:
        raise ScenarioValidationError(
            f"too many scenarios ({len(files)}), max {MAX_SCENARIOS}"
        )
    loaded = 0
    for f in files:
        try:
            raw = _yaml_loads(f.read_text())
        except Exception as e:
            raise ScenarioValidationError(f"{f.name}: YAML parse error: {e}")
        if not isinstance(raw, dict):
            raise ScenarioValidationError(
                f"{f.name}: top-level must be a YAML mapping, got {type(raw).__name__}"
            )
        scenario = _parse_scenario(raw, source=f.name)
        _SCENARIO_REGISTRY[scenario.scenario_id] = scenario
        loaded += 1
        logger.info("scenario_loaded", scenario_id=scenario.scenario_id, version=scenario.version)
    logger.info("scenarios_loaded_total", count=loaded)
    return loaded


def load_one(path: Path) -> Scenario:
    """Load a single scenario from a file. Used in tests."""
    raw = _yaml_loads(path.read_text())
    return _parse_scenario(raw, source=path.name)


# ---------------------------------------------------------------------------
# Matcher
# ---------------------------------------------------------------------------

def try_match_scenario(
    user_message: str,
    active_scenarios: list[str] | None = None,
) -> ScenarioMatch | None:
    """Pure: find the first scenario that matches the user message.

    `active_scenarios` is the list of scenario_ids that are already
    open for this user. We skip those (no scenario stacking).

    Returns the ScenarioMatch (scenario + matched pattern + opening
    text + patience budget) or None.

    The first-match-wins rule: scenarios are checked in
    `all_scenarios()` order (sorted by scenario_id for determinism).
    """
    active_set = set(active_scenarios or ())
    for scenario in sorted(all_scenarios(), key=lambda s: s.scenario_id):
        if scenario.scenario_id in active_set:
            continue  # No stacking
        if not _message_matches(user_message, scenario):
            continue
        # Found one
        return ScenarioMatch(
            scenario=scenario,
            matched_pattern=_which_pattern_matched(user_message, scenario),
            opening=scenario.opening,
            patience_budget=scenario.patience.initial_messages,  # caller adjusts per-user
        )
    return None


def _message_matches(message: str, scenario: Scenario) -> bool:
    """Internal: does the user message match this scenario's trigger?"""
    if scenario.trigger.match == "substring":
        lower = message.lower()
        return any(p.lower() in lower for p in scenario.trigger.patterns)
    if scenario.trigger.match == "regex":
        for p in scenario._compiled_patterns:
            if p.search(message):
                return True
        return False
    if scenario.trigger.match == "llm_judge":
        # v4.3.0: not implemented. v5.x can plug an LLM judge here.
        # For now, fall back to substring matching on the first pattern.
        lower = message.lower()
        return any(p.lower() in lower for p in scenario.trigger.patterns)
    return False


def _which_pattern_matched(message: str, scenario: Scenario) -> str:
    """Internal: return the pattern string that matched (for logging)."""
    if scenario.trigger.match == "substring":
        lower = message.lower()
        for p in scenario.trigger.patterns:
            if p.lower() in lower:
                return p
    if scenario.trigger.match == "regex":
        for i, p in enumerate(scenario._compiled_patterns):
            if p.search(message):
                return scenario.trigger.patterns[i]
    if scenario.trigger.match == "llm_judge":
        return scenario.trigger.patterns[0] if scenario.trigger.patterns else ""
    return ""


# ---------------------------------------------------------------------------
# Patience budget
# ---------------------------------------------------------------------------

def compute_patience_budget(
    initial_messages: int,
    opt_out_count: int,
    decay: ScenarioPatienceDecay,
) -> int:
    """Pure: compute the current patience budget after N opt-outs.

    `opt_out_count` is the number of times the user has explicitly
    opted out of this scenario type. Decay decrements the budget
    each time, floored at the configured minimum.
    """
    budget = initial_messages - (opt_out_count * decay.on_opt_out)
    return max(budget, decay.floor)


# Bring the Final type into scope (import at runtime to avoid circular)
from typing import Final  # noqa: E402
