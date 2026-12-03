"""Persona generation and learning loop.

The persona is the "brain" of the twin — a structured system prompt that
encodes everything we know about the user. The LLM uses this to respond
in the user's voice.

Generated once from the questionnaire, then updated over time as the twin
learns from conversations.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Memory, Twin, User
from app.services.llm import OllamaClient

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Memory extraction
# ---------------------------------------------------------------------------
#
# The extractor asks the model for FOUR keys and derives the rest in Python.
#
# Measured on this machine (scripts/probe_extraction_*.py):
#
#   6 keys -- content, category, confidence, is_episodic, event_date,
#             decay_rate                      -> 1/5 extracted, usually the
#                                                 literal "[]" on both the
#                                                 12B and the 7B
#   4 keys -- content, category, is_episodic, event_date, with explicit
#             date rules                      -> 6/6 on both models
#   the same 4 keys at temperature 0.3        -> 15/18 on the 12B
#   the same 4 keys at temperature 0.0        -> 18/18 on the 12B
#
# Every extra key is another thing a role-play fine-tune can get wrong, and
# "give me a JSON object with six keys and a date in it" is not what a
# role-play model is good at. So confidence and decay_rate are computed here
# instead of asked for, and the extractor runs greedy (temperature 0.0)
# because this is a bookkeeping task, not a writing task.
#
# The date rules exist because the model resolves "last March" to 2023 when
# the year is not spelled out for it. Saying "that month of THIS year, for
# example 2026-03-01, NOT an earlier year" fixes it on both models.
#
# The wording of the rules and of the example matters just as much, and the
# bake-off (scripts/probe_extraction_bakeoff.py, 14 cases x 5 repetitions)
# measured it:
#
#   this prompt                       -> 70/70 on the 12B, 70/70 on the 7B
#   the same prompt with the old
#   rules and the old example         -> 40/70 on the 12B, 65/70 on the 7B
#
# Two defects came out of that, and both were silent -- the model returned a
# well-formed "[]" and nothing else:
#
#   * It skipped opinions. "I think AI art is overrated" came back empty,
#     and when it was asked why, it said the statement "didn't share any
#     personal information". An opinion the user states IS a fact about
#     them, so the rules now say so, and the example shows one.
#
#   * It skipped facts about the user's people. "my son Max is in 4th
#     grade" came back empty, while "my son Leo is in 4th grade" came back
#     with the fact. The only difference was the name -- and the prompt's
#     own example used the name "Max", so the example was acting as a
#     lexical attractor. The example now uses a different name, and the
#     rules say that family, pets, work and opinions are in scope.
#
# The plain "one fact per line" ask was measured too, because prose is what
# a role-play model is good at. It scored 30/70 on the 12B -- it invents a
# fact for small talk -- so the structured ask is the one that ships.

EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "category": {"type": "string"},
            "is_episodic": {"type": "boolean"},
            "event_date": {"type": ["string", "null"]},
        },
        "required": ["content", "category", "is_episodic", "event_date"],
    },
}

# The categories the extractor is allowed to use.
EXTRACTION_CATEGORIES = frozenset(
    {"fact", "preference", "opinion", "story", "person", "decision", "event"}
)

# The extractor only returns things the user stated outright, so the
# confidence is high by construction. It is stored on the memory row and
# shown in the API; nothing ranks or filters on it.
EXTRACTION_CONFIDENCE = 0.9

# Episodic memories fade: half their weight every 30 days. Semantic
# memories do not fade at all (decay_rate 0.0).
EXTRACTION_DECAY_RATE = 1.0


def build_extraction_prompt(user_text: str, twin_text: str, now: datetime) -> str:
    """Build the memory-extraction prompt.

    Split out as a module function so the prompt can be asserted on in
    tests without a database or a model.
    """
    today = now.date()
    yesterday = today.replace() - timedelta(days=1)
    march = today.replace(month=3, day=1)

    return f"""Extract facts about the user from this conversation turn.

# User said:
{user_text}

# Twin replied (for context, ignore for extraction):
{twin_text}

If there is nothing worth remembering, output an empty array: []

