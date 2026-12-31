"""Verify the shared projection after updates and revocation."""

from copy import deepcopy
from datetime import datetime, timedelta

import pytest

from madk_core.monitoring.__main__ import NOW, SNAPSHOT
from madk_core.overview import project_data
from madk_core.read_access import Authority, Grant, ReadAPI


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
    for state in ("active", "blocked"):
        source["assignments"][0]["status"] = state
        panel = project_data(reader, session, ["demo"])
        detail = reader.read(
            {"project_id": "demo", "method": "GET", "resource": "assignments",
             "detail_id": "attempt-1"},
            session=session,
        )
        assert panel["demo"]["assignments"][0]["status"] == detail["data"]["status"] == state
        assert "hidden/app" not in str(panel) and "other-project" not in str(panel)

    with pytest.raises(PermissionError):
        project_data(reader, session, ["demo", "other-project"])
    auth.provision("lead", None)
    with pytest.raises(PermissionError):
        project_data(reader, session, ["demo"])
