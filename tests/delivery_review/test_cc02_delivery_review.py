import json
from pathlib import Path

import jsonschema
import pytest

from madk_core import delivery_review as dr
from madk_core.assignment_inbox import LEADER_ID, InboxError

SHA = "a" * 40


def setup_case(monkeypatch, suffix="", stopped=True):
    task = "MADK-53-R9" + suffix
    prefix = f"cloud-codex-02 · 云 Linux · cc02-test · {task} · feature/foo · "
    bodies = [
        f"### Leader 派单 · {task} · 首项执行 · 8 点\n指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。",
        prefix + "ACCEPTED",
        prefix + ("已交付并停工" if stopped else "DELIVERED") + f" · Draft PR #126 HEAD {SHA}",
    ]
    rows = []
    for i, body in enumerate(bodies, 1):
        stamp = f"2026-12-13T00:00:0{i}Z"
        user = (
            {"id": LEADER_ID, "login": "weiyuzzz"}
            if i == 1
            else {"id": 367607264, "login": "JohnBrown-31243"}
        )
        rows.append({"id": i, "created_at": stamp, "updated_at": stamp, "user": user, "body": body})
    monkeypatch.setattr(dr, "comments", lambda issue: lambda *_: (rows, None))
    repo = {"full_name": dr.inbox.REPO}
    pr = {
        "number": 126,
        "state": "open",
        "draft": True,
        "base": {"ref": "main", "repo": repo},
        "head": {"sha": SHA, "repo": repo},
    }
    monkeypatch.setattr(dr.inbox, "_get", lambda path: (pr, False))
    monkeypatch.setattr(dr.inbox, "_matrix", lambda n, s, c: c.update(dict.fromkeys(c, "success")))
    return pr


def check(root, live=True):
    data = dr.review(root, "cloud-codex-02", 53, 1, live=live)
    schema = Path(__file__).resolve().parents[2] / "schemas/delivery-review/report.json"
    jsonschema.validate(data, json.loads(schema.read_text(encoding="utf-8")))
    assert not data["merge_authorized"]
    return data


def test_live_and_history(tmp_path, monkeypatch):
    pr = setup_case(monkeypatch)
    assert check(tmp_path)["status"] == "提醒人工审查"
    pr["state"] = "closed"
    assert check(tmp_path)["status"] == "已关闭历史"
    monkeypatch.setattr(dr.inbox, "_get", lambda *_: pytest.fail())
    assert check(tmp_path, False)["current"] is None


@pytest.mark.parametrize(
    "case", ["drift", "wrong", "fork", "target", "missing", "limit", "page", "rework", "unstopped"]
)
def test_unknown(tmp_path, monkeypatch, case):
    pr = setup_case(monkeypatch, "-F1" if case == "rework" else "", case != "unstopped")
    if case == "drift":
        pr["head"]["sha"] = "b" * 40
    if case == "wrong":
        pr["number"] = 127
    if case == "fork":
        pr["head"]["repo"] = {"full_name": "other"}
    if case == "target":
        pr["base"]["ref"] = "other"
    if case == "missing":
        monkeypatch.setattr(dr.inbox, "_matrix", lambda *_: None)
    if case == "limit":

        def fail(*args):
            raise dr.inbox.Incomplete("rate_limited")

        monkeypatch.setattr(dr.inbox, "_get", fail)
    if case == "page":

        def broken(*args):
            raise InboxError("incomplete_page")

        monkeypatch.setattr(dr, "comments", lambda issue: broken)
    assert check(tmp_path)["status"] == "未知"
