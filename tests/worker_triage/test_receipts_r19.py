import json
import os
import sqlite3

import pytest

from madk_core.assignment_inbox import LEADER_ID
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.assignment_inbox.team import inspect_team
from madk_core.receipt_observer import ACCOUNT_ID, observe
from madk_core.worker_triage import triage
from madk_core.worker_triage.__main__ import main


def setup_case(root, worker=MAC, kind="DELIVERED", suffix=""):
    issue = 52 if worker == MAC else 53
    task = f"MADK-{issue}-R16{suffix}"
    target = (
        "指定 Mac @JohnBrown-31243，Refs #52。"
        if worker == MAC
        else "指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。"
    )
    bodies = [f"### Leader 派单 · {task} · 首项执行 · 5 点\n{target}"]
    if worker == MAC:
        identity = f" · {task} · Mac Darwin · mac-test · {SHARED}"
        bodies += [
            "ACCEPTED" + identity,
            (kind or "DELIVERED")
            + identity
            + " · Draft PR #121 本项已停工。\n完整提交 "
            + "a" * 40,
        ]
    else:
        prefix = f"cloud-codex-02 · 云 Linux · cc02-test · {task} · feature/demo · "
        bodies += [prefix + "ACCEPTED", prefix + "已交付并停工，Draft PR #119，HEAD " + "a" * 40]
    rows = []
    for i, body in enumerate(bodies):
        stamp = f"2020-01-01T00:00:0{i}Z"
        rows.append(
            {
                "id": i + 1,
                "created_at": stamp,
                "updated_at": stamp,
                "body": body,
                "user": {"login": SHARED, "id": ACCOUNT_ID}
                if i
                else {"login": "weiyuzzz", "id": LEADER_ID},
            }
        )

    def seed():
        inspect_team(
            root,
            account=SHARED,
            issue=issue,
            worker_id=worker,
            live=True,
            reader=lambda *_: (rows, None),
        )

    seed()
    if kind:
        observe(root, worker, issue, 1, live=True, reader=lambda *_: (rows, None))
    return rows, seed


def result(root, worker=MAC, enabled=True):
    return triage(
        root, SHARED, 52 if worker == MAC else 53, worker_id=worker, include_receipts=enabled
    )


@pytest.mark.parametrize(
    "kind,suffix,label",
    [
        ("DELIVERED", "", "缓存交付声明"),
        ("BLOCKED", "", "缓存阻塞声明"),
        (None, "", "回执缺失"),
        ("DELIVERED", "-F1", "回执待核"),
    ],
)
def test_labels_preserve_all_fields(tmp_path, kind, suffix, label):
    setup_case(tmp_path, kind=kind, suffix=suffix)
    baseline = result(tmp_path, enabled=False)
    actual = result(tmp_path)
    assert label in actual["items"][0]["label"]
    actual["items"][0]["label"] = baseline["items"][0]["label"]
    assert actual == baseline and not actual["execution_authorized"]


def test_scoped_cache_and_edited_comment(tmp_path):
    rows, seed = setup_case(tmp_path)
    setup_case(tmp_path, CLOUD, kind=None)
    assert "回执缺失" in result(tmp_path, CLOUD)["items"][0]["label"]
    assert "缓存交付声明" in result(tmp_path)["items"][0]["label"]
    rows[0]["updated_at"] = "2020-01-02T00:00:00Z"
    seed()
    assert "回执待核" in result(tmp_path)["items"][0]["label"]


@pytest.mark.parametrize("fault", ["age", "conflict", "corrupt"])
def test_stale_and_ambiguous(tmp_path, fault):
    setup_case(tmp_path)
    path = next(tmp_path.rglob("receipt-observer-v1.sqlite3"))
    if fault == "age":
        os.utime(path, (1000000000, 1000000000))
    elif fault == "corrupt":
        path.write_bytes(b"bad")
    else:
        db = sqlite3.connect(path)
        events = json.loads(db.execute("SELECT events FROM reports").fetchone()[0])
        events.append({"comment_id": 4, "statements": ["BLOCKED"]})
        db.execute("UPDATE reports SET events=?", (json.dumps(events),))
        db.commit()
        db.close()
    assert "回执待核" in result(tmp_path)["items"][0]["label"]


def test_cli_opt_in(tmp_path, monkeypatch, capsys):
    setup_case(tmp_path, CLOUD)
    monkeypatch.setenv("MADK_TRIAGE_RECEIPTS", "1")
    assert (
        main(
            [
                "--cache-dir",
                str(tmp_path),
                "--worker-id",
                CLOUD,
                "--account",
                SHARED,
                "--issue",
                "53",
            ]
        )
        == 0
    )
    assert "缓存交付声明" in capsys.readouterr().out
