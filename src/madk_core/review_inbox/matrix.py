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
DAILY = (*CORE, INTEL_JOB)
PROFILES = {
    "docs": ("quick",),
    "web": ("browser",),
    "python": CORE,
    "python-web": (*CORE, "browser"),
    "platform-intel": DAILY,
    "platform-web-intel": (*DAILY, "browser"),
    "desktop-intel": (*DAILY, "desktop"),
    "all-intel": (*DAILY, "browser", "desktop"),
    # Historical scoped reports name the ARM job. Never substitute one for the other.
    "platform": PLATFORM,
    "platform-web": (*PLATFORM, "browser"),
    "desktop": (*PLATFORM, "desktop"),
    "all": (*PLATFORM, "browser", "desktop"),
    "full": (*LEGACY, "browser", "desktop"),
}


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
    py = web = desktop = platform = False
    if not paths:
        return "all"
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
            desktop = platform = py = True
        elif path.startswith("schemas/"):
            # Contracts are consumed by both the CLI and the Web importer.
            py = web = True
            if path.startswith(("schemas/desktop-", "schemas/quota-summary")):
                desktop = platform = True
        elif path.startswith(("src/", "tests/", "scripts/")):
            py = True
            if any(word in path for word in ("web_", "review_", "dashboard", "browser")):
                web = True
            if path.endswith((".ps1", ".bat", ".cmd", ".sh")) or any(
                word in path
                for word in (
                    "adapter",
                    "platform",
                    "desktop",
                    "device",
                    "windows",
                    "macos",
                    "linux",
                    "shell",
                    "path",
                    "process",
                    "worker",
                    "host",
                    "launcher",
                    "session",
                    "workspace",
                    "install",
                    "environment",
                    "storage",
                    "filesystem",
                    "monitor",
                    "checkout",
                    "subprocess",
                    "git_",
                    "service",
                    "terminal",
                    "recovery",
                )
            ):
                platform = True
            if path.endswith("/review_inbox/matrix.py"):
                return "all"
        else:
            # Includes workflows, shared dependencies and unfamiliar paths.
            return "all"
    if desktop:
        return "all" if web else "desktop"
    if platform:
        return "platform-web" if web else "platform"
    if py:
        return "python-web" if web else "python"
    return "web" if web else "docs"


def changed_platform_code():
    # A generic module may also start using process, path or platform APIs.
    pattern = (
        r"(^|[^[:alnum:]_])(os[.]|sys[.]platform|platform[.]|pathlib|Path[(]|"
        r"subprocess|shutil|tempfile|multiprocessing|winreg|fcntl|msvcrt|"
        r"ctypes|signal[.]|darwin|win32|posix)"
    )
    return bool(
        subprocess.check_output(
            [
                "git",
                "diff",
                "--name-only",
                "--no-renames",
                "-G",
                pattern,
                "HEAD^1",
                "HEAD",
                "--",
                "*.py",
            ]
        )
    )


def select(event, head, base, files, sensitive):
    if event != "pull_request" or any(
        ref.startswith(("release/", "rc/", "milestone/")) for ref in (head, base)
    ):
        return "full"
    choice = profile(files())
    if choice in ("python", "python-web") and sensitive():
        choice = choice.replace("python", "platform")
    return choice + "-intel" if choice in {"platform", "platform-web", "desktop", "all"} else choice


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
    suites = PROFILES[profile]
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
        os.getenv("GITHUB_HEAD_REF", ""),
        os.getenv("GITHUB_BASE_REF", ""),
        changed_files,
        changed_platform_code,
    )
    jobs = jobs_for(choice)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as stream:
        print("profile=" + choice, file=stream)
        print("matrix=" + json.dumps({"include": jobs}), file=stream)
    print(choice, *PROFILES[choice], sep="\n")
