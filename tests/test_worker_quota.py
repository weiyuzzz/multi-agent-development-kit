"""Local App Server inputs only. No login, live Worker or remote writes."""

import json
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from test_goal_lifecycle import LEADER, managed  # noqa: F401

from madk_core import auto_worker, automation
from madk_core.errors import PolicyViolation

RESET = 2_100_000_000
SHORT = {"windowDurationMins": 300, "usedPercent": 10, "resetsAt": RESET}
WEEK = {"windowDurationMins": 10080, "usedPercent": 92, "resetsAt": RESET + 3600}
DEFAULT = {"primary": SHORT, "limitId": "codex"}
USER = {
    "type": "chatgpt",
    "email": "offline@example.invalid",
    "planType": "business",
    "workspaceName": "offline-team",
}
LOGIN = {"account": USER, "userId": "sample-user", "requiresOpenaiAuth": True}


def probe(tmp_path, monkeypatch, reply, before=LOGIN, after=LOGIN):
    logins = iter([before, after])
    calls = []

    def call(method, params):
        calls.append((method, params))
        if method == "account/read":
            return next(logins)
        assert method == "account/rateLimits/read"
        return reply

    server = SimpleNamespace(call=call)
    monkeypatch.setattr(auto_worker, "connect", lambda *a, **kw: nullcontext(server))
    args = SimpleNamespace(
        device="worker", state_dir=tmp_path, heartbeat_dir=tmp_path, quota_snapshot=tmp_path / "q"
    )
    auto_worker.probe(args, "project", "acct")
    return calls


@pytest.mark.parametrize(
    ("limits", "remaining", "reset"),
    [
        ({"rateLimitsByLimitId": {"codex": {"secondary": WEEK}}}, 8, RESET + 3600),
        ({"rateLimits": {"primary": SHORT, "secondary": WEEK}}, 8, RESET),
        ({"rateLimits": {"secondary": dict(WEEK, usedPercent=100)}}, 0, RESET + 3600),
        ({"rateLimits": {"primary": dict(SHORT, usedPercent=0)}}, 100, RESET),
        ({"rateLimits": {"primary": dict(SHORT, windowDurationMins=None)}}, 90, RESET),
    ],
)
def test_report_only_validated_main_windows(
    tmp_path, monkeypatch, capsys, limits, remaining, reset
):
    calls = probe(tmp_path, monkeypatch, {"rateLimits": DEFAULT, **limits})
    read = ("account/read", {"refreshToken": False})
    assert calls == [read, ("account/rateLimits/read", {"excludeResetCreditDetails": True}), read]
    row = json.loads((tmp_path / "q/acct.json").read_text())
    assert row["remaining_percent"] == remaining
    assert row["reset_at"] == auto_worker.utc_time(
        datetime.fromtimestamp(reset, UTC).isoformat()
    )
    assert row["hint"] == ("pause" if remaining <= 15 else "none")
    assert len(list(tmp_path.glob("madk-heartbeat-*.json"))) == 1
    exported = capsys.readouterr().out + "".join(f.read_text() for f in tmp_path.rglob("*.json"))
    for marker in (USER["email"], USER["workspaceName"], LOGIN["userId"], USER["planType"]):
        assert marker not in exported


