"""End-to-end CLI reads against the adapter's in-memory GitHub fixture."""

import json

import pytest
import test_delivery
from test_delivery import KEY, LEADER, SID, STOP, publish
from test_github_adapter import (
    BUSINESS_REPOSITORY,
    CHECKPOINT_SHA,
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_CREDENTIAL,
    handoff_report,
)

from madk_core import github_cli
from madk_core.cli import main
from madk_core.github_client import GitHubApiError
from madk_core.leader_status import MAX_BYTES, _ci, _pulls

project = test_delivery.project
ARGS = ["github", "leader-status", "--project-repository", PROJECT_REPOSITORY]


@pytest.fixture
def query(project, monkeypatch, capsys):
    adapter, _ = project
    client = adapter.client
    original = client.get_json
    client.pr["number"] = 7
    monkeypatch.setattr(github_cli, "GitHubClient", lambda *a, **kw: client)
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", LEADER_CREDENTIAL)

    def read(path, *, params=None):
        if path == f"/repos/{PROJECT_REPOSITORY}/commits/HEAD":
            return {"sha": "b" * 40}
        if path.endswith("/issues"):
            assert params == {"state": "open", "per_page": 100, "page": 1}
            return [
                {"state": "open", "number": 7, "pull_request": {}},
                {"state": "open", "number": 12, "labels": [{"name": "stage:blocked"}]},
                {"state": "open", "number": 13, "labels": [], "body": "private"},
            ]
        if path.endswith("/check-runs"):
            assert CHECKPOINT_SHA in path
            return {
                "total_count": 1,
                "check_runs": [
                    {"head_sha": CHECKPOINT_SHA, "status": "completed", "conclusion": "success"}
                ],
            }
        if path.endswith("/status"):
            return {"sha": CHECKPOINT_SHA, "total_count": 0, "state": "pending"}
        return original(path, params=params)

    monkeypatch.setattr(client, "get_json", read)

    def run(*args):
        with monkeypatch.context() as patch:

            def forbidden(*a, **kw):
                pytest.fail("attempted write")

            patch.setattr(client, "put_contents", forbidden)
            patch.setattr(client, "post_json", forbidden)
            assert main(ARGS + list(args)) == 0
        out = capsys.readouterr().out
        assert len(out.encode()) <= MAX_BYTES
        assert all(
            x not in out
            for x in (LEADER_CREDENTIAL, "credential_sha256", "synthetic", "body", "title")
        )
        return json.loads(out)

    return run


def test_report_and_release(project, query):
    adapter, _ = project
    overview = query()
    assert overview["execution_authorized"] is False
    assert overview["workers"]["items"][0]["counts"] == {"active": 1}
    assert overview["open_prs"]["items"] == [
        {"pr": f"{BUSINESS_REPOSITORY}#7", "head": CHECKPOINT_SHA, "ci": "success"}
    ]
    assert not overview["awaiting_review"]["items"]
    publish(project)
    result = query("--limit", "1")
    assert result["workers"]["items"][0]["counts"] == {"delivered": 1}
    assert result["workers"]["omitted"] == 2
    assert result["awaiting_review"]["items"][0]["assignment"] == KEY
    assert result["recent_events"]["items"][0]["event_type"] == "assignment.delivered"
    assert result["recent_events"]["omitted"] == 2
    adapter.release_delivery(KEY, **LEADER, **STOP)
    result = query()
    assert not result["awaiting_review"]["items"]
    assert all(not w["counts"] for w in result["workers"]["items"])


def test_handoff(project, query):
    adapter, _ = project
    report = handoff_report()
    assert report["from_session_id"] == SID
    adapter.publish_handoff(report, actor_credential=WORKER_CREDENTIAL)
    result = query()
    assert result["awaiting_review"]["items"][0]["state"] == "handed_off"


@pytest.mark.parametrize(
    "args", [["--limit", "0"], ["--limit", "11"], ["--project-branch", "old"], []]
)
def test_invalid_or_worker_denied(query, monkeypatch, capsys, args):
    if not args:
        monkeypatch.setenv("MADK_AGENT_CREDENTIAL", WORKER_CREDENTIAL)
    assert main(ARGS + args) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert WORKER_CREDENTIAL not in captured.err


