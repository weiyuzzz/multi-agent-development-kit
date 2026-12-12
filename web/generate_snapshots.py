"""Generate only synthetic monitoring responses from the merged Host demo."""
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from madk_core.monitoring import query

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web/samples"
OUT.mkdir(exist_ok=True)
schema = json.loads((ROOT / "schemas/monitoring/response.schema.json").read_text(encoding="utf8"))
validator = Draft202012Validator(schema, format_checker=FormatChecker())
samples = json.loads(subprocess.check_output([
    sys.executable, str(ROOT / "examples/worker-host/demo.py"), "--heartbeat-samples"
]))


def save(name, status, when, empty=False):
    row = {"project_id": "demo", "agent_id": "worker-a", "membership": "enabled", "host": status}
    result = query(
        {"projects": [{"project_id": "demo"}], "workers": [] if empty else [row]},
        "demo", "workers", authorized_projects={"demo"},
        as_of=datetime.fromtimestamp(when, UTC).isoformat().replace("+00:00", "Z"),
    )
    validator.validate(result)
    if "error" in result:
        raise ValueError(result["error"])
    (OUT / f"{name}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")


for name in ("online", "paused", "stopped", "reconnected"):
    save(name, samples[name], samples[name]["observed_at"])
for age in (10, 11):
    save(f"cached-{age}", samples["online"], samples["online"]["heartbeat_at"] + age)
save("empty", None, samples["online"]["observed_at"], empty=True)
