"""Read-only diagnostics. Never forward raw process output to the operator."""

import argparse
import importlib.util
import json
import os
import platform
import re
import subprocess

from .device import GhClient, device_secret
from .errors import MadkError
from .github_adapter import GitHubProjectAdapter


def add_doctor(commands):
    p = commands.add_parser("doctor", help="Check tools and optional GitHub connectivity")
    p.add_argument("--repository", type=repo_name, help="Probe HTTPS Git access to owner/repo")
    p.add_argument("--project-repository", type=repo_name)
    p.add_argument("--device", help="Verify an enrolled Agent with its private Project")


def repo_name(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", value) or value.split("/")[1] in (
        ".",
        "..",
    ):
        raise argparse.ArgumentTypeError("Expected owner/repository")
    return value


def _probe(*args):
    try:
        p = subprocess.run(
            args,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=15,
            env={
                **os.environ,
                "GIT_TERMINAL_PROMPT": "0",
                "GCM_INTERACTIVE": "never",
                "GH_PROMPT_DISABLED": "1",
            },
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, b""
    return p.returncode == 0, p.stdout if p.returncode == 0 else p.stderr


def doctor(args):
    if bool(args.project_repository) != bool(args.device):
        raise ValueError("Use --project-repository and --device together")
    checks = {}

    def check(name, success, hint, optional=False):
        checks[name] = (
            {"status": "ok"}
            if success
            else {"status": "warning" if optional else "failed", "hint": hint}
        )

    for tool in ("git", "gh"):
        check(tool, _probe(tool, "--version")[0], f"Install {tool} and check PATH")
    for module in ("keyring", "yaml"):
        check(
            module,
            importlib.util.find_spec(module) is not None,
            "Install madk-core[device]",
            not args.device,
        )
    for kind in ("AUTHOR", "COMMITTER"):
        check(
            kind.lower(),
            _probe("git", "var", "GIT_" + kind + "_IDENT")[0],
            "Check Git name/email in the intended workspace",
            True,
        )
    proxy_names = sorted(
        name
        for name in os.environ
        if name.lower() in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}
    )
    url = "https://github.com/" + (args.repository + ".git" if args.repository else "")
    found, proxy = _probe("git", "config", "--get-urlmatch", "http.proxy", url)
    proxy_kind = "unset"
    if found and proxy.strip():
        proxy_kind = (
            "loopback"
            if re.search(rb"(?:^|//|@)(?:localhost|127\.0\.0\.1|\[::1\])(?::|/|$)", proxy, re.IGNORECASE)
            else "configured"
        )
    if args.repository:
        ok, output = _probe("git", "ls-remote", "--exit-code", "--refs", url, "refs/heads/*")
        hint = "Check repository name, branches, Git access and network"
        if not ok and (b"proxy" in output.lower() or proxy_kind == "loopback"):
            hint = "Check proxy settings and whether the configured proxy is running"
        check("git_remote", ok, hint)
    if args.repository or args.device:
        check(
            "github_user",
            _probe("gh", "api", "--hostname", "github.com", "/user", "--silent")[0],
            "Check gh auth status and API connectivity",
        )
    if args.device:
        try:
            adapter = GitHubProjectAdapter(GhClient(timeout=15), args.project_repository)
            adapter.check_identity(device_secret(adapter, args.device), args.device)
        except (MadkError, OSError, ValueError, RuntimeError):
            check(
                "identity",
                False,
                "Check the active gh user, private project, enrollment and unlocked native store",
            )
        else:
            check("identity", True, "")
    ok = all(item["status"] != "failed" for item in checks.values())
    print(
        json.dumps(
            {
                "ok": ok,
                "python": platform.python_version(),
                "os": platform.system(),
                "proxy_environment_names": proxy_names,
                "git_https_proxy": proxy_kind,
                "checks": checks,
            },
            indent=2,
        )
    )
    return 0 if ok else 2
