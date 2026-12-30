"""Opt-in, read-only review of Goal receipts in one private management repository."""

import argparse
import json
import re
from collections import defaultdict
from urllib.parse import quote

from .. import delivery, lifecycle
from ..control import project_state
from ..decisions import _closed
from ..device import GhClient, resilient_reads
from ..errors import MadkError
from ..github_adapter import GitHubProjectAdapter, _validate_unique_event_history
from ..issue_ref import issue_key
from ..leader_transfer import verify_review_packet
from ..overview.business import _REPO
from ..overview.evidence import _report
from ..overview.github import _packets
from ..overview.trace import _unique
from ..usage_index.supervised import supervised_reviews
from .outcomes import _amount, _check

_TOKEN = re.compile(r"Codex turn tokens \(input \+ output\): (unknown|0|[1-9][0-9]{0,15})")
_GOAL = re.compile(r"Goal turns [1-9][0-9]* evidence ([a-f0-9]{64})")


def _usage(lines, seen):
    """Only pair the two supervised markers. A plain turn is not a Goal."""
    tokens = []
    goals = []
    for line in lines:
        if line.strip().startswith("Codex turn tokens"):
            match = _TOKEN.fullmatch(line)
            _check(match)
            tokens.append(match[1])
        elif line.strip().startswith("Goal turns"):
            match = _GOAL.fullmatch(line)
            _check(match)
            goals.append(match[1])
    _check(len(tokens) <= 1 and len(goals) <= 1)
    if not goals:
        return None
    _check(goals[0] not in seen)
    seen.add(goals[0])
    if not tokens or tokens[0] == "unknown":
        return None
    value = int(tokens[0])
    _check(_amount(value))
    return value


def _identity(client, repo):
    root = f"/repos/{repo}"
    meta = client.get_json(root)
    _check(
        meta["private"] is True
        and meta["visibility"] == "private"
        and meta["full_name"] == repo
        and meta["permissions"]["admin"] is True
        and type(meta["id"]) is int
        and meta["id"] > 0
    )
    branch = meta["default_branch"]
    ref = client.get_json(root + "/git/ref/heads/" + quote(branch, safe="/"))
    obj = ref["object"]
    _check(
        ref["ref"] == "refs/heads/" + branch
        and obj["type"] == "commit"
        and re.fullmatch("[0-9a-f]{40}", obj["sha"])
    )
    return meta["id"], branch, obj["sha"]


def _check_yaml(text):
    import yaml

    class UniqueLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            mapping = super().construct_mapping(node, deep=deep)
            _check(len(mapping) == len(node.value))
            return mapping

    try:
        yaml.load(text, Loader=UniqueLoader)
    except yaml.YAMLError:
        raise ValueError from None


class _Pinned:
    """Expose only the management documents needed for this invocation."""

    def __init__(self, client, repo, revision):
        self.client, self.repo, self.revision = client, repo, revision
        self.reports = {}

    def get_json(self, path, *, params):
        _check(
            path == f"/repos/{self.repo}/contents/.madk/assignments"
            and params == {"ref": self.revision}
        )
        return self.client.get_json(path, params=params)

    def get_contents(self, repository, path, *, ref):
        _check(
            repository == self.repo
            and ref == self.revision
            and re.fullmatch(
                r"\.madk/(?:project\.(?:json|ya?ml)|events/(?:manifest\.json|events\.jsonl|"
                r"partitions/[A-Za-z0-9_-]+\.json)|(?:assignments|deliveries|handoffs)/"
                r"[A-Za-z0-9][A-Za-z0-9_.-]*\.json)",
                path,
            )
        )
        blob = self.client.get_contents(repository, path, ref=ref)
        if path.endswith((".yml", ".yaml")):
            _check_yaml(blob.content)
        elif path.endswith(".jsonl"):
            for line in blob.content.splitlines():
                if line.strip():
                    json.loads(line, object_pairs_hook=_unique)
        else:
            doc = json.loads(blob.content, object_pairs_hook=_unique)
            if path.startswith((".madk/deliveries/", ".madk/handoffs/")):
                self.reports[path] = doc
        return blob


def _history(config, packets, events):
    """Replay in event order. Reassignment needs the preceding release, not a later one."""
    leader = config["leader"]["agent_id"]
    project = config["project_id"]
    _validate_unique_event_history(events)
    closed = _closed(events, leader)
    _, matched = supervised_reviews(events)
    sessions, starts, proofs, released = {}, {}, {}, set()
    histories = defaultdict(list)
    for pos, event in enumerate(events):
        key, kind, data = event["aggregate_id"], event["event_type"], event["payload"]
        _check(event["project_id"] == project)
        if kind == "session.registered":
            _check(
                event["aggregate_type"] == "session"
                and data["session_id"] == key
                and key not in sessions
                and data["agent_id"] == event["actor_id"]
            )
            sessions[key] = data["agent_id"]
        elif kind == "lease.released":
            _check(event["event_id"] in matched)
            released.add(data["assignment_id"])
        elif kind.startswith("assignment.") or event["aggregate_type"] == "assignment":
            _check(event["aggregate_type"] == "assignment")
            packet = packets[key]
            worker = packet["preferred_worker_agent_id"]
            issue = packet["issue_ref"]
            history = histories[issue_key(issue)]
            if kind == "assignment.created":
                _check(
                    key not in starts
                    and event["actor_id"] == packet["created_by_leader"] == leader
                    and worker != leader
                    and packet["assignment_type"] == "active"
                    and event["idempotency_key"] == f"assignment:{key}:published"
                    and data["baseline"] == config["policies"]["lifecycle"]["baseline"]
                    and all(
                        data[k] == packet[k]
                        for k in (
                            "issue_ref",
                            "branch",
                            "preferred_worker_agent_id",
                            "points",
                            "assignment_type",
                        )
                    )
                    and all(
                        data.get(k) == packet.get(k) for k in ("delivery_repository", "rework_of")
                    )
                )
                if history:
                    _check(history[-1]["aggregate_id"] in released)
                delivery.predecessor(history, event)
                if packet.get("rework_of"):
                    lifecycle.check_attempt(config, packet, events[:pos], closed=released)
                else:
                    verify_review_packet(config, events[: pos + 1] if history else (), packet)
                starts[key] = event
            else:
                _check(
                    kind in ("assignment.delivered", "assignment.handed_off")
                    and key in starts
                    and key not in proofs
                    and sessions[data["from_session_id"]] == event["actor_id"] == worker
                    and data["branch"] == packet["branch"]
                    and data["issue_ref"] == issue
                )
                proofs[key] = event
            history.append(event)
    _check(starts.keys() == packets.keys() and released == closed)
    return starts, proofs, released


