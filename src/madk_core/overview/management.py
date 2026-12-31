"""Terminal-confirmed project administration. Unconfirmed proposals have no write authority."""

import base64
import json
import re
import secrets
from datetime import UTC, datetime
from threading import Lock
from time import monotonic

from ..codex_session.control import ACTIONS
from ..github_adapter import GitHubProjectAdapter
from ..global_registry import GlobalRegistry
from ..leader_status import _attach_quota
from ..registry_sync.projection import utc_time

_CONFIG = ".madk/project.json"
_MUTATION = """
mutation WorkbenchDispatch($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) { commit { oid } }
}
"""


def _require(value):
    if not value:
        raise ValueError("Unverified management request")


def _expired(request, authorized, deadline):
    return (
        not authorized()
        or monotonic() >= deadline
        or (
            request["action"] == "quota"
            and request["reset_at"] <= utc_time(datetime.now(UTC).isoformat())
        )
    )


def _dispatch(client, adapter, revision, paused, request_id, allowed):
    """An atomic HEAD precondition covers both the registry and project config."""
    repo = adapter.project_repository
    config = adapter.load_project_config()
    original = client.get_contents(repo, _CONFIG, ref=revision)
    _require(json.loads(original.content) == config)
    dispatch = config["policies"]["dispatch"]
    _require(dispatch.get("paused") is (not paused))
    dispatch["paused"] = paused
    contents = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
    action = "Pause" if paused else "Resume"
    payload = {
        "branch": {"repositoryNameWithOwner": repo, "branchName": "main"},
        "expectedHeadOid": revision,
        "message": {"headline": f"{action} dispatch via workbench ({request_id})"},
        "fileChanges": {
            "additions": [{"path": _CONFIG, "contents": base64.b64encode(contents).decode("ascii")}]
        },
    }
    _require(allowed())
    response = client.post_json("/graphql", {"query": _MUTATION, "variables": {"input": payload}})
    _require(not response.get("errors"))
    oid = response["data"]["createCommitOnBranch"]["commit"]["oid"]
    _require(re.fullmatch("[a-f0-9]{40}", oid))
    check = GitHubProjectAdapter(client, repo, project_branch=oid)
    _require(check.load_project_config() == config)
    return oid


