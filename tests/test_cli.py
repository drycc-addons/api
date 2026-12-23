import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from tests.test_conformance import VALID_META, VALID_PLANS, VALID_SCHEMA


class ConformanceCommandTest(unittest.TestCase):
    def test_sources_command_is_deterministic_and_reports_the_class_count(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            class_dir = root / "valkey"
            class_dir.mkdir()
            for filename, value in (
                ("meta.yaml", VALID_META),
                ("plans.yaml", copy.deepcopy(VALID_PLANS)),
                ("schema.yaml", VALID_SCHEMA),
            ):
                (class_dir / filename).write_text(yaml.safe_dump(value), encoding="utf-8")

            command = [
                sys.executable,
                "-m",
                "conformance",
                "sources",
                "--provider",
                f"provider-test={root}",
            ]
            first = subprocess.run(command, check=True, capture_output=True, text=True)
            second = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual(first.stdout, second.stdout)
            self.assertIn("provider-test", first.stdout)
            self.assertIn("1 class", first.stdout)


if __name__ == "__main__":
    unittest.main()
