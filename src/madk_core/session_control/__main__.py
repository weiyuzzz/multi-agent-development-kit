"""Offline demonstration. Each line is a receipt with current session state."""

import json

from . import Command, Control, Target


def main():
    target = Target("demo", "worker", "a1", "s1")
    control = Control(target)
    pause = Command(target, "c1", "direct", "pause")
    resume = Command(target, "c2", "leader", "resume")

    def show(cmd):
        print(json.dumps(control.snapshot(cmd)))

    control.sim.leader_online = False
    control.issue(pause)
    show(pause)
    control.deliver(pause, lose_receipt=True)
    control.timeout(pause)
    show(pause)
    control.sim.leader_online = True
    control.retry_sync(pause)
    show(pause)
    control.reconcile(pause)
    show(pause)
    control.issue(resume)
    control.deliver(resume)
    show(resume)


if __name__ == "__main__":
    main()
