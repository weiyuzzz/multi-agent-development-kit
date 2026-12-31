"""Evidence shared by supervised submit and independent Leader verification."""

import hashlib
import json
import re

from .errors import ConflictError, PolicyViolation
from .issue_ref import validate_issue_ref
from .models import OwnershipEvent, validate_checklist


def _require(condition, message):
    if not condition:
        raise PolicyViolation(message)


def _business(adapter, packet):
    repo = adapter.delivery_repository(packet)
    _require(all(part not in {".", ".."} for part in repo.split("/")), "Invalid repository")
    meta = adapter.client.get_json(f"/repos/{repo}")
    _require(
        isinstance(meta, dict)
        and meta.get("full_name") == repo
        and meta.get("default_branch")
        and packet["branch"] != meta["default_branch"],
        "Repository mismatch or default branch",
    )
    return repo, meta["default_branch"]


def _pulls(adapter, repo, branch):
    path = f"/repos/{repo}/pulls"
    matches = adapter.client.get_json(
        path, params={"state": "all", "head": repo.split("/")[0] + ":" + branch}
    )
    _require(isinstance(matches, list) and len(matches) <= 1, "Ambiguous PR history")
    return matches


def _pull(adapter, repo, branch, base, head, title, body, *, create=False, review_issue_state=None):
    path = f"/repos/{repo}/pulls"
    matches = _pulls(adapter, repo, branch)
    if matches:
        pr = matches[0]
    elif create:
        pr = adapter.client.post_json(
            path, {"head": branch, "base": base, "title": title, "body": body}
        )
    else:
        return None
    _require(
        isinstance(pr, dict)
        and isinstance(pr.get("head"), dict)
        and isinstance(pr["head"].get("repo"), dict)
        and isinstance(pr.get("base"), dict),
        "Incomplete PR response",
    )
    # Only Leader review of a persisted delivery can use a closed, merged PR.
    # GitHub's list endpoint supplies merged_at without the detail endpoint's merged flag.
    merged = pr.get("state") == "closed" and (
        pr.get("merged") is True or ("merged" not in pr and _text(pr.get("merged_at")))
    )
    if review_issue_state == "closed":
        _require(merged, "Closed Issue requires a merged PR")
    open_pr = pr.get("state") == "open" and not pr.get("merged_at") and not pr.get("merged")
    _require(
        _text(pr.get("html_url"))
        and (open_pr or (review_issue_state is not None and merged))
        and pr["head"].get("sha") == head
        and pr["head"].get("ref") == branch
        and pr["head"]["repo"].get("full_name") == repo
        and pr["base"].get("ref") == base
        and pr.get("body") == body
        and pr.get("title") == title,
        "Branch already has a different or ineligible PR. Ask the Leader to review.",
    )
    return pr["html_url"]


def pr_text(report):
    if "handoff_id" not in report:
        report = {k: report[k] for k in _FIELDS}
        report["tests_run"] = [
            {"command": t["command"], "result": t["result"]} for t in report["tests_run"]
        ]
    issue = report["issue_ref"]
    body = (
        f"Closes {issue}\n\n~~~json\n" + json.dumps(report, ensure_ascii=False, indent=2) + "\n~~~"
    )
    return "Deliver " + issue, body


# Preserve the original submit PR formatting even after sorted JSON storage.
_FIELDS = (
    "schema_version",
    "assignment_id",
    "project_id",
    "issue_ref",
    "from_session_id",
    "branch",
    "checkpoint_commit",
    "changed_files",
    "completed",
    "tests_run",
)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _validate(doc, key):
    _require(
        isinstance(doc, dict) and set(doc) - {
            "acceptance_checklist", "remaining", "blockers"
        } == {*_FIELDS, "base", "pr_url"},
        "Incomplete delivery report",
    )
    _require(
        all(_text(doc[k]) for k in (*_FIELDS[:7], "base", "pr_url"))
        and doc["schema_version"] == "1.0"
        and doc["assignment_id"] == key
        and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", doc["checkpoint_commit"]),
        "Invalid delivery identity or checkpoint",
    )
    if "acceptance_checklist" in doc:
        validate_checklist(doc["acceptance_checklist"])
    for field in ("remaining", "blockers"):
        if field in doc:
            values = doc[field]
            _require(isinstance(values, list) and all(map(_text, values)), f"Invalid {field}")
    validate_issue_ref(doc["issue_ref"])
    for field in ("changed_files", "completed", "tests_run"):
        values = doc[field]
        _require(isinstance(values, list) and values, f"Missing {field}")
        for value in values:
            if field == "tests_run":
                _require(
                    isinstance(value, dict)
                    and set(value) == {"command", "result"}
                    and all(map(_text, value.values())),
                    "Incomplete test evidence",
                )
            else:
                _require(_text(value), f"Invalid {field}")


