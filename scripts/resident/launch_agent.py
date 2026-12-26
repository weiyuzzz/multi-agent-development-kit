"""Generate a per-user Leader launch agent. Loading it is an explicit separate step."""

import argparse
import os
import plistlib
import shutil
import sys
from pathlib import Path


def agent(python, gh, repository, device, state):
    return {
        "Label": "org.madk.leader",
        "ProgramArguments": [
            str(python),
            "-I",
            "-m",
            "madk_core.cli",
            "leader",
            "resident",
            "--project-repository",
            repository,
            "--device",
            device,
            "--state-dir",
            str(state),
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 60,
        "ProcessType": "Background",
        "Umask": 0o077,
        "EnvironmentVariables": {
            "PATH": str(gh.parent) + ":/usr/bin:/bin:/usr/sbin:/sbin",
            "GH_PROMPT_DISABLED": "1",
            "GH_NO_UPDATE_NOTIFIER": "1",
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-repository", required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "darwin" or os.getuid() == 0 or not shutil.which("gh"):
        parser.error("Run as the signed-in macOS user with gh on PATH")
    state = args.state_dir.resolve()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
        parser.error("Use a private directory owned by this user")
    spec = agent(
        Path(sys.executable),
        Path(shutil.which("gh")).absolute(),
        args.project_repository,
        args.device,
        state,
    )
    dest = Path.home() / "Library" / "LaunchAgents" / (spec["Label"] + ".plist")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as file:
        plistlib.dump(spec, file)
    print(dest)


if __name__ == "__main__":
    main()
