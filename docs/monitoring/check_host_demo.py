"""Validate #52 demo.py --heartbeat-samples from stdin in a monitoring checkout."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from madk_core.monitoring import query


def check(samples):
    path = Path(__file__).resolve().parents[2] / "schemas/monitoring/response.schema.json"
    validator = Draft202012Validator(
        json.loads(path.read_text(encoding="utf8")), format_checker=FormatChecker()
    )

    def verify(label, status, instant, expected):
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
            as_of=datetime.fromtimestamp(instant, UTC).isoformat().replace("+00:00", "Z"),
        )
        if not validator.is_valid(result) or "error" in result:
            raise ValueError("Invalid monitoring response")
        worker = result["data"][0]
        host = worker["host"]
        if (
            worker["availability"] != expected
            or host["online_status"] != status["online_status"]
            or host["accepting"] != status["accepting"]
            or worker["assignment_id"] is not None
        ):
            raise ValueError("Unexpected projection for " + label)
        print(label, expected, worker["freshness"], host["execution_state"])

    for label, expected in {
        "online": "online",
        "paused": "online",
        "age_10_seconds": "online",
        "age_11_seconds": "unknown",
        "stopped": "offline",
        "reconnected": "online",
    }.items():
        status = samples[label]
        verify(label, status, status["observed_at"], expected)

    cached = samples["online"]
    for age in (10, 11, 299, 300):
        verify(
            f"cached_{age}",
            cached,
            cached["heartbeat_at"] + age,
            "online" if age == 10 else "unknown",
        )


if __name__ == "__main__":
    check(json.load(sys.stdin))