# Stable command vocabulary for both Worker reports and cross-platform Leader replay.
PYTEST_CONFIGS = (
    "pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini",
    "pyproject.toml", "tox.ini", "setup.cfg",
)
PYTEST_ARGS = (
    "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir=.", "--confcutdir=.", "-c",
)
_PYTEST_COMMANDS = {
    " ".join(("python", *PYTEST_ARGS, config))
    for config in (*PYTEST_CONFIGS, "nul", "/dev/null")
}


def _suite(command):
    # Only the exact invocations supported by the supervised runner are equivalent.
    if command in _PYTEST_COMMANDS:
        return "python -m pytest -q"
    return {
        "python -B -m pytest -q -p no:cacheprovider": "python -m pytest -q",
        "pytest -q": "python -m pytest -q",
        "python -B -m unittest -v": "python -m unittest",
        "python -m unittest -v": "python -m unittest",
    }.get(command, command)


def require_clean(report, packet, *, transfer=False):
    """Check evidence before release. Caller independently verifies the remote checkpoint."""
    for field in ("completed", "changed_files", "remaining", "blockers"):
        values = report.get(field)
        _require(
            isinstance(values, list) and all(map(_text, values))
            and (values or field in ("remaining", "blockers")),
            f"Incomplete Handoff: supply {field}",
        )
    tests = report.get("tests_run")
    _require(isinstance(tests, list) and tests, "Missing passing test evidence")
    passed = set()
    for test in tests:
        _require(
            isinstance(test, dict) and _text(test.get("command")) and _text(test.get("result"))
            and re.fullmatch(r"(?:[1-9][0-9]* )?passed", test["result"].strip(), re.IGNORECASE),
            "Tests must pass. Report passed or N passed for each command",
        )
        passed.add(_suite(test["command"]))
    for command in packet.get("tests", []):
        _require(_suite(command) in passed, f"Missing passing evidence for {command}")
    rows = report.get("acceptance_checklist")
    _require(rows, "Supply acceptance_checklist from the original Packet and verify passes")
    validate_checklist(rows, packet)
    if transfer:
        _require(
            all(row["passes"] for row in rows) or report["remaining"],
            "Describe remaining work for unchecked acceptance items",
        )
    else:
        _require(all(row["passes"] for row in rows), "Confirm passes for every acceptance item")
        _require(not report["remaining"] and not report["blockers"], "Resolve remaining work and blockers")


def _same_delivery_target(old, following):
    source, target = old["payload"], following["payload"]
    issue = source.get("issue_ref", "")
    default = issue.split("#")[0]
    origin = source.get("delivery_repository", default)
    repo = target.get("delivery_repository", default)
    return (
        issue == target.get("issue_ref")
        and _text(origin) and _text(repo)
        and origin.casefold() == repo.casefold()
    )


def predecessor(history, created):
    """Validate same-branch transfers and explicitly linked, reviewed rework."""
    # Each pair closes one attempt. Only the last transition determines whether
    # the current Worker must take over a checkpoint on the existing branch.
    if (history[0] if history else created)["payload"].get("rework_of"):
        raise ConflictError("Missing rejected attempt")
    if len(history) % 2:
        raise ConflictError("An Active assignment requires a completed handoff before replacement")
    previous = None
    for index in range(0, len(history), 2):
        old, end = history[index : index + 2]
        following = history[index + 2] if index + 2 < len(history) else created
        source, fields, target = old["payload"], end["payload"], following["payload"]
        if not _same_delivery_target(old, following):
            raise ConflictError("Transfer cannot change delivery repository")
        if not (
            old["event_type"] == following["event_type"] == "assignment.created"
            and old["aggregate_id"] == end["aggregate_id"] != following["aggregate_id"]
            and old["project_id"] == end["project_id"] == following["project_id"]
            and old["actor_id"] == following["actor_id"]
            and source.get("assignment_type") == target.get("assignment_type") == "active"
            and source.get("preferred_worker_agent_id") == end["actor_id"]
            and source.get("branch") == fields.get("branch")
            and source.get("issue_ref") == fields.get("issue_ref")
            and source.get("baseline") == target.get("baseline")
        ):
            raise ConflictError("Inconsistent assignment history")
        if end["event_type"] == "assignment.delivered":
            if not (
                target.get("rework_of") == old["aggregate_id"]
                and source["branch"] != target["branch"]
                and source.get("baseline")
            ):
                raise ConflictError("Expected a reviewed rework assignment")
            previous = None
            continue
        if not (
            end["event_type"] == "assignment.handed_off"
            and "rework_of" not in target
            and end["actor_id"] != target.get("preferred_worker_agent_id")
            and source.get("branch") == target.get("branch")
            and fields.get("handoff_id")
            and re.fullmatch(
                r"[a-f0-9]{40}(?:[a-f0-9]{24})?", fields.get("checkpoint_commit") or ""
            )
        ):
            raise ConflictError("Expected an Active transfer on the handed-off branch")
        previous = end
    return previous


