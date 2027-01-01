"""Tool-repository CI policy. Also runs directly in Actions before installation."""

import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

LEGACY = tuple(
    f"test ({system}-latest, {version})"
    for system in ("ubuntu", "windows", "macos")
    for version in ("3.11", "3.12")
)
CORE = (LEGACY[1], LEGACY[3])
PLATFORM = (*CORE, LEGACY[5])
INTEL_JOB = "test (macos-26-intel, 3.12)"
OLD_DAILY = (*CORE, INTEL_JOB)
PROFILES = {
    "docs": ("quick",),
    "dev-tests": ("changed tests",),
    "dev-ui": ("desktop contracts", "desktop"),
    "dev-python": (LEGACY[1],),
    "dev-desktop": (LEGACY[1], "desktop"),
    "release": (*LEGACY, "desktop"),
    # Read-only historical profiles. A missing browser job must still fail old reports.
    "web": ("browser",),
    "dev-python-web": (LEGACY[1], "browser"),
    "dev-all": (LEGACY[1], "browser", "desktop"),
    "full": (*LEGACY, "browser", "desktop"),
    "python": CORE,
    "python-web": (*CORE, "browser"),
    "platform-intel": OLD_DAILY,
    "platform-web-intel": (*OLD_DAILY, "browser"),
    "desktop-intel": (*OLD_DAILY, "desktop"),
    "all-intel": (*OLD_DAILY, "browser", "desktop"),
    # Historical scoped reports name the ARM job. Never substitute one for the other.
    "platform": PLATFORM,
    "platform-web": (*PLATFORM, "browser"),
    "desktop": (*PLATFORM, "desktop"),
    "all": (*PLATFORM, "browser", "desktop"),
}
# Manual platform checks cannot qualify as PR evidence.
PLATFORM_CHECKS = {"windows": (LEGACY[3],), "macos": (LEGACY[5],)}


def required(profile):
    return ("scope", *PROFILES[profile], f"required ({profile})")


def expected(names):
    """Never infer a smaller suite from an absent, failed or cancelled job."""
    markers = [key for key in PROFILES if f"required ({key})" in names]
    if not markers and "scope" not in names:
        return LEGACY
    return required(markers[0]) if len(markers) == 1 else ()


def successful(cells):
    keys = expected(cells)
    return bool(keys) and cells == dict.fromkeys(keys, "success")


def independent_tests(paths):
    """Limit narrowing to ordinary test modules without other test consumers."""
    if not paths or not all(
        re.fullmatch(r"tests/(?:[A-Za-z0-9_]+/)*test_[A-Za-z0-9_]+\.py", name) for name in paths
    ):
        return False
    modules = [Path(name) for name in paths]
    # A removed/renamed file, symlink or unusual path needs the broader suite.
    if any(not p.is_file() or p.resolve() != p.absolute() for p in modules):
        return False
    # Collecting a new file alone can hide a duplicate pytest module name.
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "tests"])
    names = Counter(Path(os.fsdecode(p)).name.casefold() for p in tracked.split(b"\0") if p)
    if any(names[p.name.casefold()] != 1 for p in modules):
        return False
    # Tests sometimes import fixtures from another test module. Search the
    # tracked tree for references, including imports from conftest and helpers.
    refs = subprocess.run(
        ["git", "grep", "--cached", "-l", "-z", "-F", "-f", "-", "--", "tests"],
        input="".join(p.stem + "\n" for p in modules).encode(),
        stdout=subprocess.PIPE,
        check=False,
    )
    if refs.returncode not in (0, 1):
        raise RuntimeError("could not determine test dependencies")
    return not {os.fsdecode(p) for p in refs.stdout.split(b"\0") if p}.difference(paths)


