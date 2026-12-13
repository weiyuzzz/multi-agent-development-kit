"""Read-only observations for an operator-supplied empty disposable repository."""

import os
import re
import subprocess
from pathlib import Path

from madk_core.host_session import capabilities

MANUAL = ["费用上限", "本次单次授权", "停机负责人", "实际回执、暂停和退出证据"]


def _git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
               GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    return subprocess.run(
        ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
         "--git-dir=.git", "--work-tree=.", *args],
        cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=5, check=True,
    ).stdout


def repository(root: Path, expected: str):
    if not re.fullmatch(r"[a-fA-F0-9]{40}", expected):
        return "invalid_head"
    try:
        meta = root / ".git"
        if root.is_symlink() or meta.is_symlink() or not meta.is_dir():
            return "no_repository"
        pinned = expected.lower().encode()
        if _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip() != pinned:
            return "drift"
        if _git(root, "ls-tree", "-z", pinned.decode()):
            return "not_blank"
        # An empty committed tree needs neither an index entry nor a worktree file.
        if _git(root, "ls-files", "--stage", "-z") or any(p.name != ".git" for p in root.iterdir()):
            return "dirty"
        if _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip() != pinned:
            return "drift"
        return "clean_blank"
    except FileNotFoundError:
        return "git_missing"
    except subprocess.TimeoutExpired:
        return "timeout"
    except (OSError, subprocess.SubprocessError, ValueError):
        return "unknown"


def report(*, local=False, root=None, expected=None):
    repo = "offline"
    failures = []

    def read(args):
        if not local:
            return ""
        try:
            return capabilities._read(args)
        except FileNotFoundError:
            failures.append("missing")
        except subprocess.TimeoutExpired:
            failures.append("timeout")
        except (OSError, subprocess.SubprocessError, UnicodeError):
            failures.append("unknown")
        return ""

    if local:
        repo = repository(root, expected) if root and expected else "no_repository"
    evidence = capabilities.inspect_capabilities(read)
    tool = "offline"
    if local:
        if failures:
            tool = failures[0]
        elif evidence["version"] == "unknown":
            tool = "unknown"
        elif evidence["local"]["start"]["environment"] == "help_present":
            tool = "help_present"
        else:
            tool = "incomplete"
    return {
        "schema_version": 1,
        "repository": repo,
        "codex": tool,
        "version": evidence["version"],
        "local_help": [key for key, item in evidence["local"].items()
                       if item["environment"] == "help_present"],
        "manual": list(MANUAL),
        "execution_authorized": False,
    }