@pytest.mark.parametrize(
    "conclusion,state,expected",
    [
        ("success", "failure", "failure"),
        ("failure", "success", "failure"),
        ("success", "pending", "pending"),
        (None, None, "pending"),
        ("neutral", None, "unknown"),
        ("success", None, "success"),
    ],
)
def test_ci(conclusion, state, expected):
    class Client:
        def get_json(self, path, params):
            if path.endswith("/status"):
                return {
                    "sha": CHECKPOINT_SHA,
                    "total_count": int(state is not None),
                    "state": state,
                }
            return {
                "total_count": 1,
                "check_runs": [
                    {
                        "head_sha": CHECKPOINT_SHA,
                        "status": "completed" if conclusion else "queued",
                        "conclusion": conclusion,
                    }
                ],
            }

    assert _ci(Client(), BUSINESS_REPOSITORY, CHECKPOINT_SHA) == expected


def test_pr_budget_and_errors():
    class Client:
        def get_json(self, path, params):
            if path == "/repos/demo/work/pulls":
                assert params["per_page"] == 3 and params["state"] == "open"
                return [
                    {"state": "open", "number": i, "head": {"sha": "a" * 40}} for i in range(1, 4)
                ]
            raise GitHubApiError("private diagnostic")

    result = _pulls(Client(), ["demo/denied", "demo/work", "demo/more"], 2)
    assert result["unavailable"] == ["demo/denied"]
    assert result["unscanned"] == 1 and result["truncated"]
    assert [pr["ci"] for pr in result["items"]] == ["unknown", "unknown"]
    assert "diagnostic" not in json.dumps(result)


def test_release_must_match_persisted_session(project, monkeypatch, capsys, query):
    adapter, _ = project
    publish(project)
    adapter.release_delivery(KEY, **LEADER, **STOP)
    events = adapter.read_events()
    events[-1]["payload"]["stopped_session"] = "different"
    monkeypatch.setattr(type(adapter), "read_events", lambda self: events)
    assert main(ARGS) == 2
    assert capsys.readouterr().out == ""


