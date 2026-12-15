import json
import sys

import pytest

from scripts import issue_project as board


def issue(number=42, extra=()):
    labels = ("type:feature", "area:web", "stage:triage", *extra)
    return {
        "number": number,
        "labels": [{"name": name} for name in labels],
        "milestone": None,
        "node_id": "I_example",
    }


def test_labels_and_roadmap_exception():
    assert list(board.gaps(issue(51))) == []
    assert list(board.gaps(issue())) == ["missing milestone"]
    item = issue(51, ("priority:P0", "priority:P1", "stage:blocked"))
    assert set(board.gaps(item)) == {
        "missing blocker category",
        "expected one stage: label",
        "conflicting priorities",
    }


def test_default_audits_pages_without_writes(monkeypatch):
    def read(*args):
        assert args[:2] == ("api", "--paginate") and "pull_request" in args[-1]
        return json.dumps(issue(51)) + "\n" + json.dumps(issue())

    monkeypatch.setattr(board, "gh", read)
    monkeypatch.setattr(sys, "argv", ["issue_project.py"])
    with pytest.raises(SystemExit) as result:
        board.main()
    assert result.value.code == 1


def test_import_reuses_views_and_preserves_custom_filters(monkeypatch):
    views = [{"name": name, "filter": "custom", "id": name} for name in board.VIEWS]
    views.pop()
    calls = []

    def request(query, **variables):
        calls.append(variables)
        if "views(first" in query:
            return {"node": {"views": {"nodes": views, "pageInfo": {"hasNextPage": False}}}}
        if "createProjectV2View" in query:
            return {"createProjectV2View": {"projectV2View": {"id": "new"}}}
        return {}

    monkeypatch.setattr(board, "graphql", request)
    board.configure_views("project")
    assert len(calls) == 3
    assert calls[-1]["v"] == "new"
    assert "stage:blocked" in calls[-1]["q"]