def guard_transition(event, events):
    if event["event_type"] not in {"assignment.created", "assignment.handed_off"}:
        return
    issue = event["payload"]["issue_ref"]
    history = [
        e
        for e in events
        if e["aggregate_type"] == "assignment" and e["payload"].get("issue_ref") == issue
    ]
    if event["event_type"] == "assignment.created":
        predecessor(history, event)
    elif (
        not history
        or history[-1]["event_type"] != "assignment.created"
        or history[-1]["aggregate_id"] != event["aggregate_id"]
    ):
        raise ConflictError("Only the current assignment can hand off")
    else:
        predecessor(history[:-1], history[-1])


def _verify_predecessor(adapter, event, doc):
    fields = event["payload"]
    report = adapter.get_handoff_report(fields["handoff_id"])
    if (
        report["assignment_id"] != event["aggregate_id"]
        or report["from_session_id"] == doc["from_session_id"]
        or any(report[k] != doc[k] for k in ("project_id", "issue_ref", "branch"))
        or any(report[k] != fields.get(k) for k in ("checkpoint_commit", "from_session_id"))
    ):
        raise ConflictError("Inconsistent predecessor handoff")
    checkpoint = report["checkpoint_commit"]
    final = doc["checkpoint_commit"]
    previous = adapter.get_assignment_packet(doc["issue_ref"], report["assignment_id"])
    current = adapter.get_assignment_packet(doc["issue_ref"], doc["assignment_id"])
    repo = adapter.delivery_repository(previous)
    _require(repo.casefold() == adapter.delivery_repository(current).casefold(),
             "Transfer cannot change delivery repository")
    tip, status = adapter._verify_checkpoint_branch_ancestry(repo, doc["branch"], checkpoint)
    _require(
        tip == final and status == ("identical" if checkpoint == final else "behind"),
        "Handoff checkpoint must be an ancestor of the final commit",
    )


def _history(adapter, events, doc, worker, leader, payload):
    key, sid, issue = doc["assignment_id"], doc["from_session_id"], doc["issue_ref"]
    registrations = [
        e for e in events if e["aggregate_type"] == "session" and e["aggregate_id"] == sid
    ]
    _require(
        len(registrations) == 1
        and registrations[0]["event_type"] == "session.registered"
        and registrations[0]["project_id"] == doc["project_id"]
        and registrations[0]["actor_id"] == worker["agent_id"],
        "Missing or uncertain Session",
    )
    binding = registrations[0]["payload"]
    kind = binding.get("github_identity_type")
    _require(
        kind in ("user", "installation")
        and worker.get(f"github_{kind}_id")
        and worker[f"github_{kind}_id"] == binding.get("github_identity_id"),
        "Session identity changed",
    )
    session = adapter._load_session_for_actor(
        sid,
        project_id=doc["project_id"],
        actor={
            **worker,
            "authenticated_identity_type": kind,
            "authenticated_identity_id": binding["github_identity_id"],
        },
    )
    _require(
        all(
            binding.get(k) == session[k]
            for k in (
                "session_id",
                "agent_id",
                "account_id",
                "github_identity_type",
                "github_identity_id",
            )
        )
        and session.get("status", "active") == "active",
        "Inconsistent Session registration",
    )

    history = [
        e
        for e in events
        if (
            e["aggregate_type"] == "assignment"
            and (e["aggregate_id"] == key or e["payload"].get("issue_ref") == issue)
            or e["aggregate_type"] == "execution_lease"
            and e["payload"].get("assignment_id") == key
        )
    ]
    start = next((i for i, e in enumerate(history) if e["aggregate_id"] == key), None)
    _require(start is not None, "Missing assignment")
    previous = predecessor(history[:start], history[start])
    if previous:
        _verify_predecessor(adapter, previous, doc)
    current = history[start:]
    created = current[0]
    _require(
        created["event_type"] == "assignment.created"
        and all(e["project_id"] == doc["project_id"] for e in current)
        and created["actor_id"] == leader
        and created["payload"].get("assignment_type") == "active"
        and created["payload"].get("preferred_worker_agent_id") == worker["agent_id"]
        and created["payload"].get("branch") == doc["branch"]
        and created["payload"].get("issue_ref") == issue,
        "Invalid Active ownership",
    )
    transfer = "handoff_id" in payload
    kind = "assignment.handed_off" if transfer else "assignment.delivered"
    expected = [
        (kind, "assignment", key, worker["agent_id"], payload),
        (
            "lease.released",
            "execution_lease",
            ("handoff-" if transfer else "delivery-") + key,
            leader,
            dict(payload, assignment_id=key, reason="handoff" if transfer else "pr_created",
                 stopped_session=sid),
        ),
    ]
    if len(current) > 3:
        raise ConflictError("New ownership events after delivery")
    for e, spec in zip(current[1:], expected, strict=False):
        expected_key = (f"handoff:{payload['handoff_id']}:recorded"
                        if transfer and spec[0] == kind else f"{spec[0]}:{key}")
        if (
            tuple(
                e[k]
                for k in ("event_type", "aggregate_type", "aggregate_id", "actor_id", "payload")
            )
            != spec
            or e["idempotency_key"] != expected_key
        ):
            raise ConflictError("Stale ownership or conflicting delivery")
    return len(current) - 1, expected


