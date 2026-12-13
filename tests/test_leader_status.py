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
