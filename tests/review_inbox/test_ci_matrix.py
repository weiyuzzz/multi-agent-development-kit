import json
import subprocess
from pathlib import Path

import jsonschema
import pytest

from madk_core.review_inbox import matrix
from madk_core.review_watch.reviews import _validate_row

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "paths, choice",
    [
        (["docs/guide.md"], "docs"),
        (["CHANGELOG.md"], "docs"),
        (["CONTRIBUTING.md"], "docs"),
        (["CHANGELOG.md", "tests/test_install_guide.py"], "dev-python"),
        (["CONTRIBUTING.md", "tests/test_events.py"], "dev-python"),
        (["CHANGELOG.md", "web/ReviewView.tsx"], "dev-desktop"),
        (["CONTRIBUTING.md", "desktop/host/panel.cjs"], "dev-desktop"),
        (["CHANGELOG.md", "other/CHANGELOG.md"], "dev-desktop"),
        (["CONTRIBUTING.md", "unknown.md"], "dev-desktop"),
        (["CHANGELOG.md", "src/madk_core/review_inbox/matrix.py"], "dev-desktop"),
        (["docs/intake-bridge/demo.py"], "dev-desktop"),
        (["scripts/demo.ps1"], "dev-python"),
        (["README.md", "web/ReviewView.tsx"], "dev-desktop"),
        (["tests/test_events.py"], "dev-python"),
        (["src/madk_core/read_access/control.py"], "dev-python"),
        (["src/madk_core/worker_host/process.py"], "dev-python"),
        (["desktop/host/panel.cjs"], "dev-desktop"),
        (["tests/test_paths.py", "web/login/src/index.ts"], "dev-desktop"),
        (["schemas/desktop-observations.schema.json"], "dev-desktop"),
        ([".github/actions/desktop/action.yml"], "dev-desktop"),
        (["pyproject.toml"], "dev-desktop"),
        (["unclassified"], "dev-desktop"),
        ([], "dev-desktop"),
    ],
)
def test_scope(paths, choice, monkeypatch):
    monkeypatch.setattr(matrix, "changed_files", lambda: paths)
    actual = matrix.select("pull_request", suite="full")
    assert actual == choice
    jobs = matrix.jobs_for(actual)
    python = [j["name"] for j in jobs if j["suite"] == "python"]
    assert python == ([] if choice == "docs" else ["test (ubuntu-latest, 3.12)"])


SHA = "a" * 40


def test_full():
    assert matrix.select("workflow_dispatch", suite="full", sha=SHA, expected_sha=SHA) == "release"
    assert matrix.PROFILES["release"] == (*matrix.LEGACY, "desktop")
    assert matrix.PROFILES["full"] == (*matrix.LEGACY, "browser", "desktop")
    assert len(matrix.PROFILES["full"]) == 8
    assert [name for name in matrix.PROFILES["full"] if "macos" in name] == [
        "test (macos-latest, 3.11)",
        "test (macos-latest, 3.12)",
    ]


def test_rename_deletion_and_spaces(monkeypatch):
    def diff(argv):
        assert "--no-renames" in argv and "-z" in argv and argv[-2:] == ["HEAD^1", "HEAD"]
        return b"docs/one two.md\0desktop/old.cjs\0web/new.ts\0"

    monkeypatch.setattr(subprocess, "check_output", diff)
    assert matrix.profile(matrix.changed_files()) == "dev-desktop"


@pytest.mark.parametrize("choice", matrix.PROFILES)
def test_exact_profile_required(choice):
    names = matrix.required(choice)
    schema = json.loads((ROOT / "schemas/review-inbox/report.json").read_text())
    rule = schema["properties"]["items"]["items"]["properties"]["ci"]
    complete = dict.fromkeys(names, "success")
    assert matrix.successful(complete)
    jsonschema.validate(complete, rule)
    row = {
        "pr": 1,
        "head": "a" * 40,
        "draft": False,
        "target": "main",
        "green": True,
        "reasons": [],
        "change": "new",
        "ci": complete,
    }
    _validate_row(row, "live")
    for name in names:
        partial = complete.copy()
        del partial[name]
        assert not matrix.successful(partial)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(partial, rule)
        assert not matrix.successful({**complete, name: "skipped"})
    assert not matrix.successful({**complete, "unexpected": "success"})
    for name in matrix.PROFILES[choice]:
        info = matrix.job(name)
        assert info["suite"] in {"quick", "python", "browser", "desktop"}
        assert info["runner"] in {
            "ubuntu-latest",
            "windows-latest",
            "macos-latest",
            "macos-26-intel",
        }


