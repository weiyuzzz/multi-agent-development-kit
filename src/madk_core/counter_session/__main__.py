import argparse
import json
from time import sleep
from uuid import uuid4

from madk_core.session_control import Command, Target

from . import supervised


def target(label):
    return Target("demo", "cloud-codex-02", label, uuid4().hex)


def demo():
    with supervised(target("A")) as a, supervised(target("B")) as b:
        print(json.dumps({"isolated": a.counter.directory != b.counter.directory}))

        def send(session, action, channel="direct"):
            label = "A" if session is a else "B"
            cmd = Command(session.counter.target, uuid4().hex, channel, action)
            print(json.dumps(dict(task=label, action=action, phase="requested")), flush=True)
            print(json.dumps(dict(task=label, **session.issue(cmd).public())))
            return cmd

        sleep(0.1)
        a.leader.leader_online = False
        pause = send(a, "pause")
        a.leader.leader_online = True
        print(json.dumps(dict(task="A", phase="sync_only", **a.retry_sync(pause).public())))
        print(json.dumps(dict(task="A", phase="replay", **a.issue(pause).public())))
        send(b, "progress")
        sleep(0.15)
        send(b, "progress")
        send(a, "progress")
        send(a, "resume", "leader")
        sleep(0.15)
        send(a, "progress")
        send(a, "stop")
        send(b, "stop", "leader")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["demo"])
    parser.parse_args()
    demo()
