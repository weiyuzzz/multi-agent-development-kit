"""Supervised outcome coordinator. Recompute from durable facts on every tick."""

import json
import re
import time
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from urllib.parse import quote

from . import decisions, worker
from .config import validate_project_config
from .control import project_state
from .delivery import _business, require_clean
from .device import ReadExhausted
from .errors import AssignmentPacketMissing, NotFoundError
from .github_adapter import GitHubProjectAdapter, _validate_assignment_packet, _validate_id
from .gsd_sync import sync
from .leader_status import _attach_quota_snapshot, _ci, _ownership, observation
from .lifecycle import attempt_id, digest, packet_for, project_review, review_for
from .planning import require
from .quota_scheduling import suggest_schedule
from .worker_host.claim import _head
from .worker_host.runner import profile
from .worker_host.store import StateStore


def add_commands(commands):
    for name in ("cycle", "decide", "transfer"):
        p = commands.add_parser(name, allow_abbrev=False)
        p.add_argument("--project-repository", required=True)
        p.add_argument("--device", required=True)
        p.add_argument("--state-dir", required=True, type=Path)
        p.add_argument("--planning", default=Path(".planning"), type=Path)
        p.add_argument("--baseline", required=True)
        p.add_argument("--apply", action="store_true")
        if name in ("cycle", "transfer"):
            p.add_argument("--heartbeat-dir", required=True, type=Path)
            p.add_argument("--quota-snapshot", required=True, type=Path)
        if name == "transfer":
            p.add_argument("--handoff-id", required=True)
            p.add_argument("--to-worker", required=True)
            p.add_argument("--expires", required=True, type=int)
            p.add_argument("--approve-transfer")
        elif name == "cycle":
            p.add_argument("--compare-advice", type=Path, help="Private read-only evidence file")
            p.add_argument("--rounds", type=int, default=1, help="0 for continuous polling")
            p.add_argument("--interval", type=int, default=120)
            p.add_argument(
                "--approve-assignment", help="Authorize one exact preview in supervised mode"
            )
            p.add_argument(
                "--codex-goal",
                action="store_true",
                help="Request read-only Codex review for each new dispatch snapshot",
            )
            p.add_argument("--timeout", type=int, default=900)
        else:
            p.add_argument("--assignment-id", required=True)
            p.add_argument("--checkpoint", required=True)
            p.add_argument("--candidate", help="Approved release/device evidence SHA")
            p.add_argument(
                "--decision",
                nargs=4,
                action="append",
                required=True,
                metavar=("ID", "RESULT", "ENV", "EVIDENCE"),
            )
            p.add_argument("--feedback", default="")
            p.add_argument("--spent", type=int, required=True)


def _snapshot(adapter, credential, args):
    revision = _head(adapter)
    pinned = GitHubProjectAdapter(
        adapter.client, adapter.project_repository, project_branch=revision
    )
    actor = pinned.check_identity(credential, args.device)
    config = pinned.load_project_config()
    require(
        actor["is_leader"]
        and actor["agent_id"] == config["leader"]["agent_id"]
        and actor["project_id"] == config["project_id"],
        "current Leader required",
    )
    require(
        config["policies"].get("lifecycle", {}).get("baseline") == args.baseline,
        "enable lifecycle and verify baseline",
    )
    registry = pinned.load_agents_registry()
    events = pinned.read_events()
    require(_head(adapter) == revision, "project moved during read")
    return config, registry, events, revision


def _workers(config, registry, events, args):
    rows = _ownership(
        events,
        config["project_id"],
        config["leader"]["agent_id"],
        registry,
        len(registry["agents"]) + len(events) + 1,
    )["workers"]["items"]
    _attach_quota_snapshot(rows, registry["agents"], args.quota_snapshot)
    for row in rows:
        row["heartbeat"] = (
            observation(args.heartbeat_dir, config["project_id"], row["worker"], datetime.now(UTC))
            or {}
        )
    return rows


def _latest(events):
    return {e["payload"]["issue_ref"]: e for e in events if e["event_type"] == "assignment.created"}