def test_workflow_contract():
    yaml = pytest.importorskip("yaml")
    directory = ROOT / ".github"
    workflow = yaml.load((directory / "workflows/ci.yml").read_text(), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"pull_request", "workflow_dispatch"}
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["suite"]["options"] == ["full", "windows", "macos"]
    assert inputs["sha"]["required"] == "true"
    choose = workflow["jobs"]["scope"]["steps"][-1]
    assert choose["env"] == {
        "REQUESTED_SUITE": "${{ inputs.suite }}",
        "EXPECTED_SHA": "${{ inputs.sha }}",
    }
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {"scope", "check", "required"}
    assert workflow["jobs"]["required"]["needs"] == ["scope", "check"]
    steps = workflow["jobs"]["check"]["steps"]
    headless = [step for step in steps if step.get("if") == "matrix.headless"]
    assert len(headless) == 2
    assert headless[0]["uses"].startswith("actions/setup-node@")
    assert headless[0]["with"]["node-version"] == "24"
    assert headless[1]["run"] == (
        "node --test desktop/test/headless-cli.test.cjs desktop/test/headless.test.cjs"
    )
    (disk,) = [step for step in steps if step.get("run") == "bash desktop/test/archive-full.sh"]
    assert disk["if"] == "matrix.headless && runner.os == 'Linux'"
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == "${{ " + disk["if"] + " && 2 || 1 }}"
    assert not (directory / "actions/workbench").exists()
    assert "browser" not in str(steps)
    for name in ("desktop",):
        assert not (directory / f"workflows/{name}.yml").exists()
        action = yaml.load(
            (directory / f"actions/{name}/action.yml").read_text(encoding="utf8"),
            Loader=yaml.BaseLoader,
        )
        assert action["runs"]["using"] == "composite"
        scripts = [s for s in action["runs"]["steps"] if "run" in s]
        assert all(s["working-directory"] and s["shell"] for s in scripts)
        assert any("npm test" in s["run"] for s in scripts)


@pytest.mark.parametrize("event", ["milestone", "push", "schedule", "unknown"])
def test_no_automatic_release(event):
    with pytest.raises(ValueError):
        matrix.select(event, suite="full", sha=SHA, expected_sha=SHA)


@pytest.mark.parametrize("suite", ["full", "windows", "macos"])
def test_dispatch_requires_exact_candidate(suite):
    for expected in ["", SHA[:8], "b" * 40]:
        with pytest.raises(ValueError):
            matrix.select("workflow_dispatch", suite=suite, sha=SHA, expected_sha=expected)
    with pytest.raises(ValueError):
        matrix.select("workflow_dispatch", suite="unknown", sha=SHA, expected_sha=SHA)


@pytest.mark.parametrize("suite", ["windows", "macos"])
def test_optional_platform_does_not_count_as_pr(suite):
    choice = matrix.select("workflow_dispatch", suite=suite, sha=SHA, expected_sha=SHA)
    (job,) = matrix.jobs_for(choice)
    assert job["runner"] == suite + "-latest"
    assert job["version"] == "3.12"
    assert not matrix.expected(["scope", job["name"], f"required ({suite})"])


def test_legacy_python_still_needs_windows():
    cells = dict.fromkeys(matrix.required("dev-python"), "success")
    cells["required (python)"] = cells.pop("required (dev-python)")
    assert not matrix.successful(cells)


@pytest.mark.parametrize("profile", matrix.PROFILES)
def test_headless_reuses_one_job_per_non_windows_desktop_platform(profile):
    jobs = matrix.jobs_for(profile)
    assert tuple(job["name"] for job in jobs) == matrix.PROFILES[profile]
    selected = [job for job in jobs if job["headless"]]
    if "desktop" not in matrix.PROFILES[profile]:
        assert not selected
        return
    mac = "macos-26-intel" if profile.endswith("-intel") else "macos-latest"
    runners = ["ubuntu-latest"] if profile.startswith("dev-") else [mac, "ubuntu-latest"]
    assert sorted(job["runner"] for job in selected) == runners
    assert all(job["suite"] == "python" and job["version"] == "3.12" for job in selected)


def test_macos_runner_cannot_be_substituted_in_a_report():
    schema = json.loads((ROOT / "schemas/review-inbox/report.json").read_text())
    rule = schema["properties"]["items"]["items"]["properties"]["ci"]
    cells = dict.fromkeys(matrix.required("desktop-intel"), "success")
    cells[matrix.LEGACY[5]] = cells.pop(matrix.INTEL_JOB)
    assert not matrix.successful(cells)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(cells, rule)
    cells["required (desktop)"] = cells.pop("required (desktop-intel)")
    assert matrix.successful(cells)
