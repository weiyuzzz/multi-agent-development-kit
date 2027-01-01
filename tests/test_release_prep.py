"""Release-prep document stays aligned with the V1 release gate."""

import json
import re
import tomllib
from pathlib import Path

import pytest

from madk_core import __version__
from madk_core.cli import main

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "RELEASE-PREP.md"


def _text() -> str:
    return DOC.read_text(encoding="utf-8")


def test_release_prep_covers_required_sections() -> None:
    text = _text()
    for heading in (
        "## 完整版功能清单（已合并）",
        "## 已知限制",
        "## 候选版本对照",
        "## 发版前检查项",
        "## 与 V2/V3 的边界",
    ):
        assert heading in text


def test_candidate_versions_match_distributions_and_docs(capsys):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    desktop = json.loads((ROOT / "desktop/package.json").read_bytes())
    lock = json.loads((ROOT / "desktop/package-lock.json").read_bytes())
    version = desktop["version"]
    assert lock["version"] == lock["packages"][""]["version"] == version
    assert project["version"] == __version__ == version.replace("-rc.", "rc")
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"madk {__version__}"
    for name in (
        "README.md", "CHANGELOG.md", "docs/ROADMAP.md", "docs/INSTALL-GUIDE.md",
        "docs/RELEASE-PREP.md", "docs/V1-RELEASE-NOTES.md", "docs/V1-RELEASE-CHECKLIST.md",
    ):
        assert f"v{version}" in (ROOT / name).read_text(encoding="utf-8"), name


def test_release_prep_does_not_claim_release() -> None:
    text = _text()
    assert "未发布，不打标签" in text
    assert "不构成发版批准" in text
    assert "v1.0.0-rc.1" in text
    # Open PRs and local branches must not be counted as shipped.
    assert "开放 PR、本地分支和计划中的扩展" in text


def test_release_documents_share_the_freeze_record() -> None:
    # Match the named record even if other #30 comments precede it.
    record = re.compile(
        r"\[#30 冻结记录\]\(https://github\.com/weiyuzzz/"
        r"multi-agent-development-kit/issues/30#issuecomment-(\d+)\)"
    )
    prep = _text()
    sha = re.search(r"\[`([0-9a-f]{40})`\]\(https://github\.com/[^)]+/commit/\1\)", prep)
    assert sha is not None
    reference = record.search(prep)
    assert reference is not None
    for name in ("RELEASE-PREP.md", "V1-RELEASE-CHECKLIST.md", "V1-RELEASE-NOTES.md"):
        text = (DOC.parent / name).read_text(encoding="utf-8")
        assert "尚未冻结" not in text, name
        assert record.findall(text) == [reference[1]], name
        if name == "V1-RELEASE-CHECKLIST.md":
            assert sha[1] in text


def test_release_prep_names_key_limitations() -> None:
    text = _text()
    for phrase in (
        "V1 派单使用手动登记的额度",
        "GitHub App 安装令牌未验证",
        "第二产品 Skill 未验证",
        "无自动合并",
        "独立 Web 已退出",
        "跨项目隔离",
        "V3 桌面端",
        "RUN 和 DELIVER",
        "auto_delivery",
        "完整 SHA 与停工会话",
        "Windows 真实远端恢复未验",
    ):
        assert phrase in text


def test_release_gate_distinguishes_daily_and_full_ci() -> None:
    from madk_core.review_inbox.matrix import INTEL_JOB, PROFILES, required

    text = _text()
    assert INTEL_JOB.split("(")[1].split(",")[0] in text
    assert "macos-latest ARM" in text
    assert "push 与 PR 全跑" not in text
    row = next(line for line in text.splitlines() if line.startswith("| 2 | 完整 CI |"))
    assert f"共 {len(PROFILES['release'])} 项" in row
    assert all(
        name in row for name in (required("release")[-1], "scope", "Windows 桌面")
    )


def test_checklist_covers_each_protocol_item_once() -> None:
    text = (DOC.parent / "V1-RELEASE-CHECKLIST.md").read_text(encoding="utf-8")
    section = text.split("## 协议逐条复核", 1)[1].split("\n## ", 1)[0]
    items = []
    for line in section.splitlines():
        if line.startswith("| "):
            items.extend(int(i) for i in re.findall(r"\d+", line.split("|")[1]))
    assert sorted(items) == list(range(1, 16))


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


def test_windows_scope_decision_is_consistent_with_release_notes() -> None:
    decision = "https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8285142313"
    for name in ("RELEASE-PREP.md", "V1-RELEASE-CHECKLIST.md", "V1-RELEASE-NOTES.md"):
        text = (DOC.parent / name).read_text(encoding="utf-8")
        if name == "V1-RELEASE-NOTES.md":
            text = text.split("## 已知限制与尚未承诺的能力", 1)[1]
        (entry,) = (line for line in text.splitlines() if decision in line)
        assert "issues/265#issuecomment-8290666735" in entry, name
        assert "暂停" not in entry, name
        for phrase in ("整机离线期间新增真实事件", "整机重启登录", "已裁减", "未验证", "不计通过"):
            assert phrase in entry, name
