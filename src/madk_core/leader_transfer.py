"""Explicit, recoverable Leader publication after a separately attested stop."""

import time

from . import decisions, leader_host
from .delivery import require_clean
from .errors import AssignmentPacketMissing
from .github_adapter import GitHubProjectAdapter, _validate_id
from .gsd_sync import sync
from .lifecycle import digest, packet_for
from .models import acceptance_checklist
from .planning import require
from .quota_scheduling import suggest_schedule


def _replacement(config, event, worker):
    fields = event["payload"]
    packet = packet_for(config, fields["issue_ref"], worker)
    packet["assignment_id"] = (
        "asg_"
        + digest(
            [
                "transfer",
                packet["assignment_id"],
                event["aggregate_id"],
                fields["handoff_id"],
                fields["checkpoint_commit"],
                worker,
            ]
        )[:32]
    )
    packet["branch"] = fields["branch"]
    return packet


def verify_review_packet(config, events, packet):
    issue = packet["issue_ref"]
    worker = packet["preferred_worker_agent_id"]
    expected = packet_for(config, issue, worker, packet.get("rework_of"))
    if packet == expected:
        return
    history = [
        e
        for e in events
        if e["aggregate_type"] == "assignment"
        and e["payload"].get("issue_ref") == issue
        and e["event_type"] in ("assignment.created", "assignment.handed_off")
    ]
    require(
        len(history) >= 2
        and history[-1]["aggregate_id"] == packet["assignment_id"]
        and history[-1]["event_type"] == "assignment.created"
        and history[-2]["event_type"] == "assignment.handed_off"
        and history[-2]["aggregate_id"] not in decisions.cancelled(events)
        and history[-2]["aggregate_id"] in decisions._closed(events, config["leader"]["agent_id"])
        and packet == _replacement(config, history[-2], worker),
        "review packet changed",
    )
    return history[-2]


def verify_takeover(config, events, packet, permit):
    """A published transfer needs independent stop evidence AND local consent."""
    handoff = verify_review_packet(config, events, packet)
    # The stop attestation must precede publication, not just exist at replay time.
    creation = next(
        (i for i, e in enumerate(events) if e["event_type"] == "assignment.created"
         and e["aggregate_id"] == packet["assignment_id"]), 0
    )
    require(
        handoff is not None
        and handoff["aggregate_id"] in decisions._closed(
            events[:creation], config["leader"]["agent_id"]
        )
        and config["policies"]["lifecycle"]["mode"] == "auto_delivery"
        and permit["assignment_id"] == packet["assignment_id"]
        and permit["worker"] == packet["preferred_worker_agent_id"]
        and permit["handoff_id"] == handoff["payload"]["handoff_id"]
        and permit["checkpoint"] == handoff["payload"]["checkpoint_commit"],
        "Automatic takeover not authorized",
    )


def _check_publication(adapter, issue, kind, key, value, *, optional=False):
    check = adapter._inspect_marker_comments(issue, f"<!-- madk:{kind}:{key} -->", value)
    if optional and not check["comment_ids"]:
        return False
    require(
        len(check["comment_ids"]) == 1 and check["equivalent_comment_ids"], "reconcile publication"
    )
    return True


def _plan(args, policies):
    plan = sync(args.planning, policies)
    require(
        not plan["disagreement"]
        and not policies["dispatch"]["paused"]
        and not policies["outcome_control"]["reviewing"],
        "paused or GSD changed",
    )
    return plan["phases"]


def _local_inputs(cfg, registry, other, args):
    phases = _plan(args, cfg["policies"])
    rows = leader_host._workers(cfg, registry, other, args)
    accounts = {a["agent_id"]: a["account_id"] for a in registry["agents"]}
    schedule = suggest_schedule(rows, accounts=accounts, keep_aliases=True)
    name = args.to_worker
    require(any(w["worker"] == name for w in schedule["available"]), "capacity changed")
    return next(row["quota"] for row in rows if row["worker"] == name), phases