@pytest.mark.parametrize(
    "reply",
    [
        {"rateLimitsByLimitId": {"codex": {}}},
        {"rateLimitsByLimitId": {"codex": None}},
        {"rateLimitsByLimitId": {"codex": dict(DEFAULT, limitId="other")}},
        {"rateLimitsByLimitId": {"other": DEFAULT}},
        {"rateLimitsByLimitId": []},
        {"rateLimits": dict(DEFAULT, limitId="other")},
        {"rateLimits": dict(DEFAULT, spendControlReached=True)},
        {"rateLimits": dict(DEFAULT, rateLimitReachedType="rate_limit_reached")},
        {
            "rateLimitsByLimitId": {"codex": DEFAULT},
            "rateLimits": dict(DEFAULT, spendControlReached=True),
        },
        {
            "rateLimitsByLimitId": {"codex": DEFAULT},
            "rateLimits": dict(DEFAULT, rateLimitReachedType="rate_limit_reached"),
        },
        {"rateLimits": dict(DEFAULT, planType="plus")},
        {"ordinaryUsageAllowed": False},
        {"ordinaryUsageAllowed": 1},
        {"rateLimits": {"credits": {"hasCredits": True, "balance": "9"}}},
        {"rateLimits": dict(DEFAULT, secondary=SHORT)},
        {"rateLimits": dict(DEFAULT, secondary={})},
        *[
            {"rateLimits": dict(DEFAULT, secondary=dict(WEEK, **bad))}
            for bad in [
                {"resetsAt": True}, {"resetsAt": 253402300800}, {"resetsAt": None},
                {"usedPercent": -1}, {"usedPercent": 101}, {"usedPercent": False},
                {"windowDurationMins": 0}, {"windowDurationMins": None},
            ]
        ],
    ],
)
def test_no_probe_publication_on_ambiguous_or_denied_limits(tmp_path, monkeypatch, reply):
    with pytest.raises(PolicyViolation):
        probe(tmp_path, monkeypatch, {"rateLimits": DEFAULT, **reply})
    assert not list(tmp_path.rglob("*"))


@pytest.mark.parametrize(
    "after",
    [
        {"account": None},
        dict(LOGIN, userId="another-user"),
        dict(LOGIN, account=dict(USER, email="different@example.invalid")),
        dict(LOGIN, account=dict(USER, workspaceName="another-team")),
        dict(LOGIN, account=dict(USER, planType="plus")),
        dict(LOGIN, workspaceRouting={"chatgptAccountId": "another-route"}),
    ],
)
def test_changed_login_does_not_refresh_existing_files(tmp_path, monkeypatch, after):
    probe(tmp_path, monkeypatch, {"rateLimits": DEFAULT})
    previous = {p: p.read_bytes() for p in tmp_path.rglob("*.json")}
    with pytest.raises(PolicyViolation) as error:
        probe(tmp_path, monkeypatch, {"rateLimits": DEFAULT}, after=after)
    assert "offline" not in str(error.value)
    assert previous == {p: p.read_bytes() for p in tmp_path.rglob("*.json")}


def test_reject_wrong_account_and_unidentified_session(tmp_path, monkeypatch):
    route = dict(LOGIN, workspaceRouting={"chatgptAccountId": "local-id"})
    with pytest.raises(PolicyViolation):
        probe(tmp_path, monkeypatch, {"rateLimits": DEFAULT, "accountId": "other"}, route, route)
    for login in [{"account": {"type": "apiKey"}}, {"account": dict(USER, email=None)}]:
        with pytest.raises(PolicyViolation):
            probe(tmp_path, monkeypatch, {"rateLimits": DEFAULT}, login, login)
    assert not list(tmp_path.rglob("*"))


def test_failed_probe_stops_leader_before_dispatch(managed, monkeypatch):  # noqa: F811
    adapter, args = managed
    args.authorize = lambda *a: None
    args.confirm_merge = False
    monkeypatch.setattr(automation, "_child", lambda *a: SimpleNamespace(wait=lambda: 1))
    monkeypatch.setattr(automation.leader_host, "cycle", lambda *a: pytest.fail("placement"))
    before = adapter.client.put_count
    with pytest.raises(PolicyViolation, match="Worker probe failed"):
        automation.coordinate(adapter, LEADER, args)
    assert adapter.client.put_count == before and not adapter.read_events()



def test_matching_routing_ignores_unrelated_feature_cap(tmp_path, monkeypatch):
    login = dict(LOGIN, workspaceRouting={"chatgptAccountId": "workspace-1"})
    reply = {
        "accountId": "workspace-1",
        "ordinaryUsageAllowed": True,
        "rateLimits": {"limitId": "other", "spendControlReached": True},
        "rateLimitsByLimitId": {
            "codex": {"secondary": WEEK, "planType": "business", "spendControlReached": False}
        },
    }
    probe(tmp_path, monkeypatch, reply, login, login)
    row = json.loads((tmp_path / "q/acct.json").read_text())
    assert row["remaining_percent"] == 8
