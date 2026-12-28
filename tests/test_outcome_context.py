import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_github_adapter import (
    LEADER_CREDENTIAL,
    WORKER_B_CREDENTIAL,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    assignment_packet,
    project_config,
)
from test_github_adapter import PROJECT_REPOSITORY as REPO

from madk_core.cli import main
from madk_core.context import blob_id, context
from madk_core.errors import ConflictError, PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubFile
from madk_core.planning import check_dispatch


def project(**changes):
    packet = assignment_packet()
    rule = {k: packet[k] for k in ("goal", "scope", "acceptance_criteria")}
    rule.update(
        state="ready",
        budget=3,
        split=None,
        spent=0,
        stalled=0,
        simulation_rounds=0,
        forecast_rises=0,
    )
    config = project_config()
    config["policies"]["dispatch"] = {
        "version": "1.0",
        "paused": False,
        "outcomes": {packet["issue_ref"]: rule | changes},
    }
    return config


def install(client, config):
    client.files[REPO, ".madk/project.json"] = GitHubFile(json.dumps(config), "config")


@pytest.mark.parametrize(
    "changes",
    [
        {"state": "accepted"},
        {"state": "deferred"},
        {"state": "blocked"},
        {"stalled": 2},
        {"simulation_rounds": 3},
        {"forecast_rises": 2},
        {"spent": 2},
        {"scope": ["elsewhere"]},
        {"goal": "extra polish"},
        {"acceptance_criteria": ["less"]},
        {"budget": True},
        {"split": {"reason": "quota", "impact": "free slot"}},
    ],
)
def test_rejection_precedes_all_writes(changes):
    client = FakeGitHubClient()
    install(client, project(**changes))
    with pytest.raises(PolicyViolation):
        GitHubProjectAdapter(client, REPO).publish_assignment(
            assignment_packet(), actor_credential=LEADER_CREDENTIAL
        )
    assert not client.put_count and not client.comments


@pytest.mark.parametrize("kind", ["active", "reserved", "rework"])
def test_pause(kind):
    client = FakeGitHubClient()
    config = project()
    config["policies"]["dispatch"]["paused"] = True
    install(client, config)
    with pytest.raises(PolicyViolation, match="paused"):
        GitHubProjectAdapter(client, REPO).publish_assignment(
            assignment_packet() | {"assignment_type": kind}, actor_credential=LEADER_CREDENTIAL
        )
    assert not client.put_count


def test_split_and_budget():
    packet = assignment_packet()
    prior = [
        {
            "event_type": "assignment.created",
            "aggregate_id": "earlier",
            "project_id": packet["project_id"],
            "payload": packet,
        }
    ]
    with pytest.raises(PolicyViolation, match="split"):
        check_dispatch(project(budget=5)["policies"]["dispatch"], packet, prior)
    plan = project(budget=5, split={"reason": "handoff", "impact": "device unavailable"})
    assert check_dispatch(plan["policies"]["dispatch"], packet, prior)["projected_points"] == 6


def test_offline_preview(tmp_path):
    config = project()
    schema = Path(__file__).parents[1] / "schemas/project.schema.json"
    Draft202012Validator(json.loads(schema.read_text())).validate(config)
    args = ["check-dispatch"]
    for name, data in (("packet", assignment_packet()), ("project", config), ("events", None)):
        path = tmp_path / (name + ".json")
        path.write_text(json.dumps(data) if data else "")
        args.extend(["--" + name, str(path)])
    assert main(args) == 0


def test_changed_plan_rechecked_before_append(monkeypatch):
    client = FakeGitHubClient()
    install(client, project())
    adapter = GitHubProjectAdapter(client, REPO)
    append = adapter._append_event

    def pause(*args, **kwargs):
        config = project()
        config["policies"]["dispatch"]["paused"] = True
        install(client, config)
        return append(*args, **kwargs)

    monkeypatch.setattr(adapter, "_append_event", pause)
    with pytest.raises(ConflictError):
        adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    assert not adapter.read_events() and not client.comments


class SnapshotClient(FakeGitHubClient):
    def get_json(self, path, *, params=None):
        if path == f"/repos/{REPO}/commits/HEAD":
            return {"sha": "b" * 40}
        if path.endswith("/contents/.madk/events/partitions"):
            rows = []
            for (repo, name), file in self.files.items():
                if name.startswith(".madk/events/partitions/"):
                    sha = blob_id(file.content.encode())
                    self.files[repo, name] = GitHubFile(file.content, sha)
                    rows.append({"type": "file", "path": name, "sha": sha})
            return rows
        return super().get_json(path, params=params)


