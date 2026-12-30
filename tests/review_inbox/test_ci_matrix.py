import json
import subprocess
from pathlib import Path

import jsonschema
import pytest

from madk_core.review_inbox import matrix
from madk_core.web_read_api.reviews import _validate_row

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "paths, choice",
    [
        (["docs/guide.md"], "docs"),
        (["CHANGELOG.md"], "docs"),
        (["CONTRIBUTING.md"], "docs"),
        (["CHANGELOG.md", "tests/test_install_guide.py"], "platform"),
        (["CONTRIBUTING.md", "tests/test_events.py"], "python"),
        (["CHANGELOG.md", "web/ReviewView.tsx"], "web"),
        (["CONTRIBUTING.md", "desktop/host/panel.cjs"], "desktop"),
        (["CHANGELOG.md", "other/CHANGELOG.md"], "all"),
        (["CONTRIBUTING.md", "unknown.md"], "all"),
        (["CHANGELOG.md", "src/madk_core/review_inbox/matrix.py"], "all"),
        (["docs/intake-bridge/demo.py"], "all"),
        (["scripts/demo.ps1"], "platform"),
        (["README.md", "web/ReviewView.tsx"], "web"),
        (["tests/test_events.py"], "python"),
        (["src/madk_core/web_access/control.py"], "python-web"),
        (["src/madk_core/worker_host/process.py"], "platform"),
        (["desktop/host/panel.cjs"], "desktop"),
        (["tests/test_paths.py", "web/login/src/index.ts"], "platform-web"),
        (["schemas/desktop-observations.schema.json"], "all"),
        ([".github/actions/desktop/action.yml"], "all"),
        (["pyproject.toml"], "all"),
        (["unclassified"], "all"),
        ([], "all"),
    ],
)
def test_scope(paths, choice):
    actual = matrix.select("pull_request", "feat/x", "main", lambda: paths, lambda: False)
    assert actual.removesuffix("-intel") == choice
    mac = [name for name in matrix.PROFILES[actual] if "macos" in name]
    if choice in ("all", "platform", "desktop", "platform-web"):
        assert mac == ["test (macos-26-intel, 3.12)"]
    else:
        assert mac == []


@pytest.mark.parametrize(
    "event, branch",
    [
        ("milestone", ""),
        ("push", ""),
        ("workflow_dispatch", ""),
        ("pull_request", "release/1"),
        ("pull_request", "rc/1"),
    ],
)
def test_full(event, branch):
    assert (
        matrix.select(
            event,
            branch,
            "main",
            lambda: pytest.fail("no diff needed"),
            lambda: pytest.fail("no scan needed"),
        )
        == "full"
    )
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
    assert matrix.profile(matrix.changed_files()) == "all"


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
    assert set(workflow["on"]) == {"pull_request", "milestone", "push", "workflow_dispatch"}
    assert set(workflow["on"]["push"]) == {"tags"}
    assert workflow["on"]["milestone"]["types"] == ["closed"]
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
    for name in ("desktop", "workbench"):
        assert not (directory / f"workflows/{name}.yml").exists()
        action = yaml.load(
            (directory / f"actions/{name}/action.yml").read_text(encoding="utf8"),
            Loader=yaml.BaseLoader,
        )
        assert action["runs"]["using"] == "composite"
        scripts = [s for s in action["runs"]["steps"] if "run" in s]
        assert all(s["working-directory"] and s["shell"] for s in scripts)
        assert any("npm test" in s["run"] for s in scripts)


def test_sensitive_lines_even_in_ordinary_modules(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = Path("src/events.py")
    path.parent.mkdir()
    subprocess.run(["git", "init", "-q"], check=True)

    def commit(text):
        path.write_text(text)
        subprocess.run(["git", "add", "."], check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgSign=false",
                "commit",
                "-qm",
                "test",
            ],
            check=True,
        )

    def choose():
        return matrix.select(
            "pull_request", "feat", "main", matrix.changed_files, matrix.changed_platform_code
        )

    commit("import os\n")
    commit("import os\na = os.name\n")
    assert choose() == "platform-intel"
    commit("import os\na = os.name\nb = 1\n")
    assert choose() == "python"
    commit("b = 1\n")
    assert choose() == "platform-intel"


@pytest.mark.parametrize("profile", matrix.PROFILES)
def test_headless_reuses_one_job_per_non_windows_desktop_platform(profile):
    jobs = matrix.jobs_for(profile)
    assert tuple(job["name"] for job in jobs) == matrix.PROFILES[profile]
    selected = [job for job in jobs if job["headless"]]
    if "desktop" not in matrix.PROFILES[profile]:
        assert not selected
        return
    mac = "macos-26-intel" if profile.endswith("-intel") else "macos-latest"
    assert sorted(job["runner"] for job in selected) == [mac, "ubuntu-latest"]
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
