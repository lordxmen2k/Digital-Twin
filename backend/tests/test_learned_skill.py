"""Unit tests for the LearnedSkill primitive (v4.5.0).

Tests:
- Hard rules (constants)
- is_skill_eligible_for_learned (the threshold check)
- is_patch_stale (LRU/fallback check)
- build_augmented_prompt (the actual prompt-construction logic)
- should_refresh_patch (when to re-generate)
- can_user_have_more_patches (the per-user cap)

Total: 18 tests
"""
from __future__ import annotations

import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.services.learned_skill import (  # noqa: E402
    LEARNED_SKILL_MIN_FEEDBACK,
    LEARNED_SKILL_FEEDBACK_WINDOW_DAYS,
    LEARNED_SKILL_MAX_PER_USER,
    LEARNED_SKILL_LRU_FALLBACK_DAYS,
    LEARNED_SKILL_PROMPT_GENERATION_COST_MAX_USD,
    LearnedSkillPatch,
    SkillFeedback,
    build_augmented_prompt,
    can_user_have_more_patches,
    count_recent_feedback,
    is_patch_stale,
    is_skill_eligible_for_learned,
    should_refresh_patch,
)


def _fb(skill_id: str = "event-outfit", days_ago: int = 5,
        feedback_type: str = "positive", user_id: uuid.UUID | None = None) -> SkillFeedback:
    return SkillFeedback(
        feedback_id=uuid.uuid4(),
        user_id=user_id or uuid.uuid4(),
        skill_id=skill_id,
        feedback_type=feedback_type,
        feedback_text="ok" if feedback_type == "positive" else None,
        created_at=datetime.now(timezone.utc) - timedelta(days=days_ago),
    )


class LearnedSkillConstantsTests(unittest.TestCase):
    def test_min_feedback(self):
        self.assertEqual(LEARNED_SKILL_MIN_FEEDBACK, 3)

    def test_feedback_window(self):
        self.assertEqual(LEARNED_SKILL_FEEDBACK_WINDOW_DAYS, 30)

    def test_max_per_user(self):
        self.assertEqual(LEARNED_SKILL_MAX_PER_USER, 10)

    def test_lru_fallback(self):
        self.assertEqual(LEARNED_SKILL_LRU_FALLBACK_DAYS, 90)

    def test_prompt_cost_cap(self):
        self.assertLessEqual(LEARNED_SKILL_PROMPT_GENERATION_COST_MAX_USD, 0.10)


class CountRecentFeedbackTests(unittest.TestCase):
    def test_zero_feedback(self):
        self.assertEqual(count_recent_feedback([]), 0)

    def test_three_recent(self):
        fbs = [_fb(days_ago=1), _fb(days_ago=5), _fb(days_ago=10)]
        self.assertEqual(count_recent_feedback(fbs), 3)

    def test_older_than_window_excluded(self):
        fbs = [_fb(days_ago=5), _fb(days_ago=40), _fb(days_ago=60)]
        self.assertEqual(count_recent_feedback(fbs), 1)

    def test_window_boundary(self):
        # Just inside the window: include
        fbs = [_fb(days_ago=LEARNED_SKILL_FEEDBACK_WINDOW_DAYS - 1)]
        self.assertEqual(count_recent_feedback(fbs), 1)
        # Just outside the window: exclude
        fbs = [_fb(days_ago=LEARNED_SKILL_FEEDBACK_WINDOW_DAYS + 1)]
        self.assertEqual(count_recent_feedback(fbs), 0)


class IsSkillEligibleTests(unittest.TestCase):
    def test_no_feedback_not_eligible(self):
        e = is_skill_eligible_for_learned([], "event-outfit")
        self.assertFalse(e.is_eligible)
        self.assertIn("0 feedback", e.reason)

    def test_2_feedback_not_eligible(self):
        fbs = [_fb() for _ in range(2)]
        e = is_skill_eligible_for_learned(fbs, "event-outfit")
        self.assertFalse(e.is_eligible)
        self.assertEqual(e.recent_feedback_count, 2)

    def test_3_feedback_eligible(self):
        fbs = [_fb() for _ in range(3)]
        e = is_skill_eligible_for_learned(fbs, "event-outfit")
        self.assertTrue(e.is_eligible)
        self.assertEqual(e.recent_feedback_count, 3)

    def test_mixed_feedback_types_count(self):
        # Positive + negative + clarification all count toward eligibility
        fbs = [
            _fb(feedback_type="positive"),
            _fb(feedback_type="negative"),
            _fb(feedback_type="clarification"),
        ]
        e = is_skill_eligible_for_learned(fbs, "event-outfit")
        self.assertTrue(e.is_eligible)

    def test_other_skill_feedback_not_counted(self):
        # Only feedback for the target skill counts
        fbs = [
            _fb(skill_id="event-outfit", days_ago=1),
            _fb(skill_id="event-outfit", days_ago=2),
            _fb(skill_id="fridge-recipe", days_ago=3),  # different skill
        ]
        e = is_skill_eligible_for_learned(fbs, "event-outfit")
        self.assertEqual(e.recent_feedback_count, 2)
        self.assertFalse(e.is_eligible)


