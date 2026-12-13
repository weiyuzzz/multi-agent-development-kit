from datetime import UTC, datetime, timedelta

import pytest

from madk_core.overview import render
from madk_core.overview.__main__ import demo
from madk_core.web_access import Authority, Grant, ReadAPI


def test_leader_has_no_other_project_in_source():
    assert "orbit" not in demo(leader=True)
    assert "orbit" in demo()
    assert "心跳已过期" in demo()
    assert "未知会话 1" in demo()


def test_scope_revocation_and_conflict():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    auth = Authority(leaders={"alpha": "alice"}, clock=lambda: now)
    auth.provision("alice", Grant("leader", frozenset({"alpha"})))
    session = auth.issue("alice", ttl=timedelta(seconds=10))
    worker = {
        "project_id": "alpha",
        "agent_id": "agent",
        "membership": "enabled",
        "quota_remaining_percent": 0,
        "extra": "PRIVATE_FIELD",
    }
    data = {"projects": [{"project_id": "alpha"}, {"project_id": "beta"}], "workers": [worker]}
    api = ReadAPI(auth, data)
    html = render(api, session, ["alpha"])
    assert "PRIVATE_FIELD" not in html and "剩余额度 0%" in html
    with pytest.raises(PermissionError):
        render(api, session, ["alpha", "beta"])
    data["workers"].append({**worker, "membership": "disabled"})
    with pytest.raises(PermissionError):
        render(api, session, ["alpha"])
    data["workers"].pop()
    auth.logout(session)
    with pytest.raises(PermissionError):
        render(api, session, ["alpha"])


def test_no_partial_snapshot_when_session_expires():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    auth = Authority(leaders={}, clock=lambda: now)
    auth.provision("operator", Grant("admin", frozenset({"alpha"})))
    session = auth.issue("operator", ttl=timedelta(seconds=1))

    class ExpiringAPI(ReadAPI):
        def read(self, *args, **kwargs):
            nonlocal now
            result = super().read(*args, **kwargs)
            now += timedelta(seconds=1)
            return result

    with pytest.raises(PermissionError):
        render(ExpiringAPI(auth, {"projects": [{"project_id": "alpha"}]}), session, ["alpha"])
