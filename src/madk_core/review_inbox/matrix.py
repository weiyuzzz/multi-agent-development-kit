"""Tool-repository CI policy. Also runs directly in Actions before installation."""

import json
import os
import subprocess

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
    "web": ("browser",),
    "dev-python": (LEGACY[1],),
    "dev-python-web": (LEGACY[1], "browser"),
    "dev-desktop": (LEGACY[1], "desktop"),
    "dev-all": (LEGACY[1], "browser", "desktop"),
    "full": (*LEGACY, "browser", "desktop"),
    # Historical PR reports retain their original job requirements.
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


def profile(paths):
    py = web = desktop = False
    if not paths:
        return "dev-all"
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
        if path.startswith("web/"):
            web = True
        elif path.startswith("desktop/"):
            desktop = py = True
        elif path.startswith("schemas/"):
            # Contracts are consumed by both the CLI and the Web importer.
            py = web = True
            if path.startswith(("schemas/desktop-", "schemas/quota-summary")):
                desktop = True
        elif path.startswith(("src/", "tests/", "scripts/")):
            py = True
            if any(word in path for word in ("web_", "review_", "dashboard", "browser")):
                web = True
            if path.endswith("/review_inbox/matrix.py"):
                return "dev-all"
        else:
            # Includes workflows, shared dependencies and unfamiliar paths.
            return "dev-all"
    if desktop:
        return "dev-all" if web else "dev-desktop"
    if py:
        return "dev-python-web" if web else "dev-python"
    return "web" if web else "docs"


def select(event, *, suite="", sha="", expected_sha=""):
    if event == "pull_request":
        return profile(changed_files())
    if event != "workflow_dispatch" or suite not in ("full", *PLATFORM_CHECKS):
        raise ValueError("unknown CI request")
    if not sha or sha != expected_sha:
        raise ValueError("selected ref does not match the requested commit")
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
    runner = "windows-latest" if name == "desktop" else "ubuntu-latest"
    return {"name": name, "runner": runner, "suite": name, "version": "3.12"}


def jobs_for(profile):
    suites = PLATFORM_CHECKS.get(profile) or PROFILES[profile]
    jobs = [job(name) for name in suites]
    for item in jobs:
        # Windows already exercises the CLI in the desktop suite.
        item["headless"] = (
            "desktop" in suites
            and item["suite"] == "python"
            and item["version"] == "3.12"
            and item["runner"] != "windows-latest"
        )
    return jobs


if __name__ == "__main__":
    choice = select(
        os.environ["GITHUB_EVENT_NAME"],
        suite=os.getenv("REQUESTED_SUITE", ""),
        sha=os.environ["GITHUB_SHA"],
        expected_sha=os.getenv("EXPECTED_SHA", ""),
    )
    jobs = jobs_for(choice)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as stream:
        print("profile=" + choice, file=stream)
        print("matrix=" + json.dumps({"include": jobs}), file=stream)
    print(choice, *(item["name"] for item in jobs), sep="\n")