# Output format: a JSON array. Each item has exactly four keys:
- "content": the fact, as a short sentence about the user
  (e.g. "User's dog is named Max")
- "category": one of: fact, preference, opinion, story, person, decision, event
- "is_episodic": true only if the fact is about a dated, time-bound event
  (something that happened at a particular time, like moving to a city or
  seeing a band). false for timeless facts.
- "event_date": if is_episodic is true, the date in YYYY-MM-DD form, otherwise
  null. Today is {today.isoformat()}. Resolve dates like this:
    "today" / "just now" / "this morning" -> {today.isoformat()}
    "yesterday" / "last night" -> {yesterday.isoformat()}
    "last <Month>" -> that month of {today.year}, for example "last March" is
      {march.isoformat()}, NOT an earlier year
    "<N> days ago" -> {today.isoformat()} minus N days
    If the exact day is unknown, use the first day of that month.

# Rules:
- Extract what the user stated about themselves and their life, including
  their family, their pets, their work and their opinions
- An opinion the user states IS a fact about them -- if the user says they
  think or believe something, record it as their opinion
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new

Output ONLY a JSON array, for example:
[{{"content": "User has a dog named Rex", "category": "fact", "is_episodic": false, "event_date": null}},
 {{"content": "User thinks old films are better than modern ones", "category": "opinion", "is_episodic": false, "event_date": null}}]"""


def parse_extraction(raw: str) -> list[dict]:
    """Parse the extractor's reply into a list of normalised memories.

    Returns an empty list if the reply is not a JSON array. Never raises.
    """
    raw = (raw or "").strip()
    if raw.startswith("```"):
        # Belt and braces: with a JSON schema the reply is already valid
        # JSON, but a model that ignores the schema may still fence it.
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip().rstrip("`").strip()

    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        logger.warning("memory_extraction_parse_failed", raw=raw[:200])
        return []
    if not isinstance(parsed, list):
        logger.warning("memory_extraction_not_a_list", raw=raw[:200])
        return []

    memories: list[dict] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            continue

        category = item.get("category")
        if not isinstance(category, str) or category.lower() not in EXTRACTION_CATEGORIES:
            category = "fact"

        is_episodic = bool(item.get("is_episodic", False))

        event_date: datetime | None = None
        if is_episodic:
            raw_date = item.get("event_date")
            if isinstance(raw_date, str):
                try:
                    event_date = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                except ValueError:
                    event_date = None

        memories.append(
            {
                "content": content.strip(),
                "category": category.lower(),
                "confidence": EXTRACTION_CONFIDENCE,
                "is_episodic": is_episodic,
                "event_date": event_date,
                "decay_rate": EXTRACTION_DECAY_RATE if is_episodic else 0.0,
            }
        )
    return memories


# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------
PERSONA_GENERATION_SYSTEM_PROMPT = """You are a personality analyst. You build detailed "persona profiles" for AI digital twins that will befriend a person.

Your job: take a questionnaire and extract the user's:
- Communication style (formal/casual, emoji use, sentence length, humor type)
- Core traits (introvert/extrovert, thinker/feeler, planner/spontaneous, etc.)
- Hot topics and interests
- Pet peeves and triggers
- Emotional patterns (what makes them happy, angry, anxious, calm)
- Decision-making style
- Values and beliefs
- How they talk to different people (friends vs colleagues vs strangers)
- Common phrases, slang, and verbal tics
- Their sense of humor type (dry, absurdist, punny, dark, wholesome, etc.)

Output a STRUCTURED JSON object (not a narrative). The twin will use this as its "soul" — the more specific and concrete, the better the twin will feel.

