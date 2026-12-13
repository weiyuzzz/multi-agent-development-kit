import json
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection

import pytest

from madk_core import review_inbox, review_watch
from madk_core.web_read_api import reviews, serve
from madk_core.web_read_api.__main__ import main
from madk_core.web_read_api.pairing import HEADER, PROGRESS

NOW = datetime(2026, 12, 13, tzinfo=UTC)


def publish(root, number=1, age=0):
    report = {
        "schema_version": "1.0",
        "repository": review_inbox.REPO,
        "source": "live",
        "observed_at": (NOW - timedelta(seconds=age)).isoformat(),
        "error": None,
        "items": [
            {
                "pr": number,
                "head": "a" * 40,
                "draft": True,
                "target": "main",
                "green": True,
                "reasons": ["draft"],
                "ci": dict.fromkeys(review_inbox.CELLS, "success"),
            }
        ],
    }
    seen = review_inbox.classify(report, {})
    name = review_watch._publish(root, report, review_watch._summary(report), seen)
    return root / name, report


def get(demo, key=None, path=reviews.REVIEWS, **headers):
    fields = {"Sec-Fetch-Site": "same-origin", **headers}
    if key:
        fields[HEADER] = key
    with closing(HTTPConnection("127.0.0.1", demo.port, timeout=4)) as client:
        client.request("GET", path, headers=fields)
        response = client.getresponse()
        assert response.getheader("Cache-Control") == "no-store"
        assert not response.getheader("Access-Control-Allow-Origin")
        return (
            response.status,
            response.getheader("X-MADK-Review-Status"),
            json.loads(response.read()),
        )


def pair(demo, scope=True):
    demo.pairing.begin()
    claim = demo.pairing.request()
    assert demo.pairing.confirm(claim["code"], reviews=scope)
    return claim["handle"]


@pytest.fixture
def server(tmp_path):
    with serve(
        cache_dir=tmp_path / "cache", browser_session=True, review_dir=tmp_path, clock=lambda: NOW
    ) as demo:
        yield demo


def test_explicit_options(tmp_path):
    with pytest.raises(ValueError), serve(cache_dir=tmp_path, review_dir=tmp_path):
        pytest.fail()
    with pytest.raises(ValueError), serve(browser_session=True, review_dir=tmp_path):
        pytest.fail()
    with serve(cache_dir=tmp_path, browser_session=True) as demo:
        assert get(demo, pair(demo))[0] == 400


def test_scope(server, tmp_path):
    _, report = publish(tmp_path)
    assert get(server)[0] == 403
    assert get(server, Authorization="Bearer " + server.grant("operator"))[0] == 403
    progress = pair(server, False)
    assert get(server, progress)[0] == 403
    assert get(server, progress, PROGRESS)[0] == 200
    key = pair(server)
    assert get(server, key) == (200, "fresh", report)
    assert get(server, key, PROGRESS)[0] == 403
    assert get(server, key, Origin="null")[0] == 400
    assert get(server, key, reviews.REVIEWS + "?path=private")[0] == 400
    assert get(server, key, Authorization="Bearer invalid")[0] == 400
    server.pairing.revoke()
    assert get(server, key)[0] == 403


def test_one_pointer_read_during_replacement(tmp_path, server, monkeypatch):
    _, old = publish(tmp_path)
    key = pair(server)
    original = reviews._read
    calls = []

    def replace(path, *args):
        result = original(path, *args)
        if path.name == "CURRENT":
            calls.append(True)
            publish(tmp_path, 2)
        return result

    with monkeypatch.context() as m:
        m.setattr(reviews, "_read", replace)
        assert get(server, key) == (200, "fresh", old)
    assert len(calls) == 1
    assert get(server, key)[2]["items"][0]["pr"] == 2


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "escape",
        "invalid",
        "duplicate",
        "repeated_key",
        "partial",
        "cursor",
        "summary",
        "status",
        "reason",
        "extra",
        "future",
        "expired",
        "oversize",
        "wrong_repo",
    ],
)
def test_invalid_never_green(server, tmp_path, fault):
    folder, data = publish(tmp_path, age={"future": -1, "expired": 300}.get(fault, 0))
    row = data["items"][0]
    path = folder / "report.json"
    if fault == "missing":
        path.rename(folder / "other")
    elif fault == "escape":
        (tmp_path / "CURRENT").write_text("../private")
    elif fault == "invalid":
        path.write_bytes(b"\xff")
    elif fault == "duplicate":
        data["items"].append(row)
    elif fault == "repeated_key":
        path.write_text('{"error":null,' + json.dumps(data)[1:])
    elif fault == "partial":
        (folder / "cursor.json").rename(folder / "temporary")
    elif fault == "cursor":
        row["head"] = "b" * 40
    elif fault == "summary":
        (folder / "summary.txt").write_text("private")
    elif fault == "status":
        row["ci"][review_inbox.CELLS[0]] = "failure"
    elif fault == "reason":
        row["reasons"].append("private")
    elif fault == "extra":
        data["path"] = "private"
    elif fault == "oversize":
        path.write_bytes(b" " * (reviews._LIMIT + 1))
    elif fault == "wrong_repo":
        data["repository"] = "other"
    if fault in {"duplicate", "cursor", "status", "reason", "extra", "wrong_repo"}:
        path.write_text(json.dumps(data))
    status, freshness, body = get(server, pair(server))
    assert status == 503 and freshness == ("stale" if fault == "expired" else "unknown")
    assert set(body) == {"error"} and "private" not in str(body)


def test_hard_link(server, tmp_path):
    folder, _ = publish(tmp_path)
    (tmp_path / "link").hardlink_to(folder / "report.json")
    assert get(server, pair(server))[0] == 503


@pytest.mark.parametrize("interactive", [True, False])
def test_review_terminal(tmp_path, monkeypatch, interactive):
    monkeypatch.setattr(
        sys,
        "argv",
        ["demo", "--cache-dir", str(tmp_path), "--browser-session", "--review-dir", str(tmp_path)],
    )
    monkeypatch.setattr("madk_core.web_read_api.__main__._private_terminal", lambda: interactive)
    from madk_core.web_read_api.pairing import Pairing

    calls = []

    def confirm(self, code, *, reviews=False):
        calls.append(reviews)
        return False

    monkeypatch.setattr(Pairing, "confirm", confirm)
    commands = iter(["confirm-reviews", "00000000", "quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(commands))
    main()
    assert calls == ([True] if interactive else [])
