import json
import time

from madk_core.web_login.accounts import AccountJournal
from madk_core.web_login.local_status import observation
from madk_core.windows_monitor.live import execution, publish, windows

from .test_access_scope import setup


def test_admin_only(tmp_path):
    now = int(time.time())
    sample = {
        "heartbeat": now,
        "execution": "active",
        "checked": now,
        "windows": {"300": {"remaining": 0, "reset": now + 60, "private": "secret"}},
    }
    for role in ("admin", "leader", "worker"):
        directory = tmp_path / role
        directory.mkdir()
        client, _, _ = setup(directory, role, journal=AccountJournal(directory))
        publish(directory, sample)
        response = client.get("/api/usage")
        assert b"secret" not in response.data
        if role == "admin":
            assert response.json["devices"]["windows"]["300"]["remaining"] == 0
        elif role == "leader":
            assert "devices" not in response.json
        else:
            assert response.status_code == 403


def test_expiry_and_recovery(tmp_path):
    assert observation(tmp_path, 500)["status"] == "unconnected"
    sample = {
        "heartbeat": 500,
        "execution": "active",
        "checked": 500,
        "windows": {"300": {"remaining": 10, "reset": 530}},
    }
    publish(tmp_path, sample)
    assert observation(tmp_path, 499)["status"] == "unknown"
    assert observation(tmp_path, 500)["execution"] == "active"
    assert observation(tmp_path, 530)["windows"] == {}
    assert observation(tmp_path, 561)["status"] == "lost"
    assert observation(tmp_path, 561)["execution"] == "unknown"
    publish(
        tmp_path, {**sample, "heartbeat": 800, "windows": {"300": {"remaining": 10, "reset": 950}}}
    )
    assert observation(tmp_path, 800)["windows"] == {}
    (tmp_path / "local-status.json").write_text("{")
    assert observation(tmp_path, 800)["status"] == "unknown"
    publish(tmp_path, sample)
    assert observation(tmp_path, 501)["status"] == "online"


def test_quota():
    row = {"windowDurationMins": 10080, "usedPercent": 0, "resetsAt": 800}
    assert windows({"rateLimits": {"limitId": "other", "primary": row}}) == {}
    assert windows({"rateLimitsByLimitId": {"codex": {"secondary": row}}}) == {
        "10080": {"remaining": 100, "reset": 800}
    }
    row["usedPercent"] = True
    assert windows({"rateLimits": {"limitId": "codex", "primary": row}}) == {}


def test_selected_thread(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    path = (
        tmp_path
        / "sessions/2026/01/01"
        / "rollout-2026-01-01T00-00-00-11111111-1111-1111-1111-111111111111.jsonl"
    )
    path.parent.mkdir(parents=True)
    for kind, expected in [
        ("task_started", "active"),
        ("item_completed", "active"),
        ("task_complete", "completed"),
        ("turn_aborted", "aborted"),
    ]:
        with path.open("a") as f:
            f.write(
                json.dumps(
                    {
                        "timestamp": "1970-01-01T00:10:00Z",
                        "ordinal": 1,
                        "type": "event_msg",
                        "payload": {"type": kind},
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )
        assert execution(path, 610) == expected
        if expected == "active":
            assert execution(path, 730) == "unknown"
