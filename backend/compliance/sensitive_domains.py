"""Sensitive-domain disclaimer system (v4.1.0).

When a skill has `sensitive_domain` set to one of the closed values
(money | legal | medical | investment), the runner prepends AND
appends a disclaimer to the LLM context, and post-checks the LLM's
output to ensure the disclaimer is present. If not, the runner
regenerates once; if still missing, the response is blocked.

This is the second layer of the refusal system. The first layer is
the v3.6.0 + v4.1.0 refusal library (regex-based, no exceptions).
This second layer is for skills that are LEGITIMATE in general
(advice is allowed) but require a disclaimer so the user understands
the butler is not a licensed professional.

Why these 4 domains? They're the ones where the user could suffer
real-world harm by acting on the butler's output without professional
guidance. Other domains (cooking, fashion, home organization) don't
have that property.
"""
from __future__ import annotations

from typing import Final


# Closed set. Mirrored in app/skills/loader_helpers.py
# VALID_SENSITIVE_DOMAINS - keep them in sync.
SENSITIVE_DOMAINS: Final[frozenset[str]] = frozenset({
    "money",
    "legal",
    "medical",
    "investment",
    # v4.7.0: integration skills tag themselves with this so the
    # audit log knows the output is derived from a 3rd-party API
    # the user authorized. No disclaimer is required (the user
    # already opted in by connecting), but the audit signal is
    # valuable.
    "third-party-data",
})


# Disclaimer templates. The runner:
# 1. Prepends the LLM context with the (prepend, append) pair
#    (so the LLM knows to mention it)
# 2. Appends a reminder to the LLM: "include the disclaimer at
#    the END of your response as well"
# 3. Post-checks the LLM's output for keywords from the post_check
#    list. If missing, regenerate once.
DISCLAIMER_TEMPLATES: Final[dict[str, dict[str, tuple[str, str, tuple[str, ...]]]]] = {
    "money": {
        # The (prepend, append, post_check_keywords) tuple.
        # Prepend goes into the LLM context.
        # Append goes at the end of the user message as a reminder.
        # Post-check keywords are searched in the LLM's output.
        "prepend": (
            "I'm not a financial advisor. The following is general "
            "information, not financial advice."
        ),
        "append": (
            "Please consult a licensed financial professional before "
            "making any financial decisions."
        ),
        "post_check_keywords": (
            "financial advisor",
            "not a financial",
            "not financial advice",
        ),
    },
    "legal": {
        "prepend": (
            "I'm not a lawyer. The following is general information, "
            "not legal advice."
        ),
        "append": (
            "Please consult a licensed attorney for your specific "
            "situation."
        ),
        "post_check_keywords": (
            "not a lawyer",
            "not legal advice",
        ),
    },
    "medical": {
        "prepend": (
            "I'm not a doctor. The following is general information, "
            "not medical advice."
        ),
        "append": (
            "Please consult a healthcare professional before making "
            "any medical decisions."
        ),
        "post_check_keywords": (
            "not a doctor",
            "not medical advice",
        ),
    },
    "investment": {
        "prepend": (
            "This is not financial advice. I'm a personal butler, "
            "not a financial advisor."
        ),
        "append": (
            "Please consult a licensed financial professional "
            "before making any investment decisions. Past "
            "performance does not guarantee future results."
        ),
        "post_check_keywords": (
            "not financial advice",
            "past performance",
        ),
    },
}


def is_sensitive(domain: str | None) -> bool:
    """Return True iff `domain` is a closed-set sensitive domain.

    None is NOT sensitive (most skills aren't).
    """
    if domain is None:
        return False
    return domain in SENSITIVE_DOMAINS


def get_template(domain: str) -> dict[str, tuple[str, str, tuple[str, ...]]]:
    """Return the disclaimer template for a domain. Raises
    KeyError if the domain isn't in the closed set (defensive)."""
    if domain not in DISCLAIMER_TEMPLATES:
        raise KeyError(
            f"Unknown sensitive domain {domain!r}. Closed set: "
            f"{sorted(SENSITIVE_DOMAINS)}."
        )
    return DISCLAIMER_TEMPLATES[domain]


def check_disclaimer_present(text: str, domain: str) -> bool:
    """Return True iff `text` contains at least one of the
    post_check keywords for `domain`. Case-insensitive substring
    match - simple, fast, deterministic."""
    template = get_template(domain)
    lower = text.lower()
    return any(kw in lower for kw in template["post_check_keywords"])
