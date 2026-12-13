import json
from contextlib import closing
from http.client import HTTPConnection
from unittest.mock import Mock

import pytest

from madk_core import batch_review, local_launcher, public_progress
from madk_core.local_launcher import __main__ as cli
from madk_core.local_launcher.review_mode import report_dir


@pytest.fixture
def args(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    names = ["index-X.js", "index-Y.css", "mark-Z.svg"]
    for name in names:
        (assets / name).write_bytes(b"test")
    (dist / "index.html").write_text(" ".join(f'src="/assets/{name}"' for name in names))
    (tmp_path / "reports").mkdir()
    monkeypatch.setattr(local_launcher.subprocess, "run", Mock(side_effect=AssertionError))
    return ["--state-dir", str(tmp_path / "state"), "--web-dist", str(dist)]


@pytest.mark.parametrize(
    "directory", ["state", "state/child", "dist", "dist/assets", ".", "missing"]
)
def test_invalid_directory_before_sync(args, tmp_path, directory):
    path = tmp_path / directory
    if directory != "missing":
        path.mkdir(exist_ok=True, parents=True)
    assert cli.main([*args, "--live", "--browser-session", "--review-dir", str(path)]) == 1
    assert report_dir.get() is None


def test_requires_browser(args, tmp_path):
    assert cli.main([*args, "--review-dir", str(tmp_path / "reports")]) == 1
    assert not (tmp_path / "state").exists()


@pytest.mark.parametrize("enabled,private", [(False, True), (True, False)])
def test_confirm_requires_both(args, tmp_path, monkeypatch, enabled, private):
    monkeypatch.setattr(local_launcher, "_private_terminal", lambda: private)
    confirm = Mock(side_effect=AssertionError)
    monkeypatch.setattr("madk_core.web_read_api.pairing.Pairing.confirm", confirm)
    lines = iter(["confirm-reviews", "12345678", "quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    extra = ["--review-dir", str(tmp_path / "reports")] if enabled else []
    assert cli.main([*args, "--browser-session", *extra]) == 0
    confirm.assert_not_called()


def test_read_real_batch_and_clear_on_interrupt(tmp_path, args, monkeypatch):
    cache = tmp_path / "state"
    cache.mkdir()
    output = tmp_path / "reports"
    monkeypatch.setattr(public_progress, "fetch", lambda: ([], []))
    public_progress.progress(cache, live=True)
    assert batch_review.check(output=output, cache_dir=cache) == 0
    original = cli.console
    monkeypatch.setattr(local_launcher, "_private_terminal", lambda: True)

    def console(demo, open_browser, *, concurrent):
        assert concurrent is None

        def lines():
            yield "pair"
            claim = demo.pairing.request()
            yield "confirm-reviews"
            yield claim["code"]
            assert not demo.pairing.authorized(claim["handle"])
            with closing(HTTPConnection("127.0.0.1", demo.port, timeout=4)) as client:
                client.request(
                    "GET",
                    "/v1/projects/madk/reviews",
                    headers={"X-MADK-Session": claim["handle"], "Sec-Fetch-Site": "same-origin"},
                )
                response = client.getresponse()
                assert response.status == 200 and json.loads(response.read())["items"] == []
            yield "revoke"
            assert not demo.pairing.authorized(claim["handle"], reviews=True)
            raise KeyboardInterrupt

        iterator = lines()
        monkeypatch.setattr("builtins.input", lambda _: next(iterator))
        original(demo, open_browser, concurrent=concurrent)

    monkeypatch.setattr(cli, "console", console)
    assert cli.main([*args, "--browser-session", "--review-dir", str(output)]) == 130
    assert report_dir.get() is None
