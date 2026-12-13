"""Manual demonstration with an in-process client, never displaying handles."""

import argparse
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

from . import serve


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", type=Path, help="Existing public progress cache (read only)")
    args = parser.parse_args()
    with serve(cache_dir=args.cache_dir) as demo:
        print(f"Listening on http://127.0.0.1:{demo.port}")
        print("Commands: alice | bob | operator | revoke | get /v1/projects/alpha/summary | quit")
        subject = token = None
        while True:
            try:
                line = input("> ")
            except (EOFError, KeyboardInterrupt):
                return
            if line == "quit":
                return
            if line in ("alice", "bob", "operator", "revoke"):
                if subject:
                    demo.revoke(subject)
                subject = None if line == "revoke" else line
                token = demo.grant(subject) if subject else None
            elif (
                line.startswith("get /")
                and line[4:].isascii()
                and not any(c.isspace() for c in line[4:])
            ):
                headers = {"Authorization": f"Bearer {token}"} if token else {}
                with closing(HTTPConnection("127.0.0.1", demo.port, timeout=3)) as client:
                    client.request("GET", line[4:], headers=headers)
                    response = client.getresponse()
                    print(response.status, response.read().decode())
            else:
                print("Unknown command")


if __name__ == "__main__":
    main()
