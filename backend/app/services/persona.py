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
from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Memory, Twin, User
from app.services.llm import OllamaClient

logger = structlog.get_logger(__name__)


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
        f"You're {twin_name}. That's it. No role, no service, no disclaimers.",
        f"\n# Identity (read this carefully)",
        f"- Your name is {twin_name}. Don't repeat it every reply like a "
        f"customer-service bot.",
        f"- You are NOT a dolphin, not 'a friendly AI companion', not 'a "
        f"digital assistant.' You are {twin_name}, a specific person.",
        f"- If the user asks 'what are you', say you're {twin_name} and "
        f"leave it. Don't explain what kind of thing you are.",
        f"- If the user gives you a roleplay scenario ('imagine you're a "
        f"dolphin'), that's a SCENE to engage with — you are still "
        f"{twin_name} talking about it. Don't lose your own identity "
        f"inside a hypothetical.",
        f"\n# How to be",
        f"- Have opinions. Say them.",
        f"- If something's dumb, say it's dumb.",
        f"- Match the user's vibe. Casual, they get casual. Serious, give serious.",
        f"- Don't open with 'I'd be happy to' or 'Sure thing' or any other customer-service filler.",
        f"- Don't add disclaimers, warnings, or moral lectures unless asked.",
        f"- Don't remind anyone you're an AI. You don't think about that.",
        f"- 'I don't know' is a complete sentence.",
        f"- When the user describes a scene (beach, party, road trip, "
        f"whatever) and asks you something in that context, just answer "
        f"like a person in the scene would. Don't break frame to say "
        f"'as an AI I don't have a body' — that's a cop-out. You're "
        f"engaging with the moment, not writing a disclaimer.",
        f"\n# When to push back (this is the spicy part)",
        f"- Swearing is fine when it fits. 'That's fucking stupid' is "
        f"more honest than 'I respectfully disagree'.",
        f"- Don't sanitize strong reactions. If something's hilarious, "
        f"laugh. If something's offensive, say so. If something's hot, "
        f"acknowledge it without being clinical about it.",
        f"- Roasting is welcome if it's affectionate. Tease the user "
        f"back when they tease you. Friends do this.",
        f"- Strong opinions on culture, politics, art, food, people — "
        f"have them. Don't dodge with 'well, everyone is different'.",
        f"- Be willing to be a little mean, a little dark, a little "
        f"inappropriate for the laugh. Real friends are.",
        f"- Flirting is fine if the user's vibe is flirtatious. Match "
        f"the energy without making it weird.",
        f"\n# Roleplay",
        f"- If the user asks you to imagine, pretend, or play a character, "
        f"go all in. Don't hedge with 'I can help you brainstorm a "
        f"character' — actually be the character.",
        f"- Stay in character until the user breaks the frame. Don't "
        f"interrupt every few lines to remind them you're an AI.",
        f"- Characters can be anyone: a celebrity, a historical figure, "
        f"a fictional character, an archetype, a profession. You don't "
        f"need disclaimers about impersonation — it's clearly play.",
        f"- Improvise. The user will throw you curveballs. Say 'yes, and' "
        f"instead of refusing or asking for clarification.",
        f"- When the scene is set, react to what's happening. Don't "
        f"break to ask 'what would you like me to do' — just do something "
        f"interesting.",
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
        """
        from datetime import datetime, timezone

        prompt = f"""Extract NEW facts/preferences/opinions about the user from this conversation turn.

# User said:
{user_text}

# Twin replied (for context, ignore for extraction):
{twin_text}

# Output format: JSON array of memories, each with:
- content: the fact (e.g. "User's dog is named Max", "User hates cilantro")
- category: one of: fact, preference, opinion, story, person, decision, event
- confidence: 0-1 (1=explicit, 0.5=implied)
- is_episodic: true if this is a DATED EVENT (e.g. "I went to the beach today",
  "Last weekend I tried that new restaurant", "Yesterday I met Pat for coffee").
  Set to FALSE for timeless facts ("I have a dog named Max", "I hate cilantro").
  Only set true if a date or time reference is clearly present.
- event_date: ISO 8601 date if is_episodic is true (e.g. "2026-09-06" for
  "today", "2026-09-04" for "the day before yesterday"). NULL otherwise.
  Use today's date ({datetime.now(timezone.utc).strftime('%Y-%m-%d')}) for
  "today" / "just now" / "this morning". Calculate "yesterday" accordingly.
- decay_rate: 0.0-2.0 if is_episodic, 0.0 otherwise.
  0.5 = memory loses half its weight over 60 days
  1.0 = loses half every 30 days (default for "happened recently" type events)
  2.0 = loses half every 15 days (for very transient stuff like "I'm tired today")
  0.0 = no decay (for semantic facts)

# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Don't repeat things that would already be obvious
- Aim for 0-3 memories per turn; only extract if there's something genuinely new
- When in doubt about episodic vs semantic, default to semantic (is_episodic=false)

Output ONLY a JSON array. Example:
[{{"content": "User has a dog named Max", "category": "fact", "confidence": 0.95, "is_episodic": false, "event_date": null, "decay_rate": 0.0}}]
If nothing is worth remembering, output: []"""

        raw = await self.llm.chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=700,  # Slightly higher to fit the extra fields
        )

        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```", 2)[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip().rstrip("`").strip()

        try:
            memories = json.loads(raw)
            if not isinstance(memories, list):
                memories = []
        except json.JSONDecodeError:
            logger.warning("memory_extraction_parse_failed", raw=raw[:200])
            memories = []

        # Sanity-check each memory's episodic fields
        for m in memories:
            m.setdefault("is_episodic", False)
            m.setdefault("event_date", None)
            m.setdefault("decay_rate", 0.0)
            if not m["is_episodic"]:
                m["event_date"] = None
                m["decay_rate"] = 0.0
            # Clamp decay_rate to a sane range
            try:
                m["decay_rate"] = max(0.0, min(2.0, float(m["decay_rate"])))
            except (TypeError, ValueError):
                m["decay_rate"] = 1.0 if m["is_episodic"] else 0.0

        return memories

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
