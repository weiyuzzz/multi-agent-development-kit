import pytest

from madk_core.overview.__main__ import demo
from madk_core.overview.live import LiveConfig, quota_pause_hint, validate_write_base_url


def test_write_base_url_loopback_only():
    assert validate_write_base_url("http://127.0.0.1:8766") == "http://127.0.0.1:8766"
    assert validate_write_base_url("http://localhost:8766/") == "http://localhost:8766"
    for bad in (
        "https://127.0.0.1:8766",
        "http://example.com:8766",
        "http://user:pass@127.0.0.1:8766",
        "http://127.0.0.1:8766/api",
        "http://127.0.0.1:8766/?token=x",
    ):
        with pytest.raises(ValueError):
            validate_write_base_url(bad)


def test_live_config_bounds():
    assert LiveConfig().writes_enabled is False
    assert LiveConfig(refresh_seconds=30).refresh_seconds == 30
    for bad in ({"refresh_seconds": 1}, {"refresh_seconds": 7200},
                {"quota_pause_threshold": 101}):
        with pytest.raises(ValueError):
            LiveConfig(**bad)


def test_quota_pause_hint():
    assert "建议暂停派单" in quota_pause_hint(15)
    assert "建议暂停派单" in quota_pause_hint(0)
    assert quota_pause_hint(16) is None
    assert "人工核实" in quota_pause_hint("unknown")


def test_live_page_controls_and_csp():
    html = demo(live=LiveConfig(refresh_seconds=30, write_base_url="http://127.0.0.1:8766"))
    assert "location.reload" in html and "30000" in html
    assert 'data-write="pause"' in html and 'data-write="resume"' in html
    assert 'class="quota-form"' in html and "登记额度" in html
    assert "建议暂停派单" in html  # demo quotas include 13%
    assert "connect-src http://127.0.0.1:8766" in html
    assert "confirm(" in html


def test_default_page_has_no_write_controls():
    html = demo()
    assert "data-write" not in html
    assert "<form" not in html
    assert "connect-src" not in html
    assert "location.reload" not in html
    assert "建议暂停派单" in html  # hint is read-only display
