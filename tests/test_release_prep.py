"""Release-prep document stays aligned with the V1 release gate."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "RELEASE-PREP.md"


def _text() -> str:
    return DOC.read_text(encoding="utf-8")


def test_release_prep_covers_required_sections() -> None:
    text = _text()
    for heading in (
        "## 完整版功能清单（已合并）",
        "## 已知限制",
        "## 版本号建议",
        "## 发版前检查项",
        "## 与 V2/V3 的边界",
    ):
        assert heading in text


def test_release_prep_does_not_claim_release() -> None:
    text = _text()
    assert "未发布，不打标签" in text
    assert "不构成发版批准" in text
    assert "v1.0.0-rc.1" in text
    # Open PRs and local branches must not be counted as shipped.
    assert "开放 PR、本地分支和计划中的扩展" in text


def test_release_prep_names_key_limitations() -> None:
    text = _text()
    for phrase in (
        "真实额度无自动采集",
        "GitHub App 安装令牌未验证",
        "第二产品 Skill 未验证",
        "无自动合并",
        "Web 仅本地回环",
        "Windows 真实远端恢复未验",
    ):
        assert phrase in text


def test_release_prep_local_links_exist() -> None:
    text = _text()
    links = re.findall(r"\]\(([^)]+)\)", text)
    local = [link for link in links if not link.startswith(("http://", "https://", "#"))]
    assert local, "expected local documentation links"
    for link in local:
        target = (DOC.parent / link.split("#", 1)[0]).resolve()
        assert target.exists(), f"missing link target: {link}"


def test_release_docs_link_to_release_prep() -> None:
    for name in ("V1-RELEASE-CHECKLIST.md", "V1-RELEASE-NOTES.md"):
        text = (ROOT / "docs" / name).read_text(encoding="utf-8")
        assert "RELEASE-PREP.md" in text, name
