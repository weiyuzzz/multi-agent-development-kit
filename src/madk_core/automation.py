"""Same-machine coordinator. Only an explicit local manifest grants execution."""

import json
import os
import re
import subprocess
import sys
import time
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from . import auto_worker, leader_host
from .codex_session.goals import GoalHeld
from .decisions import _closed
from .device import ReadExhausted, device_secret, resilient_reads
from .errors import AssignmentPacketMissing
from .github_adapter import GitHubProjectAdapter, _validate_id
from .github_snapshot import SnapshotClient
from .lifecycle import digest, review_for
from .planning import require
from .worker_host.store import StateStore
from .worker_host.supervised import _read


def contract(config, registry):
    """Review results can advance. Task and device authority cannot expand."""
    pinned = deepcopy(config)
    policies = pinned["policies"]
    policies["lifecycle"].pop("feedback")
    policies["outcome_control"].pop("batches")
    for rule in policies["dispatch"]["outcomes"].values():
        rule.pop("state")
        rule.pop("split", None)
    return digest([pinned, registry])


def authorize(spec, config, registry):
    policies = config["policies"]
    tasks = policies["lifecycle"]["tasks"]
    require(
        policies["lifecycle"]["mode"] == "auto_delivery"
        and not policies["dispatch"]["paused"]
        and not policies["outcome_control"]["reviewing"]
        and spec["baseline"] == policies["lifecycle"]["baseline"]
        and spec["leader"] == config["leader"]["agent_id"]
        and len(config["repositories"]) == 1
        and config["repositories"][0]["full_name"] == spec["business"] != spec["project"]
        and tasks
        and all(i.split("#")[0] == spec["business"] for i in tasks)
        and all(
            criterion["proof"] == "product"
            for issue in tasks
            for criterion in policies["outcome_control"]["tasks"][issue]["criteria"]
        )
        and contract(config, registry) == spec["contract"],
        "Automation paused or outside the trusted local contract",
    )


def _child(args, name, key=None):
    require(name in args.spec["homes"] and name != args.device, "Unknown Worker")
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "madk_core.cli",
        "automate",
        "--manifest",
        str(args.manifest),
        "--worker",
        name,
    ]
    if key:
        cmd += ["--assignment", key]
    home = args.spec["homes"][name]
    env = dict(os.environ, CODEX_HOME=home, CODEX_SQLITE_HOME=home)
    env.pop("CODEX_THREAD_ID", None)
    process = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL)
    print(json.dumps({"worker": name, "assignment": key, "pid": process.pid}), flush=True)
    return process


def _recover(adapter, config, events):
    """Find a published but unfinished attempt without advancing a local cursor."""
    transitioned = {
        e["aggregate_id"]
        for e in events
        if e["event_type"] in ("assignment.delivered", "assignment.handed_off")
    }
    for issue, event in leader_host._latest(events).items():
        key = event["aggregate_id"]
        if (
            issue not in config["policies"]["lifecycle"]["tasks"]
            or key in transitioned
            or review_for(config, key)
        ):
            continue
        try:
            packet = adapter.get_assignment_packet(issue, key)
        except AssignmentPacketMissing:
            return None
        check = adapter._inspect_marker_comments(issue, f"<!-- madk:assignment:{key} -->", packet)
        if check["equivalent_comment_ids"]:
            return packet["preferred_worker_agent_id"], key
    return None


def coordinate(adapter, secret, args):
    from .auto_review import examine, finish

    args.waiting_for_merge = {}
    for _ in range(100):
        config, agents, events, rev = leader_host._snapshot(adapter, secret, args)
        args.authorize(config, agents)
        active = _recover(adapter, config, events)
        if not active:
            released = _closed(events, args.device)
            pending = next(
                (
                    e
                    for e in events
                    if e["event_type"] == "assignment.delivered"
                    and not review_for(config, e["aggregate_id"])
                    and e["aggregate_id"] not in args.waiting_for_merge
                    and e["payload"]["issue_ref"] in config["policies"]["lifecycle"]["tasks"]
                ),
                None,
            )
            if pending:
                key = pending["aggregate_id"]
                record = examine(adapter, secret, args, config, pending, rev, key in released)
                if record:
                    args.waiting_for_merge[key] = record
                    print(json.dumps(record), flush=True)
                continue
            tasks = config["policies"]["lifecycle"]["tasks"]
            outcomes = config["policies"]["dispatch"]["outcomes"]
            if all(outcomes[i]["state"] == "accepted" for i in tasks):
                leader_host.sync(args.planning, config["policies"], write=True)
                print('{"status":"accepted"}', flush=True)
                return 0
            waiting = {record["issue_ref"] for record in args.waiting_for_merge.values()}
            remaining = [i for i in tasks if outcomes[i]["state"] == "ready" and i not in waiting]
            if remaining:
                names = {
                    n
                    for i in remaining
                    for n in config["policies"]["outcome_control"]["tasks"][i]["workers"]
                }
                probes = [_child(args, n) for n in sorted(names)]
                codes = [p.wait() for p in probes]
                require(not any(codes), "Worker probe failed")
                status = leader_host.cycle(adapter, secret, args)
                print(json.dumps(status), flush=True)
                if status["published"]:
                    active = status["worker"], status["assignment_id"]
                elif not waiting:
                    return 3
            if not active:
                require(waiting, "No eligible outcomes")
                if not args.confirm_merge:
                    print('{"status":"awaiting_final_merge"}', flush=True)
                    return 0
                for key, record in args.waiting_for_merge.items():
                    finish(adapter, secret, args, key, record)
                args.waiting_for_merge.clear()
                continue
        for attempt in range(3):
            code = _child(args, *active).wait()
            if code == 0:
                break
            require(code != 4, "Worker Goal held. Keep the original assignment")
            print(json.dumps({"status": "reconciling_worker", "attempt": attempt + 1}), flush=True)
            time.sleep(3)
            cfg, agents, history, _ = leader_host._snapshot(adapter, secret, args)
            args.authorize(cfg, agents)
            if any(
                e["event_type"] == "assignment.delivered" and e["aggregate_id"] == active[1]
                for e in history
            ):
                break
            require(active == _recover(adapter, cfg, history), "Assignment changed")
        else:
            require(False, "Worker recovery limit reached. Lease retained")
    require(False, "Coordination limit reached")


