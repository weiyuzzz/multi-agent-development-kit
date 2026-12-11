from __future__ import annotations

import unittest

from madk_core.config import validate_project_config


class ProjectConfigTests(unittest.TestCase):
    def test_valid_project_config(self) -> None:
        data = {
            "schema_version": "1.0",
            "project_id": "project-a",
            "name": "Project A",
            "leader": {"agent_id": "leader-a", "mode": "manager_only"},
            "repositories": [{"full_name": "owner/repo"}],
            "policies": {
                "max_active_per_worker": 1,
                "max_reserved_per_worker": 1,
                "account_usage_index": "global_registry",
                "max_active_per_account_per_project": 1,
                "cross_project_active_allowed": True,
                "leader_dispatch_mode": "serial_during_pr_review",
                "unknown_session_releases_lease": False,
            },
        }
        self.assertEqual(validate_project_config(data), [])

    def test_missing_leader_is_invalid(self) -> None:
        data = {
            "schema_version": "1.0",
            "project_id": "project-a",
            "name": "Project A",
            "leader": {},
            "repositories": [{"full_name": "owner/repo"}],
            "policies": {
                "max_active_per_worker": 1,
                "max_reserved_per_worker": 1,
                "account_usage_index": "global_registry",
                "max_active_per_account_per_project": 1,
                "cross_project_active_allowed": True,
                "leader_dispatch_mode": "serial_during_pr_review",
                "unknown_session_releases_lease": False,
            },
        }
        self.assertIn("leader.agent_id is required", validate_project_config(data))


if __name__ == "__main__":
    unittest.main()
