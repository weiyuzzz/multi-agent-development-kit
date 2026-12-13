import json
from copy import deepcopy

import pytest
from test_delivery import KEY, LEADER, PATH, STOP, counts, project, publish  # noqa: F401
from test_github_adapter import PROJECT_REPOSITORY

from madk_core.errors import ConflictError, NotFoundError, PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubApiError


def reopen(adapter):
    """Move only persisted fake server state to a new client and adapter."""
    old = adapter.client
    client = type(old)()
    client.__dict__.update(deepcopy(vars(old)))
    return GitHubProjectAdapter(client, PROJECT_REPOSITORY)


@pytest.mark.parametrize(
    "interruption", ["pr_only", "report", "assignment.delivered", "lease.released"]
)
def test_delivery_recovery_with_new_client(project, interruption, monkeypatch):  # noqa: F811
    adapter, report = project
    if interruption == "lease.released":
        publish(project)

    if interruption != "pr_only":
        client = adapter.client
        put = client.put_contents

        def lose_response(repo, path, content, **kwargs):
            result = put(repo, path, content, **kwargs)
            if (path == PATH and interruption == "report") or (
                "/partitions/" in path
                and json.loads(content)["events"][-1]["event_type"] == interruption
            ):
                raise GitHubApiError("simulated lost response after commit")
            return result

        with monkeypatch.context() as context:
            context.setattr(client, "put_contents", lose_response)
            with pytest.raises(GitHubApiError):
                if interruption == "lease.released":
                    adapter.release_delivery(KEY, **LEADER, **STOP)
                else:
                    publish(project)

    adapter = reopen(adapter)
    if interruption in {"pr_only", "report"}:
        with pytest.raises((NotFoundError, PolicyViolation)):
            adapter.verify_delivery(KEY, **LEADER)
        with pytest.raises((NotFoundError, PolicyViolation)):
            adapter.release_delivery(KEY, **LEADER, **STOP)
        assert counts(adapter) == (0, 0)
    existing_release = int(interruption == "lease.released")
    assert counts(adapter)[1] == existing_release
    result = publish((adapter, report))
    assert result["lease_released"] is bool(existing_release)
    writes = adapter.client.put_count
    pr = deepcopy(adapter.client.pr)
    comments = deepcopy(adapter.client.comments)
    for _ in range(2):
        adapter = reopen(adapter)
        assert adapter.verify_delivery(KEY, **LEADER)["delivery_persisted"]
        assert counts(adapter) == (1, existing_release)
        assert adapter.client.put_count == writes
    for _ in range(2):
        adapter = reopen(adapter)
        assert adapter.release_delivery(KEY, **LEADER, **STOP)["lease_released"]
        assert counts(adapter) == (1, 1)
        assert adapter.client.put_count == writes + 1 - existing_release
        assert adapter.client.pr == pr
        assert adapter.client.comments == comments


@pytest.mark.parametrize("fault", ["missing_stop", "head_drift"])
def test_restart_cannot_release_without_authoritative_inputs(project, fault):  # noqa: F811
    adapter, _ = project
    publish(project)
    adapter = reopen(adapter)
    stop = STOP.copy()
    if fault == "missing_stop":
        stop["stopped_session"] = None
    else:
        adapter.client.pr["head"]["sha"] = "b" * 40
        with pytest.raises((PolicyViolation, ConflictError)):
            adapter.verify_delivery(KEY, **LEADER)
    writes = adapter.client.put_count
    with pytest.raises((PolicyViolation, ConflictError)):
        adapter.release_delivery(KEY, **LEADER, **stop)
    assert counts(adapter) == (1, 0)
    assert adapter.client.put_count == writes
