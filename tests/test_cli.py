from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from madk_core.cli import init_project
from madk_core.config import load_document, validate_project_config


class CliBootstrapTests(unittest.TestCase):
    def test_init_creates_valid_project_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            init_project(
                root,
                project_id="project-a",
                name="Project A",
                leader_agent_id="leader-a",
                repository="owner/repo",
            )
            config_path = root / ".madk" / "project.yml"
            if not config_path.exists():
                config_path = root / ".madk" / "project.json"
            data = load_document(config_path)
            self.assertEqual(validate_project_config(data), [])
            self.assertTrue((root / ".madk" / "events" / "events.jsonl").exists())
            self.assertTrue((root / ".madk" / "snapshots" / "current.json").exists())


if __name__ == "__main__":
    unittest.main()
