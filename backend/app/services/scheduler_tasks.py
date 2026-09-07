"""ProactiveFlow scheduler (v4.2.0).

Polls every 60s for due ProactiveFlows and advances their state
machines. Sends the due messages through the existing v3.8.0
ping channel (same one-ping/week cap).

Hard rules (enforced + tested in test_proactive_flow.py):
1. POLL_INTERVAL_S = 60
2. DUE_WINDOW_S = 90
3. Sends via the v3.8.0 pings channel (no new ping surface).
4. Tone check (passes_tone_check) on every outgoing message.
5. Max 1 active flow per user (already enforced by can_start_new_flow).

This module is pure-logic: it doesn't actually send Telegram
messages or hit the DB. The wiring is in the chat orchestrator's
periodic tick (or a dedicated worker in v5.x).
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Final

from app.services.proactive_flow import (
    FlowState,
    advance_state,
    can_send_message,
    compute_next_action,
    is_valid_trigger,
    passes_tone_check,
)


logger = logging.getLogger(__name__)


POLL_INTERVAL_S: Final[int] = 60
DUE_WINDOW_S: Final[int] = 90


@dataclass
class DueFlow:
    """A flow that the scheduler should act on this tick."""
    flow_id: uuid.UUID
    user_id: uuid.UUID
    state: str
    trigger: str
    next_message_text: str


def select_due_flows(
    flows: list[FlowState],
    flow_payloads: dict[uuid.UUID, dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> list[DueFlow]:
    """Pure: given a list of flow states + payloads, return the
    flows that are due for an action right now.

    A flow is due if:
    - state is in {asked, asked_again} (we need to send a message)
    - AND next_action_at is within DUE_WINDOW_S of now

    The payloads dict provides the trigger + payload info needed
    to build the next message. (Caller loads this from the DB.)
    If payloads is None, the flow's own trigger is used and the
    message text is empty.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    flow_payloads = flow_payloads or {}
    due: list[DueFlow] = []
    for f in flows:
        if f.is_terminal or f.state not in ("asked", "asked_again"):
            continue
        if f.next_action_at is None:
            continue
        if f.flow_id is None:
            continue
        delta = (f.next_action_at - now).total_seconds()
        # due if now is at or past next_action_at, but not more than DUE_WINDOW_S in the future
        if -DUE_WINDOW_S <= delta <= DUE_WINDOW_S:
            payload = flow_payloads.get(f.flow_id) or {}
            # Build a placeholder message (the real implementation
            # uses build_wedding_reminder_message etc., depending
            # on the trigger)
            msg = payload.get("next_message_text", "")
            due.append(DueFlow(
                flow_id=f.flow_id,
                user_id=f.user_id or uuid.uuid4(),
                state=f.state,
                trigger=f.trigger or payload.get("trigger", "unknown"),
                next_message_text=msg,
            ))
    return due


def apply_send(
    flow: FlowState,
    message_text: str,
    now: datetime | None = None,
) -> FlowState:
    """Pure: given a flow that the scheduler is sending a message on,
    return a NEW FlowState with the message counted and the
    state advanced. If the tone check fails, return the flow
    unchanged (no send, no state change).

    The caller persists the new state.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if not can_send_message(flow):
        return flow
    if not passes_tone_check(message_text):
        logger.warning(
            "proactive_flow_message_failed_tone_check",
            extra={"flow_state": flow.state, "text_preview": message_text[:80]},
        )
        return flow
    # Determine the event
    if flow.state == "asked":
        event = "send_followup"
    elif flow.state == "asked_again":
        event = "followup_no_response"
    else:
        return flow  # No valid event from this state
    new_state = advance_state(flow.state, event)
    next_action = compute_next_action(new_state, now)
    return FlowState(
        state=new_state,
        messages_sent=flow.messages_sent + 1,
        paused=flow.paused,
        last_user_message_at=flow.last_user_message_at,
        next_action_at=next_action,
        created_at=flow.created_at,
        finished_at=now if new_state in ("expired", "cancelled", "done") else flow.finished_at,
    )