def run(cli):
    path = cli.manifest.resolve(strict=True)
    spec = _read(path)
    require(
        type(spec["version"]) is int
        and spec["version"] == 1
        and not (cli.worker and cli.confirm_merge)
        and (cli.worker or not cli.assignment)
        and len(spec["homes"]) >= 2,
        "Invalid mode",
    )
    takeovers = spec.get("takeovers", {})
    require(isinstance(takeovers, dict), "Invalid takeovers")
    for assignment, permit in takeovers.items():
        require(
            isinstance(permit, dict)
            and set(permit) == {
                "assignment_id", "handoff_id", "worker", "base_sha", "checkpoint", "report_sha256"
            }
            and all(isinstance(v, str) and v for v in permit.values())
            and assignment == permit["assignment_id"]
            and permit["worker"] in spec["homes"]
            and permit["worker"] != spec["leader"]
            and re.fullmatch("[a-f0-9]{40}", permit["base_sha"])
            and re.fullmatch("[a-f0-9]{40}", permit["checkpoint"])
            and re.fullmatch("[a-f0-9]{64}", permit["report_sha256"]),
            "Invalid takeover binding",
        )
    for repo in (spec["project"], spec["business"]):
        require(re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repo), "Invalid repository")
    for name in spec["homes"]:
        _validate_id(name, "agent")
    homes = {n: Path(p).resolve(strict=True) for n, p in spec["homes"].items()}
    name = cli.worker or spec["leader"]
    require(
        name in homes
        and len(set(homes.values())) == len(homes)
        and (not cli.worker or cli.worker != spec["leader"])
        and homes[name] == Path(os.environ["CODEX_HOME"]).resolve(),
        "Use the bound Codex instance",
    )
    root = path.parent
    args = SimpleNamespace(
        **vars(cli),
        spec=spec,
        project_repository=spec["project"],
        device=name,
        baseline=spec["baseline"],
        assignment_id=cli.assignment,
        state_dir=root / name,
        quota_snapshot=root / "quota",
        heartbeat_dir=root / "beats",
        planning=root / "plan",
        apply=True,
        approve_assignment=None,
        codex_goal=True,
        timeout=900,
    )
    args.manifest = path
    args.heartbeat_dir.mkdir(exist_ok=True)
    client = SnapshotClient(spec["project"])
    adapter = GitHubProjectAdapter(client, spec["project"])

    def guard(config, agents):
        require(_read(path) == spec, "Local manifest changed")
        authorize(spec, config, agents)
        if cli.worker:
            require(
                not leader_host.sync(args.planning, config["policies"])["disagreement"],
                "GSD evidence changed",
            )
        repo = client.get_json("/repos/" + spec["business"])
        require(
            repo["private"] is True
            and repo["full_name"] == spec["business"]
            and not repo["archived"]
            and repo["default_branch"] == config["repositories"][0]["default_branch"],
            "Business repository changed",
        )

    args.authorize = guard
    with resilient_reads():
        try:
            secret = device_secret(adapter, name)
            if cli.worker:
                identity = adapter.check_identity(secret, name)
                config, agents = adapter.load_project_config(), adapter.load_agents_registry()
                guard(config, agents)
                require(not identity["is_leader"], "Worker required")
                try:
                    auto_worker.run(adapter, secret, args, config, agents)
                except GoalHeld as exc:
                    print(str(exc), file=sys.stderr, flush=True)
                    return 4
                return 0
            with StateStore(args.state_dir).host_lock(spec["project"], name):
                for attempt in range(3):
                    try:
                        return coordinate(adapter, secret, args)
                    except ReadExhausted:
                        if attempt == 2:
                            raise
                        time.sleep(10)
        finally:
            print(json.dumps({"agent": name, "github": client.metrics}), flush=True)