def release_handoff(adapter, handoff_id, credential, stopped_session, checkpoint):
    """Record an explicit Leader attestation. A handoff alone never frees capacity."""
    adapter.require_private_project()
    actor, registry = adapter._authenticate_actor(credential)
    config = adapter.load_project_config()
    leader = config["leader"]["agent_id"]
    _require(actor["agent_id"] == leader, "Only the current Leader can release")
    doc = adapter.get_handoff_report(handoff_id)
    key, issue = doc["assignment_id"], doc["issue_ref"]
    packet = adapter.get_assignment_packet(issue, key)
    worker = adapter._registered_agent(registry, packet.get("preferred_worker_agent_id"))
    _require(
        packet["project_id"] == doc["project_id"] == config["project_id"]
        and packet["branch"] == doc["branch"]
        and packet["created_by_leader"] == leader != worker["agent_id"]
        and packet["assignment_type"] == "active"
        and doc["checkpoint_pushed"] is True
        and stopped_session == doc["from_session_id"]
        and checkpoint == doc["checkpoint_commit"]
        and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", checkpoint),
        "Confirm assigned Worker, stopped Session and full pushed checkpoint",
    )
    require_clean(doc, packet, transfer=True)
    payload = {k: doc[k] for k in (
        "handoff_id", "issue_ref", "branch", "checkpoint_commit", "from_session_id"
    )}

    def check(events):
        stage, expected = _history(adapter, events, doc, worker, leader, payload)
        _require(stage >= 1, "Missing handoff event")
        _require(adapter.reconcile_issue_comments(issue)["status"] == "clean",
                 "Reconcile Issue comments first")
        repo = adapter.delivery_repository(packet, config)
        tip, status = adapter._verify_checkpoint_branch_ancestry(repo, doc["branch"], checkpoint)
        _require(tip == checkpoint and status == "identical", "Handoff branch moved")
        return stage, expected

    def guard(events):
        _require(
            adapter._authenticate_actor(credential) == (actor, registry)
            and adapter.load_project_config() == config
            and adapter.get_assignment_packet(issue, key) == packet
            and adapter.get_handoff_report(handoff_id) == doc,
            "Handoff authority or evidence changed",
        )
        check(events)

    stage, expected = check(adapter.read_events())
    if stage == 1:
        kind, aggregate, identifier, author, data = expected[1]
        event = OwnershipEvent.create(
            event_type=kind, project_id=doc["project_id"], aggregate_type=aggregate,
            aggregate_id=identifier, actor_id=author, idempotency_key=f"{kind}:{key}",
            payload=data,
        )
        adapter._append_event(event.to_dict(), guard=guard)
        stage, _ = check(adapter.read_events())
        _require(stage == 2, "Unconfirmed handoff release")
    return {"handoff_id": handoff_id, "assignment_id": key, "lease_released": True}


