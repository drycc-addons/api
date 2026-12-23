import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class BuildContractTest(unittest.TestCase):
    def test_dev_tooling_uses_latest_without_codename(self):
        dockerfile = (ROOT / "Dockerfile.test").read_text(encoding="utf-8")
        self.assertIn("FROM ${DEV_REGISTRY}/drycc/python-dev:latest", dockerfile)
        self.assertNotIn("CODENAME", dockerfile)

        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertIn("TEST_IMAGE := $(DEV_REGISTRY)/drycc/api-test:latest", makefile)
        self.assertNotIn("CODENAME", makefile)

        for name in ("test-linux.yml", "e2e-linux.yml"):
            pipeline = (ROOT / ".woodpecker" / name).read_text(encoding="utf-8")
            self.assertNotIn("CODENAME", pipeline, name)
