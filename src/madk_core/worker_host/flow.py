"""Device-only supervised CLI. The old github, start and submit commands stay available."""

import json
import sys
import time
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

from .. import dispatch_watch, leader_auto_review, worker
from ..device import ReadExhausted, resilient_reads
from ..errors import PolicyViolation
from ..github_client import GitHubApiError
from ..github_snapshot import SnapshotClient
from . import claim


def add_commands(sub):
    for role, actions in (
        ("worker", ("run", "execute", "recover", "deliver")),
        ("leader", ("watch", "review")),
    ):
        commands = sub.add_parser(role, help=f"Supervised {role} workflow").add_subparsers(
            dest="action", required=True
        )
        if role == "leader":
            from ..leader_tools import add_commands as add_outcomes
            add_outcomes(commands)
            from ..leader_host import add_commands as add_lifecycle
            add_lifecycle(commands)
        for action in (*actions, "resident"):
            parser = commands.add_parser(action, allow_abbrev=False)
            parser.add_argument("--project-repository", required=True)
            parser.add_argument("--device", required=True)
            parser.add_argument(
                "--state-dir",
                type=Path,
                required=True,
                help="Private persistent directory outside checkouts",
            )
            if action in ("run", "watch"):
                parser.add_argument(
                    "--rounds", type=int, default=0, help="0 for continuous polling, or 1–30"
                )
                parser.add_argument("--interval", type=int, default=120, help="60–3600 seconds")
            if action == "resident":
                parser.add_argument("--interval", type=int, default=180)
                mode = parser.add_mutually_exclusive_group()
                mode.add_argument("--status", action="store_true", help="Read local service status")
                mode.add_argument(
                    "--once",
                    action="store_true",
                    help="One real poll, including local Worker claim",
                )
                mode.add_argument(
                    "--probe",
                    action="store_true",
                    help="Isolated offline and online reads, no claim",
                )
                continue
            if action in ("run", "execute"):
                parser.add_argument("--codex-goal", action="store_true",
                                    help="Explicitly request a bound Codex Goal after RUN")
            if action == "execute":
                parser.add_argument("--resume-goal", action="store_true",
                                    help="Reattach only to this assignment's saved goal")
            if role == "worker":
                parser.add_argument(
                    "--timeout", type=int, default=900, help="Seconds per local model/test process"
                )
            if action == "run":
                parser.add_argument(
                    "--tasks",
                    type=int,
                    default=1,
                    help="Up to 10 sequential interactive deliveries with separate confirmations",
                )
                mode = parser.add_mutually_exclusive_group()
                mode.add_argument("--claim", action="store_true", help="Claim locally then stop")
                mode.add_argument(
                    "--interactive",
                    action="store_true",
                    help="Claim, then prompt separately for execution and publication",
                )
                mode.add_argument("--dry-run", action="store_true", help="Preview only (default)")
            if action == "recover":
                parser.add_argument(
                    "--expect",
                    action="append",
                    nargs=2,
                    metavar=("FILE", "SHA256"),
                    help="Independent pre-repair hash per changed file, required for confirmation",
                )
            if action in ("execute", "recover", "deliver"):
                parser.add_argument("--assignment-id", required=True)
                parser.add_argument(
                    "--confirm",
                    action="store_true",
                    help="Request interactive confirmation; otherwise preview",
                )
            if action == "review":
                parser.add_argument("--limit", type=int, default=50)


def _leader(adapter, credential, args):
    if args.action == "review":
        args.cache_dir = args.state_dir / "reviews"
        return leader_auto_review.auto_review(adapter, credential, args)

    def emit(result):
        if result["role"] != "leader" or result["truncated"]:
            raise PolicyViolation("Wrong role or incomplete notification batch")
        print(json.dumps(dict(result, received_utc=datetime.now(UTC).isoformat())), flush=True)

    for i in range(args.rounds) if args.rounds else count():
        if i:
            time.sleep(args.interval)
        try:
            dispatch_watch.poll_once(
                adapter,
                credential,
                args.state_dir / "notifications",
                emit,
                device=args.device,
                limit=50,
            )
        except ReadExhausted:
            if i + 1 == args.rounds:
                raise
            print("Leader offline. Retrying next poll.", file=sys.stderr, flush=True)
    return 0


