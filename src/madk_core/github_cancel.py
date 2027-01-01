"""Owner-only recovery for superseded, pre-lifecycle GitHub handoffs."""

import argparse
import base64
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from . import historical
from .decisions import _closed
from .device import GhClient
from .errors import MadkError
from .github_adapter import (
    GitHubProjectAdapter, _event_partition_path, _serialize_json_document,
    _validate_id, _validate_unique_event_history,
)
from .leader_status import _ownership
from .leader_transfer import _check_publication
from .models import OwnershipEvent
from .planning import require, validate_plan
from .usage_index.supervised import supervised_reviews

CONFIG = ".madk/project.json"
MUTATION = """
mutation CancelLegacy($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) { commit { oid } }
}
"""


def _owner(client, repo, user, *, private=False):
    meta = client.get_json("/repos/" + repo)
    require(meta["full_name"] == repo and meta["owner"]["type"] == "User"
            and meta["owner"]["login"] == user["login"] == repo.split("/")[0]
            and meta["owner"]["id"] == user["id"] and meta["permissions"]["admin"] is True
            and meta["permissions"]["push"] is True and meta["archived"] is False
            and (not private or (meta["private"] is True and meta["default_branch"] == "main")),
            "personal repository owner required")


def _business(client, request, doc, user):
    repo, number = request["issue_ref"].split("#")
    root = "/repos/" + repo
    pr = client.get_json(f"{root}/pulls/{request['pull_number']}")
    require(pr["number"] == request["pull_number"] and pr["state"] == "closed"
            and pr["merged"] is False and pr["head"]["repo"]["full_name"] == repo
            and pr["head"]["sha"] == request["checkpoint_commit"]
            and pr["head"]["ref"] == doc["branch"], "closed PR checkpoint required")
    branch = "refs/heads/" + doc["branch"]
    refs = client.get_json(root + "/git/matching-refs/heads/" + quote(doc["branch"], safe=""))
    require(isinstance(refs, list) and not any(r["ref"] == branch for r in refs),
            "source branch still present")
    issue = client.get_json(f"{root}/issues/{number}")
    require(issue["number"] == int(number) and "pull_request" not in issue
            and issue["state"] == "open" and {"superseded", "stage:blocked"}
            <= {v["name"] for v in issue["labels"]}, "expected blocked superseded issue")
    return _evidence(client, request, user)


def _evidence(client, request, user):
    repo, number = request["issue_ref"].split("#")
    root = "/repos/" + repo
    evidence = client.get_json(f"{root}/issues/comments/{request['evidence_comment_id']}")
    require(evidence["id"] == request["evidence_comment_id"]
            and evidence["issue_url"] == "https://api.github.com" + root + "/issues/" + number
            and evidence["user"]["id"] == user["id"]
            and request["checkpoint_commit"] in evidence["body"],
            "owner evidence must identify this checkpoint")
    return hashlib.sha256(evidence["body"].encode()).hexdigest()


def _bind(adapter, cfg, registry, events, request):
    created, registration, handoff = historical.history(events, request)
    project = cfg["project_id"]
    key, issue = request["assignment_id"], request["issue_ref"]
    worker, issuer = handoff["actor_id"], created["actor_id"]
    agents = {a["agent_id"]: a for a in registry["agents"]}
    current = cfg["leader"]["agent_id"]
    require(agents[issuer]["status"] == "disabled" and agents[current]["status"] == "enabled"
            and current not in (issuer, worker) and worker != issuer
            and registration["payload"]["account_id"] == agents[worker]["account_id"],
            "legacy issuer or Worker binding changed")
    packet = adapter.get_assignment_packet(issue, key, expected_worker=worker, expected_project=project)
    doc = adapter.get_handoff_report(request["handoff_id"])
    sid = request["stopped_session"]
    _validate_id(sid, "session")
    session = json.loads(adapter.client.get_contents(
        adapter.project_repository, f".madk/sessions/{sid}.json", ref=adapter.project_branch
    ).content)
    require(session["project_id"] == doc["project_id"] == created["project_id"] == project
            and all(session[k] == v for k, v in registration["payload"].items())
            and packet["created_by_leader"] == issuer and packet["assignment_type"] == "active"
            and packet["branch"] == doc["branch"] and packet["points"] == created["payload"]["points"]
            and adapter.delivery_repository(packet, cfg) == issue.split("#")[0]
            and doc["assignment_id"] == key and doc["checkpoint_pushed"] is True
            and "acceptance_checklist" not in doc
            and all(doc[k] == v for k, v in handoff["payload"].items()), "legacy documents changed")
    _check_publication(adapter, issue, "assignment", key, packet)
    _check_publication(adapter, issue, "handoff", request["handoff_id"], doc)
    return doc, [e["event_id"] for e in (created, registration, handoff)]


