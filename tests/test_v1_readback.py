"""Compare the two merged read surfaces on shared synthetic data, without a UI deployment."""

import json
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from http.client import HTTPConnection

import pytest

from madk_core.monitoring.__main__ import NOW, SNAPSHOT
from madk_core.overview import render
from madk_core.web_access import Authority, Grant, ReadAPI
from madk_core.web_read_api import serve_status


def test_leader_readback_after_change_and_revocation():
    source = deepcopy(SNAPSHOT)
    source["projects"].append({"project_id": "other-project"})
    source["assignments"].append(
        {**source["assignments"][0], "project_id": "other-project", "issue_ref": "hidden/app#2"}
    )
    auth = Authority(leaders={"demo": "lead"}, clock=lambda: datetime.fromisoformat(NOW))
    auth.provision("lead", Grant("leader", frozenset({"demo"})))
    session = auth.issue("lead", ttl=timedelta(seconds=60))
    reader = ReadAPI(auth, source)
    loads = []

    def load(project):
        loads.append(project)
        return source

    with serve_status(authority=auth, load_snapshot=load) as server:
        handle = server.grant("lead")

        def get(project, resource, expected=200):
            with closing(HTTPConnection("127.0.0.1", server.port, timeout=5)) as conn:
                conn.request(
                    "GET",
                    f"/v1/projects/{project}/{resource}",
                    headers={"Authorization": f"Bearer {handle}"},
                )
                response = conn.getresponse()
                assert response.status == expected
                document = json.loads(response.read())
                assert "hidden/app" not in str(document)
                return document

        for state, label in (("active", "执行中"), ("blocked", "受阻派单")):
            source["assignments"][0]["status"] = state
            summary = get("demo", "status")["data"]
            assert summary["by_status"] == {state: 1}
            assert get("demo", "assignments/attempt-1")["data"]["status"] == state
            html = render(reader, session, ["demo"])
            assert f"<small>{label}</small><b>1</b>" in html
            assert "hidden/app" not in html and "other-project" not in html

        denied = get("other-project", "status", 403)
        with pytest.raises(PermissionError):
            render(reader, session, ["demo", "other-project"])
        auth.provision("lead", None)
        assert get("demo", "status", 403) == denied
        with pytest.raises(PermissionError):
            render(reader, session, ["demo"])
        assert loads == ["demo"] * 4
