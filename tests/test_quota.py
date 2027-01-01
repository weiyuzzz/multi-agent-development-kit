from __future__ import annotations

import unittest

from madk_core.errors import PolicyViolation
from madk_core.models import QuotaObservation
from madk_core.quota import (
    project_scoped_quota_snapshot,
    resolve_latest_quota,
    validate_quota_observation,
)


def observation(oid: str, project: str, observed: str, received: str, value: float, confidence: str = "measured"):
    return QuotaObservation(
        observation_id=oid,
        account_id="acct-a",
        project_id=project,
        session_id=f"session-{project}",
        observed_at=observed,
        received_at=received,
        remaining_percent=value,
        confidence=confidence,
        source="test-adapter",
    )


class QuotaTests(unittest.TestCase):
    def test_actual_observation_time_wins_over_later_arrival(self) -> None:
        older_but_received_later = observation(
            "q1", "project-a", "2026-12-10T10:00:00Z", "2026-12-10T10:10:00Z", 60
        )
        newer_but_received_earlier = observation(
            "q2", "project-b", "2026-12-10T10:05:00Z", "2026-12-10T10:06:00Z", 45
        )
        result = resolve_latest_quota([older_but_received_later, newer_but_received_earlier])
        self.assertEqual(result.latest.observation_id, "q2")
        self.assertFalse(result.conflicting_same_time_values)

    def test_same_observed_time_conflict_is_not_guessed(self) -> None:
        first = observation("q1", "project-a", "2026-12-10T10:05:00Z", "2026-12-10T10:06:00Z", 45)
        second = observation("q2", "project-b", "2026-12-10T10:05:00Z", "2026-12-10T10:07:00Z", 40)
        result = resolve_latest_quota([first, second])
        self.assertIsNone(result.latest)
        self.assertTrue(result.conflicting_same_time_values)

    def test_unordered_quota_clock_is_not_usable(self) -> None:
        for stamp, error in (
            ("2026-12-10T10:00:00.0000001Z", ValueError),
            ("2026-12-10T10:00:00.000001Z", PolicyViolation),
        ):
            item = observation("q1", "project-a", stamp, "2026-12-10T10:00:00Z", 60)
            with self.subTest(stamp=stamp), self.assertRaises(error):
                resolve_latest_quota([item])

    def test_unknown_observation_cannot_claim_percentage(self) -> None:
        item = observation("q1", "project-a", "2026-12-10T10:05:00Z", "2026-12-10T10:06:00Z", 10, "unknown")
        with self.assertRaises(PolicyViolation):
            validate_quota_observation(item)

    def test_project_snapshot_does_not_leak_other_project_observations(self) -> None:
        a = observation("q1", "project-a", "2026-12-10T10:05:00Z", "2026-12-10T10:06:00Z", 45)
        b = observation("q2", "project-b", "2026-12-10T10:05:00Z", "2026-12-10T10:06:00Z", 30)
        result = project_scoped_quota_snapshot([a, b], project_id="project-a", member_account_ids={"acct-a"})
        self.assertEqual([item.observation_id for item in result], ["q1"])


if __name__ == "__main__":
    unittest.main()
