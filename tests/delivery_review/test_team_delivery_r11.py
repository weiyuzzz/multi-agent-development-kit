import json
from pathlib import Path

import jsonschema
import pytest

from madk_core import delivery_review as dr
from madk_core.assignment_inbox import LEADER_ID
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.delivery_review.__main__ import main
from madk_core.receipt_observer.team import CLOUD_ONE, WINDOWS

SHA = "a" * 40
SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "schemas/delivery-review/report.json").read_text(
        encoding="utf-8"
    )
)


def declarations(identity, issue):
    task = f"MADK-{issue}-R10"
    if identity == WINDOWS:
        account, author = WINDOWS, 367609241
        target = f"指定 Windows @{account}，Refs #{issue}。"
        accepted = f"ACCEPTED · {task} · Windows {account} · win-test"
        delivered = (
            f"DELIVERED / STOPPED · Draft PR https://github.com/{dr.inbox.REPO}/pull/7\n"
            f"{task} · Windows {account} · win-test · 2 点 · Refs #{issue}\n"
            f"feature/demo · {SHA} · main {'b' * 40}"
        )
    elif identity == CLOUD_ONE:
        account, author = CLOUD_ONE, LEADER_ID
        target = f"指定 云 Codex @{account}，Refs #{issue}。"
        device = "云 Codex Linux @weiyuzzz，会话 weiyuzzz-test。"
        accepted = f"{task} ACCEPTED，{device}"
        delivered = f"{task} 交付停工，{device}Draft PR #7，已推送 {SHA}。"
    else:
        account, author = SHARED, 367607264
        if identity == MAC:
            target = f"指定 Mac @{account}，Refs #52。"
            device = f" · {task} · Mac Darwin · mac-test · {account}"
            accepted = "ACCEPTED" + device
            delivered = f"DELIVERED{device} · Draft PR #7 本项已停工。\n完整提交 {SHA}"
        else:
            target = f"指定 云 Codex 2 @{account}，Refs #53。Worker ID cloud-codex-02。"
            device = f"cloud-codex-02 · 云 Linux · cc02-test · {task} · feature/demo · "
            accepted = device + "ACCEPTED"
            delivered = device + f"已交付并停工。Draft PR #7，HEAD {SHA}"
    assignment = f"### Leader 派单 · {task} · 首项执行 · 2 点\n{target}"
    rows = []
    for i, body in enumerate((assignment, accepted, delivered), 1):
        stamp = f"2026-12-13T00:00:0{i}Z"
        user = (LEADER_ID, CLOUD_ONE) if i == 1 else (author, account)
        rows.append(
            {
                "id": i,
                "body": body,
                "created_at": stamp,
                "updated_at": stamp,
                "user": {"id": user[0], "login": user[1]},
            }
        )
    return rows


@pytest.mark.parametrize(
    "identity,issue",
    [(WINDOWS, 26), (WINDOWS, 28), (CLOUD_ONE, 27), (CLOUD_ONE, 48), (MAC, 52), (CLOUD, 53)],
)
@pytest.mark.parametrize("case", ["ok", "author", "issue", "fork", "unstopped", "closed"])
def test_team_delivery_cli(tmp_path, monkeypatch, capsys, identity, issue, case):
    rows = declarations(identity, issue)
    if case == "author":
        rows[1]["user"]["id"] = 1
    if case == "unstopped":
        rows[2]["body"] = (
            rows[2]["body"]
            .replace(" / STOPPED", "")
            .replace("交付停工", "交付")
            .replace("本项已停工", "")
            .replace("已交付并停工", "DELIVERED")
        )
    if case == "issue":
        issue = 52 if issue != 52 else 53
    monkeypatch.setattr(dr, "comments", lambda _: lambda *_: (rows, None))
    repo = dr.inbox.REPO
    pr = {
        "number": 7,
        "state": "closed" if case == "closed" else "open",
        "draft": True,
        "base": {"ref": "main", "repo": {"full_name": repo}},
        "head": {"sha": SHA, "repo": {"full_name": "other/fork" if case == "fork" else repo}},
    }

    def get(path):
        assert case in ("ok", "closed", "fork")
        assert path == "pulls/7"
        return pr, False

    monkeypatch.setattr(dr.inbox, "_get", get)
    monkeypatch.setattr(dr.inbox, "_matrix", lambda n, s, c: c.update(dict.fromkeys(c, "success")))
    selector = "--worker-id" if identity in (MAC, CLOUD) else "--account"
    args = [
        selector,
        identity,
        "--issue",
        str(issue),
        "--comment-id",
        "1",
        "--cache-dir",
        str(tmp_path),
        "--json",
    ]
    main([*args, "--live"])
    data = json.loads(capsys.readouterr().out)
    jsonschema.validate(data, SCHEMA)
    assert data["status"] == {"ok": "提醒人工审查", "closed": "已关闭历史"}.get(case, "未知")
    assert data["declaration"]["worker_id"] == identity
    assert data["merge_authorized"] is False
    if case == "ok":
        monkeypatch.setattr(dr.inbox, "_get", lambda *_: pytest.fail("offline PR read"))
        main(args)
        cached = json.loads(capsys.readouterr().out)
        assert cached["status"] == "仅历史" and cached["current"] is None
        assert cached["declaration"]["receipts"] == data["declaration"]["receipts"]
        assert not cached["merge_authorized"]


@pytest.mark.parametrize(
    "selectors",
    [
        [],
        ["--worker-id", MAC, "--account", WINDOWS],
        ["--account", SHARED],
        ["--worker-id", CLOUD_ONE],
    ],
)
def test_selector_required_and_exclusive(tmp_path, selectors):
    with pytest.raises(SystemExit) as exc:
        main([*selectors, "--issue", "52", "--comment-id", "1", "--cache-dir", str(tmp_path)])
    assert exc.value.code == 2
