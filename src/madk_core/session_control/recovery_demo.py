"""Run each step in a fresh Python process against the same synthetic file."""

import argparse
import json
from pathlib import Path

from . import Command, Target
from .recovery import LocalSession


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("step", choices=["start", "retry", "verify", "resume"])
    args = parser.parse_args()
    target = Target("demo", "worker", "assignment", "session")
    cmd = Command(target, "pause-1", "direct", "pause")
    if args.step == "start":
        session = LocalSession.create(args.file, target)
        session.issue(cmd, leader_online=False)
        session.deliver(cmd, lose_receipt=True)
    else:
        session = LocalSession(args.file, target)
        if args.step == "retry":
            session.issue(cmd)
            session.deliver(cmd)
            session.retry_sync(cmd)
        elif args.step == "verify":
            session.reconcile(cmd)
        else:
            cmd = Command(target, "resume-1", "leader", "resume")
            session.issue(cmd)
            session.deliver(cmd)
    print(json.dumps(session.snapshot(cmd)))


if __name__ == "__main__":
    main()
