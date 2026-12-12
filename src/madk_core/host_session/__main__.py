"""Run each demo stage in its own process."""

import argparse
import json
from pathlib import Path

from madk_core.worker_host.adapters import Offer
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import StateStore, identity_key

from . import Binding, Command, HostControl, HostSession, Target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=("start", "retry", "verify", "resume"))
    args = parser.parse_args()
    start = args.stage == "start"
    if start:
        args.root.mkdir(exist_ok=False)
    elif not args.root.is_dir():
        parser.error("missing demo directory")
    store = StateStore(args.root)
    control = HostControl(store, "demo", "worker")
    if start:
        for task, grant in [("current", "active"), ("next", "reserved")]:
            store.offer(Offer("demo", task, "worker", task, "worker", task, grant=grant))
        host = WorkerHost(control)
        with host.session():
            host.poll()
    target = Target("demo", "worker", "assignment", "session")
    binding = Binding(target, "current", identity_key("demo", "current"))
    cmd = Command(target, "pause-1", "direct", "pause")
    with HostSession(control, binding).open(create=start) as bridge:
        if start:
            control.request("pause")
            bridge.step()
            control.request("resume")
            bridge.send(cmd, leader_online=False, lose_receipt=True)
        elif args.stage == "retry":
            bridge.send(cmd)
            bridge.retry_sync(cmd)
        elif args.stage == "verify":
            bridge.verify(cmd)
        else:
            cmd = Command(target, "resume-1", "leader", "resume")
            bridge.send(cmd)
        advanced = bridge.step()
        status = control.status()
        print(
            json.dumps(
                {
                    **bridge.snapshot(cmd),
                    "run_id": binding.run_id,
                    "task_id": binding.task_id,
                    "accepting": status["accepting"],
                    "advanced": advanced,
                    "steps_done": status["current"]["steps_done"],
                }
            )
        )


if __name__ == "__main__":
    main()
