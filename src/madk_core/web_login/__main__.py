"""Private proxy backend. Configuration is operator-owned and read once at startup."""

import argparse
import json
import os
from pathlib import Path

from waitress import serve

from . import create_app
from .oidc import Provider


def unique_accounts(pairs):
    accounts = dict(pairs)
    if len(accounts) != len(pairs):
        raise ValueError("Duplicate subject")
    return accounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("web/dist/login"))
    parser.add_argument("--port", type=int, default=9045)
    args = parser.parse_args()
    if not (args.dist / "index.html").is_file():
        parser.error("Build web/dist/login first")
    env = os.environ
    try:
        provider = Provider.discover(
            env["MADK_WEB_ISSUER"], env["MADK_WEB_CLIENT_ID"], env["MADK_WEB_CLIENT_SECRET"]
        )
        app = create_app(
            env["MADK_WEB_ORIGIN"],
            provider,
            json.loads(env["MADK_WEB_SUBJECTS"], object_pairs_hook=unique_accounts),
            args.dist.resolve(),
        )
    except Exception:  # noqa: BLE001 - keep configuration and discovery errors private
        parser.error("Check private Web configuration and OIDC availability")
    serve(app, host="127.0.0.1", port=args.port, max_request_body_size=1024)


if __name__ == "__main__":
    main()