def test_recheck_leader_before_output(project, monkeypatch, capsys, query):
    adapter, _ = project
    original = type(adapter).check_identity

    def changed(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if not self.project_branch:
            result["is_leader"] = False
        return result

    monkeypatch.setattr(type(adapter), "check_identity", changed)
    assert main(ARGS) == 2
    assert not capsys.readouterr().out


def test_bounds_recent_order_and_reserved(project, query, monkeypatch):
    adapter, _ = project
    first = adapter.read_events()[0]
    events = [
        {
            **first,
            "event_id": f"evt_{i}",
            "aggregate_id": f"asg_{i}",
            "payload": {
                **first["payload"],
                "assignment_type": "reserved",
                "preferred_worker_agent_id": f"worker-{i}",
            },
        }
        for i in range(100)
    ]
    monkeypatch.setattr(type(adapter), "read_events", lambda self: events)
    result = query("--limit", "10")
    assert result["workers"]["omitted"] == 93
    assert result["workers"]["items"][0]["counts"] == {"reserved": 1}
    recent = result["recent_events"]
    assert recent["omitted"] == 90 and recent["items"][0]["event_id"] == "evt_99"


def test_incomplete_or_wrong_head_is_unknown():
    class Partial:
        def get_json(self, path, params):
            if path.endswith("/status"):
                return {"sha": CHECKPOINT_SHA, "total_count": 1, "state": "success"}
            return {"total_count": 2, "check_runs": []}

    assert _ci(Partial(), BUSINESS_REPOSITORY, CHECKPOINT_SHA) == "unknown"


@pytest.mark.parametrize("remaining,hint", [(0, "pause"), (15, "pause"), (15.1, "none")])
def test_manual_quota_scoped_read_only(tmp_path, query, remaining, hint):
    from madk_core.global_registry import GlobalRegistry

    registry = GlobalRegistry(tmp_path)
    for account in ("codex-worker-account", "private-outsider"):
        registry.register(
            "account",
            {
                "schema_version": "1.0",
                "account_id": account,
                "platform": "codex",
                "platform_account_id": account,
                "username": account,
                "status": "active",
            },
        )
        registry.record_quota(
            account_id=account,
            remaining=remaining,
            source="private-source",
            project_id="private-project",
            session_id="private-session",
            reset_at="2099-01-01T00:00:00Z",
        )
    assert "quota" not in query()["workers"]["items"][0]
    args = ["--global-registry", str(tmp_path)]
    result = query(*args)
    assert not result["execution_authorized"] and "private-" not in json.dumps(result)
    active, idle, other = result["workers"]["items"]
    assert active["counts"] == {"active": 1}
    quota = active["quota"]
    assert quota["hint"] == hint and quota["remaining_percent"] == remaining
    assert quota["reset_at"] == "2099-01-01T00:00:00.000000Z"
    assert idle["quota"] == other["quota"] == {"state": "unknown", "hint": "verify"}
    scheduling = result["scheduling"]
    assert scheduling["execution_authorized"] is False and not scheduling["truncated"]
    assert {row["worker"] for row in scheduling["verify"]} == {idle["worker"], other["worker"]}
    registry.record_quota(
        account_id="codex-worker-account",
        remaining=80,
        source="delayed",
        project_id="demo",
        session_id="previous",
        observed_at="2020-01-01T00:00:00Z",
        reset_at="2020-01-01T01:00:00Z",
    )
    assert query(*args, "--limit", "1")["workers"]["items"] == [active]


def test_quota_never_resumes_on_reset():
    from madk_core.leader_status import _quota_hint

    now = "2026-01-02T00:00:00.000000Z"
    row = {
        "state": "known",
        "value": 0,
        "observed_at": "2026-01-01T00:00:00.000000Z",
        "confidence": "reported",
    }
    for reading, state in [
        (row, "unverified"),
        (dict(row, reset_at=now), "expired"),
        (dict(row, state="conflict"), "conflict"),
        (dict(row, state="unknown"), "unknown"),
        (dict(row, observed_at="2027-01-01T00:00:00.000000Z"), "conflict"),
    ]:
        assert _quota_hint(reading, now) == {"state": state, "hint": "verify"}


def test_invalid_local_quota_is_private(tmp_path, query, capsys):
    folder = tmp_path / "quota-observations"
    folder.mkdir()
    (folder / "private.json").write_text("private-data")
    assert main(ARGS + ["--global-registry", str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "private" not in captured.err and str(tmp_path) not in captured.err


def test_status_sources_and_heartbeat(query, tmp_path):
    import time
    from datetime import datetime

    from madk_core.overview.heartbeat import report_path

    data = query("--limit", "1")
    assert datetime.fromisoformat(data["observed_at"]).utcoffset().total_seconds() == 0
    assert data["sources"]["quota"] == data["sources"]["heartbeat"] == "unavailable"
    assert data["sources"]["assignments"] == "project_revision_snapshot"
    assert data["sources"]["open_counts"] == "github_live_read"
    assert data["open_counts"] == {"issues": 2, "prs": 1, "unscanned": 0, "unavailable": []}
    assert data["blockers"]["items"] == [f"{BUSINESS_REPOSITORY}#12"]
    worker = data["workers"]["items"][0]
    assert worker["heartbeat"]["availability"] == "unknown"
    path = report_path(tmp_path, data["project"], worker["worker"])
    for delay, expected in ((0, "online"), (600, "unknown"), (-600, "unknown")):
        now = time.time() - delay
        path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "project": data["project"],
                    "worker": worker["worker"],
                    "heartbeat_at": now,
                    "observed_at": now,
                    "stale_after_seconds": 60,
                    "online_status": "online",
                }
            )
        )
        result = query("--heartbeat-dir", str(tmp_path))
        assert result["sources"]["heartbeat"] == "synced_snapshot"
        assert result["workers"]["items"][0]["heartbeat"]["availability"] == expected
        assert result["execution_authorized"] is False


def test_count_bounds_error_and_pagination():
    from madk_core.leader_status import _open_work

    class Client:
        def get_json(self, path, params):
            if "denied" in path:
                raise GitHubApiError("private")
            start = (params["page"] - 1) * 100
            if "short" in path and start:
                return []
            return [
                {"number": start + i, "state": "open", "labels": [{"name": "stage:blocked"}]}
                for i in range(1, 101)
            ]

    result = _open_work(Client(), ["demo/short"], 2)
    assert result["open_counts"]["issues"] == 100
    assert result["blockers"]["omitted"] == 98
    for repo in ("demo/denied", "demo/long"):
        result = _open_work(Client(), [repo], 1)
        assert result["open_counts"]["issues"] is result["open_counts"]["prs"] is None
        assert result["blockers"]["incomplete"]
        assert "private" not in json.dumps(result)
