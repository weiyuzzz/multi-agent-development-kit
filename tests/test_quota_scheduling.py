import pytest

from madk_core.quota_scheduling import suggest_schedule


def worker(name, remaining=None, *, registration="enabled", counts=None, latest=None, quota=None):
    row = {"worker": name, "registration": registration, "counts": counts or {}}
    if quota is not None:
        row["quota"] = quota
    elif remaining is not None:
        row["quota"] = {
            "state": "known",
            "remaining_percent": remaining,
            "hint": "pause" if remaining <= 15 else "none",
        }
    if latest is not None:
        row["latest"] = latest
    return row


def test_ranks_available_by_remaining_then_name():
    result = suggest_schedule([worker("b", 50), worker("a", 50), worker("c", 90)])
    assert [(r["worker"], r["rank"]) for r in result["available"]] == [
        ("c", 1),
        ("a", 2),
        ("b", 3),
    ]
    assert result["execution_authorized"] is False


def test_low_quota_paused_and_reassignment_suggested():
    latest = {"state": "active", "assignment": "asg_1", "issue": "o/r#1"}
    result = suggest_schedule([worker("low", 10, counts={"active": 1}, latest=latest), worker("ok", 80)])
    assert result["pause"] == [{"worker": "low", "remaining_percent": 10, "reason": "low_quota"}]
    assert result["busy"][0]["worker"] == "low"
    assert result["reassign"] == [
        {
            "worker": "low",
            "assignment": "asg_1",
            "issue": "o/r#1",
            "suggested_worker": "ok",
            "reason": "low_quota",
        }
    ]


def test_reassignment_without_candidate_is_explicit():
    latest = {"state": "reserved", "assignment": "asg_2", "issue": "o/r#2"}
    result = suggest_schedule([worker("low", 0, counts={"reserved": 1}, latest=latest)])
    assert result["reassign"][0]["suggested_worker"] is None
    assert result["reassign"][0]["reason"] == "no_available_worker"


def test_unknown_quota_is_verify_never_available():
    result = suggest_schedule(
        [
            worker("missing"),
            worker("expired", quota={"state": "expired", "hint": "verify"}),
            worker("summary", quota={"state": "known", "value": 70}),
        ]
    )
    assert [r["worker"] for r in result["available"]] == ["summary"]
    assert {r["worker"]: r["reason"] for r in result["verify"]} == {
        "missing": "quota_unknown",
        "expired": "quota_expired",
    }


def test_busy_and_disabled_workers_are_not_available():
    result = suggest_schedule(
        [
            worker("busy", 90, counts={"active": 1}),
            worker("off", 90, registration="disabled"),
            worker("review", 90, counts={"delivered": 1}),
        ]
    )
    assert not result["available"]
    assert [r["worker"] for r in result["busy"]] == ["busy", "review"]
    assert result["busy"][0]["worker"] == "busy"
    assert result["unavailable"] == [{"worker": "off", "reason": "not_enabled"}]


def test_invalid_readings_and_threshold():
    result = suggest_schedule([worker("bad", quota={"state": "known", "value": 101})])
    assert result["verify"] == [{"worker": "bad", "reason": "quota_conflict"}]
    with pytest.raises(ValueError):
        suggest_schedule([], pause_threshold=101)
