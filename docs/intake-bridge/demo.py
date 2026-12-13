"""Offline rehearsal using only #73 synthetic data and a durable mock counter."""

import json
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory

from madk_core.intake_bridge import IntakeBridge
from madk_core.intake_preflight import LocalBinding
from madk_core.worker_host.adapters import Offer
from madk_core.worker_host.store import HostControl, StateStore

fixture = run_path(str(Path(__file__).resolve().parents[1] / "intake-preflight/demo.py"))


def demo(root):
    source = root / "source"
    binding = LocalBinding("demo/project", source, fixture["create_repo"](source))
    packet = fixture["packet"]("bridge-demo")
    project, worker, branch = fixture["PROJECT"], fixture["WORKER"], fixture["BRANCH"]
    store = StateStore(root / "host")
    control = HostControl(store, project, worker)
    offer = Offer(project, packet["assignment_id"], worker, branch, worker, branch)
    store.offer(offer)

    def show(result, expected):
        print(json.dumps(result.to_dict()))
        if result.outcome != expected:
            raise RuntimeError("Unexpected intake outcome")

    with IntakeBridge(
        root / "preflight", control, packet, binding, stale_after=120
    ).session() as bridge:
        show(bridge.prepare(), "prepared")
        store.set_online(False)
        show(bridge.claim(), "blocked")
        store.set_online(True)
        show(bridge.claim(), "started")
        store.offer(offer)
        show(bridge.claim(), "duplicate")

    with IntakeBridge(
        root / "preflight", control, packet, binding, stale_after=120
    ).session() as restart:
        show(restart.claim(), "duplicate")
        assert control.status()["current"]["steps_done"] == 0


if __name__ == "__main__":
    with TemporaryDirectory(prefix="intake-bridge-") as directory:
        demo(Path(directory))
