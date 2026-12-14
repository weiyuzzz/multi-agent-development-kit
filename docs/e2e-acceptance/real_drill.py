"""Cross-check private receipts from the #203 handoff drill without printing their contents."""

import argparse
import json
import re
from pathlib import Path


def require(condition):
    if not condition:
        raise ValueError("inconsistent evidence")


def verify(claim, session, poll, review, checkpoint):
    require(re.fullmatch("[0-9a-f]{40}", checkpoint))
    require(claim["status"] == "awaiting_confirmation" and claim["dry_run"] is False)
    require(claim["human_confirmation_required"] is True and claim["executed"] is False)
    require(claim["execution_authorized"] is False)
    require(claim["project_id"] == poll["project_id"] == review["project_id"])
    require(poll["role"] == "leader" and poll["execution_authorized"] is False)
    require(poll["truncated"] == review["truncated"] == 0 and review["auto_merge"] is False)
    beats, last = session[:-1], session[-1]
    require(1 <= len(beats) <= 60 and last["status"] == "stopped")
    require(last["heartbeats"] == len(beats) and last["local_session"])
    for index, row in enumerate(session, 1):
        require(row["assignment_id"] == claim["assignment_id"] and row["worker"] == claim["worker"])
        require(row["dry_run"] is False and row["execution_authorized"] is False)
        require(row["lease_released"] is False and row["local_session"] == last["local_session"])
        require(0 < row["context_bytes"] == last["context_bytes"] <= 6000)
        if index <= len(beats):
            require(row["status"] == "heartbeat" and row["sequence"] == index)

    def match(rows):
        (row,) = [r for r in rows if r["assignment_id"] == claim["assignment_id"]]
        require(row["worker"] == claim["worker"] and row["issue_ref"] == claim["issue_ref"])
        require(row["event_type"] == "assignment.handed_off")
        require(row["checkpoint_commit"] == checkpoint)
        return row

    notice = match(poll["notifications"])
    require(notice["handoff_id"] and notice["branch"])
    decision = match(review["reviews"])
    # #189 handoffs have no PR URL. #199 must hold, never recommend merging on this evidence.
    require(decision["human_confirmation_required"] is True)
    require(decision["recommendation"] == "hold" and "no_pr_url" in decision["reasons"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("claim", "session", "poll", "review"):
        parser.add_argument(name, type=Path)
    parser.add_argument("checkpoint")
    args = parser.parse_args()
    try:

        def read(path):
            return path.read_text(encoding="utf-8")

        verify(
            json.loads(read(args.claim)),
            [json.loads(s) for s in read(args.session).splitlines()],
            json.loads(read(args.poll)),
            json.loads(read(args.review)),
            args.checkpoint,
        )
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        parser.error("Incomplete or inconsistent drill receipts. Check originals privately.")
    print("Matched claim, stopped session, handoff and hold. Human review required.")


if __name__ == "__main__":
    main()
