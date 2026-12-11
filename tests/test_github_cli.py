from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from madk_core.cli import build_parser
from madk_core.github_cli import _load_json_object


class GitHubCliTests(unittest.TestCase):
    def test_validate_issue_command_parses_connection_arguments(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "validate-issue",
                "--project-repository",
                "acme/project-madk",
                "--issue",
                "acme/business#12",
                "--project-branch",
                "main",
            ]
        )
        self.assertEqual(args.command, "github")
        self.assertEqual(args.github_command, "validate-issue")
        self.assertEqual(args.project_repository, "acme/project-madk")
        self.assertEqual(args.issue, "acme/business#12")
        self.assertEqual(args.project_branch, "main")
        self.assertEqual(args.token_env, "GITHUB_TOKEN")

    def test_publish_assignment_command_parses_packet_and_actor(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "publish-assignment",
                "--project-repository",
                "acme/project-madk",
                "--packet",
                "packet.json",
                "--actor-id",
                "leader-a",
            ]
        )
        self.assertEqual(args.github_command, "publish-assignment")
        self.assertEqual(args.packet, Path("packet.json"))
        self.assertEqual(args.actor_id, "leader-a")

    def test_publish_handoff_command_parses_report_and_actor(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "publish-handoff",
                "--project-repository",
                "acme/project-madk",
                "--report",
                "handoff.json",
                "--actor-id",
                "worker-a",
            ]
        )
        self.assertEqual(args.github_command, "publish-handoff")
        self.assertEqual(args.report, Path("handoff.json"))
        self.assertEqual(args.actor_id, "worker-a")

    def test_register_session_command_parses_session_and_connection(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "register-session",
                "--project-repository",
                "acme/project-madk",
                "--session-id",
                "session-worker-a",
            ]
        )
        self.assertEqual(args.github_command, "register-session")
        self.assertEqual(args.session_id, "session-worker-a")
        self.assertEqual(args.agent_credential_env, "MADK_AGENT_CREDENTIAL")
        self.assertIsNone(args.actor_id)

    def test_cli_does_not_expose_an_installation_id_override(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "register-session",
                "--project-repository",
                "acme/project-madk",
                "--session-id",
                "session-worker-a",
            ]
        )
        self.assertFalse(hasattr(args, "installation_id"))
        self.assertFalse(hasattr(args, "installation_id_env"))

    def test_generate_agent_credential_command_needs_no_github_connection(self) -> None:
        args = build_parser().parse_args(
            ["github", "generate-agent-credential", "--agent-id", "worker-a"]
        )
        self.assertEqual(args.github_command, "generate-agent-credential")
        self.assertEqual(args.agent_id, "worker-a")

    def test_publish_assignment_actor_id_is_only_an_optional_assertion(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "publish-assignment",
                "--project-repository",
                "acme/project-madk",
                "--packet",
                "packet.json",
            ]
        )
        self.assertIsNone(args.actor_id)
        self.assertEqual(args.agent_credential_env, "MADK_AGENT_CREDENTIAL")

    def test_migrate_events_command_parses_connection_arguments(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "migrate-events",
                "--project-repository",
                "acme/project-madk",
            ]
        )
        self.assertEqual(args.github_command, "migrate-events")
        self.assertEqual(args.project_repository, "acme/project-madk")

    def test_snapshot_events_command_requires_projection_state_file(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "snapshot-events",
                "--project-repository",
                "acme/project-madk",
                "--state",
                "projection.json",
            ]
        )
        self.assertEqual(args.github_command, "snapshot-events")
        self.assertEqual(args.state, Path("projection.json"))

    def test_reconcile_comments_command_parses_issue_reference(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "reconcile-comments",
                "--project-repository",
                "acme/project-madk",
                "--issue",
                "acme/business#12",
            ]
        )
        self.assertEqual(args.github_command, "reconcile-comments")
        self.assertEqual(args.issue, "acme/business#12")
        self.assertEqual(args.project_repository, "acme/project-madk")

    def test_load_json_object_reads_json_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "packet.json"
            path.write_text(json.dumps({"assignment_id": "asg-1"}), encoding="utf-8")
            self.assertEqual(_load_json_object(path), {"assignment_id": "asg-1"})

    def test_load_json_object_rejects_non_object_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "array.json"
            path.write_text("[1, 2]", encoding="utf-8")
            with self.assertRaises(ValueError):
                _load_json_object(path)


    def test_get_parent_issue_command_parses_repository_qualified_issue(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "get-parent-issue",
                "--project-repository",
                "acme/project-madk",
                "--issue",
                "acme/backend#12",
            ]
        )
        self.assertEqual(args.github_command, "get-parent-issue")
        self.assertEqual(args.issue, "acme/backend#12")

    def test_list_sub_issues_command_parses_repository_qualified_issue(self) -> None:
        args = build_parser().parse_args(
            [
                "github",
                "list-sub-issues",
                "--project-repository",
                "acme/project-madk",
                "--issue",
                "acme/backend#12",
            ]
        )
        self.assertEqual(args.github_command, "list-sub-issues")
        self.assertEqual(args.issue, "acme/backend#12")



if __name__ == "__main__":
    unittest.main()