def profile(paths):
    py = desktop = False
    if not paths:
        return "dev-desktop"
    if independent_tests(paths):
        return "dev-tests"
    if all(path.startswith("desktop/ui/") or path == "desktop/index.html" for path in paths):
        return "dev-ui"
    for original in paths:
        path = original.lower()
        if (
            (
                path.startswith("docs/")
                and path.endswith((".md", ".txt", ".svg", ".webp", ".png", ".jpg"))
            )
            or path.startswith(".github/issue_template/")
            or path
            in (
                "readme.md",
                "changelog.md",
                "contributing.md",
                "agents.md",
                "license",
                ".github/pull_request_template.md",
            )
        ):
            continue
        if path.startswith(("desktop/", "schemas/desktop-", "schemas/quota-summary")):
            desktop = True
        elif path.startswith(("src/", "tests/", "scripts/", "schemas/")):
            py = True
            if path.endswith("/review_inbox/matrix.py"):
                return "dev-desktop"
        else:
            # Includes workflows, shared dependencies and unfamiliar paths.
            return "dev-desktop"
    if desktop:
        return "dev-desktop"
    return "dev-python" if py else "docs"


def select(event, *, suite="", sha="", expected_sha="", ref="", final_candidate=False):
    if event == "pull_request":
        return profile(changed_files())
    if event != "workflow_dispatch" or suite not in ("full", *PLATFORM_CHECKS):
        raise ValueError("unknown CI request")
    if not re.fullmatch("[0-9a-f]{40}", sha) or sha != expected_sha:
        raise ValueError("selected ref does not match the requested commit")
    if suite == "full":
        if ref != "refs/heads/main" or final_candidate is not True:
            raise ValueError("full requires an explicitly confirmed final candidate on main")
        return "release"
    return suite


def changed_files():
    # Checkout pins the PR merge commit and both parents. No API path count limit.
    raw = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD"]
    )
    return [os.fsdecode(item) for item in raw.split(b"\0") if item]


def job(name):
    if name in LEGACY or name == INTEL_JOB:
        runner, version = name.removeprefix("test (").removesuffix(")").split(", ")
        return {"name": name, "runner": runner, "suite": "python", "version": version}
    if name in ("changed tests", "desktop contracts"):
        return {"name": name, "runner": "ubuntu-latest", "suite": "focused", "version": "3.12"}
    runner = "windows-latest" if name == "desktop" else "ubuntu-latest"
    return {"name": name, "runner": runner, "suite": name, "version": "3.12"}


def jobs_for(profile):
    suites = PLATFORM_CHECKS.get(profile) or PROFILES[profile]
    jobs = [job(name) for name in suites]
    for item in jobs:
        # Windows already exercises the CLI in the desktop suite.
        item["headless"] = (
            "desktop" in suites
            and item["suite"] in ("python", "focused")
            and item["version"] == "3.12"
            and item["runner"] != "windows-latest"
        )
    return jobs


def test_targets(choice):
    if choice == "dev-tests":
        paths = changed_files()
        if not independent_tests(paths):
            raise ValueError("changed test selection no longer matches the merge")
        return paths
    docs = [
        "tests/test_product_scope.py",
        "tests/test_install_guide.py",
        "tests/test_release_prep.py",
        "tests/live_recovery/test_runbook.py",
    ]
    if choice == "docs":
        return docs
    if choice == "dev-ui":
        return [*docs, "tests/test_delivery_cycle.py", "tests/review_inbox/test_ci_matrix.py"]
    raise ValueError("not a focused CI profile")


if __name__ == "__main__":
    if sys.argv[1:] == ["--pytest"]:
        # Never interpolate filenames from a PR into a workflow or shell script.
        targets = test_targets(os.environ["CHECK_PROFILE"])
        sys.exit(subprocess.call([sys.executable, "-m", "pytest", "-q", "--", *targets]))
    choice = select(
        os.environ["GITHUB_EVENT_NAME"],
        suite=os.getenv("REQUESTED_SUITE", ""),
        sha=os.environ["GITHUB_SHA"],
        expected_sha=os.getenv("EXPECTED_SHA", ""),
        ref=os.environ["GITHUB_REF"],
        final_candidate=os.getenv("FINAL_CANDIDATE") == "true",
    )
    jobs = jobs_for(choice)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as stream:
        print("profile=" + choice, file=stream)
        print("matrix=" + json.dumps({"include": jobs}), file=stream)
    print(choice, *(item["name"] for item in jobs), sep="\n")
