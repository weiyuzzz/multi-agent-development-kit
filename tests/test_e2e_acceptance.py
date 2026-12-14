"""Offline full-chain acceptance drill: synthetic data, no network."""

import json

from madk_core.cli import main
from madk_core.e2e_acceptance import KNOWN_LIMITATIONS, render_markdown, run_drill

STAGES = [
    "dispatch",
    "claim_discovery",
    "launch_gate",
    "delivery_notice",
    "review_advice",
    "quota_scheduling",
    "fault_report",
]


def test_drill_passes_all_stages_in_order():
    report = run_drill()
    assert report["status"] == "passed"
    assert report["offline"] is True and report["synthetic"] is True
    assert [stage["stage"] for stage in report["stages"]] == STAGES
    assert all(stage["status"] == "passed" for stage in report["stages"])
    assert report["known_limitations"] == KNOWN_LIMITATIONS


def test_drill_never_authorizes_execution_or_merge():
    report = run_drill()
    by_name = {stage["stage"]: stage["detail"] for stage in report["stages"]}
    assert by_name["dispatch"]["execution_authorized"] is False
    assert by_name["launch_gate"]["session"]["execution_authorized"] is False
    assert by_name["review_advice"]["auto_merge"] is False
    assert by_name["quota_scheduling"]["auto_pause"] is False
    assert by_name["fault_report"]["auto_retry"] is False
    assert by_name["fault_report"]["auto_release"] is False


def test_quota_advice_pauses_low_account_only():
    report = run_drill()
    accounts = {
        item["account_id"]: item["advice"]
        for item in report["stages"][5]["detail"]["accounts"]
    }
    assert accounts == {"account-a": "pause_suggested", "account-b": "available"}


def test_cli_json_and_markdown_output(capsys, tmp_path):
    output = tmp_path / "report.md"
    assert main(["e2e-drill", "--format", "markdown", "--output", str(output)]) == 0
    printed = capsys.readouterr().out
    assert "passed" in printed and "已知限制" in printed
    assert output.read_text(encoding="utf-8") == printed

    assert main(["e2e-drill"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "passed"


def test_markdown_lists_every_stage_and_limitation():
    text = render_markdown(run_drill())
    for stage in STAGES:
        assert stage in text
    for limitation in KNOWN_LIMITATIONS:
        assert limitation in text
