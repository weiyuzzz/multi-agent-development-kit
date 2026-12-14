import json
from contextlib import closing
from http.client import HTTPConnection

from madk_core.web_read_api import serve
from madk_core.web_read_api.writes import WriteOps

DENIED = {"schema_version": "1.0", "error": "forbidden"}


def post(demo, path, token=None, body=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = json.dumps(body).encode() if body is not None else b""
    with closing(HTTPConnection("127.0.0.1", demo.port, timeout=5)) as client:
        client.request("POST", path, body=payload, headers=headers)
        response = client.getresponse()
        return response.status, json.loads(response.read())


def make_ops(tmp_path, state):
    def set_paused(project_id, paused):
        state["paused"] = paused
        return True

    def record_quota(project_id, fields):
        state["quota"] = fields
        return "obs-1"

    return WriteOps(
        audit_path=tmp_path / "audit.jsonl", set_paused=set_paused, record_quota=record_quota
    )


def test_writes_disabled_by_default():
    with serve() as demo:
        token = demo.grant("alice")
        assert post(demo, "/v1/projects/alpha/dispatch/pause", token)[0] == 405


def test_pause_resume_and_quota_with_audit(tmp_path):
    state = {}
    with serve(write_ops=make_ops(tmp_path, state)) as demo:
        alice = demo.grant("alice")
        bob = demo.grant("bob")
        assert post(demo, "/v1/projects/alpha/dispatch/pause") == (403, DENIED)
        assert post(demo, "/v1/projects/alpha/dispatch/pause", bob) == (403, DENIED)
        status, data = post(demo, "/v1/projects/alpha/dispatch/pause", alice)
        assert status == 200 and data["paused"] is True and state["paused"] is True
        status, data = post(demo, "/v1/projects/alpha/dispatch/resume", alice)
        assert status == 200 and data["paused"] is False
        body = {
            "account_id": "acct-1",
            "remaining": 42.5,
            "reset_at": "2026-12-14T00:00:00Z",
            "source": "manual",
            "session_id": "run-1",
        }
        status, data = post(demo, "/v1/projects/alpha/quota", alice, body)
        assert status == 200 and data["observation_id"] == "obs-1"
        assert state["quota"]["remaining"] == 42.5
        bad = dict(body, remaining=150)
        assert post(demo, "/v1/projects/alpha/quota", alice, bad) == (403, DENIED)
    entries = [json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [e["action"] for e in entries] == [
        "dispatch.pause",
        "dispatch.resume",
        "quota.record",
        "quota.record",
    ]
    assert entries[0]["subject"] == "alice" and entries[-1]["ok"] is False
