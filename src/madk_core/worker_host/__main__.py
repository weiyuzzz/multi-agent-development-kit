"""Local Worker Host CLI."""

import argparse
import json
import logging
import math
import signal
import sqlite3
from pathlib import Path

from .adapters import Offer
from .service import WorkerHost
from .store import DEFAULT_STALE_AFTER_SECONDS, HostAlreadyRunning, HostControl, StateStore


def _positive_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("expected a finite number greater than zero")
    return seconds


def _positive_steps(value: str) -> int:
    steps = int(value)
    if not 1 <= steps <= 2**31 - 1:
        raise argparse.ArgumentTypeError("expected 1 to 2147483647 steps")
    return steps


def _label(value: str) -> str:
    if not value.strip() or len(value) > 256 or not value.isprintable():
        raise argparse.ArgumentTypeError(
            "expected a printable, nonempty label up to 256 characters"
        )
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a local MADK Worker Host with mock tasks.")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--project", type=_label, required=True)
    parser.add_argument("--worker", type=_label, required=True)
    commands = parser.add_subparsers(required=True, dest="command")
    run = commands.add_parser("run", help="run the foreground service until stopped")
    run.add_argument(
        "--single-task",
        nargs=2,
        type=_label,
        metavar=("TASK_ID", "BRANCH"),
        help="only claim or resume this exact simulated assignment and branch",
    )
    run.add_argument("--interval", type=_positive_seconds, default=1)
    run.add_argument("--stale-after", type=_positive_seconds, default=DEFAULT_STALE_AFTER_SECONDS)
    run.add_argument("--capability", type=_label, action="append", default=[])
    commands.add_parser("status", help="print local JSON status")
    commands.add_parser("pause", help="stop taking new work")
    commands.add_parser("resume", help="resume taking new work")
    commands.add_parser("stop", help="request a checkpoint and graceful exit")
    offer = commands.add_parser("offer", help="deliver a simulated assignment")
    offer.add_argument("task_id", type=_label)
    offer.add_argument("--branch", type=_label, required=True)
    offer.add_argument("--owner", type=_label)
    offer.add_argument("--observed-branch", type=_label)
    offer.add_argument("--unauthorized", action="store_true")
    offer.add_argument("--reserved", action="store_true")
    offer.add_argument("--steps", type=_positive_steps, default=5)
    for name in ("activate", "revoke"):
        command = commands.add_parser(name, help=f"{name} a simulated assignment")
        command.add_argument("task_id", type=_label)
    source = commands.add_parser(
        "source", help="set simulated source availability for this state dir"
    )
    source.add_argument("availability", choices=("online", "offline"))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "run" and args.stale_after <= args.interval:
        parser.error("--stale-after must exceed --interval")
    try:
        store = StateStore(args.state_dir)
        control = HostControl(store, args.project, args.worker)
        if args.command == "run":
            stopped = False

            def request_stop(_signum, _frame):
                nonlocal stopped
                stopped = True

            previous = {
                sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)
            }
            try:
                logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
                WorkerHost(
                    control,
                    single_task=tuple(args.single_task) if args.single_task else None,
                    interval=args.interval,
                    stale_after=args.stale_after,
                    capabilities=tuple(dict.fromkeys(args.capability)),
                ).run(lambda: stopped)
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)
        elif args.command == "status":
            print(json.dumps(control.status(), ensure_ascii=True, indent=2))
        elif args.command in ("pause", "resume", "stop"):
            control.request(args.command)
        elif args.command == "offer":
            print(
                store.offer(
                    Offer(
                        project=args.project,
                        task_id=args.task_id,
                        worker=args.worker,
                        branch=args.branch,
                        owner=args.owner or args.worker,
                        observed_branch=args.observed_branch or args.branch,
                        authorized=not args.unauthorized,
                        grant="reserved" if args.reserved else "active",
                        steps=args.steps,
                    )
                )
            )
        elif args.command == "activate":
            store.activate(args.project, args.worker, args.task_id)
        elif args.command == "revoke":
            store.revoke(args.project, args.worker, args.task_id)
        elif args.command == "source":
            store.set_online(args.availability == "online")
    except HostAlreadyRunning as exc:
        parser.exit(1, f"{exc}\n")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Worker Host: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