def _attempt(adapter, cfg, packet, proof, released, seen):
    key, issue = packet["assignment_id"], packet["issue_ref"]
    review = lifecycle.review_for(cfg, key)
    if not proof:
        _check(not review)
        return "open", None
    payload = proof["payload"]
    handoff = proof["event_type"] == "assignment.handed_off"
    evidence = {
        "kind": "handoff" if handoff else "delivery",
        "repository": adapter.delivery_repository(packet, cfg),
        "checkpoint": payload["checkpoint_commit"],
    }
    _check(_report(adapter, packet, payload, evidence, {}) == "matched")
    path = "handoffs/" + payload["handoff_id"] if handoff else "deliveries/" + key
    report = adapter.client.reports[f".madk/{path}.json"]
    delivery.require_clean(report, packet, transfer=handoff)
    tokens = _usage(report["completed"], seen)
    if handoff:
        _check(not review)
        return "handoff", tokens
    _check(evidence["pull"] and payload["assignment_id"] == key)
    if not review:
        return "delivered", tokens
    decisions = review["decisions"]
    criteria = cfg["policies"]["outcome_control"]["tasks"][issue]["criteria"]
    _check(
        key in released
        and review["kind"] == "delivery"
        and review["issue"] == issue
        and [d["id"] for d in decisions] == [c["id"] for c in criteria]
        and decisions
        and all(
            d["sha"] == evidence["checkpoint"] and d["result"] in ("accepted", "rejected")
            for d in decisions
        )
    )
    rejected = any(d["result"] == "rejected" for d in decisions)
    _check(rejected == (key in cfg["policies"]["lifecycle"]["feedback"]))
    return ("rejected" if rejected else "accepted"), tokens


def _rollup(rows):
    known = [r["tokens"] for r in rows if r["tokens"] is not None]
    _check(_amount(sum(known)))
    return {
        "attempts": len(rows),
        "measured": len(known),
        "reported_tokens": sum(known) if known or not rows else None,
    }


def _review(adapter, project, summary):
    cfg = adapter.load_project_config()
    _check(cfg["project_id"] == project)
    policies = cfg["policies"]
    lifecycle.validate(policies)
    state = project_state(policies)["items"]
    events = adapter.read_events()
    packets = _packets(adapter, cfg)
    starts, proofs, released = _history(cfg, packets, events)
    seen = set()
    groups = defaultdict(list)
    for key in starts:
        packet = packets[key]
        issue = packet["issue_ref"]
        status, tokens = _attempt(adapter, cfg, packet, proofs.get(key), released, seen)
        groups[issue].append(
            {
                "stage": "rework" if lifecycle.revision_source(cfg, packet) else "execution",
                "status": status,
                "tokens": tokens,
                "released": key in released,
            }
        )
    totals = {"accepted": [], "pending": []}
    outcomes = []
    for issue, rows in groups.items():
        accepted = rows[-1]["status"] == "accepted"
        _check(not any(r["status"] == "accepted" for r in rows[:-1]))
        _check(
            accepted == state[issue]["complete"]
            and accepted == (policies["dispatch"]["outcomes"][issue]["state"] == "accepted")
        )
        totals["accepted" if accepted else "pending"].extend(rows)
        outcomes.append(
            {
                "issue": f"issue-{len(outcomes) + 1}",
                "accepted": accepted,
                "rows": rows,
                **_rollup(rows),
            }
        )
    _check(all(not item["complete"] or issue in groups for issue, item in state.items()))
    result = {
        "version": 1,
        "source": "receipt",
        "outcome_count": len(outcomes),
        "accepted": _rollup(totals["accepted"]),
        "pending": _rollup(totals["pending"]),
    }
    if not summary:
        result["outcomes"] = outcomes
    return result


def review(client, repository, project, *, enabled=False, summary=False, revision=None):
    if enabled is not True:
        return {"status": "disabled"}
    _check(_REPO.fullmatch(repository) and project)
    identity = _identity(client, repository)
    head = identity[2]
    _check(revision is None or revision == head)
    pinned = _Pinned(client, repository, head)
    adapter = GitHubProjectAdapter(pinned, repository, project_branch=head)
    result = _review(adapter, project, summary)
    _check(_identity(client, repository) == identity)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--enable", action="store_true")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--revision")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    try:
        with resilient_reads():
            result = review(
                GhClient(background=True),
                args.repository,
                args.project,
                enabled=args.enable,
                summary=args.summary,
                revision=args.revision,
            )
    except (
        MadkError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        OSError,
        OverflowError,
        RuntimeError,
        ImportError,
    ):
        parser.error("Cannot verify management access, project revision or Goal evidence")
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
