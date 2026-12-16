"""Private proxy backend. Configuration is operator-owned and read once at startup."""

import argparse
import json
import os
from pathlib import Path

from waitress import serve

from . import create_app
from .access import Policy
from .accounts import AccountJournal
from .oidc import Provider


def unique_accounts(pairs):
    accounts = dict(pairs)
    if len(accounts) != len(pairs):
        raise ValueError("Duplicate subject")
    return accounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("web/dist/login"))
    parser.add_argument(
        "--policy", type=Path, help="Private authorization snapshot outside web/dist"
    )
    parser.add_argument(
        "--pilot-accounts", type=Path, help="Private isolated account journal directory"
    )
    parser.add_argument("--port", type=int, default=9045)
    parser.add_argument("--require-mfa", action="store_true", help="Require signed amr mfa")
    parser.add_argument("--check", action="store_true", help="Check configuration without serving")
    args = parser.parse_args()
    if not (args.dist / "index.html").is_file():
        parser.error("Build web/dist/login first")
    if args.policy and args.policy.resolve().is_relative_to(args.dist.resolve()):
        parser.error("Keep the authorization snapshot outside the public directory")
    if args.pilot_accounts and (
        not args.policy
        or not args.pilot_accounts.is_dir()
        or args.pilot_accounts.resolve().is_relative_to(args.dist.resolve())
        or args.policy.resolve().is_relative_to(args.pilot_accounts.resolve())
        or (args.pilot_accounts / "accounts.jsonl").is_symlink()
        or (args.pilot_accounts / "projects.jsonl").is_symlink()
    ):
        parser.error("Use a separate private pilot directory and --policy")
    env = os.environ
    try:
        provider = Provider.discover(
            env["MADK_WEB_ISSUER"],
            env["MADK_WEB_CLIENT_ID"],
            env["MADK_WEB_CLIENT_SECRET"],
            require_mfa=args.require_mfa,
        )
        subjects = json.loads(env["MADK_WEB_SUBJECTS"], object_pairs_hook=unique_accounts)
        policy = Policy(args.policy, provider.issuer) if args.policy else None
        app = create_app(
            env["MADK_WEB_ORIGIN"],
            provider,
            subjects,
            args.dist.resolve(),
            journal=AccountJournal(args.pilot_accounts) if args.pilot_accounts else None,
            policy=policy,
        )
        if args.check:
            if policy and not any(policy.resolve(sub) for sub in subjects):
                raise ValueError("No enabled mapping")
            print("Discovery and configuration OK. Login and MFA not tested.")
            return
    except Exception:  # noqa: BLE001 - keep configuration and discovery errors private
        parser.error("Check private Web configuration and OIDC availability")
    serve(app, host="127.0.0.1", port=args.port, max_request_body_size=1024)


if __name__ == "__main__":
    main()
