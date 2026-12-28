import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_github_adapter import (
    BUSINESS_REPOSITORY,
    CHECKPOINT_SHA,
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_B_CREDENTIAL,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    assignment_packet,
    handoff_report,
)

from madk_core import github_cli, worker
from madk_core.cli import main
from madk_core.delivery import pr_text
from madk_core.errors import ConflictError, NotFoundError, PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubApiError, GitHubFile

KEY = assignment_packet()["assignment_id"]
SID = "session-worker-a"
PATH = f".madk/deliveries/{KEY}.json"
URL = f"https://github.com/{BUSINESS_REPOSITORY}/pull/7"
LEADER = {"actor_credential": LEADER_CREDENTIAL}
STOP = {"stopped_session": SID, "checkpoint": CHECKPOINT_SHA}


class Client(FakeGitHubClient):
    def get_json(self, path, *, params=None):
        if path == f"/repos/{BUSINESS_REPOSITORY}":
            return {"full_name": BUSINESS_REPOSITORY, "default_branch": "main"}
        if path == f"/repos/{BUSINESS_REPOSITORY}/pulls":
            return [self.pr]
        return super().get_json(path, params=params)


@pytest.fixture
def project():
    client = Client()
    adapter = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    adapter.publish_assignment(assignment_packet(), **LEADER)
    adapter.register_session(SID, actor_credential=WORKER_CREDENTIAL)
    report = handoff_report()
    for k in (
        "handoff_id",
        "quota_observation_id",
        "created_at",
        "checkpoint_pushed",
    ):
        del report[k]
    from madk_core.models import acceptance_checklist

    report.update(remaining=[], blockers=[], acceptance_checklist=acceptance_checklist(assignment_packet(), ["ac-1"]))
    title, body = pr_text(report)
    client.pr = {
        "title": title,
        "body": body,
        "state": "open",
        "html_url": URL,
        "base": {"ref": "main"},
        "head": {
            "sha": CHECKPOINT_SHA,
            "ref": report["branch"],
            "repo": {"full_name": BUSINESS_REPOSITORY},
        },
    }
    return adapter, report


def publish(project):
    adapter, report = project
    return adapter.publish_delivery(report, URL, "main", actor_credential=WORKER_CREDENTIAL)


def counts(adapter):
    names = [e["event_type"] for e in adapter.read_events()]
    return names.count("assignment.delivered"), names.count("lease.released")


