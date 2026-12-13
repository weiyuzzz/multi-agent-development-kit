import json

import pytest

from madk_core import assignment_inbox as inbox

BODY = (
    "### Leader 派单 · MADK-52-R5 · 首项执行 · 8 点\n"
    "指定 Mac @JohnBrown-31243，Refs #52。\n原文不可出现在结果"
)


def comment(key=1, *, body=BODY, author=108586793, extra=0):
    return {
        "id": key,
        "body": body,
        "user": {"id": author, "login": "weiyuzzz"},
        "updated_at": f"2026-02-01T00:00:0{extra}Z",
    }


def run(root, rows):
    return inbox.inspect(root, live=True, reader=lambda page, deadline: (rows, None))


def test_default_is_offline_and_restart_can_read_committed_candidate(tmp_path):
    state = tmp_path / "none"
    assert not inbox.inspect(state, reader=lambda *a: pytest.fail("network"))["candidates"]
    assert not state.exists()
    first = run(state, [comment(), comment()])
    assert len(first["candidates"]) == 1
    assert "原文" not in json.dumps(first, ensure_ascii=False)
    assert run(state, [comment()])["candidates"] == []
    assert inbox.inspect(state)["candidates"] == first["candidates"]


@pytest.mark.parametrize(
    "item",
    [
        comment(author=999),
        comment(body=BODY.replace("JohnBrown-31243", "JohnBrown-31243-other")),
        comment(body="引用旧派单\n" + BODY),
        comment(body="> " + BODY),
        comment(body="~~~text\n" + BODY),
        comment(body=BODY.replace("Leader 派单", "ACCEPTED")),
    ],
)
def test_wrong_worker_same_name_and_quotes_are_not_candidates(tmp_path, item):
    assert run(tmp_path, [item])["candidates"] == []


def test_edit_and_old_redelivery(tmp_path):
    run(tmp_path, [comment()])
    edited = comment(body=BODY.replace("首项执行", "Reserved 预留"), extra=1)
    assert run(tmp_path, [edited])["candidates"][0]["stage"] == "reserved"
    assert run(tmp_path, [edited, edited])["candidates"] == []
    assert run(tmp_path, [comment(extra=2, body="撤回")])["candidates"] == []
    assert run(tmp_path, [edited])["candidates"] == []
    assert inbox.inspect(tmp_path)["candidates"] == []


@pytest.mark.parametrize("fault", ["empty", "rate_limited", "redirect", "bad_link", "conflicting"])
def test_interrupted_pages_do_not_advance_cursor(tmp_path, monkeypatch, fault):
    monkeypatch.setattr(inbox, "PAGE_SIZE", 1)
    link = f'<https://{inbox.HOST}{inbox.ENDPOINT}?per_page=1&page=2>; rel="next"'

    def read(page, deadline):
        if page == 1:
            return [comment()], "garbage" if fault == "bad_link" else link
        if fault in ("rate_limited", "redirect"):
            raise inbox.InboxError(fault)
        return ([comment(extra=1)] if fault == "conflicting" else []), None

    result = inbox.inspect(tmp_path, live=True, reader=read)
    assert result["status"] == "unknown"
    assert not (tmp_path / "inbox.sqlite3").exists()
    assert inbox.inspect(tmp_path)["candidates"] == []


def test_successful_pagination_reuses_only_page_number(tmp_path, monkeypatch):
    monkeypatch.setattr(inbox, "PAGE_SIZE", 2)
    link = f'<https://{inbox.HOST}{inbox.CANONICAL}?per_page=2&page=2>; rel="next"'
    pages = {1: ([comment(1), comment(2)], link), 2: ([comment(3)], None)}
    result = inbox.inspect(tmp_path, live=True, reader=lambda number, deadline: pages[number])
    assert [item["comment_id"] for item in result["candidates"]] == [1, 2, 3]


def test_same_revision_conflict_rolls_back_other_items(tmp_path):
    run(tmp_path, [comment()])
    assert run(tmp_path, [comment(2), comment(body=BODY + "!")])["error_code"] == "version_conflict"
    assert len(inbox.inspect(tmp_path)["candidates"]) == 1