def test_bounded_role_context(tmp_path):
    client = SnapshotClient()
    install(client, project())
    adapter = GitHubProjectAdapter(client, REPO)
    packet = assignment_packet()
    for _ in range(2):
        adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    assert len(client.comments) == 1
    first = context(adapter, LEADER_CREDENTIAL, tmp_path)
    assert first["partition_downloads"] == first["event_count"] == 1
    cached = context(adapter, LEADER_CREDENTIAL, tmp_path)
    assert cached["partition_downloads"] == 0 and cached["partition_hits"] == 1
    assert first["recent"] == cached["recent"]
    next(tmp_path.glob("*/*")).write_bytes(b"damaged")
    assert context(adapter, LEADER_CREDENTIAL, tmp_path) == first
    with pytest.raises(PolicyViolation, match="budget"):
        context(adapter, LEADER_CREDENTIAL, tmp_path, budget=1)
    task = {"issue": packet["issue_ref"], "assignment_id": packet["assignment_id"]}
    with pytest.raises(PolicyViolation):
        context(adapter, WORKER_CREDENTIAL, tmp_path)
    with pytest.raises(PolicyViolation):
        context(adapter, WORKER_B_CREDENTIAL, tmp_path, **task)
    brief = context(adapter, WORKER_CREDENTIAL, tmp_path, **task)
    assert "recent" not in brief and not brief["execution_authorized"]
    assert brief["task"]["goal"] == packet["goal"]
    adapter.register_session("s1", actor_credential=WORKER_CREDENTIAL)
    updated = context(adapter, LEADER_CREDENTIAL, tmp_path)
    assert updated["event_count"] == 2 and updated["partition_downloads"] == 1


def test_public_page_revalidated_and_edited(monkeypatch):
    from time import monotonic

    from madk_core import assignment_inbox as inbox

    calls = []
    responses = iter([(200, b"[1]"), (304, b""), (200, b"[2]"), (200, b"[]"), (500, b"")])

    class Connection:
        def __init__(self, *args, **kwargs):
            self.status, self.raw = next(responses)
            self.length = 0

        def request(self, method, url, headers):
            calls.append(headers)

        def close(self):
            pass

        def getresponse(self):
            return self

        def read1(self, size):
            result, self.raw = self.raw, b""
            return result

        def getheader(self, name):
            return '"test"' if name == "ETag" else None

    monkeypatch.setattr(inbox.http.client, "HTTPSConnection", Connection)
    monkeypatch.setattr(inbox, "_pages", inbox.OrderedDict())
    for expected in ([1], [1], [2], []):
        assert inbox._page(1, monotonic() + 10)[0] == expected
    assert "If-None-Match" not in calls[0] and calls[1]["If-None-Match"] == '"test"'
    with pytest.raises(inbox.InboxError):
        inbox._page(1, monotonic() + 10)