def process(adapter, key, credential, *, document=None, confirmation=None):
    """Publish, read back or release. Never trust a local receipt as remote evidence."""
    path = f".madk/deliveries/{key}.json"
    publishing = document is not None
    adapter.require_private_project()
    actor, registry = adapter._authenticate_actor(credential)
    config = adapter.load_project_config()
    leader = config["leader"]["agent_id"]
    if not publishing:
        _require(actor["agent_id"] == leader, "Only the current Leader can verify or release")
        document = json.loads(
            adapter.client.get_contents(
                adapter.project_repository, path, ref=adapter.project_branch
            ).content
        )
    doc = document
    _validate(doc, key)
    issue, sid, head = doc["issue_ref"], doc["from_session_id"], doc["checkpoint_commit"]
    if confirmation is not None:
        _require(confirmation == (sid, head), "Confirm stopped Session and reviewed checkpoint")
    packet = adapter.get_assignment_packet(issue, key)
    if "acceptance_checklist" in doc:
        validate_checklist(doc["acceptance_checklist"], packet)
    worker = adapter._registered_agent(registry, packet.get("preferred_worker_agent_id"))
    _require(
        packet["project_id"] == doc["project_id"] == config["project_id"]
        and packet["branch"] == doc["branch"]
        and packet["assignment_type"] == "active"
        and packet.get("created_by_leader") == leader != worker["agent_id"],
        "Invalid assignment",
    )
    if publishing:
        _require(actor["agent_id"] == worker["agent_id"], "Only assigned Worker can deliver")
        adapter._load_session_for_actor(sid, project_id=doc["project_id"], actor=actor)
    payload = {
        k: doc[k]
        for k in (
            "assignment_id",
            "issue_ref",
            "branch",
            "checkpoint_commit",
            "from_session_id",
            "pr_url",
        )
    }
    payload["report_sha256"] = hashlib.sha256(
        json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    def check(events):
        stage, expected = _history(adapter, events, doc, worker, leader, payload)
        _require(publishing or stage >= 1, "Missing delivery event")
        _require(
            adapter.reconcile_issue_comments(issue)["status"] == "clean",
            "Reconcile Issue comments first",
        )
        issue_state = adapter.get_issue(issue, allow_closed=not publishing).get("state")
        _require(issue_state in ("open", "closed"), "Invalid Issue state")
        repo, base = _business(adapter, packet)
        title, body = pr_text(doc)
        _require(
            base == doc["base"]
            and _pull(
                adapter,
                repo,
                doc["branch"],
                base,
                head,
                title,
                body,
                review_issue_state=None if publishing else issue_state,
            )
            == doc["pr_url"],
            "PR or base changed",
        )
        tip, status = adapter._verify_checkpoint_branch_ancestry(repo, doc["branch"], head)
        _require(
            tip == head and status == "identical",
            "Remote branch moved. Push and verify the reviewed checkpoint before release",
        )
        if confirmation and stage == 1:
            require_clean(doc, packet)
        return stage, expected

    stage, expected = check(adapter.read_events())

    def confirm_artifact():
        stored = json.loads(
            adapter.client.get_contents(
                adapter.project_repository, path, ref=adapter.project_branch
            ).content
        )
        _require(stored == doc, "Stored delivery changed")

    if publishing and stage == 0:
        adapter._write_immutable_json(path, doc, f"Record MADK delivery {key}")
    if (publishing and stage == 0) or (confirmation and stage == 1):
        kind, aggregate, identifier, author, data = expected[stage]
        event = OwnershipEvent.create(
            event_type=kind,
            project_id=doc["project_id"],
            aggregate_type=aggregate,
            aggregate_id=identifier,
            actor_id=author,
            idempotency_key=f"{kind}:{key}",
            payload=data,
        )

        def guard(events):
            current_actor, current_registry = adapter._authenticate_actor(credential)
            _require(
                current_actor == actor
                and current_registry == registry
                and adapter.load_project_config() == config
                and adapter.get_assignment_packet(issue, key) == packet,
                "Authority changed during publication",
            )
            confirm_artifact()
            current_stage, _ = check(events)
            if current_stage != stage and not any(
                e["idempotency_key"] == event.idempotency_key for e in events
            ):
                raise ConflictError("Delivery state changed during publication")

        adapter._append_event(event.to_dict(), guard=guard)
        stage, _ = _history(adapter, adapter.read_events(), doc, worker, leader, payload)
        _require(stage >= (1 if publishing else 2), "Unconfirmed delivery state")
    # The report and event live in different files. A successful event write
    # alone cannot confirm that the same evidence is still available.
    confirm_artifact()
    return {
        "pr": doc["pr_url"],
        "report": doc,
        "delivery_path": path,
        "delivery_persisted": True,
        "lease_released": stage == 2,
    }
