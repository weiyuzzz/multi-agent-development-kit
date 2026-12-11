"""CLI commands for the GitHub Project MADK adapter."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from .github_adapter import GitHubProjectAdapter
from .github_client import GitHubClient


def add_github_subcommands(subparsers: Any) -> None:
    github = subparsers.add_parser("github", help="Read and publish Project MADK data through GitHub")
    commands = github.add_subparsers(dest="github_command", required=True)

    validate = commands.add_parser("validate-issue", help="Verify an Issue belongs to the configured project")
    _add_connection_arguments(validate)
    validate.add_argument("--issue", required=True, help="Repository-qualified Issue, owner/repo#123")

    assignment = commands.add_parser("publish-assignment", help="Publish an Assignment Packet")
    _add_connection_arguments(assignment)
    assignment.add_argument("--packet", required=True, type=Path, help="Path to an Assignment Packet JSON file")
    assignment.add_argument("--actor-id", required=True, help="MADK Leader agent ID")

    handoff = commands.add_parser("publish-handoff", help="Publish a Handoff Report")
    _add_connection_arguments(handoff)
    handoff.add_argument("--report", required=True, type=Path, help="Path to a Handoff Report JSON file")
    handoff.add_argument("--actor-id", required=True, help="MADK Worker agent ID")


def _add_connection_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-repository", required=True, help="Project MADK Repository, owner/name")
    parser.add_argument("--project-branch", help="Project MADK branch; defaults to the repository default branch")
    parser.add_argument("--config-path", help="Project config path; defaults to .madk/project.yml/.yaml/.json")
    parser.add_argument("--token-env", default="GITHUB_TOKEN", help="Environment variable containing the GitHub token")
    parser.add_argument("--api-url", default="https://api.github.com", help="GitHub REST API base URL")
    parser.add_argument("--timeout", type=float, default=20.0, help="HTTP request timeout in seconds")


def run_github_command(args: argparse.Namespace) -> int:
    token = os.environ.get(args.token_env)
    if not token:
        raise ValueError(
            f"GitHub token environment variable {args.token_env!r} is not set"
        )
    client = GitHubClient(
        token,
        api_base_url=args.api_url,
        timeout=args.timeout,
    )
    adapter = GitHubProjectAdapter(
        client,
        args.project_repository,
        project_branch=args.project_branch,
        config_path=args.config_path,
    )

    if args.github_command == "validate-issue":
        issue = adapter.get_issue(args.issue)
        print(json.dumps(
            {
                "valid": True,
                "issue_ref": args.issue,
                "title": issue.get("title"),
                "state": issue.get("state"),
            },
            ensure_ascii=False,
            indent=2,
        ))
        return 0

    if args.github_command == "publish-assignment":
        packet = _load_json_object(args.packet)
        result = adapter.publish_assignment(packet, actor_id=args.actor_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.github_command == "publish-handoff":
        report = _load_json_object(args.report)
        result = adapter.publish_handoff(report, actor_id=args.actor_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    raise ValueError(f"Unsupported GitHub command: {args.github_command}")


def _load_json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value