class IsPatchStaleTests(unittest.TestCase):
    def test_fresh_patch(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="earth tones",
            evidence_count=3,
            generated_at=datetime.now(timezone.utc),
            last_refreshed_at=datetime.now(timezone.utc) - timedelta(days=10),
            base_skill_version="0.1.0",
        )
        self.assertFalse(is_patch_stale(p))

    def test_old_patch(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="earth tones",
            evidence_count=3,
            generated_at=datetime.now(timezone.utc) - timedelta(days=200),
            last_refreshed_at=datetime.now(timezone.utc) - timedelta(days=200),
            base_skill_version="0.1.0",
        )
        self.assertTrue(is_patch_stale(p))


class BuildAugmentedPromptTests(unittest.TestCase):
    def test_includes_base_body(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="prefers earth tones",
            evidence_count=5,
            generated_at=datetime.now(timezone.utc),
            last_refreshed_at=datetime.now(timezone.utc),
            base_skill_version="0.1.0",
        )
        out = build_augmented_prompt("# Original body\nPick 3 outfits.", p)
        self.assertIn("# Original body", out)
        self.assertIn("Pick 3 outfits.", out)

    def test_includes_user_preferences(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="prefers earth tones over jewel tones; dislikes flowy",
            evidence_count=5,
            generated_at=datetime.now(timezone.utc),
            last_refreshed_at=datetime.now(timezone.utc),
            base_skill_version="0.1.0",
        )
        out = build_augmented_prompt("base", p)
        self.assertIn("earth tones", out)
        self.assertIn("dislikes flowy", out)

    def test_includes_evidence_count(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="x",
            evidence_count=42,
            generated_at=datetime.now(timezone.utc),
            last_refreshed_at=datetime.now(timezone.utc),
            base_skill_version="0.1.0",
        )
        out = build_augmented_prompt("base", p)
        self.assertIn("42 past interactions", out)


class ShouldRefreshPatchTests(unittest.TestCase):
    def test_stale_patch_refresh(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="x",
            evidence_count=3,
            generated_at=datetime.now(timezone.utc) - timedelta(days=200),
            last_refreshed_at=datetime.now(timezone.utc) - timedelta(days=200),
            base_skill_version="0.1.0",
        )
        # Even with 0 new feedback, stale patch should refresh
        self.assertTrue(should_refresh_patch(p, new_feedback_count=0))

    def test_fresh_patch_3_new_feedback_refresh(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="x",
            evidence_count=3,
            generated_at=datetime.now(timezone.utc),
            last_refreshed_at=datetime.now(timezone.utc),
            base_skill_version="0.1.0",
        )
        self.assertTrue(should_refresh_patch(p, new_feedback_count=3))

    def test_fresh_patch_few_new_feedback_no_refresh(self):
        p = LearnedSkillPatch(
            patch_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            base_skill_id="event-outfit",
            preferences_text="x",
            evidence_count=3,
            generated_at=datetime.now(timezone.utc),
            last_refreshed_at=datetime.now(timezone.utc),
            base_skill_version="0.1.0",
        )
        self.assertFalse(should_refresh_patch(p, new_feedback_count=1))


class CanUserHaveMorePatchesTests(unittest.TestCase):
    def test_under_cap(self):
        self.assertTrue(can_user_have_more_patches(0))
        self.assertTrue(can_user_have_more_patches(9))

    def test_at_cap(self):
        self.assertFalse(can_user_have_more_patches(10))

    def test_over_cap(self):
        self.assertFalse(can_user_have_more_patches(15))


if __name__ == "__main__":
    unittest.main()