def _head(client, repo):
    return client.get_json(f"/repos/{repo}/commits/main")["sha"]


def _read(client, repo, revision):
    # The ordinary adapter prefers YAML. Never change a shadowed JSON plan or
    # authorize a cancellation using a shadowed registry, even at readback.
    tree = client.get_json(f"/repos/{repo}/git/trees/{revision}", params={"recursive": "1"})
    require(tree.get("truncated") is False, "incomplete control tree")
    files = {item["path"]: item for item in tree["tree"]}
    for name in ("project", "agents"):
        base = f".madk/{name}"
        row = files.get(base + ".json", {})
        require(base + ".yml" not in files and base + ".yaml" not in files
                and row.get("type") == "blob" and row.get("mode") in ("100644", "100755"),
                "unambiguous regular JSON configuration required")
    return _read_documents(client, repo, revision)


def _read_documents(client, repo, revision):
    adapter = GitHubProjectAdapter(client, repo, project_branch=revision,
                                   config_path=CONFIG, agents_path=".madk/agents.json")
    cfg, registry = adapter.load_project_config(), adapter.load_agents_registry()
    _, manifest, partitions, events = adapter._read_event_state()
    adapter._assert_legacy_source_unchanged(manifest)
    require(manifest["project_id"] == cfg["project_id"] and
            all(e["project_id"] == cfg["project_id"] for e in events), "different project")
    return adapter, cfg, registry, manifest, partitions[-1][0], events


def _project(cfg, registry, events, appended):
    leader = cfg["leader"]["agent_id"]
    _validate_unique_event_history(events)
    keys = {e["payload"]["assignment_id"] for e in appended}
    prefix = events[:-len(appended)]
    require(_closed(events, leader) == _closed(prefix, leader) | keys, "unexpected release")
    pending, matched = supervised_reviews(events)
    previous, old_matches = supervised_reviews(prefix)
    require(keys <= previous and pending == previous - keys
            and matched == old_matches | {e["event_id"] for e in appended},
            "unrelated supervised lease changed")
    view = _ownership(events, cfg["project_id"], leader, registry, len(events))
    require(not any(r["assignment"] in keys for r in view["awaiting_review"]["items"]),
            "review still pending")


def _commit(client, repo, revision, files):
    args = {
        "branch": {"repositoryNameWithOwner": repo, "branchName": "main"},
        "expectedHeadOid": revision,
        "message": {"headline": "Cancel superseded legacy handoffs after owner cleanup"},
        "fileChanges": {"additions": [
            {"path": path, "contents": base64.b64encode(
                _serialize_json_document(value).encode()).decode()}
            for path, value in files.items()
        ]},
    }
    result = client.request_json("POST", "/graphql", payload={
        "query": MUTATION, "variables": {"input": args},
    })
    require(not result.get("errors"), "unknown commit result; verify before retry")
    return result["data"]["createCommitOnBranch"]["commit"]["oid"]