def _pending(adapter, config, events, args, latest):
    """Recover incomplete writes before selecting new work. No local cursor is authoritative."""
    policies = config["policies"]
    spec = policies["lifecycle"]
    if policies["dispatch"]["paused"] or policies["outcome_control"]["reviewing"]:
        return None, {"status": "paused_or_reviewing"}, []
    pending, stopping, transfers = [], [], []
    closed = decisions._closed(events, config["leader"]["agent_id"])
    terminal = decisions.cancelled(events)
    transitioned = {
        e["aggregate_id"]: e["event_type"]
        for e in events
        if e["event_type"] in ("assignment.delivered", "assignment.handed_off")
    }
    for issue, event in latest.items():
        key = event["aggregate_id"]
        if key in terminal or issue not in spec["tasks"] or review_for(config, key):
            continue
        if transitioned.get(key) == "assignment.handed_off":
            # Stop confirmation frees capacity, never the right to take over.
            (transfers if key in closed else stopping).append(key)
            continue
        if key in transitioned:
            if key not in getattr(args, "waiting_for_merge", ()):
                pending.append(key)
            continue
        prior = event["payload"].get("rework_of")
        if key != attempt_id(config, issue, prior):
            continue
        packet = packet_for(config, issue, event["payload"]["preferred_worker_agent_id"], prior)
        try:
            stored = adapter.get_assignment_packet(issue, key)
        except AssignmentPacketMissing:
            stored = None
        require(stored is None or stored == packet, "stored attempt changed")
        if stored:
            check = adapter._inspect_marker_comments(
                issue, f"<!-- madk:assignment:{key} -->", packet
            )
            if check["equivalent_comment_ids"]:
                continue
        return packet, {"status": "repair_publication"}, []
    if pending:
        return None, {"status": "awaiting_review", "assignments": pending}, []
    if stopping:
        return None, {"status": "awaiting_stop_confirmation", "assignments": stopping}, []
    return None, None, transfers


def _match(config, registry, events, rows, latest, transfers):
    """Match one local capacity snapshot without any remote reads."""
    spec = config["policies"]["lifecycle"]
    # Unmanaged tasks must not consume matching capacity.
    from copy import deepcopy

    planning = deepcopy(config)
    for issue, task in planning["policies"]["outcome_control"]["tasks"].items():
        if issue not in spec["tasks"] or latest.get(issue, {}).get("aggregate_id") in transfers:
            task["workers"] = []
    items = decisions.recommend(planning, events, registry, rows)["items"]
    for issue, row in sorted(items.items(), key=lambda pair: pair[1]["priority"]):
        if not row.get("worker"):
            continue
        previous = latest[issue]["aggregate_id"] if issue in latest else None
        if previous and previous not in spec["feedback"]:
            continue
        return packet_for(config, issue, row["worker"], previous), {"status": "dispatch"}
    if transfers:
        return None, {"status": "awaiting_transfer", "assignments": transfers}
    state = project_state(config["policies"])
    return None, {"status": "idle", "reasons": {k: v["reason"] for k, v in state["items"].items()}}


def _branch(adapter, packet, check):
    repo, base = _business(adapter, packet)
    worker._smoke_command(adapter, repo, base)
    path = f"/repos/{repo}/git/ref/heads/"
    client = adapter.client

    def tip(name):
        ref = client.get_json(path + quote(name, safe="/"))
        require(
            ref["ref"] == "refs/heads/" + name
            and ref["object"]["type"] == "commit"
            and re.fullmatch("[0-9a-f]{40}", ref["object"]["sha"]),
            "invalid branch binding",
        )
        return ref["object"]["sha"]

    head = tip(base)
    branch = packet["branch"]
    try:
        current = tip(branch)
    except NotFoundError:
        check()
        client.post_json(f"/repos/{repo}/git/refs", {"ref": "refs/heads/" + branch, "sha": head})
        current = tip(branch)
    require(current == head == tip(base), "branch drift; do not overwrite")


