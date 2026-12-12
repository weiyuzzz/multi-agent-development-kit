"""Pipe the synthetic #52 demo lines here with the monitoring src on PYTHONPATH."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from madk_core.monitoring import query


def check(lines):
    path = Path(__file__).resolve().parents[2] / "schemas/monitoring/response.schema.json"
    validator = Draft202012Validator(
        json.loads(path.read_text(encoding="utf8")), format_checker=FormatChecker()
    )
    seen = []
    for line in lines:
        _label, _, payload = line.partition(" ")
        if not payload.startswith("{"):
            continue
        status = json.loads(payload)
        if "online_status" not in status:
            continue
        observed = datetime.fromtimestamp(status["observed_at"], UTC)
        snapshot = {
            "projects": [{"project_id": "demo"}],
            "workers": [
                {
                    "project_id": "demo",
                    "agent_id": "worker-a",
                    "membership": "enabled",
                    "host": status,
                }
            ],
        }
        result = query(
            snapshot,
            "demo",
            "workers",
            authorized_projects={"demo"},
            as_of=observed.isoformat().replace("+00:00", "Z"),
        )
        if not validator.is_valid(result) or "error" in result:
            raise ValueError("Invalid monitoring response")
        worker = result["data"][0]
        expected = {"online": "online", "unknown": "unknown", "stopped": "offline"}
        if worker["availability"] != expected[status["online_status"]]:
            raise ValueError("Host and monitoring disagree")
        if not seen or seen[-1] != status["online_status"]:
            seen.append(status["online_status"])
        print(worker["availability"], worker["freshness"], worker["host"]["execution_state"])
    if seen != ["online", "unknown", "online", "stopped"]:
        raise ValueError("Incomplete Host demo")


if __name__ == "__main__":
    check(sys.stdin)