class Management:
    def __init__(self, client, repository, credential, audit_path, registry=None, *, control=None):
        _require(credential)
        self.client = client
        self.repository = repository
        self.credential = credential
        self.audit_path = audit_path
        self.registry = registry
        self.control = control
        self.lock = Lock()
        self.pending = None
        self.receipt = None

    def _verify(self, snapshot):
        revision = snapshot["revision"]
        adapter = GitHubProjectAdapter(self.client, self.repository, project_branch=revision)
        identity = adapter.check_identity(self.credential, snapshot["leader"])
        _require(identity["is_leader"] and identity["project_id"] == snapshot["project_id"])
        root = f"/repos/{self.repository}"
        _require(self.client.get_json(root)["default_branch"] == "main")
        _require(self.client.get_json(root + "/commits/main")["sha"] == revision)
        return adapter

    def authorize(self, snapshot):
        adapter = self._verify(snapshot)
        return {a["agent_id"]: a["account_id"] for a in adapter.load_agents_registry()["agents"]}

    def project(self, result, accounts):
        if self.registry:
            workers = [{"worker": w["agent_id"]} for w in result["workers"]]
            agents = [{"agent_id": k, "account_id": v} for k, v in accounts.items()]
            _attach_quota(workers, agents, self.registry)
            result["workers"] = [
                dict(
                    row,
                    quota_remaining_percent=reading["quota"].get("remaining_percent", "unknown"),
                    quota=reading["quota"],
                )
                for row, reading in zip(result["workers"], workers, strict=True)
            ]
        with self.lock:
            self._expire()
            result["management"] = {"quota": bool(self.registry), "receipt": self.receipt}
            if self.control:
                result["management"]["control"] = self.control.view(result)

    def _expire(self):
        if self.pending and _expired(*self.pending):
            self.pending = None
            self.receipt = dict(self.receipt, status="expired")

    def propose(self, snapshot, body, authorized):
        if (
            not snapshot
            or not isinstance(body, dict)
            or body.get("revision") != snapshot["revision"]
        ):
            return None
        action = body.get("action")
        if action in ("pause", "resume"):
            if set(body) != {"revision", "action"} or snapshot["paused"] is not (
                action == "resume"
            ):
                return None
        elif action == "quota" and self.registry:
            if set(body) != {"revision", "action", "agent", "remaining", "reset_at"}:
                return None
            if not any(
                w["agent_id"] == body["agent"] and w["membership"] == "enabled"
                for w in snapshot["workers"]
            ):
                return None
            if type(body["remaining"]) is not int or not 0 <= body["remaining"] <= 100:
                return None
            try:
                body["reset_at"] = utc_time(body["reset_at"])
                if body["reset_at"] <= utc_time(datetime.now(UTC).isoformat()):
                    return None
            except (TypeError, ValueError, OverflowError):
                return None
        elif action not in ACTIONS or not self.control:
            return None
        with self.lock:
            self._expire()
            if self.pending:
                return None
            if not authorized():
                return None
            if action in ACTIONS:
                if not self.control.accepts(snapshot, body):
                    return None
                body = dict(body, **self.control.describe())
            request_id = secrets.token_hex(8)
            request = dict(
                body,
                project=snapshot["project_id"],
                leader=snapshot["leader"],
                request_id=request_id,
            )
            self.pending = (request, authorized, monotonic() + 120)
            self.receipt = {"request_id": request_id, "action": action, "status": "pending"}
            return self.receipt.copy()

    def _audit(self, request, state, evidence=None):
        entry = dict(request, state=state, at=datetime.now(UTC).isoformat(), evidence=evidence)
        entry.pop("message", None)
        entry.pop("ticket", None)
        if self.audit_path.is_symlink():
            raise ValueError
        with self.audit_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry, allow_nan=False) + "\n")

    def apply(self, confirm):
        with self.lock:
            self._expire()
            pending = self.pending
            if not pending:
                return False
            request, authorized, deadline = pending
        approved = confirm(request.copy())
        with self.lock:
            if pending is not self.pending:
                return False
            self._expire()
            if not self.pending:
                return False
            self.pending = None
            if not approved:
                self.receipt = dict(self.receipt, status="cancelled")
                return False
            snapshot = dict(request, project_id=request["project"])
            try:
                self._audit(request, "confirmed")
                adapter = self._verify(snapshot)
                if request["action"] in ACTIONS:
                    status, evidence = self.control.execute(request, lambda: not _expired(*pending))
                    self._audit(request, status, evidence)
                    self.receipt = dict(self.receipt, status=status, evidence=evidence)
                    return True
                if request["action"] == "quota":
                    agents = adapter.load_agents_registry()["agents"]
                    agent = next(
                        a
                        for a in agents
                        if a["agent_id"] == request["agent"] and a["status"] == "enabled"
                    )
                    registry = GlobalRegistry(self.registry)
                    _require(registry.read("account")[agent["account_id"]]["status"] == "active")
                    if _expired(*pending):
                        self.receipt = dict(self.receipt, status="expired")
                        return False
                    evidence = registry.record_quota(
                        account_id=agent["account_id"],
                        remaining=request["remaining"],
                        reset_at=request["reset_at"],
                        source="workbench-manual",
                        project_id=request["project"],
                        session_id="workbench-" + request["request_id"],
                    )
                    _require(evidence in registry.read("quota"))
                else:
                    _require(authorized() and monotonic() < deadline)
                    evidence = _dispatch(
                        self.client,
                        adapter,
                        request["revision"],
                        request["action"] == "pause",
                        request["request_id"],
                        lambda: authorized() and monotonic() < deadline,
                    )
                self._audit(request, "verified", evidence)
            except Exception:  # noqa: BLE001 - ambiguous network outcomes must never retry
                if request["action"] in ACTIONS:
                    self.control.uncertain = True
                    try:
                        self._audit(request, "unverified")
                    except OSError:
                        pass
                self.receipt = dict(self.receipt, status="unverified")
                return False
            self.receipt = dict(self.receipt, status="verified", evidence=evidence)
            return True
