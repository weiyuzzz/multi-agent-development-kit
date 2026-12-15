import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from jsonschema import Draft202012Validator

from madk_core.overview import source
from madk_core.overview.business import business_status
from madk_core.overview.heartbeat import observation, publish, report_path, with_reports
from madk_core.worker_host.store import StateStore

REPO = "allowed/repo"
SHA = "a" * 40


class Client:
    conclusion = "success"

    def get_json(self, path, *, params):
        assert path.startswith("/repos/allowed/repo/")
        row = {
            "number": 1,
            "state": "open",
            "title": "Issue",
            "updated_at": "2026-01-01T12:30:00Z",
            "body": "PRIVATE",
        }
        if path.endswith("/issues"):
            return [row, {"pull_request": {}}]
        if path.endswith("/pulls"):
            return [dict(row, number=2, head={"sha": SHA})]
        if path.endswith(f"/{SHA}/check-runs"):
            run = {"status": "completed", "conclusion": self.conclusion, "head_sha": SHA}
            return {"total_count": 1, "check_runs": [run]}
        assert path.endswith(f"/{SHA}/status")
        return {"total_count": 0, "sha": SHA}


def test_scoped_business_refresh(monkeypatch):
    assert business_status(None, REPO, []) is None
    assert business_status(None, "../bad", ["../bad"]) is None
    project = {"activity": None, "repositories": [REPO], "revision": "b" * 40}
    monkeypatch.setattr(source, "github_snapshot", lambda *_: project)
    reader = source.ProjectSource("a/p", "unused", business_repository=REPO)
    reader.client = Client()
    result = reader()
    assert "PRIVATE" not in str(result) and "repositories" not in result
    assert len(result["business"]["issues"]["rows"]) == 1
    assert result["business"]["pulls"]["rows"][0]["ci"] == "success"
    reader.client.conclusion = "failure"
    reader.next_check = 0
    assert reader()["business"]["pulls"]["rows"][0]["ci"] == "failure"


def test_independent_missing_evidence():
    class Partial(Client):
        def get_json(self, path, *, params):
            if path.endswith(("/issues", "/check-runs")):
                raise OSError("private upstream details")
            return super().get_json(path, params=params)

    status = business_status(Partial(), REPO, [REPO])
    assert status["issues"] is None
    assert status["pulls"]["rows"][0]["ci"] == "unknown"


def test_synced_report_same_clock_tick(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from madk_core.overview import heartbeat

    tick = 1_800_000_000.0000007
    report = {
        "version": 1,
        "project": "p",
        "worker": "agent",
        "heartbeat_at": tick,
        "observed_at": tick,
        "stale_after_seconds": 10,
        "online_status": "online",
    }
    report_path(tmp_path, "p", "agent").write_text(json.dumps(report))
    snapshot = {"project_id": "p", "workers": [{"agent_id": "agent"}]}
    monkeypatch.setattr(heartbeat, "time", SimpleNamespace(time=lambda: tick))
    assert with_reports(snapshot, tmp_path)["workers"][0]["availability"] == "online"
    monkeypatch.setattr(heartbeat, "time", SimpleNamespace(time=lambda: tick - 1))
    assert with_reports(snapshot, tmp_path) == snapshot


def test_host_report_scope_expiry_and_redaction(tmp_path):
    store = StateStore(tmp_path / "host")
    with store.write() as db:
        db.execute(
            "INSERT INTO workers(project,worker,running,heartbeat,last_error) "
            "VALUES ('p','agent',1,?,'PRIVATE')",
            (time.time(),),
        )
    publish(StateStore(store.root, read_only=True), tmp_path, "p", "agent")
    path = report_path(tmp_path, "p", "agent")
    item = json.loads(path.read_bytes())
    schema = Path(__file__).parents[2] / "schemas/monitoring/heartbeat-report.schema.json"
    Draft202012Validator(json.loads(schema.read_bytes())).validate(item)
    assert "PRIVATE" not in str(item)
    snapshot = {"project_id": "p", "workers": [{"agent_id": "agent", "membership": "enabled"}]}
    result = with_reports(snapshot, tmp_path)["workers"][0]
    assert result["availability"] == "online" and result["heartbeat_source"] == "synced"
    sampled = datetime.fromtimestamp(item["observed_at"], UTC)
    assert result["heartbeat_observed_at"] == sampled.isoformat()
    now = datetime.now(UTC)
    assert (
        observation(tmp_path, "p", "agent", now + timedelta(minutes=10))["availability"]
        == "unknown"
    )
    assert not observation(tmp_path, "p", "agent", now - timedelta(minutes=10))
    for invalid in ({"project": "other"}, {"worker": "wrong"}, {"extra": 0}):
        path.write_text(json.dumps(item | invalid))
        assert with_reports(snapshot, tmp_path) == snapshot
    path.write_bytes(b"x" * 4097)
    assert with_reports(snapshot, tmp_path) == snapshot
