import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jsonschema
import pytest

from madk_core.overview.trace import trace

NOW = datetime(2026, 12, 1, tzinfo=UTC)
REPO = "org/project"


def sample():
    tasks = [
        {
            "assignment_id": aid,
            "issue_ref": f"{owner}/api#4",
            "agent_id": "worker",
            "session_id": sid,
            "lease_status": "held",
        }
        for aid, owner, sid in [("one", "first", "s1"), ("two", "second", "s4")]
    ]
    data = {
        "project_id": "p",
        "revision": "a" * 40,
        "assignments": tasks,
        "sessions": [
            {"session_id": f"s{i}", "agent_id": "worker", "status": status}
            for i, status in enumerate(("ended", "active", "waiting_input", "active", "unknown"), 1)
        ],
    }
    doc = {
        "version": 1,
        "repository": REPO,
        "project_id": "p",
        "revision": data["revision"],
        "links": [],
    }
    for sid, kind, previous, thread, age in [
        ("s1", "root", None, "private", 400),
        ("s2", "resume", "s1", "private", 300),
        ("s3", "child", "s2", "another", 10),
        ("s4", "root", None, "private", 1),
    ]:
        index = int(sid == "s4")
        task = tasks[index]
        doc["links"].append(
            {
                "assignment_id": task["assignment_id"],
                "agent_id": "worker",
                "issue_ref": task["issue_ref"],
                "device_id": "desktop" if index else "laptop",
                "session_id": sid,
                "thread_id": thread,
                "relation": kind,
                "previous_session_id": previous,
                "observed_at": (NOW - timedelta(seconds=age)).isoformat(),
            }
        )
    return data, doc


def project(path, data, doc):
    path.write_text(json.dumps(doc), encoding="utf8")
    return trace(data, REPO, path, now=NOW)


def test_trace_distinct_repos_shared_thread_and_unlinked(tmp_path):
    data, doc = sample()
    schema = Path(__file__).parents[2] / "schemas/session-timeline/links-v1.json"
    jsonschema.validate(doc, json.loads(schema.read_text()))
    original = copy.deepcopy(data)
    result = project(tmp_path / "local", data, doc)
    assert result["evidence"] == "verified"
    assert (result["attempts"], result["sessions"], result["unassigned"]) == (2, 4, 1)
    assert result["threads"] == 2
    assert [r["activity"] for r in result["rows"]] == [
        "ended",
        "disconnected",
        "waiting_input",
        "running",
    ]
    assert [r["shared"] for r in result["rows"]] == [True, True, False, True]
    assert result["rows"][0]["thread"] == result["rows"][3]["thread"]
    assert len({r["device_id"] for r in result["rows"]}) == 2
    assert "private" not in str(result)
    assert data == original
    assert [r["lease_status"] for r in data["assignments"]] == ["held", "held"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("assignment_id", "two"),
        ("issue_ref", "second/api#4"),
        ("agent_id", "other"),
        ("device_id", "../private"),
        ("previous_session_id", "s4"),
        ("previous_session_id", "s2"),
        ("relation", "root"),
        ("unexpected", "value"),
        ("observed_at", "2026-12-01T01:00:00+00:00"),
        ("observed_at", "invalid"),
    ],
)
def test_reject_partial_ambiguous_cycles_and_future(tmp_path, field, value):
    data, doc = sample()
    doc["links"][1][field] = value
    result = project(tmp_path / "file", data, doc)
    assert result["evidence"] == "rejected"
    assert result["sessions"] == 2
    assert all(r["device_id"] is None for r in result["rows"])


def test_recheck_project_and_revision_and_never_keep_old_links(tmp_path):
    from unittest.mock import patch

    from madk_core.overview import source

    data, doc = sample()
    data["activity"] = None
    path = tmp_path / "file"
    project(path, data, doc)
    reader = source.ProjectSource(REPO, "unused", session_links=path)
    with (
        patch.object(source, "github_snapshot", return_value=data),
        patch.object(source, "business_status", return_value=None),
        patch.object(source, "handoff_comments", return_value={}),
    ):
        assert reader()["trace"]["evidence"] == "verified"
        for key, value in [
            ("repository", "another/project"),
            ("project_id", "p2"),
            ("revision", "b" * 40),
        ]:
            path.write_text(json.dumps(dict(doc, **{key: value})))
            assert reader()["trace"]["evidence"] == "rejected"
        path.write_text('{"version":1,"version":1}')
        assert reader()["trace"]["evidence"] == "rejected"
        path.unlink()
        assert reader()["trace"]["evidence"] == "rejected"
        assert "trace" not in reader.previous


