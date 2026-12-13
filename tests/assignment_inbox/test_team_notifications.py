import pytest

from madk_core import assignment_inbox as inbox
from madk_core.assignment_inbox.team import ACCOUNTS, inspect_team

MAC, WINDOWS, CLOUD = tuple(ACCOUNTS)
BASE_TIME = "2026-12-13T00:00:00Z"
EDIT_TIME = "2026-12-13T00:00:01Z"


def comment(comment_id=123, *, issue=52, account=MAC, suffix="", stage="首项执行", **overrides):
    item = {
        "id": comment_id,
        "user": {"id": inbox.LEADER_ID, "login": "weiyuzzz"},
        "updated_at": BASE_TIME,
        "body": (
            f"### Leader 派单 · MADK-{issue}-R7{suffix} · {stage} · 8 点\n"
            f"指定 {ACCOUNTS[account]} @{account}，Refs #{issue}。验收文本"
        ),
    }
    return item | overrides


def inspect(path, items=None, *, account=MAC, issue=52):
    return inspect_team(
        path, account=account, issue=issue, live=items is not None, reader=lambda *_: (items, None)
    )


@pytest.mark.parametrize(
    ("account", "issue", "suffix", "stage"),
    [
        (MAC, 52, "", "首项执行"),
        (WINDOWS, 26, "", "首项执行"),
        (WINDOWS, 28, "", "Reserved 预留"),
        (CLOUD, 48, "-F1", "首项执行"),
        (CLOUD, 27, "", "Reserved 预留"),
    ],
)
def test_account_issue_and_legacy_isolation(tmp_path, account, issue, suffix, stage):
    item = comment(account=account, issue=issue, suffix=suffix, stage=stage)
    result = inspect(tmp_path, [item, item], account=account, issue=issue)
    assert result["candidates"] == [
        {
            "comment_id": 123,
            "updated_at": BASE_TIME,
            "task_id": f"MADK-{issue}-R7{suffix}",
            "stage": "reserved" if stage.startswith("Reserved") else "candidate",
            "change": "new",
        }
    ]
    assert not inspect(tmp_path, [item], account=account, issue=issue)["candidates"]
    assert inspect(tmp_path, account=account, issue=issue)["candidates"][0]["change"] == "cached"
    assert not inbox.inspect(tmp_path)["candidates"]
    other = next(name for name in ACCOUNTS if name != account)
    assert not inspect(tmp_path, [item], account=other, issue=issue)["candidates"]
    assert not inspect(tmp_path, [item], account=account, issue=27 if issue != 27 else 28)[
        "candidates"
    ]


def test_legacy_cache_is_usable_without_migration(tmp_path):
    item = comment()
    original = inbox.inspect(tmp_path, live=True, reader=lambda *_: ([item], None))
    legacy_path = tmp_path / "inbox.sqlite3"
    original_bytes = legacy_path.read_bytes()
    assert not inspect(tmp_path)["candidates"]
    assert inspect(tmp_path, [item])["candidates"][0]["change"] == "new"
    assert inbox.inspect(tmp_path)["candidates"] == original["candidates"]
    assert legacy_path.read_bytes() == original_bytes


def test_matches_first_line_and_numeric_leader_only(tmp_path):
    body = comment()["body"]
    items = [
        comment(1, body=f"> {body}"),
        comment(2, body=f"讨论\n{body}"),
        comment(3, user={"id": 1, "login": "weiyuzzz"}),
        comment(4, body=body.replace("Refs #52。", "Refs #520。")),
        comment(5, body=body.replace("@JohnBrown-31243，", "@JohnBrown-31243-extra，")),
    ]
    assert not inspect(tmp_path, items)["candidates"]


def test_edit_withdraw_restore_and_stale_version(tmp_path):
    original = comment()
    edited = comment(stage="Reserved 预留", updated_at=EDIT_TIME)
    assert inspect(tmp_path, [original])["candidates"][0]["change"] == "new"
    assert inspect(tmp_path, [edited])["candidates"][0]["change"] == "edited"
    assert not inspect(tmp_path, [original])["candidates"]
    assert inspect(tmp_path, [])["candidates"][0]["change"] == "withdrawn"
    assert not inspect(tmp_path, [])["candidates"]
    assert not inspect(tmp_path)["candidates"]
    assert inspect(tmp_path, [edited])["candidates"][0]["change"] == "new"
    retargeted = comment(account=WINDOWS, updated_at="2026-12-13T00:00:02Z")
    assert inspect(tmp_path, [retargeted])["candidates"][0]["change"] == "withdrawn"


@pytest.mark.parametrize("fault", ["rate_limited", "malformed_page", "unstable_pagination"])
def test_incomplete_snapshot_keeps_cursor_after_restart(tmp_path, monkeypatch, fault):
    assert inspect(tmp_path, [comment()])["candidates"]
    monkeypatch.setattr(inbox, "PAGE_SIZE", 2)
    link = f'<https://api.github.com{inbox.CANONICAL}?per_page=2&page=2>; rel="next"'

    def reader(page, _deadline):
        if page == 1:
            return [comment(1), comment(2)], link
        if fault == "rate_limited":
            raise inbox.InboxError(fault)
        if fault == "unstable_pagination":
            return [comment(2)], None
        return {}, None

    failed = inspect_team(tmp_path, account=MAC, issue=52, live=True, reader=reader)
    assert failed["status"] == "unknown" and failed["error_code"] == fault
    assert not failed["candidates"]
    assert [x["comment_id"] for x in inspect(tmp_path)["candidates"]] == [123]
    assert not inspect(tmp_path, [comment()])["candidates"]


def test_successful_scoped_pagination_and_wrong_issue_link(tmp_path, monkeypatch):
    monkeypatch.setattr(inbox, "PAGE_SIZE", 2)
    root = "https://api.github.com/repositories/1491972936/issues"

    def run(link_issue):
        def reader(page, _deadline):
            if page == 1:
                return [comment(1, issue=26), comment(2, issue=26)], (
                    f'<{root}/{link_issue}/comments?per_page=2&page=2>; rel="next"'
                )
            return [comment(3, issue=26)], None

        return inspect_team(tmp_path, account=MAC, issue=26, live=True, reader=reader)

    assert run(52)["error_code"] == "invalid_pagination"
    assert [x["comment_id"] for x in run(26)["candidates"]] == [1, 2, 3]


@pytest.mark.parametrize(("account", "issue"), [("../unknown", 52), (MAC, 53), (MAC, "52")])
def test_outside_allowlist_never_reads_or_creates_cache(tmp_path, account, issue):
    def unexpected(*_args):
        pytest.fail("reader called")

    result = inspect_team(tmp_path, account=account, issue=issue, live=True, reader=unexpected)
    assert result["error_code"] == "invalid_scope"
    assert not list(tmp_path.iterdir())