def _preview(adapter, credential, args):
    adapter.require_private_project()
    cfg, registry, events, rev = leader_host._snapshot(adapter, credential, args)
    policies = cfg["policies"]
    _plan(args, policies)
    # Use the same control commit as the plan and events for this preview.
    # Remote comments and business refs stay live, as do the HEAD checks below.
    evidence = GitHubProjectAdapter(
        adapter.client, adapter.project_repository, project_branch=rev
    )
    report = evidence.get_handoff_report(args.handoff_id)
    issue = report["issue_ref"]
    original = report["assignment_id"]
    require(original not in decisions.cancelled(events), "cancelled handoff")
    old = evidence.get_assignment_packet(issue, original)
    require_clean(report, old, transfer=True)
    require(
        report["project_id"] == old["project_id"] == cfg["project_id"]
        and report["branch"] == old["branch"]
        and report["checkpoint_pushed"] is True
        and report["handoff_id"] == args.handoff_id
        and issue in policies["lifecycle"]["tasks"],
        "handoff binding changed",
    )
    _check_publication(adapter, issue, "assignment", original, old)
    _check_publication(adapter, issue, "handoff", args.handoff_id, report)
    history = [
        e
        for e in events
        if e["aggregate_type"] == "assignment" and e["payload"].get("issue_ref") == issue
    ]
    matches = [
        e
        for e in history
        if e["event_type"] == "assignment.handed_off" and e["aggregate_id"] == original
    ]
    require(
        len(matches) == 1
        and all(
            matches[0]["payload"].get(k) == report[k]
            for k in ("issue_ref", "branch", "handoff_id", "checkpoint_commit", "from_session_id")
        ),
        "missing handoff",
    )
    handoff = matches[0]
    name = args.to_worker
    packet = _replacement(cfg, handoff, name)
    key = packet["assignment_id"]
    expected_old = packet_for(cfg, issue, old["preferred_worker_agent_id"])
    require(
        all(
            old.get(k) == v for k, v in expected_old.items() if k not in ("assignment_id", "branch")
        )
        and old["preferred_worker_agent_id"] == handoff["actor_id"] != name,
        "original outcome changed",
    )
    existing = [e for e in history if e["aggregate_id"] == key]
    require(
        len(existing) <= 1
        and (
            not existing
            or (
                existing[0]["event_type"] == "assignment.created"
                and existing[0]["actor_id"] == cfg["leader"]["agent_id"]
                and history[-1] == existing[0]
            )
        )
        and len(history) >= 2 + len(existing)
        and history[-1 - len(existing)] == handoff
        and history[-2 - len(existing)]["aggregate_id"] == original
        and history[-2 - len(existing)]["event_type"] == "assignment.created"
        and history[-2 - len(existing)]["payload"].get("baseline") == args.baseline,
        "superseded handoff",
    )
    current = adapter.get_issue(issue, allow_closed=False)
    require(
        not any(l.get("name") == "stage:blocked" for l in current.get("labels", [])),
        "Issue blocked",
    )
    repo = adapter.delivery_repository(old, cfg)
    tip, status = adapter._verify_checkpoint_branch_ancestry(
        repo, old["branch"], report["checkpoint_commit"]
    )
    require(tip == report["checkpoint_commit"] and status == "identical", "checkpoint moved")
    released = original in decisions._closed(events, cfg["leader"]["agent_id"])
    require(leader_host._head(adapter) == rev, "project changed during transfer")
    result = {
        "status": "awaiting_stop_confirmation",
        "published": False,
        "execution_authorized": False,
        "revision": rev,
        "issue": issue,
        "previous": original,
        "assignment_id": key,
        "worker": name,
        "handoff_id": args.handoff_id,
        "branch": old["branch"],
        "checkpoint": tip,
        "from_session": report["from_session_id"],
        "previous_checklist": report["acceptance_checklist"],
        "completed": report["completed"],
        "tests_run": report["tests_run"],
        "remaining": report["remaining"],
        "blockers": report["blockers"],
        "released": released,
        "checklist": acceptance_checklist(packet),
        "expires": args.expires,
    }
    if not released:
        _plan(args, policies)
        return result, packet, None
    other = [e for e in events if e not in existing]
    decisions.gate(cfg, packet, events, registry)
    if existing:
        try:
            persisted = evidence.get_assignment_packet(issue, key)
        except AssignmentPacketMissing:
            persisted = None
        if persisted:
            require(persisted == packet, "replacement changed")
            if _check_publication(adapter, issue, "assignment", key, packet, optional=True):
                require(leader_host._head(adapter) == rev, "transfer changed on readback")
                _local_inputs(cfg, registry, other, args)
                return dict(result, status="published", published=True), packet, None
    require(leader_host._head(adapter) == rev, "project changed during transfer")

    def current_inputs():
        inputs = _local_inputs(cfg, registry, other, args)
        require(0 < args.expires - int(time.time()) <= 300, "expired transfer")
        return inputs

    quota, phases = current_inputs()

    def before_write():
        # A slow identity read or an immutable-file retry can outlive a heartbeat.
        # Recheck liveness, but only bind the same fields as the original approval.
        require(current_inputs() == (quota, phases), "transfer evidence changed")

    approval = digest(
        [
            adapter.project_repository,
            cfg,
            registry,
            other,
            report,
            old,
            packet,
            quota,
            phases,
            args.expires,
        ]
    )
    return dict(
        result,
        status="repair" if existing else "preview",
        approval=approval,
        reason="eligible_online_with_capacity_and_independent_release",
    ), packet, before_write


def transfer(adapter, credential, args):
    _validate_id(args.handoff_id, "handoff")
    _validate_id(args.to_worker, "worker")
    result, packet, before_write = _preview(adapter, credential, args)
    if not args.apply or result["published"]:
        return result
    require(
        before_write is not None
        and args.approve_transfer
        and result.get("approval") == args.approve_transfer,
        "confirm this transfer preview after independent release",
    )

    def check(_config=None):
        current, expected, _ = _preview(adapter, credential, args)
        require(
            expected == packet and current.get("approval") == args.approve_transfer,
            "transfer changed or already published",
        )

    adapter.publish_assignment(
        packet,
        actor_credential=credential,
        actor_id=args.device,
        dispatch_check=check,
        before_write=before_write,
    )
    final, stored, _ = _preview(adapter, credential, args)
    require(final["published"] and stored == packet, "read back transfer before retrying")
    return final