def cycle(adapter, credential, args):
    from .worker_host.supervised import _safe

    advice = getattr(args, "compare_advice", None)
    if advice is not None:
        require(
            not (args.apply or args.approve_assignment or args.codex_goal),
            "comparison is read-only",
        )
    config, registry, events, revision = _snapshot(adapter, credential, args)
    policies = config["policies"]
    mode = policies["lifecycle"]["mode"]
    if getattr(args, "authorize", None):
        args.authorize(config, registry)
    if args.apply:
        # Detect unsupported writeback formats before the first live dispatch.
        _config_file(adapter, revision, config)
    mapping = sync(args.planning, policies, write=args.apply)
    latest = _latest(events)
    packet, result, transfers = _pending(adapter, config, events, args, latest)
    if advice is not None:
        from .leader_advice import compare, read_evidence

        # Remote packet and comment checks can outlast local capacity evidence.
        # Finish them before sampling the inputs shared by matching and ranking.
        require(_head(adapter) == revision, "project moved during comparison")
        mapping = sync(args.planning, policies)
        evidence = read_evidence(advice)
    if result is None or advice is not None:
        rows = _workers(config, registry, events, args)
    if result is None:
        packet, result = _match(config, registry, events, rows, latest, transfers)
    if advice is not None:
        observed = time.time()
        result = compare(
            config, registry, events, revision, rows, packet, result,
            mapping["disagreement"], evidence, observed,
        )
        if result["status"] == "compare" and not observed <= time.time() < result["expires"]:
            result.update(
                status="wait", reason="refresh_evidence", alternatives=[], independent_outcomes=[]
            )
        return result
    result.update(
        revision=revision,
        published=False,
        execution_authorized=False,
        disagreement=mapping["disagreement"],
    )
    if not packet:
        if result["status"] == "awaiting_review":
            key = result["assignments"][0]
            event = next(
                e
                for e in events
                if e["aggregate_id"] == key
                and e["event_type"] in ("assignment.delivered", "assignment.handed_off")
            )
            if event["event_type"] == "assignment.delivered":
                result["review"] = _review(adapter, credential, args, config, event, revision)
        return result
    _validate_assignment_packet(packet)
    for name in packet["scope"]:
        _safe(name)
    repo, base = _business(adapter, packet)
    profile(packet, base)
    issue, key = packet["issue_ref"], packet["assignment_id"]
    name = packet["preferred_worker_agent_id"]
    decisions.gate(config, packet, events, registry)
    approval = digest([config, packet, mapping["phases"], registry["agents"]])
    result.update(assignment_id=key, issue=issue, worker=name, approval=approval)
    if not args.apply or mode == "manual":
        result["packet"] = packet
        return result
    require(not mapping["disagreement"], "GSD projection changed")
    require(
        (mode in ("auto_dispatch", "auto_delivery") and not args.approve_assignment)
        or args.approve_assignment == approval,
        "confirm this exact assignment preview",
    )
    original = [
        e
        for e in events
        if not (e["aggregate_id"] == key and e["event_type"] == "assignment.created")
    ]

    def check_local():
        # Only the verified history minus this attempt counts against its capacity.
        projection = sync(args.planning, policies)
        require(
            not projection["disagreement"] and projection["phases"] == mapping["phases"],
            "GSD changed",
        )
        rows = _workers(config, registry, original, args)
        ready = suggest_schedule(
            rows,
            accounts={a["agent_id"]: a["account_id"] for a in registry["agents"]},
            keep_aliases=True,
        )
        require(any(w["worker"] == name for w in ready["available"]), "capacity changed")

    def check(expected=None):
        require(expected is None or expected == config, "dispatch baseline changed")
        cfg, agents, history, _ = _snapshot(adapter, credential, args)
        remaining = [
            e
            for e in history
            if not (e["aggregate_id"] == key and e["event_type"] == "assignment.created")
        ]
        require(
            cfg == config and agents == registry and remaining == original,
            "new project evidence; replan",
        )
        current = adapter.get_issue(issue, allow_closed=False)
        require(
            not any(label.get("name") == "stage:blocked" for label in current.get("labels", [])),
            "Issue blocked",
        )
        decisions.gate(cfg, packet, history, agents)
        check_local()

    check()
    worker._smoke_command(adapter, repo, base)
    adapter._check_read_first(repo, packet["read_first"])
    if args.codex_goal:
        from .codex_session.goals import leader_goal

        leader_goal(
            args.state_dir,
            {
                "packet": packet,
                "baseline": args.baseline,
                "phases": mapping["phases"],
                "outcome": project_state(policies)["items"][issue],
            },
            approval,
            args.timeout,
            check,
        )
    check()
    _branch(adapter, packet, check)
    published = adapter.publish_assignment(
        packet,
        actor_credential=credential,
        actor_id=args.device,
        dispatch_check=check,
        before_write=check_local,
    )
    require(
        published["comment_status"] != "duplicate"
        and adapter.get_assignment_packet(issue, key) == packet,
        "reconcile publication",
    )
    result.update(published=True, comment_id=published["comment_id"])
    return result


