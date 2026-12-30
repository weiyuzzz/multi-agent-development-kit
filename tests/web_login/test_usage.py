import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from madk_core.registry_sync import RegistrySync
from madk_core.web_login.accounts import AccountJournal
from madk_core.web_login.usage import freshness, view

from .test_access_scope import setup


def test_usage(tmp_path):
    client, _, _ = setup(tmp_path, "admin", journal=AccountJournal(tmp_path))
    assert client.get("/api/usage").json["projects"][0]["freshness"] == "missing"
    sync = RegistrySync(tmp_path / "sync")
    for source, pid in [("alpha", "one"), ("beta", "two")]:
        file = Path("docs/registry-sync/fixtures") / (source + ".jsonl")
        rows = [
            json.loads(line.replace('"' + source + '"', '"' + pid + '"'))
            for line in file.read_text().splitlines()
        ]
        if source == "alpha":
            rows = rows[:4]
            rows[-1]["payload"]["reset_at"] = "2026-02-01T18:05:00+08:00"
        else:
            rows[4]["payload"]["reset_at"] = "2026-02-01T12:30:00Z"
        sync.enqueue(
            pid,
            list(enumerate(rows, 1)),
            through_revision=len(rows),
            synced_at="2026-02-01T10:20:00Z",
        )
    sync.recover()
    admin = client.get("/api/usage")
    assert datetime.fromisoformat(admin.json["generated_at"]).utcoffset() == timedelta(0)
    assert len(admin.json["projects"]) == 2
    assert b"12:30:00" in admin.data
    reset = datetime.fromisoformat("2026-02-01T10:05:00Z")
    for offset, expected in [(-1, "fresh"), (0, "stale"), (1, "stale")]:
        project = view(sync, "one", reset + timedelta(microseconds=offset))
        row = project["accounts"][0]
        assert row["leases"]
        assert row["quotas"][0]["freshness"] == expected
        assert row["quotas"][0]["reset_at"] == "2026-02-01T10:05:00.000000Z"
    assert b"beta-private" in admin.data
    leader, _, _ = setup(tmp_path, journal=AccountJournal(tmp_path))
    result = leader.get("/api/usage")
    assert b"beta" not in result.data and b"session" not in result.data
    assert len(result.json["projects"]) == 1
    assert b"12:30:00" not in result.data
    account = result.json["projects"][0]["accounts"][0]
    assert account["leases"] and len(account["quotas"]) == 1
    assert account["quotas"][0]["value"] == 64
    assert account["quotas"][0]["freshness"] == "stale"
    sync.enqueue_unavailable("one")
    assert leader.get("/api/usage").status_code == 503
    sync.recover()
    offline = leader.get("/api/usage").json["projects"][0]
    assert offline["status"] == "offline" and offline["accounts"][0]["leases"]


def test_mixed_registry_files_never_show_free_capacity(tmp_path):
    import shutil

    client, _, _ = setup(tmp_path, "admin", journal=AccountJournal(tmp_path))
    root = tmp_path / "sync"
    sync = RegistrySync(root)
    events = Path("docs/registry-sync/fixtures/alpha.jsonl").read_text().splitlines()
    rows = [json.loads(line.replace('"alpha"', '"one"')) for line in events]
    for start, end in [(0, 2), (2, 4)]:
        sync.enqueue("one", enumerate(rows[start:end], start + 1),
                     through_revision=end, synced_at="2026-02-01T10:20:00Z")
        sync.recover()
        if end == 2:
            shutil.copyfile(root / "usage.sqlite3", tmp_path / "earlier")
    assert client.get("/api/usage").json["projects"][0]["accounts"][0]["leases"]
    shutil.copyfile(tmp_path / "earlier", root / "usage.sqlite3")
    response = client.get("/api/usage")
    assert response.status_code == 503 and response.json == {"error": "unavailable"}


def test_time():
    now = datetime.now(UTC)
    assert freshness(None, now) == "missing"
    assert freshness(now.isoformat(), now) == "fresh"
    assert freshness((now - timedelta(seconds=900)).isoformat(), now) == "fresh"
    assert freshness((now - timedelta(seconds=901)).isoformat(), now) == "stale"
    assert freshness((now + timedelta(seconds=1)).isoformat(), now) == "future"


def test_web_head_observation_is_not_renewed_by_old_prefix(tmp_path):
    sync = RegistrySync(tmp_path)
    path = Path("docs/registry-sync/fixtures/alpha.jsonl")
    events = [json.loads(line) for line in path.read_text().splitlines()]
    for head, stamp in [(7, "2026-02-01T10:20:00Z"), (6, "2026-02-01T10:37:00Z")]:
        sync.enqueue("alpha", enumerate(events[:head], 1), through_revision=head, synced_at=stamp)
    sync.recover()
    data = view(sync, "alpha", datetime.fromisoformat("2026-02-01T10:37:01Z"))
    assert data["freshness"] == "stale"
    assert data["time"] == "2026-02-01T10:20:00.000000Z"
    assert data["accounts"][0]["leases"][0]["last_synced_at"] == data["time"]