def test_regression_reuse_requires_clean_matching_inputs(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from madk_core import verify

    monkeypatch.setattr(
        verify, "git", lambda *args: "" if args[-1] == "--show-prefix" else str(tmp_path)
    )
    keys = iter(["a", "a", "a", "b", "b", None, "a"])
    monkeypatch.setattr(verify, "fingerprint", lambda: next(keys))
    calls = []

    def run(cmd, *, check):
        calls.append(cmd)
        return SimpleNamespace(returncode=int(len(calls) == 7))

    monkeypatch.setattr(verify.subprocess, "run", run)
    # Keep the cache hit inside the reuse window even when Windows file
    # timestamps are ahead of the current wall-clock tick.
    cached = tmp_path / "madk-checks" / "a"
    monkeypatch.setattr(verify, "time", SimpleNamespace(time=lambda: cached.stat().st_mtime + 1))
    for count in (2, 2, 4, 6):
        assert verify.main(["--reuse"]) == 0
        assert len(calls) == count
    assert verify.main([]) == 1
    assert not cached.exists()


def test_retry_does_not_charge_recorded_points_twice():
    client = FakeGitHubClient()
    adapter = GitHubProjectAdapter(client, REPO)
    install(client, project())
    packet = assignment_packet()
    first = adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    install(client, project(spent=packet["points"]))
    retry = adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    assert retry["comment_id"] == first["comment_id"]
    assert len(client.comments) == len(adapter.read_events()) == 1


def test_pause_between_event_and_notice(monkeypatch):
    client = FakeGitHubClient()
    install(client, project())
    adapter = GitHubProjectAdapter(client, REPO)
    save = adapter._write_immutable_json

    def pause(path, *args, **kwargs):
        result = save(path, *args, **kwargs)
        if path.startswith(".madk/assignments/"):
            config = project()
            config["policies"]["dispatch"]["paused"] = True
            install(client, config)
        return result

    monkeypatch.setattr(adapter, "_write_immutable_json", pause)
    with pytest.raises(ConflictError):
        adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    assert not client.comments and len(adapter.read_events()) == 1
    monkeypatch.setattr(adapter, "_write_immutable_json", save)
    install(client, project(spent=3))
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    assert len(client.comments) == len(adapter.read_events()) == 1


def test_legacy_projection_repair_requires_the_original_packet():
    client = FakeGitHubClient()
    adapter = GitHubProjectAdapter(client, REPO)
    packet = assignment_packet()
    receipt = adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    old = project_config()
    del old["policies"]["dispatch"]
    install(client, old)
    client.comments.clear()
    assert adapter.get_assignment_packet(packet["issue_ref"], packet["assignment_id"]) == packet
    with pytest.raises(ConflictError, match="Immutable assignment"):
        adapter.publish_assignment(dict(packet, scope=["other.py"]), actor_credential=LEADER_CREDENTIAL)
    assert not client.comments
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    assert len(adapter.read_events()) == len(client.comments) == 1

    client.comments.clear()
    del client.files[REPO, receipt["assignment_path"]]
    with pytest.raises(PolicyViolation, match="Missing legacy packet"):
        adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    assert (REPO, receipt["assignment_path"]) not in client.files
    assert not client.comments and len(adapter.read_events()) == 1
    # After reconciliation, the original approved plan permits same-ID completion.
    install(client, project())
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    assert len(adapter.read_events()) == len(client.comments) == 1


def test_wrong_worker_stops_before_history_and_comments(tmp_path, monkeypatch):
    client = SnapshotClient()
    adapter = GitHubProjectAdapter(client, REPO)
    packet = assignment_packet()
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    client.get_json_calls.clear()
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: pytest.fail("history"))
    with pytest.raises(PolicyViolation):
        context(
            adapter,
            WORKER_B_CREDENTIAL,
            tmp_path,
            issue=packet["issue_ref"],
            assignment_id=packet["assignment_id"],
        )
    assert not any(path.endswith("/comments") for path, _ in client.get_json_calls)


def test_invalid_local_evidence_runs_regression(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from madk_core import verify

    monkeypatch.setattr(verify, "git", lambda *a: "" if a[-1] == "--show-prefix" else str(tmp_path))
    monkeypatch.setattr(verify, "fingerprint", lambda: "key")
    marker = tmp_path / "madk-checks" / "key"
    marker.parent.mkdir()
    marker.write_bytes(b"\xff")
    calls = []

    def run(cmd, *, check):
        calls.append(cmd)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(verify.subprocess, "run", run)
    assert verify.main(["--reuse"]) == 0
    assert len(calls) == 2 and marker.read_bytes() == b"key"


def test_worker_context_includes_explicit_delivery_repository(tmp_path):
    client = SnapshotClient()
    install(client, project())
    adapter = GitHubProjectAdapter(client, REPO)
    packet = assignment_packet() | {"delivery_repository": REPO}
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    result = context(adapter, WORKER_CREDENTIAL, tmp_path,
                     issue=packet["issue_ref"], assignment_id=packet["assignment_id"])
    assert result["task"]["delivery_repository"] == REPO
    assert not result["execution_authorized"]


@pytest.mark.parametrize("agent", ["leader-a", "worker-a"])
@pytest.mark.parametrize("phase", ["before_event", "before_packet", "before_comment"])
def test_dispatch_rechecks_agent_eligibility(monkeypatch, agent, phase):
    client = FakeGitHubClient()
    install(client, project())
    adapter = GitHubProjectAdapter(client, REPO)
    packet = assignment_packet()
    path = ".madk/assignments/" + packet["assignment_id"] + ".json"

    def disable():
        key = REPO, ".madk/agents.json"
        registry = json.loads(client.files[key].content)
        entry = next(a for a in registry["agents"] if a["agent_id"] == agent)
        entry["status"] = "disabled"
        client.files[key] = GitHubFile(json.dumps(registry), "changed")

    append = adapter._append_event
    save = adapter._write_immutable_json

    def record(*args, **kwargs):
        if phase == "before_event":
            disable()
        result = append(*args, **kwargs)
        if phase == "before_packet":
            disable()
        return result

    def write(destination, *args, **kwargs):
        result = save(destination, *args, **kwargs)
        if phase == "before_comment" and destination == path:
            disable()
        return result

    monkeypatch.setattr(adapter, "_append_event", record)
    monkeypatch.setattr(adapter, "_write_immutable_json", write)
    with pytest.raises(PolicyViolation, match="disabled"):
        adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    assert len(adapter.read_events()) == int(phase != "before_event")
    assert ((REPO, path) in client.files) == (phase == "before_comment")
    assert not client.comments
