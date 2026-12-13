"""Manual demonstration with an in-process client, optional interactive Web handoff."""

import argparse
import os
import sys
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

from . import serve


def _private_terminal():
    # Never send a handle to a pipe, redirected stream or noninteractive script.
    if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        print("Interactive terminal required.")
        return False
    if os.name == "posix" and not all(
        os.path.samestat(os.fstat(sys.stdin.fileno()), os.fstat(stream.fileno()))
        for stream in (sys.stdout, sys.stderr)
    ):
        print("Use one private terminal.")
        return False
    return True


def _handoff(demo):
    if not _private_terminal():
        return None
    token = demo.grant("operator")
    try:
        print("\033[?1049h\033[2J\033[HOperator (60s):", token, flush=True)
        input("Press Enter to clear. ")
    finally:
        print("\033[2J\033[H\033[?1049l", end="", flush=True)
    return token


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", type=Path, help="Existing public progress cache (read only)")
    parser.add_argument("--web-dist", type=Path, help="Trusted local web/dist build")
    parser.add_argument("--browser-session", action="store_true", help="Enable local pairing")
    parser.add_argument("--review-dir", type=Path, help="Read-only review-watch output")
    args = parser.parse_args()
    if args.review_dir is not None and not args.browser_session:
        parser.error("--review-dir requires --browser-session and --cache-dir")
    if args.browser_session and args.cache_dir is None:
        parser.error("--browser-session requires --cache-dir")
    if args.web_dist is not None and args.cache_dir is None:
        parser.error("--web-dist requires --cache-dir")
    with serve(
        cache_dir=args.cache_dir,
        web_dist=args.web_dist,
        browser_session=args.browser_session,
        review_dir=args.review_dir,
    ) as demo:
        print(f"Listening on http://127.0.0.1:{demo.port}")
        print("Commands: alice | bob | operator | revoke | get /v1/projects/alpha/summary | quit")
        if args.web_dist is not None:
            print("Web: handoff (private interactive terminal only)")
        if demo.pairing:
            print(
                f"本机配对 http://127.0.0.1:{demo.port}/pair  输入 pair 开始，confirm 确认，revoke 撤销"
            )
        commands = {"pair", "confirm"}
        if args.review_dir is not None:
            commands.add("confirm-reviews")
            print("独立待审授权：pair 后用 confirm-reviews 仅确认报告读取，confirm 仍仅限进度。")
        subject = token = None
        while True:
            try:
                line = input("> ")
            except (EOFError, KeyboardInterrupt):
                return
            if line == "quit":
                return
            if demo.pairing and line in commands:
                if not _private_terminal():
                    continue
                if line == "pair":
                    demo.pairing.begin()
                    print("请在本机配对页申请，60 秒内输入 confirm 核对。")
                else:
                    try:
                        code = input("请输入本机配对页的八位核对码：")
                    except (EOFError, KeyboardInterrupt):
                        return
                    reviews = line == "confirm-reviews"
                    print(
                        ("已确认，仅限待审报告 60 秒。" if reviews else "已确认，只读 60 秒。")
                        if demo.pairing.confirm(code, reviews=reviews)
                        else "配对失败，请重新发起。"
                    )
                continue
            if line == "revoke" and demo.pairing:
                demo.pairing.revoke()
            if line == "handoff" and args.web_dist is not None:
                try:
                    issued = _handoff(demo)
                except (EOFError, KeyboardInterrupt):
                    return
                if issued:
                    if subject and subject != "operator":
                        demo.revoke(subject)
                    subject, token = "operator", issued
            elif line in ("alice", "bob", "operator", "revoke"):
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
