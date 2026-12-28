"""CLI commands for the GitHub Project MADK adapter."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from .device import GhClient, device_secret, environment_secret
from .github_adapter import GitHubProjectAdapter
from .github_client import GitHubClient
from .identity import generate_agent_credential


def add_github_subcommands(subparsers: Any) -> None:
    github = subparsers.add_parser("github", help="Read and publish Project MADK data through GitHub")
    commands = github.add_subparsers(dest="github_command", required=True)

    poll = commands.add_parser("poll", help="Read new dispatch or delivery notices without claiming")
    _add_connection_arguments(poll)
    poll.add_argument("--cache-dir", required=True, type=Path)
    poll.add_argument("--rounds", type=int, default=1)
    poll.add_argument("--interval", type=int, default=120, help="Seconds between polls (60–3600)")

    claim = commands.add_parser(
        "auto-claim", allow_abbrev=False, help="Preview one Worker assignment and stop before execution"
    )
    _add_connection_arguments(claim)
    claim.add_argument("--state-dir", type=Path, help="Shared private Worker Host directory")
    mode = claim.add_mutually_exclusive_group()
    mode.add_argument("--claim", action="store_true", help="Record one local claim for human review")
    mode.add_argument("--dry-run", action="store_true", help="Read only (default)")
    claim.add_argument("--rounds", type=int, default=1)
    claim.add_argument("--interval", type=int, default=120)

    launch = commands.add_parser(
        "launch-session", allow_abbrev=False, help="Preview or confirm one isolated Codex thread"
    )
    _add_connection_arguments(launch)
    launch.add_argument("--assignment-id", required=True)
    launch.add_argument("--state-dir", type=Path, help="Same private directory as auto-claim")
    launch.add_argument("--heartbeats", type=int, default=3, help="1–60 checks, two seconds apart")
    launch_mode = launch.add_mutually_exclusive_group()
    launch_mode.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    launch_mode.add_argument("--launch", action="store_true", help="Require interactive approval")

    review = commands.add_parser(
        "auto-review", help="Summarize new deliveries with a merge recommendation (never merges)"
    )
    _add_connection_arguments(review)
    review.add_argument("--cache-dir", required=True, type=Path)
    review.add_argument("--limit", type=int, default=10, help="Max notifications (1–50)")

    status = commands.add_parser("leader-status", help="Read bounded project status as Leader")
    _add_connection_arguments(status)
    status.add_argument("--global-registry", type=Path, help="Private .madk-global quota directory")
    status.add_argument(
        "--quota-snapshot", type=Path, help="Synced .madk/quota summary directory"
    )
    status.add_argument("--heartbeat-dir", type=Path, help="Trusted synced Host observations")
    status.add_argument("--limit", type=int, default=5, help="Rows per section (1–10)")

    faults = commands.add_parser("fault-report", help="Bounded anomaly summary as Leader")
    _add_connection_arguments(faults)

    summary = commands.add_parser("context", help="Bounded evidence summary, never execution authority")
    _add_connection_arguments(summary)
    summary.add_argument("--issue")
    summary.add_argument("--assignment-id")
    summary.add_argument("--max-bytes", type=int, default=6000)

    validate = commands.add_parser("validate-issue", help="Verify an Issue belongs to the configured project")
    _add_connection_arguments(validate)
    validate.add_argument("--issue", required=True, help="Repository-qualified Issue, owner/repo#123")

    parent = commands.add_parser(
        "get-parent-issue",
        help="Read the native parent Issue for a repository-qualified Business Issue",
    )
    _add_connection_arguments(parent)
    parent.add_argument("--issue", required=True, help="Repository-qualified Issue, owner/repo#123")

    sub_issues = commands.add_parser(
        "list-sub-issues",
        help="List native child Issues for a repository-qualified Business Issue",
    )
    _add_connection_arguments(sub_issues)
    sub_issues.add_argument("--issue", required=True, help="Repository-qualified Issue, owner/repo#123")

    assignment = commands.add_parser("publish-assignment", help="Publish an Assignment Packet")
    _add_connection_arguments(assignment)
    assignment.add_argument("--packet", required=True, type=Path, help="Path to an Assignment Packet JSON file")
    assignment.add_argument(
        "--actor-id",
        help="Optional assertion checked against the authenticated Agent; never used as identity",
    )

    handoff = commands.add_parser("publish-handoff", help="Publish a Handoff Report")
    _add_connection_arguments(handoff)
    handoff.add_argument("--report", required=True, type=Path, help="Path to a Handoff Report JSON file")
    handoff.add_argument(
        "--actor-id",
        help="Optional assertion checked against the authenticated Agent; never used as identity",
    )

    enroll = commands.add_parser(
        "enroll", help="Activate a pre-approved Agent using gh or an environment credential"
    )
    enroll.add_argument("--project-repository", required=True)
    enroll.add_argument("--agent-id", required=True)
    enroll.add_argument(
        "--environment-credential",
        action="store_true",
        help="Enroll a pending Agent with the pre-provisioned MADK_AGENT_CREDENTIAL "
        "and GITHUB_TOKEN environment variables instead of gh and the native "
        "credential store (headless/cloud hosts)",
    )

    identity = commands.add_parser("whoami", help="Check this device's GitHub and MADK identity")
    _add_connection_arguments(identity)
    identity.add_argument("--actor-id", help="Assert the expected Agent ID")

    publish = commands.add_parser(
        "publish-delivery", help="Record an existing open submit PR without pushing or releasing"
    )
    _add_connection_arguments(publish)
    publish.add_argument("--report", required=True, type=Path, help="Original submit delivery.json")
    publish.add_argument("--pr-url", required=True, help="Reviewed PR URL")
    publish.add_argument("--base", required=True, help="Reviewed PR base branch")

    gate = commands.add_parser("merge-gate", help="Preview or interactively merge and release")
    _add_connection_arguments(gate)
    gate.add_argument("--assignment-id", required=True)
    gate.add_argument("--confirm", action="store_true", help="Prompt for human confirmation")

    for name in ("verify-delivery", "release-delivery", "release-handoff"):
        command = commands.add_parser(name, help="Check delivery or attest stoppage and release")
        _add_connection_arguments(command)
        command.add_argument("--handoff-id" if name == "release-handoff" else "--assignment-id",
                             required=True)
        if name.startswith("release-"):
            command.add_argument("--stopped-session", required=True, help="Session confirmed stopped by Leader")
            command.add_argument("--checkpoint", required=True, help="Reviewed full commit SHA")

    transfer = commands.add_parser("verify-transfer", help="Check a replacement Worker's context")
    _add_connection_arguments(transfer)
    for option in ("issue", "assignment-id", "handoff-id", "session-id"):
        transfer.add_argument("--" + option, required=True)
    transfer.add_argument("--output-dir", type=Path, help="New directory for the verified JSON files")

    session = commands.add_parser("register-session", help="Register this authenticated Agent's Session")
    _add_connection_arguments(session)
    session.add_argument("--session-id", required=True, help="Unique MADK Session ID")
    session.add_argument(
        "--actor-id",
        help="Optional assertion checked against the authenticated Agent; never used as identity",
    )

    migrate_events = commands.add_parser(
        "migrate-events",
        help="Migrate the legacy Ownership Event JSONL file to partitioned storage",
    )
    _add_connection_arguments(migrate_events)

    snapshot_events = commands.add_parser(
        "snapshot-events",
        help="Write an immutable rebuildable projection of the Ownership Event history",
    )
    _add_connection_arguments(snapshot_events)
    snapshot_events.add_argument(
        "--state",
        required=True,
        type=Path,
        help="Path to a JSON object containing the rebuildable projection state",
    )

    reconcile_comments = commands.add_parser(
        "reconcile-comments",
        help="Read-only audit of MADK marker comments against Ownership Events and artifacts",
    )
    _add_connection_arguments(reconcile_comments)
    reconcile_comments.add_argument(
        "--issue",
        required=True,
        help="Repository-qualified Issue, owner/repo#123",
    )

    credential = commands.add_parser(
        "generate-agent-credential",
        help="Generate a one-time secret and SHA-256 digest for a Project Agent Registry entry",
    )
    credential.add_argument("--agent-id", required=True, help="Agent ID for which the credential is generated")


def _add_connection_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--device", help="Use gh and this enrolled Agent's native credential")
    parser.add_argument("--project-repository", required=True, help="Project MADK Repository, owner/name")
    parser.add_argument("--project-branch", help="Project MADK branch; defaults to the repository default branch")
    parser.add_argument("--config-path", help="Project config path; defaults to .madk/project.yml/.yaml/.json")
    parser.add_argument("--agents-path", help="Agent Registry path; defaults to .madk/agents.yml/.yaml/.json")
    parser.add_argument("--token-env", default="GITHUB_TOKEN", help="Environment variable containing a GitHub token; manual Agent-authenticated writes require a user-bound token")
    parser.add_argument(
        "--agent-credential-env",
        default="MADK_AGENT_CREDENTIAL",
        help="Environment variable containing this Agent's private MADK credential",
    )
    parser.add_argument("--api-url", default="https://api.github.com", help="GitHub REST API base URL")
    parser.add_argument("--timeout", type=float, default=20.0, help="HTTP request timeout in seconds")


def run_github_command(args: argparse.Namespace) -> int:
    if args.github_command == "generate-agent-credential":
        credential, digest = generate_agent_credential()
        print(json.dumps(
            {
                "agent_id": args.agent_id,
                "credential": credential,
                "credential_sha256": digest,
                "warning": "Store credential outside GitHub; only credential_sha256 belongs in .madk/agents.yml.",
            },
            ensure_ascii=False,
            indent=2,
        ))
        return 0

    if args.github_command == "enroll":
        if args.environment_credential:
            token = os.environ.get("GITHUB_TOKEN")
            if not token:
                raise ValueError("GitHub token environment variable 'GITHUB_TOKEN' is not set")
            adapter = GitHubProjectAdapter(GitHubClient(token), args.project_repository)
            credential = environment_secret(
                adapter,
                args.agent_id,
                os.environ.get("MADK_AGENT_CREDENTIAL"),
                token,
            )
        else:
            adapter = GitHubProjectAdapter(GhClient(), args.project_repository)
            credential = device_secret(adapter, args.agent_id, enroll=True)
        print(json.dumps(adapter.check_identity(credential, args.agent_id), indent=2))
        return 0

    if args.github_command == "merge-gate" and args.api_url != "https://api.github.com":
        raise ValueError("Merge gate requires github.com")
    if args.github_command in ("poll", "auto-claim", "launch-session", "auto-review") and args.api_url != "https://api.github.com":
        raise ValueError("Polling requires github.com")

    if args.device:
        if (args.api_url != "https://api.github.com" or args.agents_path
                or args.config_path or args.project_branch):
            raise ValueError("Device mode uses github.com and the default Project branch and paths")
        client = GhClient(timeout=args.timeout)
    else:
        token = os.environ.get(args.token_env)
        if not token:
            raise ValueError(f"GitHub token environment variable {args.token_env!r} is not set")
        client = GitHubClient(token, api_base_url=args.api_url, timeout=args.timeout)
    adapter = GitHubProjectAdapter(
        client, args.project_repository, project_branch=args.project_branch,
        config_path=args.config_path, agents_path=args.agents_path,
    )
    credential = (device_secret(adapter, args.device) if args.device
                  else os.environ.get(args.agent_credential_env))

    if args.github_command == "leader-status":
        from .leader_status import leader_status

        print(
            leader_status(
                adapter,
                credential,
                args.limit,
                args.device,
                args.global_registry,
                args.quota_snapshot,
                heartbeat_dir=args.heartbeat_dir,
            )
        )
        return 0

    if args.github_command == "launch-session":
        from .codex_session.launch import run

        return run(adapter, credential, args)

    if args.github_command == "auto-claim":
        from .worker_host.claim import watch

        return watch(adapter, credential, args)

    if args.github_command == "fault-report":
        from .fault_recovery import run_fault_report

        if not credential:
            raise ValueError("Missing private Agent credential")
        print(run_fault_report(adapter, credential))
        return 0
    if args.github_command == "merge-gate":
        from .merge_gate import merge_gate

        print(json.dumps(merge_gate(adapter, credential, args.assignment_id, args.confirm)))
        return 0

    if args.github_command == "auto-review":
        from .leader_auto_review import auto_review

        return auto_review(adapter, credential, args)

    if args.github_command == "poll":
        from .dispatch_watch import watch

        return watch(adapter, credential, args)

    if args.github_command == "context":
        from .context import context
        if not credential:
            raise ValueError("Missing private Agent credential")
        data = context(adapter, credential, Path.home() / ".madk" / "context-v1",
                       issue=args.issue, assignment_id=args.assignment_id, budget=args.max_bytes)
        print(json.dumps(data, ensure_ascii=False))
        return 0

    if args.github_command in {"publish-delivery", "verify-delivery", "release-delivery", "release-handoff"}:
        if not credential:
            raise ValueError("Missing private Agent credential")
        if args.github_command == "publish-delivery":
            result = adapter.publish_delivery(
                _load_json_object(args.report), args.pr_url, args.base, actor_credential=credential
            )
            # Keep local evidence out of command logs.
            result = {k: v for k, v in result.items() if k != "report"}
        elif args.github_command == "release-handoff":
            result = adapter.release_handoff(
                args.handoff_id, stopped_session=args.stopped_session,
                checkpoint=args.checkpoint, actor_credential=credential,
            )
        elif args.github_command == "verify-delivery":
            result = adapter.verify_delivery(args.assignment_id, actor_credential=credential)
        else:
            result = adapter.release_delivery(
                args.assignment_id, stopped_session=args.stopped_session,
                checkpoint=args.checkpoint, actor_credential=credential,
            )
        print(json.dumps(result, indent=2))
        return 0

    if args.github_command == "whoami":
        if not credential:
            raise ValueError("Missing private Agent credential")
        print(json.dumps(adapter.check_identity(credential, args.actor_id), indent=2))
        return 0

    if args.github_command == "migrate-events":
        result = adapter.migrate_event_log()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.github_command == "snapshot-events":
        state = _load_json_object(args.state)
        result = adapter.write_event_snapshot(state)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.github_command == "reconcile-comments":
        result = adapter.reconcile_issue_comments(args.issue)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.github_command == "get-parent-issue":
        parent = adapter.get_parent_issue(args.issue)
        print(json.dumps(
            {"issue_ref": args.issue, "parent": parent},
            ensure_ascii=False,
            indent=2,
        ))
        return 0

    if args.github_command == "list-sub-issues":
        children = adapter.list_sub_issues(args.issue)
        print(json.dumps(
            {"issue_ref": args.issue, "count": len(children), "sub_issues": children},
            ensure_ascii=False,
            indent=2,
        ))
        return 0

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

    if args.github_command in {"publish-assignment", "publish-handoff", "register-session", "verify-transfer"}:
        if not credential:
            raise ValueError(
                f"Agent credential environment variable {args.agent_credential_env!r} is not set"
            )

        if args.github_command == "verify-transfer":
            result = adapter.verify_transfer(
                args.issue, args.assignment_id, args.handoff_id, args.session_id,
                actor_credential=credential,
            )
            if args.output_dir is not None:
                args.output_dir.mkdir(mode=0o700)
                for key in ("packet", "report"):
                    with (args.output_dir / f"{key}.json").open("x", encoding="utf-8") as out:
                        json.dump(result[key], out, ensure_ascii=False, indent=2)
                result = {"directory": str(args.output_dir), "lease_granted": False,
                          "requires_leader_confirmation": True}
            print(json.dumps(result, indent=2))
            return 0
        if args.github_command == "publish-assignment":
            packet = _load_json_object(args.packet)
            result = adapter.publish_assignment(
                packet,
                actor_credential=credential,
                actor_id=args.actor_id,
            )
        elif args.github_command == "publish-handoff":
            report = _load_json_object(args.report)
            result = adapter.publish_handoff(
                report,
                actor_credential=credential,
                actor_id=args.actor_id,
            )
        else:
            result = adapter.register_session(
                args.session_id,
                actor_credential=credential,
                actor_id=args.actor_id,
            )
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
