import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell entry point on Windows")
def test_powershell_rejects_reports_without_browser_session(tmp_path):
    if not shutil.which("pwsh.exe"):
        pytest.skip("PowerShell 7 required")
    repo = Path(__file__).resolve().parents[2]
    script = repo / "scripts/local-launcher/start.ps1"
    state = tmp_path / "独立 状态"
    reviews = tmp_path / "待审 报告"
    reviews.mkdir()
    sample = (repo / "web/samples/review/example.json").read_bytes()
    report = reviews / "report.json"
    report.write_bytes(sample)

    result = subprocess.run(
        [
            "pwsh.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(script),
            "--state-dir",
            str(state),
            "--review-dir",
            str(reviews),
        ],
        cwd=tmp_path,
        input=b"quit\n",
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 1
    assert b"--browser-session" in result.stdout
    assert b"http://127.0.0.1:" not in result.stdout
    assert not state.exists()
    assert report.read_bytes() == sample
