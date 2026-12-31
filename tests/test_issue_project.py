import json
import sys

import pytest

from scripts import issue_project as board


def issue(number=42, extra=()):
    labels = ("type:feature", "area:desktop", "stage:triage", *extra)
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


def test_configuration_twice(monkeypatch):
    state = {
        "repositories": [],
        "fields": [],
        "views": [{"name": "总览", "filter": ""}],
        "items": [],
    }
    calls = []

    def request(action, selection, **values):
        calls.append(action)
        if action == "linkProjectV2ToRepository":
            state["repositories"].append({"id": "repo"})
        elif action == "createProjectV2Field":
            field = {"id": "estimate", "name": "Estimate", "dataType": "NUMBER"}
            state["fields"].append(field)
            return field
        elif action == "createProjectV2View":
            if values["layout"] == "ROADMAP_LAYOUT":
                assert "configuration" not in values
            else:
                assert "visibleFieldIds" in values["configuration"]
            view = {"name": values["name"], "id": values["name"]}
            state["views"].append(view)
            return view
        elif action == "updateProjectV2View":
            assert values["viewId"] != "总览"
            state["views"][-1]["filter"] = values["filter"]
        else:
            pytest.fail(action)

    monkeypatch.setattr(board, "mutate", request)
    for _ in range(2):
        board.configure("pid", "repo", state, False)
    assert len(calls) == 2 + 2 * (len(board.VIEWS) - 1)
    assert state["views"][0]["filter"] == ""
    assert "stage:blocked" in board.unique(state["views"], "等待处理")["filter"]


def test_roadmap_without_visible_fields_still_checks_filter_and_layout(monkeypatch):
    monkeypatch.setattr(board, "VIEWS", {"Roadmap": board.VIEWS["Roadmap"]})
    empty = {"nodes": [], "pageInfo": {"hasNextPage": False}}
    view = {
        "name": "Roadmap",
        "filter": board.wanted("Roadmap"),
        "layout": "ROADMAP_LAYOUT",
        "configuration": {"visibleFields": empty},
        "groupByFields": empty,
        "verticalGroupByFields": empty,
        "sortByFields": empty,
    }
    fields = [{"name": k, "dataType": k} for k in board.NATIVE]
    fields.extend(
        [
            {"name": "Estimate", "dataType": "NUMBER"},
            {"name": "Status", "options": [{"name": n} for n in board.STAGES.values()]},
        ]
    )
    state = {"repositories": [{"id": "repo"}], "views": [view], "fields": fields, "items": []}
    assert not board.verify(state, "repo", [])
    for key, wrong in (("filter", ""), ("layout", "TABLE_LAYOUT")):
        with monkeypatch.context() as patch:
            patch.setitem(view, key, wrong)
            assert board.verify(state, "repo", [])


def test_cursor_and_ambiguity(monkeypatch):
    calls = []

    def request(query, **kwargs):
        calls.append(kwargs.get("cursor"))
        return {
            "user": {
                "projectsV2": {
                    "nodes": [{"title": board.TITLE}],
                    "pageInfo": {"hasNextPage": len(calls) == 1, "endCursor": "next"},
                }
            }
        }

    monkeypatch.setattr(board, "graphql", request)
    with pytest.raises(board.Error, match="不唯一"):
        board.find_project()
    assert calls == [None, "next"]


@pytest.mark.parametrize("flag", ["closed", "public", "template"])
def test_protected_board(monkeypatch, flag):
    project = {"title": board.TITLE, "closed": False, "public": False, "template": False}
    project[flag] = True
    monkeypatch.setattr(board, "pages", lambda *a: [project])
    with pytest.raises(board.Error):
        board.find_project()


def test_dry_run(monkeypatch):
    monkeypatch.setattr(board, "graphql", lambda *a, **kw: {"repository": {"id": "R"}})
    monkeypatch.setattr(board, "find_project", lambda number: None)
    monkeypatch.setattr(board, "mutate", lambda *a, **kw: pytest.fail("写入"))
    assert not board.manage("dry-run", False, [issue(51)])


def test_partial_response_not_success(monkeypatch):
    monkeypatch.setattr(board, "gh", lambda *a, **kw: '{"errors":[{}],"data":{"user":null}}')
    with pytest.raises(board.Error):
        board.find_project()


def test_cards_retry_and_protect_owner(monkeypatch):
    rows = [dict(issue(51, ("priority:P0", "custom")), node_id=i) for i in ("a", "b", "c")]
    original = json.dumps(rows)
    state = {
        "fields": [{"name": "Status", "id": "s", "options": [{"name": "待整理", "id": "t"}]}],
        "items": [],
    }
    actions = []

    def request(action, selection, **kwargs):
        actions.append(action)
        if action == "addProjectV2ItemById":
            key = kwargs["contentId"]
            if key == "b" and len(state["items"]) == 1:
                raise board.Error("网络")
            item = {
                "id": key,
                "content": {"repository": {"nameWithOwner": board.REPO}, "id": key},
                "isArchived": False,
                "fieldValueByName": {"name": "自定义"} if key == "c" else None,
            }
            state["items"].append(item)
            return item
        assert action == "updateProjectV2ItemFieldValue"
        assert kwargs["fieldId"] == "s" and kwargs["itemId"] != "c"
        state["items"][-1]["fieldValueByName"] = {"name": "待整理"}

    monkeypatch.setattr(board, "mutate", request)
    assert board.sync("p", state, rows)
    assert not board.sync("p", state, rows)
    assert not board.sync("p", state, rows)
    assert actions.count("addProjectV2ItemById") == 4
    assert actions.count("updateProjectV2ItemFieldValue") == 2
    assert original == json.dumps(rows)


