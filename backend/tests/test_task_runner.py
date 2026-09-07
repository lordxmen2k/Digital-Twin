"""Unit tests for task_runner (v4.2.0).

6 tests covering the 7 hard rules:
- MAX_TASKS_PER_USER=1
- TASK_DURATION_MAX_S=1800
- TASK_TOKEN_MAX=50_000
- TASK_COST_MAX_USD=0.50
- TASK_MAX_RETRIES=1
- TASK_EXPIRY_DAYS=14
- TASK_CLAIM_TIMEOUT_S=60

Plus the state machine transitions.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent

# Load task_runner via importlib
spec = importlib.util.spec_from_file_location(
    "app.services.task_runner_test",
    backend_dir / "app" / "services" / "task_runner.py",
)
# Pre-register the loader's stub in sys.modules
loader_spec = importlib.util.spec_from_file_location(
    "app.services.skill_loader_test",
    backend_dir / "app" / "services" / "skill_loader.py",
)
loader_mod = importlib.util.module_from_spec(loader_spec)
sys.modules["app.services.skill_loader_test"] = loader_mod
loader_spec.loader.exec_module(loader_mod)

# Stub out the get/all_skills/RegisteredSkill/skill_loader attributes
# that task_runner imports
class _RegisteredSkill:
    def __init__(self):
        self.spec = type("S", (), {
            "cost_typical": lambda: 0.05,
            "body": "stub",
            "name": "stub-skill",
        })()


loader_mod.SKILL_REGISTRY = {"stub-skill": _RegisteredSkill()}
loader_mod.get = lambda _id: _RegisteredSkill()
loader_mod.all_skills = lambda: list(loader_mod.SKILL_REGISTRY.values())

tr_mod = importlib.util.module_from_spec(spec)
sys.modules["app.services.task_runner_test"] = tr_mod
spec.loader.exec_module(tr_mod)


class TaskRunnerConstants(unittest.TestCase):
    def test_hard_rule_max_tasks_per_user(self):
        self.assertEqual(tr_mod.MAX_TASKS_PER_USER, 1)

    def test_hard_rule_cost_cap(self):
        self.assertEqual(tr_mod.TASK_COST_MAX_USD, 0.50)

    def test_hard_rule_duration_cap(self):
        self.assertEqual(tr_mod.TASK_DURATION_MAX_S, 30 * 60)

    def test_hard_rule_token_cap(self):
        self.assertEqual(tr_mod.TASK_TOKEN_MAX, 50_000)

    def test_hard_rule_max_retries(self):
        self.assertEqual(tr_mod.TASK_MAX_RETRIES, 1)

    def test_hard_rule_expiry_days(self):
        self.assertEqual(tr_mod.TASK_EXPIRY_DAYS, 14)


class TaskRunnerStateMachine(unittest.TestCase):
    def test_pending_to_running_on_claim(self):
        self.assertEqual(tr_mod.advance_state("pending", "worker_claim"), "running")

    def test_running_awaiting_user(self):
        self.assertEqual(tr_mod.advance_state("running", "awaiting_user"), "awaiting_user")

    def test_awaiting_user_running_on_response(self):
        self.assertEqual(tr_mod.advance_state("awaiting_user", "user_responded"), "running")

    def test_running_done_on_task_done(self):
        self.assertEqual(tr_mod.advance_state("running", "task_done"), "done")

    def test_running_failed_on_error(self):
        self.assertEqual(tr_mod.advance_state("running", "task_failed"), "failed")

    def test_awaiting_user_expires(self):
        self.assertEqual(tr_mod.advance_state("awaiting_user", "expired"), "expired")

    def test_running_failed_on_heartbeat_loss(self):
        self.assertEqual(tr_mod.advance_state("running", "heartbeat_lost"), "failed")

    def test_terminal_states_dont_transition(self):
        for terminal in ("done", "failed", "cancelled", "expired"):
            self.assertEqual(
                tr_mod.advance_state(terminal, "task_done"), terminal,
                f"{terminal} should not transition",
            )

    def test_cancel_from_any_non_terminal(self):
        self.assertEqual(tr_mod.advance_state("pending", "cancelled"), "cancelled")
        self.assertEqual(tr_mod.advance_state("running", "cancelled"), "cancelled")
        self.assertEqual(tr_mod.advance_state("awaiting_user", "cancelled"), "cancelled")


class TaskRunnerCapChecks(unittest.TestCase):
    def test_can_start_new_task_under_limit(self):
        self.assertTrue(tr_mod.can_start_new_task(0))
        self.assertTrue(tr_mod.can_start_new_task(0))

    def test_cannot_start_when_at_limit(self):
        self.assertFalse(tr_mod.can_start_new_task(1))
        self.assertFalse(tr_mod.can_start_new_task(2))

    def test_within_cost_cap_yes(self):
        self.assertTrue(tr_mod.is_within_cost_cap(0.10, 0.30))

    def test_within_cost_cap_no(self):
        self.assertFalse(tr_mod.is_within_cost_cap(0.40, 0.30))

    def test_within_duration_cap_fresh(self):
        now = datetime.now(timezone.utc)
        self.assertTrue(tr_mod.is_within_duration_cap(now))

    def test_within_duration_cap_old(self):
        long_ago = datetime.now(timezone.utc) - timedelta(seconds=tr_mod.TASK_DURATION_MAX_S + 1)
        self.assertFalse(tr_mod.is_within_duration_cap(long_ago))

    def test_within_token_cap_yes(self):
        self.assertTrue(tr_mod.is_within_token_cap(30_000, 15_000))

    def test_within_token_cap_no(self):
        self.assertFalse(tr_mod.is_within_token_cap(40_000, 15_000))

    def test_heartbeat_stale(self):
        long_ago = datetime.now(timezone.utc) - timedelta(seconds=tr_mod.TASK_CLAIM_TIMEOUT_S + 1)
        self.assertTrue(tr_mod.is_heartbeat_stale(long_ago))

    def test_heartbeat_fresh(self):
        now = datetime.now(timezone.utc)
        self.assertFalse(tr_mod.is_heartbeat_stale(now))

    def test_expired_awaiting_user(self):
        long_ago = datetime.now(timezone.utc) - timedelta(days=tr_mod.TASK_EXPIRY_DAYS + 1)
        self.assertTrue(tr_mod.is_expired(long_ago))

    def test_fresh_not_expired(self):
        now = datetime.now(timezone.utc)
        self.assertFalse(tr_mod.is_expired(now))


if __name__ == "__main__":
    unittest.main()
