"""Foreground GitHub intake for one supervised Worker. No execution path."""

import json
import re
import sys
import time
from itertools import count

from ..device import ReadExhausted
from ..dispatch_watch import _digest, _notifications
from ..errors import AssignmentCommentMissing, AssignmentPacketMissing, PolicyViolation
from ..github_adapter import GitHubProjectAdapter, _validate_id
from ..planning import check_dispatch, validate_plan
from ..worker import _current
from .store import HostAlreadyRunning, StateStore


class RevisionChanged(PolicyViolation):
    """The pinned snapshot is no longer current."""


_TRANSIENT = {
    RevisionChanged: "project revision changed",
    AssignmentPacketMissing: "assignment packet unavailable",
    AssignmentCommentMissing: "assignment comment missing",
}


def _head(adapter):
    path = f"/repos/{adapter.project_repository}/commits/HEAD"
    revision = adapter.client.get_json(path)["sha"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise PolicyViolation("Invalid project revision")
    return revision


def _closed(events, leader):
    """Delivery alone leaves the slot occupied until a matching Leader release."""
    closed = set()
    delivered = {}
    for event in events:
        key, kind, data = event["aggregate_id"], event["event_type"], event["payload"]
        if kind == "lease.released":
            assignment = data["assignment_id"]
            report = delivered.get(assignment)
            if (
                not report
                or event["actor_id"] != leader
                or event["aggregate_type"] != "execution_lease"
                or key != "delivery-" + assignment
                or data
                != dict(report, reason="pr_created", stopped_session=report["from_session_id"])
            ):
                raise PolicyViolation("Unverified release")
            closed.add(assignment)
        elif event["aggregate_type"] == "assignment":
            if kind == "assignment.delivered":
                delivered[key] = data
            elif kind == "assignment.handed_off" or (
                kind in ("assignment.completed", "assignment.cancelled")
                and event["actor_id"] == leader
            ):
                closed.add(key)
    return closed


def _candidate(pinned, identity):
    config = pinned.load_project_config()
    plan = config["policies"].get("dispatch")
    validate_plan(plan)
    if plan["paused"]:
        return "paused", None, []
    events = pinned.read_events()
    # Replay from zero. The notification cursor can have advanced in another process.
    pending = _notifications(events, 0, identity, config)
    registry = pinned.load_agents_registry()
    leader = config["leader"]["agent_id"]
    pinned._registered_agent(registry, leader)
    worker = pinned._registered_agent(registry, identity["agent_id"])
    peers = {a["agent_id"] for a in registry["agents"] if a["account_id"] == worker["account_id"]}
    closed = _closed(events, leader)
    active = {
        e["aggregate_id"]
        for e in events
        if e["event_type"] == "assignment.created"
        and e["payload"].get("preferred_worker_agent_id") in peers
        and e["payload"]["assignment_type"] == "active"
    } - closed
    candidates = [n for n in pending if n["assignment_id"] in active]
    if not candidates:
        return "idle", None, events
    if len(active) != 1:
        raise PolicyViolation("Multiple active assignments")
    notice = candidates[0]
    related = [
        e
        for e in events
        if e["aggregate_type"] == "assignment" and e["aggregate_id"] == notice["assignment_id"]
    ]
    if len(related) != 1:
        raise PolicyViolation("Assignment already transitioned")
    packet, previous = _current(pinned, notice["issue_ref"], identity)
    if packet["assignment_id"] != notice["assignment_id"]:
        raise PolicyViolation("Assignment changed")
    check_dispatch(plan, packet, events)
    if previous or packet["dependencies"]:
        return "manual_review", packet, events
    return "would_claim", packet, events


def _check_slot(db, key):
    if (
        db.execute(
            "SELECT 1 FROM workers WHERE project=? AND worker=? "
            "AND (NOT accepting OR stop_requested OR running)",
            key,
        ).fetchone()
        or db.execute(
            "SELECT 1 FROM tasks WHERE project=? AND worker=? AND state='running'", key
        ).fetchone()
    ):
        raise PolicyViolation("Local Worker paused, stopped or occupied")


def _record(store, key, packet, events):
    """Serialize a durable receipt with local control checks, including after restart."""
    assignment = packet["assignment_id"]
    digest = _digest(packet)
    with store.write() as db:
        _check_slot(db, key)
        db.execute("""CREATE TABLE IF NOT EXISTS github_claims_v1 (
            project TEXT, worker TEXT, assignment TEXT, digest TEXT, revision INTEGER, history TEXT,
            PRIMARY KEY (project, worker), UNIQUE (project, assignment))""")
        old = db.execute(
            "SELECT * FROM github_claims_v1 WHERE project=? AND worker=?", key
        ).fetchone()
        if old:
            n = old["revision"]
            if n > len(events) or _digest(events[:n]) != old["history"]:
                raise PolicyViolation("Claim history changed")
            if old["assignment"] == assignment:
                if old["digest"] != digest:
                    raise PolicyViolation("Claim packet changed")
                return "already_claimed"
            if old["assignment"] not in _closed(events, packet["created_by_leader"]):
                raise PolicyViolation("Previous claim unresolved")
            db.execute("DELETE FROM github_claims_v1 WHERE project=? AND worker=?", key)
        db.execute(
            "INSERT INTO github_claims_v1 VALUES (?,?,?,?,?,?)",
            (*key, assignment, digest, len(events), _digest(events)),
        )
    return "awaiting_confirmation"


def _snapshot(adapter, credential, device):
    revision = _head(adapter)
    pinned = GitHubProjectAdapter(
        adapter.client, adapter.project_repository, project_branch=revision
    )
    identity = pinned.check_identity(credential, device)
    if identity["is_leader"]:
        raise PolicyViolation("Worker required")
    key = identity["project_id"], identity["agent_id"]
    _validate_id(key[0], "project")
    _validate_id(key[1], "worker")
    status, packet, events = _candidate(pinned, identity)
    if adapter.check_identity(credential, device) != identity:
        raise PolicyViolation("Worker identity changed")
    return revision, key, status, packet, events


def inspect_once(adapter, credential, args):
    revision, key, status, packet, events = _snapshot(adapter, credential, args.device)
    result = {
        "project_id": key[0],
        "worker": key[1],
        "revision": revision,
        "dry_run": not args.claim,
        "execution_authorized": False,
        "executed": False,
    }
    if packet:
        result.update(
            assignment_id=packet["assignment_id"],
            issue_ref=packet["issue_ref"],
            packet_sha256=_digest(packet),
            human_confirmation_required=True,
        )
    if args.claim and status == "would_claim":
        args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        store = StateStore(args.state_dir)
        with store.host_lock(*key):
            if _head(adapter) != revision:
                raise RevisionChanged("Project changed during claim")
            status = _record(store, key, packet, events)
    elif _head(adapter) != revision:
        raise RevisionChanged("Project changed during preview")
    return dict(result, status=status)


def watch(adapter, credential, args, *, on_claim=None):
    if not credential or adapter.project_branch or adapter.agents_path or adapter.config_path:
        raise PolicyViolation("Use a Worker credential and default project paths")
    continuous = on_claim is not None and args.rounds == 0
    if not (continuous or 1 <= args.rounds <= 30) or not 60 <= args.interval <= 3600:
        raise PolicyViolation("Use 1–30 rounds and a 60–3600 second interval")
    if args.claim and not args.state_dir:
        raise PolicyViolation("Local claim requires the shared --state-dir")
    consecutive_gaps = 0
    for index in count() if continuous else range(args.rounds):
        if index:
            time.sleep(args.interval)
        try:
            receipt = inspect_once(adapter, credential, args)
        except ReadExhausted:
            if on_claim is None or index + 1 == args.rounds:
                raise
            print("Worker offline. Retrying next poll.", file=sys.stderr, flush=True)
            continue
        except tuple(_TRANSIENT) as exc:
            # Discard the snapshot. Never reuse partial evidence or bypass local checks.
            consecutive_gaps += 1
            reason = _TRANSIENT[type(exc)]
            if consecutive_gaps >= 3 or index + 1 == args.rounds:
                raise PolicyViolation(
                    f"Claim check failed: {reason}. Verify publication."
                ) from None
            print(f"Claim deferred: {reason}. Will retry next round.", file=sys.stderr, flush=True)
            continue
        except HostAlreadyRunning:
            raise PolicyViolation("Worker host already running") from None
        except Exception:  # noqa: BLE001 - suppress private errors and upstream data
            raise PolicyViolation(
                "Claim check failed. Verify Worker, assignment, project plan and local slot."
            ) from None
        consecutive_gaps = 0
        print(json.dumps(receipt, sort_keys=True), flush=True)
        if receipt["status"] != "idle":
            if on_claim is not None and on_claim(receipt):
                continue
            break
    return 0
