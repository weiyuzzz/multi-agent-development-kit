from datetime import UTC, datetime, timedelta

import pytest

from madk_core.overview import project_data
from madk_core.read_access import Authority, Grant, ReadAPI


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
    foreign = dict(worker, project_id="beta", quota_remaining_percent=99)
    data = {
        "projects": [{"project_id": "alpha"}, {"project_id": "beta"}],
        "workers": [worker, foreign],
    }
    api = ReadAPI(auth, data)
    panel = project_data(api, session, ["alpha"])
    (visible,) = panel["alpha"]["workers"]
    assert "PRIVATE_FIELD" not in str(panel) and visible["quota_remaining_percent"] == 0
    assert visible["project_id"] == "alpha"
    with pytest.raises(PermissionError):
        project_data(api, session, ["alpha", "beta"])
    data["workers"].append({**worker, "membership": "disabled"})
    with pytest.raises(PermissionError):
        project_data(api, session, ["alpha"])
    data["workers"].pop()
    auth.logout(session)
    with pytest.raises(PermissionError):
        project_data(api, session, ["alpha"])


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
        project_data(ExpiringAPI(auth, {"projects": [{"project_id": "alpha"}]}), session, ["alpha"])


def test_local_host_samples_are_read_only_and_scoped(tmp_path):
    import sqlite3
    import time
    from contextlib import closing

    from madk_core.overview.source import with_local_hosts
    from madk_core.worker_host.store import StateStore

    row = {"project_id": "a", "agent_id": "one", "availability": "unknown"}
    snapshot = {"project_id": "a", "workers": [row]}
    with pytest.raises(sqlite3.OperationalError):
        with_local_hosts(snapshot, tmp_path)
    assert not list(tmp_path.iterdir())
    store = StateStore(tmp_path)
    with store.write() as db:
        db.execute("INSERT INTO workers(project,worker,running,heartbeat) VALUES ('b','one',1,?)",
                   (time.time(),))
    assert with_local_hosts(snapshot, tmp_path) == snapshot
    with store.write() as db:
        db.execute("INSERT INTO workers(project,worker,running,heartbeat) VALUES ('a','one',1,?)",
                   (time.time(),))
    observed = with_local_hosts(snapshot, tmp_path)["workers"][0]
    assert observed["availability"] == "online" and "host" not in observed
    sampled = datetime.fromisoformat(observed["heartbeat_observed_at"])
    assert sampled >= datetime.fromisoformat(observed["heartbeat_at"])
    assert row["availability"] == "unknown"
    for age in (30, -30):
        with store.write() as db:
            db.execute("UPDATE workers SET heartbeat=?", (time.time() - age,))
        assert with_local_hosts(snapshot, tmp_path)["workers"][0]["availability"] == "unknown"
    with (
        closing(StateStore(tmp_path, read_only=True).connect()) as db,
        pytest.raises(sqlite3.OperationalError),
    ):
        db.execute("DELETE FROM workers")


def test_host_same_tick_rounding_preserves_freshness(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from madk_core.overview import source
    from madk_core.worker_host import store

    # A shared Windows clock tick rounds up in Unix time and down in datetime.now.
    tick = 1_800_000_000.0000007
    truncated = datetime.fromtimestamp(int(tick), UTC)
    monkeypatch.setattr(source, "datetime", SimpleNamespace(now=lambda tz: truncated))
    monkeypatch.setattr(source, "time", lambda: tick)
    monkeypatch.setattr(store, "time", SimpleNamespace(time=lambda: tick))
    snapshot = {"project_id": "a", "workers": [{"project_id": "a", "agent_id": "one"}]}
    state = store.StateStore(tmp_path)
    with state.write() as db:
        db.execute(
            "INSERT INTO workers(project,worker,running,heartbeat) VALUES ('a','one',1,?)",
            (tick,),
        )
    row = source.with_local_hosts(snapshot, tmp_path)["workers"][0]
    assert row["availability"] == "online"
    assert row["freshness"] == "fresh"
    monkeypatch.setattr(source, "time", lambda: tick - 1)
    assert source.with_local_hosts(snapshot, tmp_path)["workers"][0]["freshness"] == "unknown"


def test_activity_window_tracks_check_time_and_excludes_payload(monkeypatch):
    from madk_core.overview import source
    from madk_core.overview.github import _activity

    now = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
    events = [{"recorded_at": (now - timedelta(minutes=n)).isoformat(), "payload": "private"}
              for n in (0, 0, 59, 60)]
    counts = _activity(events)
    assert _activity([{}]) is None
    assert sum(counts.values()) == 4
    monkeypatch.setattr(source, "github_snapshot", lambda *_: {"activity": counts})
    monkeypatch.setattr(source, "datetime", type("Clock", (), {"now": lambda tz: now}))
    reader = source.ProjectSource("owner/project", "test")
    data = reader()
    assert data["activity"] == [1] + [0] * 58 + [2]
    assert "private" not in str(data)
    now += timedelta(minutes=1)
    assert reader() == data
    reader.next_check = 0
    assert reader()["activity"] == [0] * 58 + [2, 0]
