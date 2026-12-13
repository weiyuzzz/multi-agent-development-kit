import json
from pathlib import Path

import jsonschema
import pytest

from madk_core.assignment_inbox import LEADER_ID, InboxError
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.receipt_observer import ACCOUNT_ID, observe
from madk_core.receipt_observer.__main__ import main

SHA = "d" * 40
SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[2] / "schemas/receipt-observer/result.schema.json"
    ).read_text()
)


def comment(cid, body):
    timestamp = f"2026-12-13T00:00:0{cid}Z"
    return {
        "id": cid,
        "body": body,
        "created_at": timestamp,
        "updated_at": timestamp,
        "user": {"id": LEADER_ID, "login": "weiyuzzz"}
        if cid == 1
        else {"id": ACCOUNT_ID, "login": SHARED},
    }


def chain(cloud=False, suffix=""):
    issue = 53 if cloud else 52
    task = f"MADK-{issue}-R5{suffix}"
    prefix = (
        "指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。"
        if cloud
        else "指定 Mac @JohnBrown-31243，Refs #52。"
    )
    assignment = comment(1, f"### Leader 派单 · {task} · 首项执行 · 5 点\n{prefix}")
    if cloud:
        line = f"cloud-codex-02 · 云 Linux · cc02-test · {task} · feature/foo · "
        return [
            assignment,
            comment(2, line + "ACCEPTED"),
            comment(3, line + f"已交付并停工。Draft PR #12，HEAD {SHA}"),
        ]
    line = f" · {task} · Mac Darwin · mac-test · {SHARED}"
    return [
        assignment,
        comment(2, "ACCEPTED" + line),
        comment(3, "DELIVERED" + line + f" · Draft PR #12 本项已停工。\n完整提交 {SHA}"),
    ]


def scan(root, rows, cloud=False):
    result = observe(
        root,
        CLOUD if cloud else MAC,
        53 if cloud else 52,
        1,
        live=True,
        reader=lambda *_: (rows, None),
    )
    jsonschema.validate(result, SCHEMA)
    assert not result["execution_authorized"] and not result["release_verified"]
    assert "test" not in json.dumps(result)
    return result


@pytest.mark.parametrize("cloud", [True, False])
def test_scope_repeat_and_rework(tmp_path, cloud):
    first = scan(tmp_path, chain(cloud), cloud)
    assert first["status"] == "observed"
    assert first == scan(tmp_path, chain(cloud), cloud)
    assert first["receipts"][-1]["sha"] == SHA
    assert first["receipts"][-1]["pr"] == 12
    assert observe(tmp_path, MAC if cloud else CLOUD, 53 if cloud else 52, 1)["status"] == "unknown"
    assert scan(tmp_path, chain(cloud, "-F1"), cloud)["status"] == "unknown"


@pytest.mark.parametrize(
    "fault",
    [
        "edit",
        "duplicate",
        "reorder",
        "worker",
        "device",
        "session",
        "quote",
        "missing",
        "sha",
        "task",
        "author",
    ],
)
def test_ambiguous(tmp_path, fault):
    rows = chain()
    last = rows[-1]
    if fault == "edit":
        last["updated_at"] = "2026-12-13T00:00:08Z"
    elif fault == "duplicate":
        rows.append(last)
    elif fault == "reorder":
        rows.reverse()
    elif fault == "missing":
        rows.pop(1)
    elif fault == "author":
        last["user"]["id"] = 9
    elif fault == "quote":
        last["body"] = "> " + last["body"]
    else:
        old, new = {
            "worker": (SHARED, "other"),
            "device": ("Darwin", "Linux"),
            "session": ("mac-test", "mac-other"),
            "sha": (SHA, "abc"),
            "task": ("R5", "R5-F1"),
        }[fault]
        last["body"] = last["body"].replace(old, new)
    result = scan(tmp_path, rows)
    if fault == "task":
        assert len(result["receipts"]) == 1
    else:
        assert result["status"] == "unknown"


def test_blocked_offline_and_failed_refresh(tmp_path, capsys):
    rows = chain()[:2]
    rows[1]["body"] = rows[1]["body"].replace("ACCEPTED", "BLOCKED")
    assert scan(tmp_path, rows)["receipts"][0]["statements"] == ["BLOCKED"]

    def fail(*_):
        raise InboxError("incomplete_page")

    assert observe(tmp_path, MAC, 52, 1, live=True, reader=fail)["status"] == "unknown"
    assert (
        main(
            ["--cache-dir", str(tmp_path), "--worker-id", MAC, "--issue", "52", "--comment-id", "1"]
        )
        == 0
    )
    assert "缓存历史" in capsys.readouterr().out


@pytest.mark.parametrize(
    "pr,sha",
    [
        (119, "c9816da0e4375b2b867c0327f0168ee9e82fc06d"),
        (124, "935cde1006c71f0c3f427a3f3b8481afa5b38b09"),
    ],
)
def test_cloud_stop_comma(tmp_path, pr, sha):
    rows = chain(True)
    rows[-1]["body"] = (
        rows[-1]["body"].split("已交付")[0]
        + f"已交付并停工，执行位腾空，未操作正式租约。Draft PR #{pr} 已回读，HEAD {sha}。"
    )
    report = scan(tmp_path, rows, True)
    assert report["status"] == "observed"
    assert report["receipts"][-1]["pr"] == pr
    assert report["receipts"][-1]["sha"] == sha


@pytest.mark.parametrize(
    "extra",
    [" · PR #13", "\nDraft PR #13", "\n交付 PR #13", "\n另有交付 PR #13", "\n完整提交 " + "c" * 40],
)
def test_conflicting_delivery_fields(tmp_path, extra):
    rows = chain()
    lines = rows[-1]["body"].splitlines()
    rows[-1]["body"] = lines[0] + extra + "\n" + lines[1]
    assert scan(tmp_path, rows)["status"] == "unknown"


def test_mac_report_examples_are_not_delivery_fields(tmp_path):
    rows = chain()
    rows[-1]["body"] = (
        rows[-1]["body"].replace("PR #12 ", "PR #121 ")
        + "\n实测 PR #114 与 PR #110。\n> Draft PR #999"
    )
    result = scan(tmp_path, rows)
    assert result["status"] == "observed"
    assert result["receipts"][-1]["pr"] == 121


@pytest.mark.parametrize(
    "replacement", ["已交付并停工中，", "已交付并停工,", "DELIVERED，", "已交付并停工了，"]
)
def test_cloud_near_matches(tmp_path, replacement):
    rows = chain(True)
    rows[-1]["body"] = rows[-1]["body"].replace("已交付并停工。", replacement)
    assert scan(tmp_path, rows, True)["status"] == "unknown"
