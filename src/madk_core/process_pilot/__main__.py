import argparse
from time import sleep
from uuid import uuid4

from madk_core.session_control import Command, Target

from . import pilot


def demo():
    with pilot(Target("demo", "cloud-codex-02", "A", uuid4().hex)) as a, pilot(
        Target("demo", "cloud-codex-02", "B", uuid4().hex)
    ) as b:
        print("isolated", a.directory != b.directory)
        for task in (a, b):
            print(task.target.assignment_id, task.target.session_id, "started")
        for task, action in (
            (a, "progress"), (a, "pause"), (b, "progress"), (a, "progress"),
            (a, "resume"), (a, "progress"), (a, "stop"), (b, "stop"),
        ):
            sleep(0.08)
            label = task.target.assignment_id
            print(label, action, "requested", flush=True)
            print(label, *task.request(Command(task.target, uuid4().hex, "direct", action)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["demo"])
    parser.parse_args()
    demo()