def _review(adapter, credential, args, config, event, revision):
    from .leader_auto_review import review_notice

    key = event["aggregate_id"]
    issue = event["payload"]["issue_ref"]
    packet = adapter.get_assignment_packet(issue, key)
    delivery = adapter.verify_delivery(key, actor_credential=credential)
    report = delivery["report"]
    notice = dict(event["payload"], worker=event["actor_id"], event_type=event["event_type"])
    summary = review_notice(adapter.client, notice, packet["scope"])
    control = config["policies"]["outcome_control"]
    result = {
        "checkpoint": report["checkpoint_commit"],
        "lease_released": delivery["lease_released"],
        "ci": summary.get("ci", "unknown"),
        "reasons": summary["reasons"],
        "approval_required": True,
    }
    if args.apply and args.codex_goal:
        from .codex_session.goals import review_goal

        def check():
            require(
                _head(adapter) == revision
                and adapter.check_identity(credential, args.device)["is_leader"],
                "review changed during goal",
            )

        result["inspect"] = review_goal(
            args.state_dir,
            {
                "project": config["project_id"],
                "baseline": control["baseline"],
                "criteria": control["tasks"][issue]["criteria"],
                "summary": summary,
                "tests": report["tests_run"],
                "files": report["changed_files"],
                "checklist": report.get("acceptance_checklist", []),
            },
            args.timeout,
            check,
        )
        require(
            summary == review_notice(adapter.client, notice, packet["scope"]),
            "review changed during goal",
        )
    return result


def _config_file(adapter, revision, config):
    for suffix in ("yml", "yaml", "json"):
        path = ".madk/project." + suffix
        try:
            blob = adapter.client.get_contents(adapter.project_repository, path, ref=revision)
        except NotFoundError:
            continue
        from .github_adapter import _parse_document

        require(_parse_document(blob.content, path) == config, "project configuration changed")
        return path, blob
    raise NotFoundError("missing project file")


def _serialize_review(path, text, config, proposal, issue):
    if path.endswith(".json"):
        return json.dumps(proposal, indent=2, ensure_ascii=False) + "\n"
    # Patch only the changed values. Never round-trip unrelated YAML through
    # a dumper, which would strip human comments and reformat every field.
    import yaml

    root = yaml.compose(text, Loader=yaml.SafeLoader)
    changes = []
    for keys in (
        ("policies", "outcome_control", "batches"),
        ("policies", "lifecycle", "feedback"),
        ("policies", "dispatch", "outcomes", issue, "state"),
        ("policies", "dispatch", "outcomes", issue, "split"),
    ):
        node, before, after = root, config, proposal
        for key in keys:
            children = [v for k, v in node.value if k.value == key]
            require(len(children) == 1, "ambiguous YAML review path")
            node, before, after = children[0], before[key], after[key]
        if before == after:
            continue
        start, end = node.start_mark.index, node.end_mark.index
        original = text[start:end].rstrip()
        require(
            original and not re.search(r"(^|\s)#", original),
            "review commented YAML values manually",
        )
        changes.append((start, start + len(original), json.dumps(after, ensure_ascii=False)))
    for start, end, value in sorted(changes, reverse=True):
        text = text[:start] + value + text[end:]
    require(yaml.safe_load(text) == proposal, "YAML review would change unrelated data")
    return text