def test_wrong_project_missing_assignment_and_late_observation(tmp_path):
    data, doc = sample()
    doc["links"][0]["observed_at"] = (NOW - timedelta(seconds=301)).isoformat()
    assert project(tmp_path / "f", data, doc)["rows"][0]["activity"] == "ended"
    data["assignments"][0]["agent_id"] = "other"
    assert trace(data, REPO)["sessions"] == 1
    data["sessions"][0]["project_id"] = "other-project"
    with pytest.raises(ValueError):
        trace(data, REPO)


@pytest.mark.parametrize("status", ["in_review", "handed_off"])
def test_released_attempt_does_not_borrow_current_session_activity(tmp_path, status):
    data, doc = sample()
    old, current = data["assignments"]
    old.update(status=status, lease_status="released")
    current.update(status="active", session_id="s1")
    data["sessions"][0]["status"] = "active"
    doc["links"][3]["session_id"] = "s1"
    doc["links"][0]["observed_at"] = (NOW - timedelta(seconds=2)).isoformat()
    doc["links"][1]["observed_at"] = doc["links"][2]["observed_at"] = NOW.isoformat()
    original = copy.deepcopy(data)
    result = project(tmp_path / "file", data, doc)
    assert result["evidence"] == "verified"
    assert [row["activity"] for row in result["rows"]] == [
        "unknown",
        "unknown",
        "unknown",
        "running",
    ]
    assert (result["attempts"], result["sessions"], result["threads"], result["unassigned"]) == (
        2,
        3,
        2,
        2,
    )
    assert all(row["shared"] for row in result["rows"] if row["session_id"] == "s1")
    assert data == original


def test_release_is_independent_of_session_end_and_observation_age(tmp_path):
    data, doc = sample()
    old, current = data["assignments"]
    old.update(status="handed_off", lease_status="held")
    current.update(status="delivered", lease_status="unknown")
    path = tmp_path / "file"
    before = project(path, data, doc)
    assert [r["activity"] for r in before["rows"]] == [
        "ended",
        "disconnected",
        "waiting_input",
        "running",
    ]
    assert [a["lease_status"] for a in data["assignments"]] == ["held", "unknown"]
    old["lease_status"] = "released"
    assert [r["activity"] for r in project(path, data, doc)["rows"]] == [
        "ended",
        "unknown",
        "unknown",
        "running",
    ]
    assert trace(data, REPO)["rows"][0]["activity"] == "ended"
    data["sessions"][0]["status"] = "waiting_input"
    assert trace(data, REPO)["rows"][0]["activity"] == "unknown"
    data["sessions"][0]["control_status"] = "stopped"
    assert trace(data, REPO)["rows"][0]["activity"] == "ended"


def test_no_double_root_or_duplicate_binding(tmp_path):
    data, doc = sample()
    doc["links"].append(doc["links"][0])
    assert project(tmp_path / "f", data, doc)["evidence"] == "rejected"


@pytest.mark.parametrize(
    "stamp",
    [
        "20261130T235959Z",
        "2026-11-30T23:59:59+00:60",
        "2026-11-30T23:59:59.0+00",
        "2026-11-30T23:59:59+00:00:01",
        "2026-11-30T23:59:59,123Z",
        "2026-11-30T23:59:59+24:00",
        "2026-11-31T23:59:59Z",
        "2026-11-30T23:59:59",
    ],
)
def test_bad_link_time_keeps_workbench_readable_and_recovers(tmp_path, stamp):
    data, doc = sample()
    original = copy.deepcopy(data)
    path = tmp_path / "links"
    good = project(path, data, doc)
    last = doc["links"][-1]
    saved = last["observed_at"]
    last["observed_at"] = stamp
    result = project(path, data, doc)
    assert result["evidence"] == "rejected"
    assert (result["attempts"], result["sessions"], result["threads"]) == (2, 2, 0)
    assert all(row["observed_at"] is None and row["device_id"] is None for row in result["rows"])
    last["observed_at"] = saved
    assert project(path, data, doc) == good
    assert data == original


@pytest.mark.parametrize(
    "stamp,expected",
    [
        ("2026-11-30t23:55:00z", "disconnected"),
        ("2026-12-01t05:25:00.001+05:30", "running"),
        ("2026-11-30T19:55:00.123456-04:00", "running"),
        ("2026-12-01T00:00:00Z", "running"),
    ],
)
def test_link_clock_uses_the_instant_and_exposes_projection_time(tmp_path, stamp, expected):
    data, doc = sample()
    doc["links"][-1]["observed_at"] = stamp
    result = project(tmp_path / "links", data, doc)
    assert result["evidence"] == "verified"
    row = next(r for r in result["rows"] if r["session_id"] == "s4")
    assert row["activity"] == expected
    assert row["observed_at"] == stamp.upper()