def cancel(client, plan, confirm=None, *, verify=False):
    """One conditional commit, or a read-only replay after an uncertain response."""
    repo, rev, requests = (plan[k] for k in ("repository", "revision", "requests"))
    require(set(plan) == {"repository", "revision", "project_id", "requests"}
            and historical.REPO.fullmatch(repo) and historical.SHA.fullmatch(rev)
            and isinstance(requests, list) and 1 <= len(requests) <= 10
            and len({r["assignment_id"] for r in requests}) == len(requests)
            and len({r["issue_ref"] for r in requests}) == len(requests)
            and not (verify and confirm), "invalid cancellation plan")
    user = client.get_json("/user")
    _owner(client, repo, user, private=True)
    if not verify:
        require(_head(client, repo) == rev, "project moved; use --verify")
    adapter, cfg, registry, manifest, partition, events = _read(client, repo, rev)
    policies = cfg["policies"]
    require(cfg["project_id"] == plan["project_id"] and "lifecycle" not in policies
            and "outcome_control" not in policies and partition["state"] == "open",
            "only unmanaged legacy projects with an open partition")
    updated = deepcopy(cfg)
    rules = updated["policies"]["dispatch"]["outcomes"]
    receipts = []
    for request in requests:
        doc, ids = _bind(adapter, cfg, registry, events, request)
        issue = request["issue_ref"]
        business = issue.split("#")[0]
        _owner(client, business, user)
        require(business != repo and rules[issue]["state"] in ("ready", "blocked", "deferred"),
                "cannot cancel accepted or unrelated work")
        rules[issue]["state"] = "deferred"
        evidence = (_evidence(client, request, user) if verify
                    else _business(client, request, doc, user))
        receipts.append(dict(request, source_events=ids, owner_id=user["id"],
                             source_revision=rev, reason=historical.REASON,
                             evidence_sha256=evidence))
    validate_plan(updated["policies"]["dispatch"])
    path = _event_partition_path(partition["partition_id"])
    if not verify:
        digest = hashlib.sha256(json.dumps([plan, receipts], sort_keys=True).encode()).hexdigest()
        appended = [OwnershipEvent.create(
            project_id=cfg["project_id"], event_type="lease.released",
            aggregate_type="execution_lease", aggregate_id="cancel-" + row["assignment_id"],
            actor_id="github-owner." + user["login"], payload=row,
            idempotency_key="lease.released:" + row["assignment_id"],
            expected_revision=len(events) + i,
        ).to_dict() for i, row in enumerate(receipts)]
        _project(updated, registry, events + appended, appended)
        part = dict(partition, events=partition["events"] + appended)
        require(len(_serialize_json_document(part).encode()) <= manifest["partition_size_limit_bytes"],
                "not enough room in the active partition")
        require(_head(client, repo) == rev, "changed during review")
        if confirm is None:
            return {"status": "preview", "count": len(requests), "confirm": digest}
        require(confirm == digest, "confirmation mismatch")
        current = client.get_json("/user")
        require(current["id"] == user["id"], "account changed")
        _owner(client, repo, current, private=True)
        result = _commit(client, repo, rev, {path: part, CONFIG: updated})
    else:
        result = _head(client, repo)
    require(historical.SHA.fullmatch(result), "missing commit")
    commit = client.get_json(f"/repos/{repo}/commits/{result}")
    require(commit["sha"] == result and [p["sha"] for p in commit["parents"]] == [rev]
            and commit["author"]["id"] == user["id"]
            and {f["filename"] for f in commit["files"]} == {CONFIG, path}
            and all(f["status"] == "modified" for f in commit["files"]),
            "unexpected commit or author")
    _, after_cfg, agents, after_manifest, after_part, after = _read(client, repo, result)
    tail = after[len(events):]
    require(after[:len(events)] == events and len(tail) == len(requests) and after_cfg == updated
            and agents == registry and after_manifest == manifest
            and after_part == dict(partition, events=partition["events"] + tail),
            "unexpected readback")
    for e, receipt in zip(tail, receipts):
        require(e["payload"] == receipt, "wrong cancellation receipt")
    _project(after_cfg, agents, after, tail)
    require(_head(client, repo) == result, "post-commit divergence")
    return {"status": "verified", "revision": result, "event_count": len(after),
            "released": [e["payload"]["issue_ref"] for e in tail]}


class _PinnedReads(GhClient):
    """Memoize immutable blobs in memory for one CLI invocation only."""

    @lru_cache(maxsize=64)
    def _pinned(self, repository, path, ref):
        return super().get_contents(repository, path, ref=ref)

    def get_contents(self, repository, path, *, ref=None):
        if ref and historical.SHA.fullmatch(ref):
            return self._pinned(repository, path, ref)
        return super().get_contents(repository, path, ref=ref)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("plan", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--confirm", help="explicitly approve this exact preview digest")
    mode.add_argument("--verify", action="store_true", help="only read back the direct successor")
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        print(json.dumps(cancel(_PinnedReads(), plan, args.confirm, verify=args.verify)))
    except (MadkError, KeyError, IndexError, TypeError, ValueError, AttributeError, OSError) as exc:
        parser.error(f"Cancellation not verified ({type(exc).__name__}). "
                     "If a write was attempted, use --verify before any retry.")


if __name__ == "__main__":
    main()