def test_superseded_and_archived(monkeypatch):
    assert list(board.gaps(issue(51, ("superseded",))))
    row = issue(51)
    item = {
        "isArchived": True,
        "content": {"id": row["node_id"], "repository": {"nameWithOwner": board.REPO}},
    }
    monkeypatch.setattr(board, "mutate", lambda *a, **kw: pytest.fail("写入"))
    assert not board.sync("p", {"fields": [], "items": [item]}, [row])


def test_ignore_closed_foreign_and_pr(monkeypatch):
    rows = [
        issue(51),
        dict(issue(), state="closed"),
        dict(issue(), repository_url="other"),
        dict(issue(), pull_request={}),
    ]
    monkeypatch.setattr(board, "gh", lambda *a: "\n".join(map(json.dumps, rows)))
    assert board.issues() == [issue(51)]


def test_auth_failure_redacted(monkeypatch):
    def run(*a, **kw):
        return board.subprocess.CompletedProcess([], 1, "private value", "HTTP 401")

    monkeypatch.setattr(board.subprocess, "run", run)
    with pytest.raises(board.Error, match="^认证失败$"):
        board.gh("api", "user")


def test_history_patch_preserves_parent(monkeypatch):
    from scripts import issue_reconcile as history

    parent = {"state": "open", "body": "## 当前进展\n历史证据", "labels": ["custom"]}
    monkeypatch.setattr(history, "read", lambda n: parent.copy())
    calls = []

    def write(*args, payload):
        assert args[2] == "PATCH"
        data = json.loads(payload)
        assert list(data) == ["body"]
        parent.update(data)
        calls.append(args)

    monkeypatch.setattr(history, "gh", write)
    for apply in (False, True, True):
        history.reconcile(19, apply)
    assert len(calls) == 1 and parent["body"].endswith("历史证据")
    assert parent["state"] == "open"
    assert "心跳过期" in history.update_body(246, "## 验收标准\n")


def test_history_concurrent_edit(monkeypatch):
    from scripts import issue_reconcile as history

    docs = iter(["## 当前进展\n", "另一个修改"])
    monkeypatch.setattr(history, "read", lambda n: {"state": "open", "body": next(docs)})
    monkeypatch.setattr(history, "gh", lambda *a, **kw: pytest.fail("写入"))
    with pytest.raises(board.Error, match="并发"):
        history.reconcile(19, True)


def test_issue_forms():
    from pathlib import Path

    yaml = pytest.importorskip("yaml")
    root = Path(__file__).resolve().parents[1] / ".github"
    kinds = set()
    for path in (root / "ISSUE_TEMPLATE").glob("*.yml"):
        form = yaml.safe_load(path.read_text(encoding="utf-8"))
        if path.stem == "config":
            assert form["blank_issues_enabled"] is False
            continue
        kinds.add(path.stem)
        assert form["name"] and form["description"]
        assert form["labels"] == ["type:" + path.stem, "stage:triage"]
        inputs = [i for i in form["body"] if i["type"] != "markdown"]
        assert len({i["id"] for i in inputs}) == len(inputs)
        assert all(
            i["attributes"]["label"] and isinstance(i["validations"]["required"], bool)
            for i in inputs
        )
        assert any(i["validations"]["required"] for i in inputs)
    assert kinds == {"feature", "bug", "epic", "ops", "test", "docs"}


def test_number_selects_existing_custom_title(monkeypatch):
    project = {
        "number": 4,
        "title": "团队计划",
        "closed": False,
        "template": False,
        "public": False,
    }

    def request(query, **variables):
        assert "projectV2(number:$number)" in query
        assert variables == {"login": board.OWNER, "number": 4}
        return {"user": {"projectV2": project}}

    monkeypatch.setattr(board, "graphql", request)
    monkeypatch.setattr(board, "pages", lambda *a: pytest.fail("不应按名称检索"))
    assert board.find_project(4) is project


@pytest.mark.parametrize(
    "result",
    [
        None,
        {"number": 3},
        {"number": 4, "closed": True},
        {"number": 4, "closed": False, "public": True},
    ],
)
def test_number_never_falls_back_to_create(monkeypatch, result):
    def request(query, **variables):
        if "projectV2(" in query:
            return {"user": {"projectV2": result}}
        return {"viewer": {"login": board.OWNER}, "repository": {"id": "r"}}

    monkeypatch.setattr(board, "graphql", request)
    monkeypatch.setattr(board, "mutate", lambda *a, **kw: pytest.fail("不应写入"))
    with pytest.raises(board.Error):
        board.manage("init", True, [], 4)
