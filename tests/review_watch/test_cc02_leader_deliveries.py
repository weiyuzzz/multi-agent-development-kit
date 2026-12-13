import sqlite3
from contextlib import closing

import pytest

from madk_core.review_watch import deliveries as d

SHA = "a" * 40


def item(cid=1):
    return {
        "assignment": cid,
        "reason": "observed",
        "pr": 7,
        "sha": SHA,
        "status": "未核",
        "events": [],
    }


def fake(monkeypatch):
    row = d.inbox._row(7, SHA, True, "main")
    row.update(green=True, ci=dict.fromkeys(d.inbox.CELLS, "success"), reasons=["draft"])
    repo = {"full_name": d.inbox.REPO}
    pr = {
        "number": 7,
        "draft": True,
        "head": {"sha": SHA, "repo": repo},
        "base": {"ref": "main", "repo": repo},
        "state": "open",
    }
    monkeypatch.setattr(
        d.inbox, "observe", lambda **kw: {"repository": d.inbox.REPO, "items": [row], "error": None}
    )
    monkeypatch.setattr(d.inbox, "_get", lambda *_: (pr, False))
    return row, pr


def test_budget_and_drift(monkeypatch):
    row, pr = fake(monkeypatch)
    monkeypatch.setattr(d, "_scan", lambda *_: ([], [item(i) for i in (3, 2, 1)]))
    result = d.collect(d.CLOUD, 53)
    assert result[0]["status"] == "草稿待审" and result[2]["reason"] == "request_budget"
    row["ci"].popitem()
    assert d.collect(d.CLOUD, 53)[0]["status"] == "未核"
    pr["head"]["sha"] = "b" * 40
    with pytest.raises(d.inbox.Incomplete):
        d.collect(d.CLOUD, 53)


def test_receipt_drift(monkeypatch):
    pages = iter([([1], []), ([2], [])])
    monkeypatch.setattr(d, "_scan", lambda *_: next(pages))
    with pytest.raises(d.inbox.Incomplete):
        d.collect(d.MAC, 52)


def args(tmp_path):
    return ["--worker", d.CLOUD, "--issue", "53", "--output", str(tmp_path)]


def test_restart_lock_interval(tmp_path, monkeypatch, capsys):
    waits = []
    monkeypatch.setattr(d.time, "sleep", waits.append)
    monkeypatch.setattr(d, "collect", lambda *_: [item()])
    live = args(tmp_path) + ["--live"]
    assert d.main(live + ["--cycles", "2"]) == 0 and waits == [120]
    assert capsys.readouterr().out.count("交付变化") == 1
    assert d.main(live) == 0 and not capsys.readouterr().out
    assert d.main(args(tmp_path)) == 0 and "仅历史" in capsys.readouterr().out
    assert d.main(live + ["--interval", "119"]) == 2
    assert d.main(live + ["--cycles", "3"]) == 2
    with closing(sqlite3.connect(next(tmp_path.rglob("watch-lock.db")))) as db:
        db.execute("BEGIN IMMEDIATE")
        assert d.main(live) == 2


@pytest.mark.parametrize(
    "error,code",
    [
        (d.InboxError("incomplete_page"), 2),
        (d.inbox.Incomplete("rate_limited"), 2),
        (KeyboardInterrupt(), 130),
    ],
)
def test_fail_closed(tmp_path, monkeypatch, error, code):
    def fail(*args):
        raise error

    monkeypatch.setattr(d, "_scan", fail)
    assert d.main(args(tmp_path) + ["--live", "--cycles", "2"]) == code
    assert not list(tmp_path.rglob("CURRENT"))
