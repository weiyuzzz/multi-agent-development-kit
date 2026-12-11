from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]


class SchemaTests(unittest.TestCase):
    def test_all_schema_documents_are_valid_json_schema(self) -> None:
        for path in (ROOT / "schemas").glob("*.json"):
            with self.subTest(schema=path.name):
                Draft202012Validator.check_schema(json.loads(path.read_text(encoding="utf-8")))

    def test_example_project_matches_schema(self) -> None:
        schema = json.loads((ROOT / "schemas/project.schema.json").read_text(encoding="utf-8"))
        data = yaml.safe_load((ROOT / "examples/project/.madk/project.yml").read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(data)

    def test_example_agent_registry_matches_schema(self) -> None:
        schema = json.loads((ROOT / "schemas/project-agents.schema.json").read_text(encoding="utf-8"))
        data = yaml.safe_load((ROOT / "examples/project/.madk/agents.yml").read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(data)

    def test_example_assignment_packet_matches_schema(self) -> None:
        schema = json.loads((ROOT / "schemas/assignment-packet.schema.json").read_text(encoding="utf-8"))
        data = json.loads((ROOT / "examples/project/.madk/assignments/assignment-packet.example.json").read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(data)

    def test_legacy_assignment_packet_remains_schema_compatible(self) -> None:
        schema = json.loads((ROOT / "schemas/assignment-packet.schema.json").read_text(encoding="utf-8"))
        data = json.loads((ROOT / "examples/project/.madk/assignments/assignment-packet.example.json").read_text(encoding="utf-8"))
        data.pop("preferred_worker_agent_id", None)
        data.pop("created_by_leader", None)
        Draft202012Validator(schema).validate(data)

    def test_example_handoff_report_matches_schema(self) -> None:
        schema = json.loads((ROOT / "schemas/handoff-report.schema.json").read_text(encoding="utf-8"))
        data = json.loads((ROOT / "examples/project/.madk/handoffs/handoff-report.example.json").read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(data)

    def test_example_global_account_matches_schema(self) -> None:
        schema = json.loads((ROOT / "schemas/account.schema.json").read_text(encoding="utf-8"))
        data = json.loads((ROOT / "examples/global-registry/.madk-global/accounts/codex-example.json").read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(data)

    def test_example_global_usage_snapshot_matches_schema(self) -> None:
        schema = json.loads((ROOT / "schemas/account-usage-snapshot.schema.json").read_text(encoding="utf-8"))
        data = json.loads((ROOT / "examples/global-registry/.madk-global/usage/current.json").read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(data)


if __name__ == "__main__":
    unittest.main()
