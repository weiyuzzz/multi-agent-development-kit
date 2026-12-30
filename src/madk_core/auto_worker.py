"""Local Worker supervisor for an explicitly trusted Goal project."""

import os
import time
from datetime import UTC, datetime
from types import SimpleNamespace

from . import worker
from .codex_session.goals import GoalHeld
from .codex_session.launch import _verify_claim
from .codex_session.transport import connect
from .dispatch_watch import _digest
from .event_store import _process_lock
from .leader_transfer import verify_takeover
from .lifecycle import packet_for
from .overview.heartbeat import report_path
from .planning import require
from .quota_sync import build_quota_summaries, read_quota_summaries, write_quota_summaries
from .registry_sync.projection import utc_time
from .worker_host import claim, supervised
from .worker_host.store import StateStore
from .workspace import _check_tip, _git


def probe(args, project, account):
    """Only a responding, authenticated local instance can publish a heartbeat."""
    args.state_dir.mkdir(parents=True, exist_ok=True)
    with connect(args.state_dir, goal_workspace=args.state_dir) as server:
        require(server.call("account/read", {"refreshToken": False})["account"], "Sign in first")
        limits = server.call("account/rateLimits/read", {})["rateLimits"]
    windows = [limits[k] for k in ("primary", "secondary") if limits.get(k)]
    require(windows and all(w.get("resetsAt") for w in windows), "Unknown quota")
    now = utc_time(datetime.now(UTC).isoformat())
    reset = datetime.fromtimestamp(min(w["resetsAt"] for w in windows), UTC)
    value = 100 - max(w["usedPercent"] for w in windows)
    reading = {
        "account_id": account,
        "value": value,
        "unit": "percent",
        "reset_at": utc_time(reset.isoformat()),
        "observed_at": now,
        "received_at": now,
        "confidence": "reported",
        "source": "codex-app-server",
        "observation_id": args.device + str(time.time_ns()),
    }
    summaries = build_quota_summaries([reading], [account])
    # Device host locks are independent, but aliases share the manifest's quota directory.
    lock = args.quota_snapshot.parent / ".madk-worker-quota.lock"
    if lock.is_symlink() or (lock.exists() and (not lock.is_file() or lock.stat().st_nlink != 1)):
        raise ValueError("Invalid Worker quota lock")
    with _process_lock(lock):
        write_quota_summaries(args.quota_snapshot, summaries)
        snapshot = read_quota_summaries(args.quota_snapshot, account_id=account)[account]
    beat = report_path(args.heartbeat_dir, project, args.device)
    temp = beat.with_suffix(f".{os.getpid()}.tmp")
    worker._save_once(
        temp,
        {
            "version": 1,
            "project": project,
            "worker": args.device,
            "heartbeat_at": time.time(),
            "observed_at": time.time(),
            "stale_after_seconds": 300,
            "online_status": "online",
        },
    )
    os.replace(temp, beat)
    remaining = snapshot["remaining_percent"]
    display = snapshot["state"] if remaining is None else f"{remaining} %"
    print(args.device, "online", display, flush=True)


def replay(adapter, args, packet, folder, session, authorize):
    """Resume a tested local commit, even if the push response was lost."""
    tested = supervised._read(folder / "tested.json")
    receipt = supervised._read(folder / "execution.json")
    ctx = supervised._read(folder / "context.json")
    head = tested["checkpoint"]
    root = folder / "repo"
    require(
        tested["version"] == 1
        and ctx["session"] == tested["session"] == receipt["session"] == session
        and ctx["packet"] == packet
        and ctx["device"] == args.device
        and ctx["root"] == str(root.resolve())
        and receipt["schema_version"] == "1.2"
        and receipt["packet_sha256"] == _digest(packet)
        and receipt["goal_sha256"] == supervised._goal_digest(folder)
        and _git(root, "rev-parse", "HEAD") == head
        and _git(root, "rev-parse", "HEAD^") == ctx["checkpoint"] == receipt["checkpoint"]
        and supervised._tree(root, checkout=True) == supervised._tree(folder / "work")
        and all(row["passes"] for row in tested["checklist"]),
        "Tested commit or execution evidence changed",
    )
    takeover = getattr(args, "takeover", None)
    base_sha = supervised.verify_checkout(folder, packet, ctx["checkpoint"], takeover)
    _check_tip(root, base_sha, "refs/heads/" + ctx["base"])
    authorize(packet)
    result = worker._deliver(
        SimpleNamespace(
            command="submit",
            session=session,
            publish=head,
            test=tested["tests"],
            expected_checklist=tested["checklist"],
            completed=tested["completed"],
            adapter=adapter,
            authorize=authorize,
        ),
        folder,
    )
    require(result["delivery"]["delivery_persisted"], "Delivery incomplete")


def run(adapter, secret, args, config, agents):
    name = args.device
    key = config["project_id"], name
    account = next(a["account_id"] for a in agents["agents"] if a["agent_id"] == name)
    if not args.assignment_id:
        with StateStore(args.state_dir).host_lock(*key):
            probe(args, key[0], account)
        return
    args.claim = args.confirm = True
    args.takeover = args.spec.get("takeovers", {}).get(args.assignment_id)
    result = claim.inspect_once(adapter, secret, args, takeover=args.takeover)
    require(
        result["status"] in ("awaiting_confirmation", "already_claimed")
        and result["assignment_id"] == args.assignment_id,
        "No authorized local claim",
    )
    session, folder = supervised.location(args.project_repository, key, args.assignment_id)
    if (folder / "goal.json").exists() and not (folder / "execution.json").exists():
        tid = supervised._read(folder / "goal.json")["thread"]
        with connect(folder, goal_workspace=folder / "work") as server:
            goal = server.call("thread/goal/get", {"threadId": tid})["goal"]
            if not goal or goal["threadId"] != tid or goal["status"] not in ("active", "complete"):
                raise GoalHeld("Held or missing Goal. Keep the lease and review its cause")

    def authorize(packet):
        current = adapter.load_project_config()
        args.authorize(current, adapter.load_agents_registry())
        issue = packet["issue_ref"]
        require(
            current == config
            and packet["assignment_id"] == args.assignment_id
            and packet["preferred_worker_agent_id"] == name,
            "Unapproved packet or project revision",
        )
        if args.takeover is not None:
            verify_takeover(current, adapter.read_events(), packet, args.takeover)
        else:
            require(
                packet == packet_for(current, issue, name, packet.get("rework_of")),
                "Unapproved packet",
            )
        it = adapter.get_issue(issue, allow_closed=False)
        require(all(label["name"] != "stage:blocked" for label in it["labels"]), "Issue blocked")

    if (folder / "tested.json").exists():
        store = StateStore(args.state_dir)
        with store.host_lock(*key), supervised._no_hooks():
            packet = supervised._read(folder / "packet.json")
            _verify_claim(store, key, packet, adapter.read_events())
            replay(adapter, args, packet, folder, session, authorize)
        return
    if not (folder / "execution.json").exists():
        args.action = "execute"
        args.resume_goal = (folder / "goal.json").exists()
        supervised.stage(adapter, secret, args, automatic=authorize)
    args.action = "deliver"
    supervised.stage(adapter, secret, args, automatic=authorize)