def test_cli_review_release(project, monkeypatch, capsys):
    adapter, _report = project
    result = publish(project)
    assert result["delivery_persisted"] and not result["lease_released"]
    schema = Path(__file__).resolve().parents[1] / "schemas/delivery-report.schema.json"
    Draft202012Validator(json.loads(schema.read_text())).validate(result["report"])
    monkeypatch.setattr(github_cli, "GitHubClient", lambda *a, **kw: adapter.client)
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", LEADER_CREDENTIAL)
    args = ["--project-repository", PROJECT_REPOSITORY, "--assignment-id", KEY]
    writes = adapter.client.put_count
    assert main(["github", "verify-delivery", *args]) == 0
    assert json.loads(capsys.readouterr().out) == result
    assert adapter.client.put_count == writes
    for _ in range(2):
        assert (
            main(
                [
                    "github",
                    "release-delivery",
                    *args,
                    "--stopped-session",
                    SID,
                    "--checkpoint",
                    CHECKPOINT_SHA,
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["lease_released"]
    assert adapter.client.put_count == writes + 1
    assert publish(project)["lease_released"]
    assert counts(adapter) == (1, 1)
    assert adapter.client.pr["state"] == "open"


@pytest.mark.parametrize("point", ["report", "assignment.delivered", "lease.released"])
def test_lost_response(project, point, monkeypatch):
    adapter, _ = project
    client = adapter.client
    original = client.put_contents

    def lose(repo, path, content, **kwargs):
        response = original(repo, path, content, **kwargs)
        if (point == "report" and path == PATH) or (
            "/partitions/" in path and json.loads(content)["events"][-1]["event_type"] == point
        ):
            raise GitHubApiError("lost response")
        return response

    monkeypatch.setattr(client, "put_contents", lose)
    with pytest.raises(GitHubApiError):
        publish(project)
        adapter.release_delivery(KEY, **LEADER, **STOP)
    if point == "report":
        with pytest.raises(PolicyViolation):
            adapter.release_delivery(KEY, **LEADER, **STOP)
    publish(project)
    adapter.release_delivery(KEY, **LEADER, **STOP)
    assert counts(adapter) == (1, 1)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "edited",
        "empty",
        "unknown",
        "branch",
        "pr",
        "fork",
        "closed",
        "merged",
        "base",
        "body",
        "diverged",
        "comment",
    ],
)
def test_fail_closed(project, case):
    adapter, _ = project
    publish(project)
    c = adapter.client
    if case == "missing":
        del c.files[PROJECT_REPOSITORY, PATH]
    elif case in {"edited", "empty", "unknown"}:
        path = PATH if case != "unknown" else f".madk/sessions/{SID}.json"
        data = json.loads(c.files[PROJECT_REPOSITORY, path].content)
        data.update(
            {
                "edited": {"completed": ["other"]},
                "empty": {"tests_run": []},
                "unknown": {"status": "unknown"},
            }[case]
        )
        c.files[PROJECT_REPOSITORY, path] = GitHubFile(json.dumps(data), "edited")
    elif case == "branch":
        c.branch_head_sha = "b" * 40
    elif case == "pr":
        c.pr["head"]["sha"] = "c" * 40
    elif case == "fork":
        c.pr["head"]["repo"]["full_name"] = "other/business"
    elif case == "base":
        c.pr["base"]["ref"] = "other"
    elif case == "closed":
        c.pr["state"] = "closed"
    elif case == "merged":
        c.pr["merged"] = True
    elif case == "body":
        c.pr["body"] = "edited"
    elif case == "diverged":
        c.compare_status = "diverged"
    else:
        c.comments.clear()
    with pytest.raises((PolicyViolation, ConflictError, NotFoundError)):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    assert counts(adapter) == (1, 0)


@pytest.mark.parametrize("issue_state", ["open", "closed"])
@pytest.mark.parametrize("merge", [{"merged_at": "2026-12-13T12:00:00Z"}, {"merged": True}])
def test_release_after_merge(project, issue_state, merge):
    adapter, _ = project
    publish(project)
    adapter.client.pr.update(state="closed", **merge)
    adapter.client.issue["state"] = issue_state
    assert not adapter.verify_delivery(KEY, **LEADER)["lease_released"]
    for _ in range(2):
        assert adapter.release_delivery(KEY, **LEADER, **STOP)["lease_released"]
    assert adapter.verify_delivery(KEY, **LEADER)["lease_released"]
    assert counts(adapter) == (1, 1)


@pytest.mark.parametrize("field", ["title", "body", "head", "base", "branch", "html_url"])
def test_merge_does_not_override_evidence_mismatch(project, field):
    adapter, _ = project
    publish(project)
    pr = adapter.client.pr
    pr.update(state="closed", merged=True)
    if field == "head":
        pr["head"]["sha"] = "b" * 40
    elif field in {"branch", "base"}:
        pr["head" if field == "branch" else "base"]["ref"] = "changed"
    else:
        pr[field] = "changed"
    with pytest.raises(PolicyViolation):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    assert counts(adapter) == (1, 0)


def test_closed_issue_requires_merged_pr(project):
    adapter, _ = project
    publish(project)
    adapter.client.issue["state"] = "closed"
    with pytest.raises(PolicyViolation):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    assert counts(adapter) == (1, 0)


def test_cannot_publish_after_merge(project):
    adapter, _ = project
    adapter.client.pr.update(state="closed", merged=True)
    with pytest.raises(PolicyViolation):
        publish(project)
    assert counts(adapter) == (0, 0)


def test_authority_and_stop(project):
    adapter, report = project
    with pytest.raises(NotFoundError):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    for secret in (LEADER_CREDENTIAL, WORKER_B_CREDENTIAL):
        with pytest.raises(PolicyViolation):
            adapter.publish_delivery(report, URL, "main", actor_credential=secret)
    publish(project)
    with pytest.raises(PolicyViolation):
        adapter.release_delivery(KEY, actor_credential=WORKER_CREDENTIAL, **STOP)
    for sid, sha in [(None, CHECKPOINT_SHA), ("other", CHECKPOINT_SHA), (SID, "b" * 40)]:
        with pytest.raises(PolicyViolation):
            adapter.release_delivery(KEY, **LEADER, stopped_session=sid, checkpoint=sha)
    with pytest.raises(ConflictError):
        adapter.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    with pytest.raises(ConflictError):
        adapter.publish_assignment(assignment_packet() | {"assignment_id": "other"}, **LEADER)
    assert counts(adapter) == (1, 0)


@pytest.mark.parametrize("race", ["handoff", "release", "drift", "unrelated"])
def test_conflict_rechecks(project, race, monkeypatch):
    adapter, _ = project
    client = adapter.client
    if race != "handoff":
        publish(project)
    original = client.put_contents

    def race_write(repo, path, content, **kwargs):
        if "/partitions/" in path:
            monkeypatch.setattr(client, "put_contents", original)
            if race == "handoff":
                adapter.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
            elif race == "release":
                adapter.release_delivery(KEY, **LEADER, **STOP)
            else:
                client.inject_event_conflict = True
                if race == "drift":
                    client.branch_head_sha = "d" * 40
        return original(repo, path, content, **kwargs)

    monkeypatch.setattr(client, "put_contents", race_write)
    if race == "handoff":
        with pytest.raises(ConflictError):
            publish(project)
        assert counts(adapter) == (0, 0)
    elif race == "drift":
        with pytest.raises(PolicyViolation):
            adapter.release_delivery(KEY, **LEADER, **STOP)
        assert counts(adapter) == (1, 0)
    else:
        assert adapter.release_delivery(KEY, **LEADER, **STOP)["lease_released"]
        assert counts(adapter) == (1, 1)


def test_concurrent_same_delivery(project, monkeypatch):
    adapter, _ = project
    client = adapter.client
    original = client.put_contents

    def competing_write(repo, path, content, **kwargs):
        if "/partitions/" in path:
            monkeypatch.setattr(client, "put_contents", original)
            publish(project)
        return original(repo, path, content, **kwargs)

    monkeypatch.setattr(client, "put_contents", competing_write)
    assert publish(project)["delivery_persisted"]
    assert counts(adapter) == (1, 0)


def test_superseded_assignment(project, monkeypatch):
    adapter, _ = project
    later = assignment_packet() | {"assignment_id": "new"}
    with pytest.raises(ConflictError):
        adapter.publish_assignment(later, **LEADER)
    # Preserve the stale-reader test against history written by an older adapter.
    with monkeypatch.context() as legacy:
        legacy.setattr("madk_core.delivery.guard_transition", lambda *_: None)
        adapter.publish_assignment(later, **LEADER)
    with pytest.raises(ConflictError):
        publish(project)
    assert (PROJECT_REPOSITORY, PATH) not in adapter.client.files
    assert counts(adapter) == (0, 0)


def test_foreign_session(project):
    adapter, report = project
    adapter.register_session("other", actor_credential=WORKER_B_CREDENTIAL)
    report["from_session_id"] = "other"
    adapter.client.pr["body"] = pr_text(report)[1]
    with pytest.raises(PolicyViolation):
        publish(project)
    assert counts(adapter) == (0, 0)


def test_release_does_not_authorize_redispatch(project):
    adapter, report = project
    publish(project)
    adapter.release_delivery(KEY, **LEADER, **STOP)
    client = adapter.client
    before = client.put_count, len(client.comments)
    fresh = assignment_packet() | {"assignment_id": "fresh", "branch": "fresh-branch"}
    for _ in range(2):
        with pytest.raises(ConflictError):
            adapter.publish_assignment(fresh, **LEADER)
        with pytest.raises(PolicyViolation):
            worker._current(adapter, report["issue_ref"], {"agent_id": "worker-a"})
        adapter.publish_assignment(assignment_packet(), **LEADER)
        assert publish(project)["lease_released"]
        assert adapter.release_delivery(KEY, **LEADER, **STOP)["lease_released"]
    assert before == (client.put_count, len(client.comments))
    assert counts(adapter) == (1, 1)


@pytest.fixture
def transferred(project, monkeypatch):
    adapter, report = project
    client = adapter.client
    adapter.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    packet = assignment_packet() | {
        "assignment_id": "next",
        "preferred_worker_agent_id": "worker-b",
    }
    for _ in range(2):
        adapter.publish_assignment(packet, **LEADER)
    assert worker._current(adapter, report["issue_ref"], {"agent_id": "worker-b"}) == (
        packet,
        handoff_report()["handoff_id"],
    )
    adapter.register_session("session-b", actor_credential=WORKER_B_CREDENTIAL)
    client.branch_head_sha = "b" * 40
    report.update(
        assignment_id="next", from_session_id="session-b", checkpoint_commit=client.branch_head_sha
    )
    client.pr["head"]["sha"] = client.branch_head_sha
    client.pr["body"] = pr_text(report)[1]
    original = client.get_json
    client.ancestry = "behind"

    def compare(path, *, params=None):
        response = original(path, params=params)
        if path.endswith("/compare/" + client.branch_head_sha + "..." + CHECKPOINT_SHA):
            return {"status": client.ancestry}
        return response

    monkeypatch.setattr(client, "get_json", compare)
    return adapter, report


def test_transferred_delivery_rechecks_ancestry(transferred):
    adapter, report = transferred
    client = adapter.client
    for _ in range(2):
        adapter.publish_delivery(report, URL, "main", actor_credential=WORKER_B_CREDENTIAL)
    assert not adapter.verify_delivery("next", **LEADER)["lease_released"]
    stop = {"stopped_session": "session-b", "checkpoint": report["checkpoint_commit"]}
    client.ancestry = "diverged"
    with pytest.raises(PolicyViolation):
        adapter.verify_delivery("next", **LEADER)
    with pytest.raises(PolicyViolation):
        adapter.release_delivery("next", **LEADER, **stop)
    assert counts(adapter) == (1, 0)
    client.ancestry = "behind"
    for _ in range(2):
        assert adapter.release_delivery("next", **LEADER, **stop)["lease_released"]
    assert counts(adapter) == (1, 1)


@pytest.mark.parametrize("status", ["diverged", "ahead", "identical", "unknown"])
def test_unrelated_checkpoint_blocks_publication(transferred, status):
    adapter, report = transferred
    adapter.client.ancestry = status
    before = adapter.client.put_count
    with pytest.raises(PolicyViolation):
        adapter.publish_delivery(report, URL, "main", actor_credential=WORKER_B_CREDENTIAL)
    assert adapter.client.put_count == before
    assert counts(adapter) == (0, 0)


def test_reconcile_lost_release_response(project, monkeypatch):
    adapter, _ = project
    publish(project)
    client = adapter.client
    original = client.put_contents

    def lose_release(repo, path, content, **kwargs):
        response = original(repo, path, content, **kwargs)
        if (
            "/partitions/" in path
            and json.loads(content)["events"][-1]["event_type"] == "lease.released"
        ):
            raise GitHubApiError("release response lost")
        return response

    monkeypatch.setattr(client, "put_contents", lose_release)
    with pytest.raises(GitHubApiError, match="release response lost"):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    writes = client.put_count
    # Resolve an ambiguous write by reading the remote history before considering a retry.
    reader = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    result = reader.verify_delivery(KEY, **LEADER)
    assert result["delivery_persisted"] and result["lease_released"]
    assert result["report"]["checkpoint_commit"] == CHECKPOINT_SHA
    assert counts(reader) == (1, 1)
    assert client.put_count == writes


@pytest.fixture
def backfill(project, tmp_path, monkeypatch):
    adapter, report = project
    receipt = tmp_path / "delivery.json"
    receipt.write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setattr(github_cli, "GhClient", lambda **kwargs: adapter.client)
    monkeypatch.setattr(github_cli, "device_secret", lambda adapter, device: WORKER_CREDENTIAL)
    return [
        "github", "publish-delivery", "--project-repository", PROJECT_REPOSITORY,
        "--device", "worker-a", "--report", str(receipt), "--pr-url", URL, "--base", "main",
    ]


@pytest.mark.parametrize("report_only", [False, True])
def test_backfill_existing_pr_and_repeat_release(project, backfill, capsys, report_only):
    adapter, report = project
    client = adapter.client
    before = dict(client.pr)
    document = dict(report, pr_url=URL, base="main")
    if report_only:
        # An interrupted submit left the immutable file but no ownership event.
        adapter._write_immutable_json(PATH, document, "interrupted submit")
    with pytest.raises((NotFoundError, PolicyViolation)):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    assert counts(adapter) == (0, 0)

    writes = client.put_count
    for _ in range(2):
        assert main(backfill) == 0
        assert json.loads(capsys.readouterr().out) == {
            "pr": URL, "delivery_path": PATH, "delivery_persisted": True, "lease_released": False,
        }
    assert client.put_count == writes + (1 if report_only else 2)
    assert counts(adapter) == (1, 0)
    reader = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    assert reader.verify_delivery(KEY, **LEADER)["report"] == document
    assert reader.release_delivery(KEY, **LEADER, **STOP)["lease_released"]
    writes = client.put_count
    assert reader.release_delivery(KEY, **LEADER, **STOP)["lease_released"]
    assert main(backfill) == 0
    assert json.loads(capsys.readouterr().out)["lease_released"]
    assert counts(reader) == (1, 1)
    assert client.put_count == writes
    assert client.pr == before and client.pr["state"] == "open"


@pytest.mark.parametrize("case", ["branch", "missing_pr", "wrong_worker", "target", "evidence"])
def test_backfill_rejects_unverified_pr_before_writes(project, backfill, case, monkeypatch):
    adapter, report = project
    client = adapter.client
    if case == "branch":
        client.branch_head_sha = "b" * 40
    elif case == "missing_pr":
        original = client.get_json

        def without_pr(path, **kwargs):
            return [] if path.endswith("/pulls") else original(path, **kwargs)

        monkeypatch.setattr(client, "get_json", without_pr)
    elif case == "wrong_worker":
        monkeypatch.setattr(github_cli, "device_secret", lambda *args: WORKER_B_CREDENTIAL)
    elif case == "target":
        path = Path(backfill[backfill.index("--report") + 1])
        path.write_text(json.dumps(dict(report, pr_url=URL + "0")), encoding="utf-8")
    else:
        client.pr["body"] = "changed"
    writes = client.put_count
    assert main(backfill) == 2
    assert client.put_count == writes
    assert (PROJECT_REPOSITORY, PATH) not in client.files
    assert counts(adapter) == (0, 0)


def test_report_disappears_after_event_write(project, backfill, monkeypatch):
    adapter, _ = project
    client = adapter.client
    original = client.put_contents

    def lose_report(repo, path, content, **kwargs):
        result = original(repo, path, content, **kwargs)
        if "/partitions/" in path:
            del client.files[PROJECT_REPOSITORY, PATH]
        return result

    monkeypatch.setattr(client, "put_contents", lose_report)
    assert main(backfill) == 2
    writes = client.put_count
    assert main(backfill) == 2
    with pytest.raises(NotFoundError):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    assert counts(adapter) == (1, 0) and client.put_count == writes

def test_delivery_checklist_is_verified_against_the_packet(project):
    adapter, report = project
    row = {"id": "ac-1", "description": "changed", "passes": True}
    report["acceptance_checklist"] = [row]
    with pytest.raises(PolicyViolation, match="acceptance_checklist"):
        publish(project)
    assert counts(adapter) == (0, 0)
    row["description"] = assignment_packet()["acceptance_criteria"][0]
    publish(project)
    assert adapter.verify_delivery(KEY, **LEADER)["report"]["acceptance_checklist"] == [row]


@pytest.mark.parametrize(("fault", "message"), [
    ("failed", "Tests must pass"),
    ("unknown", "Tests must pass"),
    ("wrong-suite", "Missing passing evidence"),
    ("checkpoint", "Remote branch moved"),
    ("handoff", "Incomplete Handoff"),
    ("unchecked", "Confirm passes"),
    ("legacy", "acceptance_checklist"),
    ("blocked", "Resolve remaining"),
])
def test_clean_release_requires_all_evidence(project, fault, message):
    adapter, report = project
    if fault in ("failed", "unknown"):
        report["tests_run"][0]["result"] = fault
    elif fault == "wrong-suite":
        report["tests_run"][0]["command"] = "echo ok"
    elif fault == "handoff":
        del report["remaining"]
    elif fault == "legacy":
        del report["acceptance_checklist"]
    elif fault == "blocked":
        report["blockers"] = ["Pending review"]
    elif fault == "unchecked":
        report["acceptance_checklist"][0]["passes"] = False
    adapter.client.pr["body"] = pr_text(report)[1]
    publish(project)
    if fault == "checkpoint":
        adapter.client.branch_head_sha = "b" * 40
    with pytest.raises(PolicyViolation, match=message):
        adapter.release_delivery(KEY, **LEADER, **STOP)
    assert counts(adapter) == (1, 0)
