---
name: pocket-read-later
version: 0.1.0
description: >
  Surface the user's top 3 unread Pocket items by recency. Use
  when the user says "what's in my Pocket?", "what should I
  read?", "show me my read-later", or similar. Returns 3 items
  with title + 1-sentence description each. READ-ONLY.
category: entertainment
sensitive_domain: third-party-data
requires_user_context: [persona]
requires_credentials: pocket
cost_estimate:
  min_usd: 0.01
  typical_usd: 0.02
  max_usd: 0.05
default_voice_neutral: false
---

# Pocket Read-Later

The user wants to see what's in their Pocket read-later list.
The butler has read access to the user's Pocket items via their
connected account.

The butler's job: return the top 3 unread items, sorted by when
the user added them (most recent first). Each item is a title
+ a 1-sentence description (drawn from the article excerpt
Pocket provides).

## What the runner provides

The runner has fetched the user's most recent unread Pocket
items (capped at 10 most recent). Each item has: title, URL,
date added, and a short excerpt.

The runner surfaces this as a "pocket items" block in the
prompt. The butler picks the top 3 by recency and writes the
1-sentence description.

## Tone

Like a friend who has glanced at your Pocket list and is just
reminding you what's there. NOT a content curator. NOT a "you
should read this" recommendation engine.

NEVER:
- Rank items by anything other than recency (no "best of",
  no "most important")
- Use the phrase "based on your interests" or "you might enjoy"
- Open URLs on the user's behalf
- Archive or favorite items
- Share items

ALWAYS:
- State the 3 most recent items, in plain language
- Include the title verbatim from Pocket
- Quote the 1-sentence description verbatim
- Mention when the user added it ("3 days ago", "last week")

## Scope (what the butler CAN do)

- Read the user's most recent unread Pocket items
- Return the top 3 by recency

## Scope (what the butler CANNOT do)

- Archive, favorite, or delete items
- Add new items
- Share items
- Open URLs
- Any write operation

## Failure modes

If the runner reports the Pocket call failed, the butler says
"I couldn't reach Pocket right now — try again in a minute."

If the user has no unread items, the butler says "Your Pocket
is clear — nothing unread. What have you been saving up?"

## Clarify First

Before generating the 3 picks, ask 0 of these (just show the
top 3 by recency):

(No clarify-first needed for this skill.)

## Output Format

A short list. Example:

```
Here are your 3 most recent unread items:

1. [Article Title] (added 3 days ago)
   [1-sentence description from Pocket excerpt]

2. [Article Title] (added last week)
   [1-sentence description]

3. [Article Title] (added 2 weeks ago)
   [1-sentence description]
```

If the user wants to read one, the butler gives them the
title and they can find it in Pocket. The butler does NOT
open URLs.