def decide(adapter, credential, args):
    config, registry, events, revision = _snapshot(adapter, credential, args)
    if getattr(args, "authorize", None):
        args.authorize(config, registry)
    key = args.assignment_id
    _validate_id(key, "assignment")
    path, blob = _config_file(adapter, revision, config)
    entry = next((e for e in _latest(events).values() if e["aggregate_id"] == key), None)
    require(
        entry and re.fullmatch(r"[0-9a-f]{40}", args.checkpoint), "review latest full checkpoint"
    )
    issue = entry["payload"]["issue_ref"]
    require(entry["payload"].get("baseline") == args.baseline, "wrong review baseline")
    packet = adapter.get_assignment_packet(issue, key)
    from .leader_transfer import verify_review_packet

    verify_review_packet(config, events, packet)
    control = config["policies"]["outcome_control"]
    candidate = getattr(args, "candidate", None)
    kinds = {c["id"]: c["proof"] for c in control["tasks"][issue]["criteria"]}
    require([d[0] for d in args.decision] == list(kinds), "review all criteria in order")
    if candidate:
        require(candidate == control["candidate"] and not args.feedback, "wrong release candidate")
    decisions_in = [
        {
            "id": i,
            "result": r,
            "environment": env,
            "evidence": proof,
            "sha": candidate if kinds[i] != "product" and candidate else args.checkpoint,
        }
        for i, r, env, proof in args.decision
    ]
    proposal = project_review(config, packet, decisions_in, args.spent, args.feedback)
    require(not validate_project_config(proposal), "invalid review proposal")
    sync(args.planning, config["policies"])
    if proposal != config:
        delivery = adapter.verify_delivery(key, actor_credential=credential)
        report = delivery["report"]
        require(
            delivery["lease_released"]
            and delivery["delivery_persisted"]
            and report["checkpoint_commit"] == args.checkpoint,
            "verify release and checkpoint",
        )
        require_clean(report, packet)
        # A mixed batch still awards credit for each accepted criterion.
        if any(d["result"] == "accepted" for d in decisions_in):
            repo = adapter.delivery_repository(packet)
            pr = worker._pulls(adapter, repo, packet["branch"])[0]
            require(
                pr.get("state") == "closed"
                and pr.get("merged_at")
                and pr.get("merged", True) is True
                and pr["head"]["sha"] == args.checkpoint
                and _ci(adapter.client, repo, args.checkpoint) == "success",
                "acceptance requires confirmed merge and successful CI",
            )
            if candidate and candidate != args.checkpoint:
                require(
                    pr.get("merge_commit_sha") == candidate
                    and _ci(adapter.client, repo, candidate) == "success",
                    "verify the exact merge candidate and CI",
                )
        if not args.apply:
            return {"status": "proposal", "batch": review_for(proposal, key)}
        require(
            _snapshot(adapter, credential, args) == (config, registry, events, revision),
            "review changed; reread",
        )
        adapter.client.put_contents(
            adapter.project_repository,
            path,
            _serialize_review(path, blob.content, config, proposal, issue),
            sha=blob.sha,
            message=f"Record independent review {key}",
        )
        require(adapter.load_project_config() == proposal, "review write uncertain; reconcile")
    mapping = sync(args.planning, proposal["policies"], write=args.apply)
    return {
        "status": "rework" if args.feedback else "accepted",
        "assignment_id": key,
        "disagreement": mapping["disagreement"],
    }


def run(adapter, credential, args):
    if args.action == "transfer":
        from .leader_transfer import transfer

        if not args.apply:
            print(json.dumps(transfer(adapter, credential, args)))
            return 0
        args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with StateStore(args.state_dir).host_lock(adapter.project_repository, args.device):
            print(json.dumps(transfer(adapter, credential, args)))
        return 0
    if getattr(args, "compare_advice", None) is not None:
        require(args.action == "cycle" and args.rounds == 1, "single comparison required")
        print(json.dumps(cycle(adapter, credential, args)))
        return 0
    args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = StateStore(args.state_dir)
    if args.action == "decide":
        with store.host_lock(adapter.project_repository, args.device):
            print(json.dumps(decide(adapter, credential, args)))
            return 0
    require(
        0 <= args.rounds <= 30
        and 60 <= args.interval <= 3600
        and 1 <= args.timeout <= 7200
        and (not args.approve_assignment or args.rounds == 1),
        "invalid polling or confirmation options",
    )
    for i in range(args.rounds) if args.rounds else count():
        if i:
            time.sleep(args.interval)
        try:
            with store.host_lock(adapter.project_repository, args.device):
                result = cycle(adapter, credential, args)
        except ReadExhausted:
            if i + 1 == args.rounds:
                raise
            result = {"status": "offline", "execution_authorized": False}
        print(json.dumps(result), flush=True)
    return 0
