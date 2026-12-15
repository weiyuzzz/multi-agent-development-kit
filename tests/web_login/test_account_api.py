import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from madk_core.engine import ProtocolEngine
from madk_core.enums import AssignmentStatus, LeaseStatus
from madk_core.errors import ConflictError, PolicyViolation
from madk_core.models import Assignment, ExecutionLease
from madk_core.policy import ensure_account_can_start
from madk_core.web_login.accounts import AccountJournal, transition

from .test_access_scope import ORIGIN, setup

ADD = {
    "version": 0,
    "action": "register",
    "account_id": "sample",
    "platform": "test",
    "username": "显示名称",
    "platform_account_id": "stable",
}
URL = "/api/accounts"


def command(action, version):
    return {"account_id": "sample", "action": action, "version": version}


def headers(client):
    return {"Origin": ORIGIN, "X-MADK-CSRF": client.get("/auth/session").json["csrf"]}


def test_lifecycle_and_replay(tmp_path):
    directory = tmp_path / "pilot"
    journal = AccountJournal(directory)
    client, _, _ = setup(tmp_path, "admin", journal=journal)
    assert client.get("/api/access").json["accountAdmin"]

    def write(data):
        return client.post(URL, headers=headers(client), json=data)

    assert write(ADD).status_code == 200
    assert write(ADD).status_code == 409
    assert write({**ADD, "account_id": "other", "version": 1}).status_code == 409
    assert write(command("retire", 1)).status_code == 409
    for version, action in enumerate(
        ["suspend", "finalize", "restore", "suspend", "finalize", "retire"], 1
    ):
        data = command(action, version)
        if action in ("finalize", "retire"):
            assert write(data).json == {"error": "reconciliation"}
            report = {
                "event": client.get(URL).json["audit"][0]["id"],
                "observed_at": int(time.time()),
                "account_id": "sample",
                "open_leases": ["one"],
                "memberships": [],
                "all_projects_checked": True,
            }
            journal.clearance.write_text(json.dumps(report))
            assert write(data).status_code == 409
            report["open_leases"] = []
            journal.clearance.write_text(json.dumps(report))
        receipt = write(data)
        assert receipt.status_code == 200
        result = client.get(URL).json
        assert result["version"] == receipt.json["version"] == version + 1
        assert result["audit"][0]["id"] == receipt.json["event"]
        assert result["audit"][0]["actor"] == "a"
    assert AccountJournal(directory).read()["accounts"][0]["status"] == "removed"
    assert write(command("restore", 7)).status_code == 409
    assert len(journal.store.read_all()) == 7


def test_leader_denied(tmp_path):
    client, _, _ = setup(tmp_path, "leader", journal=AccountJournal(tmp_path))
    assert not client.get("/api/access").json["accountAdmin"]
    assert client.get(URL).status_code == 403
    assert client.post(URL, json=ADD, headers=headers(client)).status_code == 403
    assert not (tmp_path / "accounts.jsonl").exists()


def test_invalid_command_and_old_policy(tmp_path):
    client, path, _ = setup(tmp_path, "admin", journal=AccountJournal(tmp_path))
    auth = headers(client)
    assert client.post(URL, json=ADD, headers={"Origin": ORIGIN}).status_code == 403
    for row in [{**ADD, "version": False}, {**ADD, "role": "admin"}, {**ADD, "username": ""}]:
        assert client.post(URL, json=row, headers=auth).status_code == 400
    assert (
        client.post(
            URL, data='{"action":"x","action":"y"}', content_type="application/json", headers=auth
        ).status_code
        == 400
    )
    path.write_text("{}")
    assert client.post(URL, json=ADD, headers=auth).status_code == 403


def test_concurrent_writers(tmp_path):
    def write(n):
        try:
            return AccountJournal(tmp_path).change(
                {**ADD, "account_id": str(n), "platform_account_id": str(n)}, "actor"
            )["version"]
        except ConflictError:
            return 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, range(2))) == [0, 1]
    assert AccountJournal(tmp_path).read()["version"] == 1


def test_pause_keeps_lease_and_cancels_reservation():
    engine = ProtocolEngine()
    transition(engine, ADD, "actor")
    engine.leases["lease"] = ExecutionLease("lease", "active", "one", "sample", "worker", "session")
    engine.assignments["next"] = Assignment(
        "next", "two", "org/repo#1", "worker", "sample", "other", AssignmentStatus.RESERVED
    )
    transition(engine, command("suspend", 1), "actor")
    assert engine.assignments["next"].status == AssignmentStatus.CANCELLED
    assert engine.leases["lease"].status == LeaseStatus.HELD
    with pytest.raises(PolicyViolation):
        ensure_account_can_start(engine.accounts["sample"])
    with pytest.raises(PolicyViolation):
        transition(engine, command("finalize", 2), "actor")