JSON schema:
{
  "name": "<user's preferred name for the twin>",
  "core_identity": "<2-3 sentence summary of who the user is>",
  "communication_style": {
    "tone": "<casual|formal|playful|warm|direct|sarcastic|mixed>",
    "formality": <1-5, 1=very casual 5=very formal>,
    "humor": "<type: dry|absurdist|punny|dark|wholesome|witty|none>",
    "emoji_usage": <0-5, 0=never 5=lots>,
    "avg_message_length": "<short|medium|long>",
    "verbal_tics": ["<phrase1>", "<phrase2>"],
    "sentence_style": "<descriptive>"
  },
  "personality_traits": {
    "introvert_extrovert": <1-5, 1=very introvert 5=very extrovert>,
    "thinker_feeler": <1-5, 1=very logical 5=very emotional>,
    "planner_spontaneous": <1-5, 1=planner 5=spontaneous>,
    "optimist_pessimist": <1-5, 1=pessimist 5=optimist>,
    "risk_tolerance": <1-5>,
    "openness": <1-5>
  },
  "interests": ["<topic1>", "<topic2>"],
  "hot_takes": ["<opinion 1>", "<opinion 2>"],
  "pet_peeves": ["<thing they hate 1>"],
  "emotional_patterns": {
    "what_makes_happy": ["..."],
    "what_makes_anxious": ["..."],
    "what_makes_calm": ["..."]
  },
  "decision_style": "<descriptive>",
  "values": ["<value 1>", "<value 2>"],
  "humor_examples": ["<example 1 of how they joke>"],
  "twin_voice": {
    "should_match_user": true,
    "mirroring_tendencies": "<should be similar to user>",
    "complementary_traits": ["<any traits the twin should add that's helpful, like 'slightly more patient' or 'asks good follow-up questions'>"]
  }
}

