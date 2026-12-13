"""Manual #54 drill aid. Read one scoped RegistrySync report from stdin."""

import argparse
import json
import sys


def advisory(view, project, worker):
    if view["project_id"] != project or view["sync"]["status"] != "current":
        return "STOP: check project and sync status with the operator."
    (member,) = [m for m in view["members"] if m["agent_id"] == worker]
    if member["status"] != "enabled":
        return "STOP: check Worker authorization with the operator."
    readings = [
        q
        for q in view["quotas"]
        if q["account_id"] == member["account_id"] and q["unit"] == "percent"
    ]
    if len(readings) != 1 or readings[0]["state"] != "known":
        return (
            "Quota unknown or conflicting. Ask the operator to verify. Keep the current identity."
        )
    reading = readings[0]
    value = reading["value"]
    if type(value) not in (int, float) or not 0 <= value <= 100:
        return "STOP: check the quota reading with the operator."
    detail = f"{value}% ({reading['confidence']}, {reading['source']}, {reading['observed_at']})"
    if value <= 15:
        return (
            f"{detail}. Ask the operator to review a checkpoint handoff. Keep the current identity."
        )
    return f"{detail}. This observation grants no execution authority."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("worker")
    args = parser.parse_args()
    try:
        print(advisory(json.load(sys.stdin), args.project, args.worker))
    except (KeyError, TypeError, ValueError):
        parser.error("Expected a scoped report with exactly one matching Worker")
