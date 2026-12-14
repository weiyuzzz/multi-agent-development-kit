from __future__ import annotations

import hashlib
import unittest
from copy import deepcopy

from madk_core.errors import PolicyViolation
from madk_core.identity import (
    generate_agent_credential,
    resolve_authenticated_agent,
    validate_agents_registry,
)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class AgentIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.leader_secret = "leader-credential-with-at-least-32-characters"
        self.worker_secret = "worker-credential-with-at-least-32-characters"
        self.registry = {
            "schema_version": "1.0",
            "agents": [
                {
                    "agent_id": "leader-a",
                    "account_id": "codex-leader",
                    "github_user_id": 108586793,
                    "credential_sha256": digest(self.leader_secret),
                    "status": "enabled",
                },
                {
                    "agent_id": "worker-a",
                    "account_id": "codex-worker",
                    "github_user_id": 108586793,
                    "credential_sha256": digest(self.worker_secret),
                    "status": "enabled",
                },
            ],
        }
        self.github_user = {"type": "user", "id": 108586793, "login": "weiyuzzz"}

    def test_registry_schema_and_diagnostics(self) -> None:
        for field, value in (
            ("github_login", None), ("display_name", None), ("status", []),
            ("untrusted-label", "untrusted-value"), (42, "untrusted-value"),
        ):
            registry = deepcopy(self.registry)
            registry["agents"][0][field] = value
            errors = validate_agents_registry(registry)
            self.assertTrue(errors)
            self.assertNotIn("untrusted", str(errors))
        errors = validate_agents_registry({**self.registry, "untrusted-label": True})
        self.assertTrue(errors)
        self.assertNotIn("untrusted", str(errors))

    def test_registry_allows_multiple_agents_for_same_github_user(self) -> None:
        self.assertEqual(validate_agents_registry(self.registry), [])

    def test_distinct_agent_credential_resolves_exact_agent(self) -> None:
        actor = resolve_authenticated_agent(
            self.registry, self.github_user, self.worker_secret
        )
        self.assertEqual(actor["agent_id"], "worker-a")
        self.assertEqual(actor["account_id"], "codex-worker")
        self.assertEqual(actor["authenticated_github_user_id"], 108586793)

    def test_unknown_agent_credential_is_rejected(self) -> None:
        with self.assertRaisesRegex(PolicyViolation, "not authenticated as an Agent"):
            resolve_authenticated_agent(
                self.registry,
                self.github_user,
                "unknown-credential-with-at-least-32-characters",
            )

    def test_github_user_must_match_registered_agent(self) -> None:
        with self.assertRaisesRegex(PolicyViolation, "does not match the authenticated GitHub identity"):
            resolve_authenticated_agent(
                self.registry,
                {"type": "user", "id": 42, "login": "other-user"},
                self.worker_secret,
            )

    def test_installation_identity_can_authenticate_an_agent(self) -> None:
        secret = "installation-credential-with-at-least-32-characters"
        registry = {
            "schema_version": "1.0",
            "agents": [
                {
                    "agent_id": "worker-app",
                    "account_id": "codex-app-worker",
                    "github_installation_id": 987654,
                    "credential_sha256": digest(secret),
                    "status": "enabled",
                }
            ],
        }
        actor = resolve_authenticated_agent(
            registry,
            {"type": "installation", "id": 987654},
            secret,
        )
        self.assertEqual(actor["agent_id"], "worker-app")
        self.assertEqual(actor["authenticated_identity_type"], "installation")

    def test_disabled_agent_cannot_authenticate(self) -> None:
        self.registry["agents"][1]["status"] = "disabled"
        with self.assertRaisesRegex(PolicyViolation, "Agent is disabled"):
            resolve_authenticated_agent(
                self.registry, self.github_user, self.worker_secret
            )

    def test_duplicate_agent_credential_hash_is_invalid(self) -> None:
        self.registry["agents"][1]["credential_sha256"] = self.registry["agents"][0]["credential_sha256"]
        self.assertTrue(any(
            "must be unique per Agent" in error
            for error in validate_agents_registry(self.registry)
        ))

    def test_duplicate_agent_id_is_invalid(self) -> None:
        self.registry["agents"][1]["agent_id"] = "leader-a"
        self.assertTrue(any(
            "agent_id is duplicated" in error
            for error in validate_agents_registry(self.registry)
        ))

    def test_registry_rejects_both_or_neither_github_principal(self) -> None:
        both = deepcopy(self.registry)
        both["agents"][0]["github_installation_id"] = 987654
        self.assertTrue(any(
            "must set exactly one" in error
            for error in validate_agents_registry(both)
        ))

        neither = deepcopy(self.registry)
        neither["agents"][0].pop("github_user_id")
        self.assertTrue(any(
            "must set exactly one" in error
            for error in validate_agents_registry(neither)
        ))

    def test_credential_generation_returns_secret_and_sha256_digest(self) -> None:
        secret, secret_digest = generate_agent_credential()
        self.assertGreaterEqual(len(secret), 32)
        self.assertEqual(secret_digest, digest(secret))
        self.assertNotEqual(secret_digest, secret)


if __name__ == "__main__":
    unittest.main()