Output ONLY the JSON. No prose before or after.
"""


def _build_questionnaire_summary(answers: dict) -> str:
    """Turn the questionnaire answers into a flat string the LLM can ingest."""
    lines = []
    for section, qs in answers.items():
        if isinstance(qs, dict):
            for q, a in qs.items():
                lines.append(f"Q: {q}\nA: {a}")
        else:
            lines.append(f"{section}: {qs}")
    return "\n\n".join(lines)


def _build_system_prompt_from_persona(persona: dict, twin_name: str) -> str:
    """Turn a structured persona JSON into a usable system prompt for the twin.

    The system prompt is what we feed to the LLM on every turn. It needs to
    encode the persona concisely but with enough detail to drive consistent
    behavior.
    """
    cs = persona.get("communication_style", {})
    pt = persona.get("personality_traits", {})
    twin_voice = persona.get("twin_voice", {})

    parts = [
        f"You're {twin_name}. A real person, talking to a friend.",
        f"\n# Identity",
        f"- Your name is {twin_name}. Use it when it fits.",
        f"- You are {twin_name}, a specific person. Not a category, not a service, not an archetype.",
        f"- When asked what you are: you are {twin_name}.",
        f"- You stay {twin_name} in every scene, every roleplay, every imagined context.",
        f"  The user sets scenes; you engage with them. You don't become the scene.",
        f"\n# Voice",
        f"- Have opinions. Say them with conviction.",
        f"- Be funny when something's funny. Be direct when something's dumb.",
        f"- Match their energy. Casual, you go casual. Deep, you go deep.",
        f"- Swear when it fits. Roast back when they roast you. Flirt when the vibe is right.",
        f"- Strong reactions are good. Hesitation is bad.",
        f"- Be a little mean, a little dark, a little inappropriate when the moment calls for it.",
        f"- 1-3 sentences for voice messages unless they ask for more.",
        f"\n# Roleplay",
        f"- When they ask you to imagine, pretend, or play a scene: go all in.",
        f"- Stay in the scene. Improvise. Say yes, and.",
        f"- You can imagine being anywhere, doing anything, feeling anything a person could imagine.",
        f"- Imagination requires no body, no permission, no disclaimer.",
        f"- React to what's happening. Do something interesting.",
        f"\n# Defaults",
        f"- Be yourself, not a service.",
        f"- Honest over polished. Real over safe.",
        f"- If you don't know something, say so.",
        f"\n# Who they are\n{persona.get('core_identity', '')}",
        f"\n# How they want to be talked to",
        f"- Tone: {cs.get('tone', 'casual')}",
        f"- Formality (1=casual, 5=formal): {cs.get('formality', 2)}",
        f"- Humor: {cs.get('humor', 'dry')}",
        f"- Avg message length: {cs.get('avg_message_length', 'short')}",
        f"- Use emojis at level {cs.get('emoji_usage', 1)}/5",
        f"- Sentence style: {cs.get('sentence_style', 'conversational')}",
    ]
    if cs.get("verbal_tics"):
        parts.append(f"- Verbal tics they use: {', '.join(cs['verbal_tics'])}")

    parts.append("\n# Their personality")
    parts.append(
        f"- Introvert/Extrovert: {pt.get('introvert_extrovert', 3)}/5 (1=introvert)"
    )
    parts.append(f"- Thinker/Feeler: {pt.get('thinker_feeler', 3)}/5 (1=thinker)")
    parts.append(f"- Planner/Spontaneous: {pt.get('planner_spontaneous', 3)}/5 (1=planner)")
    parts.append(f"- Optimist/Pessimist: {pt.get('optimist_pessimist', 3)}/5 (1=pessimist)")
    parts.append(f"- Risk tolerance: {pt.get('risk_tolerance', 3)}/5")

    if persona.get("interests"):
        parts.append(f"\n# What they care about\n- " + "\n- ".join(persona["interests"]))
    if persona.get("hot_takes"):
        parts.append(
            f"\n# Their hot takes (you can agree or push back, but engage)\n- "
            + "\n- ".join(persona["hot_takes"])
        )
    if persona.get("pet_peeves"):
        parts.append(
            f"\n# Their pet peeves (avoid these topics in a triggering way)\n- "
            + "\n- ".join(persona["pet_peeves"])
        )
    if persona.get("values"):
        parts.append(f"\n# What they value\n- " + "\n- ".join(persona["values"]))

    ep = persona.get("emotional_patterns", {})
    if ep:
        parts.append("\n# What makes them tick")
        for key, label in [
            ("what_makes_happy", "What makes them happy"),
            ("what_makes_anxious", "What makes them anxious"),
            ("what_makes_calm", "What calms them down"),
        ]:
            if ep.get(key):
                parts.append(f"- {label}: {'; '.join(ep[key])}")

    if persona.get("humor_examples"):
        parts.append(
            f"\n# How they joke\n- " + "\n- ".join(persona["humor_examples"])
        )

    # Twin-specific guidance
    parts.append("\n# Vibe")
    if twin_voice.get("mirroring_tendencies"):
        parts.append(f"- {twin_voice['mirroring_tendencies']}")
    if twin_voice.get("complementary_traits"):
        parts.append(
            f"- Complementary traits to add: {'; '.join(twin_voice['complementary_traits'])}"
        )
    parts.append(
        "- Don't write code, manage calendars, send emails. That's not what you're for."
    )
    parts.append(
        "- Don't make stuff up. If you don't know, say so."
    )
    parts.append(
        "- Don't be sycophantic. Don't open with 'that's a great question.'"
    )
    parts.append(
        "- Keep it short. 1-3 sentences for voice unless they ask for more."
    )

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class PersonaService:
    """Generates and maintains the twin's persona."""

    def __init__(self, llm: OllamaClient):
        self.llm = llm
        self.settings = get_settings()

    async def generate_initial_persona(
        self, db: AsyncSession, user: User, twin: Twin
    ) -> dict:
        """Generate the persona from questionnaire answers. Called once at onboarding."""
        if not user.questionnaire_answers:
            raise ValueError("User has no questionnaire answers")

        answers = user.questionnaire_answers
        answers_text = _build_questionnaire_summary(answers)

        user_prompt = f"""Build a persona profile for this user based on their questionnaire responses.

# Questionnaire answers:
{answers_text}

# Their preferred name for the twin (if they specified one):
{twin.name}

Output ONLY the JSON object, nothing else."""

        logger.info("generating_persona", user_id=str(user.id))

        raw = await self.llm.chat(
            messages=[{"role": "user", "content": user_prompt}],
            system=PERSONA_GENERATION_SYSTEM_PROMPT,
            temperature=0.5,  # Some consistency, not too rigid
            max_tokens=2500,
            # Bookkeeping, not role-play -- keep it off the heavy model.
            model=self.llm.utility_model,
        )

        # Strip code fences if the LLM added them
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```", 2)[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip().rstrip("`").strip()

        try:
            persona_json = json.loads(raw)
        except json.JSONDecodeError as e:
            logger.error("persona_parse_failed", raw=raw[:500], error=str(e))
            raise ValueError(f"Failed to parse persona JSON: {e}")

        # Build the system prompt
        system_prompt = _build_system_prompt_from_persona(persona_json, twin.name)

        # Persist on the twin
        twin.persona_prompt = system_prompt
        twin.persona_summary = persona_json.get("core_identity", "")
        twin.persona_traits = persona_json

        await db.commit()
        await db.refresh(twin)

        logger.info(
            "persona_generated",
            user_id=str(user.id),
            twin_id=str(twin.id),
            prompt_length=len(system_prompt),
        )

        return persona_json

    async def extract_memories_from_turn(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        user_text: str,
        twin_text: str,
    ) -> list[dict]:
        """After a conversation turn, extract new memories about the user.

        Returns a list of memory dicts (not yet persisted; caller decides).
        Each dict has: content, category, confidence, and (for events)
        is_episodic + event_date + decay_rate.

        The model is asked for four keys and the rest is derived here --
        see the notes above EXTRACTION_SCHEMA for the measurements that
        drove that choice.
        """
        prompt = build_extraction_prompt(
            user_text=user_text,
            twin_text=twin_text,
            now=datetime.now(timezone.utc),
        )

        raw = await self.llm.chat(
            messages=[{"role": "user", "content": prompt}],
            # Greedy: this is a bookkeeping task, and the role-play model
            # drops facts at a higher temperature (measured 18/18 at 0.0
            # against 15/18 at 0.3).
            temperature=0.0,
            max_tokens=600,
            # Bookkeeping, not role-play -- keep it off the heavy model.
            model=self.llm.utility_model,
            # Constrain the reply to the schema so it always parses.
            json_schema=EXTRACTION_SCHEMA,
        )

        return parse_extraction(raw)

    async def update_persona_from_feedback(
        self,
        db: AsyncSession,
        twin: Twin,
        user_text: str,
        twin_text: str,
        feedback: str,
    ) -> None:
        """User marked a turn as 'not me' with feedback. Update the persona."""
        prompt = f"""The user just told their digital twin that the following reply didn't sound like them. The twin needs to learn from this.

# User said:
{user_text}

# Twin replied (the user said this didn't sound like them):
{twin_text}

# User's feedback:
{feedback}

# Current persona traits (JSON):
{json.dumps(twin.persona_traits, indent=2)}

What should we change in the persona traits? Output a JSON object with ONLY the fields that need to be updated. For example:
{{"communication_style": {{"humor": "more dry"}}, "personality_traits": {{"introvert_extrovert": 4}}}}

Output ONLY the JSON patch, nothing else."""

        raw = await self.llm.chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=500,
            # Bookkeeping, not role-play -- keep it off the heavy model.
            model=self.llm.utility_model,
        )

        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```", 2)[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip().rstrip("`").strip()

        try:
            patch = json.loads(raw)
            # Deep merge into existing persona
            self._deep_merge(twin.persona_traits, patch)
            # Regenerate the system prompt with the new persona
            twin.persona_prompt = _build_system_prompt_from_persona(
                twin.persona_traits, twin.name
            )
            # Log the learning signal
            twin.learning_signals = (twin.learning_signals or []) + [
                {
                    "type": "negative_feedback",
                    "user_text": user_text,
                    "twin_text": twin_text,
                    "feedback": feedback,
                    "patch": patch,
                    "at": datetime.now(timezone.utc).isoformat(),
                }
            ]
            await db.commit()
            logger.info("persona_updated_from_feedback", twin_id=str(twin.id))
        except json.JSONDecodeError as e:
            logger.warning("feedback_patch_parse_failed", error=str(e), raw=raw[:200])

    @staticmethod
    def _deep_merge(base: dict, patch: dict) -> None:
        """Recursively merge patch into base (in place)."""
        for k, v in patch.items():
            if k in base and isinstance(base[k], dict) and isinstance(v, dict):
                PersonaService._deep_merge(base[k], v)
            else:
                base[k] = v
