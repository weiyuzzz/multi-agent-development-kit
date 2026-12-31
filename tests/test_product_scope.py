"""Guard the product boundary without prohibiting the desktop renderer."""

from pathlib import Path

from madk_core.review_inbox import matrix

ROOT = Path(__file__).resolve().parents[1]


def test_standalone_product_stays_retired():
    for path in (
        "web", "scripts/local-launcher", "src/madk_core/local_launcher",
        "src/madk_core/web_login", "src/madk_core/web_read_api",
        ".github/actions/workbench",
    ):
        assert not (ROOT / path).exists(), path
    assert (ROOT / "desktop/package.json").is_file()
    for path in ("AGENTS.md", "skills/leader/SKILL.md"):
        assert "standalone Web product is retired" in (ROOT / path).read_text(encoding="utf8")


def test_release_reports_cannot_downgrade_old_evidence():
    old = dict.fromkeys(matrix.required("full"), "success")
    del old["browser"]
    assert not matrix.successful(old)
    current = dict.fromkeys(matrix.required("release"), "success")
    assert matrix.successful(current)
    assert not matrix.successful({**current, "browser": "success"})
