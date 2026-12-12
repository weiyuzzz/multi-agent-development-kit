"""Read-only Codex CLI surface check. No task, session or account queries."""

import json
import subprocess
from collections.abc import Callable

# Only versions with a reviewed command reference can produce positive observations.
VERSION = "0.172.0-alpha.2"
ACTIONS = ("start", "status", "resume", "append", "pause", "stop")

# Surface, action -> documented semantics, help subcommand, required usage line.
# A stream is not a status lookup. Enqueueing is not evidence of delivery.
_CHECKS = {
    ("local", "start"): ("documented", ("exec",), "Usage: codex exec [OPTIONS] [PROMPT]"),
    ("local", "status"): ("stream_only", ("exec",), "Usage: codex exec [OPTIONS] [PROMPT]"),
    ("local", "resume"): (
        "documented",
        ("exec", "resume"),
        "Usage: codex exec resume [OPTIONS] [SESSION_ID] [PROMPT]",
    ),
    ("local", "append"): (
        "queue_only",
        ("queue",),
        "Usage: codex queue [OPTIONS] --thread <THREAD> --message <TEXT>",
    ),
    ("cloud", "start"): (
        "documented",
        ("cloud", "exec"),
        "Usage: codex cloud exec [OPTIONS] --env <ENV_ID> [QUERY]",
    ),
    ("cloud", "status"): (
        "documented",
        ("cloud", "status"),
        "Usage: codex cloud status [OPTIONS] <TASK_ID>",
    ),
}


def _read(args: tuple[str, ...]) -> str:
    result = subprocess.run(
        ["codex", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=True,
        encoding="utf-8",
    )
    return result.stdout


def inspect_capabilities(read: Callable[[tuple[str, ...]], str] = _read) -> dict:
    """Use a fixed probe list or inject a fixture reader for fully offline replay."""

    def lines(args):
        try:
            return {line.strip() for line in read(args).splitlines() if line.strip()}
        except (OSError, subprocess.SubprocessError, UnicodeError):
            return set()

    recognized = lines(("--version",)) == {f"codex-cli {VERSION}"}
    report = {"version": VERSION if recognized else "unknown"}
    help_text = {}
    for surface in ("local", "cloud"):
        report[surface] = {}
        for action in ACTIONS:
            evidence = {"reference": "unknown", "environment": "unknown", "execution": "unverified"}
            report[surface][action] = evidence
            check = _CHECKS.get((surface, action))
            if not check:
                continue
            reference, command, usage = check
            evidence["reference"] = reference
            if not recognized:
                continue
            if command not in help_text:
                help_text[command] = lines((*command, "--help"))
            output = help_text[command]
            if usage in output and (reference != "stream_only" or "--json" in output):
                evidence["environment"] = "help_present"
    return report


if __name__ == "__main__":
    print(json.dumps(inspect_capabilities(), indent=2))