@resilient_reads()
def run(args):
    if args.action == "resident":
        from . import resident

        return resident.run(args)
    from .supervised import api_failure, stage

    if args.action in ("watch", "run") and not (
        0 <= args.rounds <= 30 and 60 <= args.interval <= 3600
    ):
        raise PolicyViolation("Use 0–30 rounds and 60–3600 seconds")
    if args.command == "worker" and not 1 <= args.timeout <= 7200:
        raise PolicyViolation("Use a timeout of 1–7200 seconds")
    if args.action == "run" and (
        not 1 <= args.tasks <= 10 or (args.tasks > 1 and not args.interactive)
    ):
        raise PolicyViolation("Use 1–10 tasks. Multiple tasks require --interactive")
    try:
        # Each lifecycle check pins its own revision. Reuse immutable Git objects
        # within this command, never an earlier decision or mutable branch tip.
        client = (
            SnapshotClient(args.project_repository)
            if args.command == "leader" and args.action in ("cycle", "transfer", "decide")
            else worker.GhClient()
        )
        adapter = worker.GitHubProjectAdapter(client, args.project_repository)
        while True:
            try:
                credential = worker.device_secret(adapter, args.device)
                if (
                    args.command == "leader"
                    and not adapter.check_identity(credential, args.device)["is_leader"]
                ):
                    raise PolicyViolation("Leader required")
                break
            except ReadExhausted:
                if args.action not in ("run", "watch") or args.rounds == 1:
                    raise
                if args.rounds:
                    args.rounds -= 1
                print("Startup offline. Retrying identity next poll.", file=sys.stderr, flush=True)
                time.sleep(args.interval)
        if args.command == "leader":
            if args.action in ("cycle", "decide", "transfer"):
                from ..leader_host import run as coordinate
                return coordinate(adapter, credential, args)
            return _leader(adapter, credential, args)
        if args.action != "run":
            return stage(adapter, credential, args)

        completed = 0

        def on_claim(receipt):
            nonlocal completed
            if args.interactive and receipt["status"] == "awaiting_confirmation":
                args.assignment_id = receipt["assignment_id"]
                args.confirm = True
                for action in ("execute", "deliver"):
                    args.action = action
                    stage(adapter, credential, args)
                completed += 1
                args.action = "run"
                if completed < args.tasks:
                    print(
                        json.dumps(
                            {
                                "status": "waiting_for_next_assignment",
                                "completed": completed,
                                "assignment_id": receipt["assignment_id"],
                            }
                        ),
                        flush=True,
                    )
                    return True
            return False

        args.claim = args.claim or args.interactive
        result = claim.watch(adapter, credential, args, on_claim=on_claim)
        if args.tasks > 1 and completed < args.tasks:
            raise PolicyViolation("Stopped before all requested deliveries. Inspect receipts.")
        return result
    except KeyboardInterrupt:
        print("Interrupted. Inspect session and remote state before retry.", file=sys.stderr)
        return 130
    except GitHubApiError as exc:
        raise PolicyViolation(
            f"Supervised {args.action} stopped. {api_failure(exc)}. Inspect local and remote state."
        ) from None
    except Exception as exc:
        from .runner import Blocked

        if isinstance(exc, Blocked) or (
            args.action in ("cycle", "decide", "transfer") and isinstance(exc, PolicyViolation)
        ):
            raise
        raise PolicyViolation(
            f"Supervised {args.action} stopped ({type(exc).__name__}). Check identity, claim, "
            "workspace and remote receipts before retrying."
        ) from None
