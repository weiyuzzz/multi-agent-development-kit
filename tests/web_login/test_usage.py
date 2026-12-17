import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from madk_core.registry_sync import RegistrySync
from madk_core.web_login.accounts import AccountJournal
from madk_core.web_login.usage import freshness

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
        sync.enqueue(
            pid,
            list(enumerate(rows, 1)),
            through_revision=len(rows),
            synced_at="2026-02-01T10:20:00Z",
        )
    sync.recover()
    admin = client.get("/api/usage")
    assert len(admin.json["projects"]) == 2
    assert b"beta-private" in admin.data
    leader, _, _ = setup(tmp_path, journal=AccountJournal(tmp_path))
    result = leader.get("/api/usage")
    assert b"beta" not in result.data and b"session" not in result.data
    assert len(result.json["projects"]) == 1
    account = result.json["projects"][0]["accounts"][0]
    assert account["leases"] and len(account["quotas"]) == 1
    assert account["quotas"][0]["value"] == 64
    assert account["quotas"][0]["freshness"] == "stale"
    sync.enqueue_unavailable("one")
    assert leader.get("/api/usage").status_code == 503
    sync.recover()
    offline = leader.get("/api/usage").json["projects"][0]
    assert offline["status"] == "offline" and offline["accounts"][0]["leases"]


def test_time():
    now = datetime.now(UTC)
    assert freshness(None, now) == "missing"
    assert freshness(now.isoformat(), now) == "fresh"
    assert freshness((now + timedelta(seconds=1)).isoformat(), now) == "future"
