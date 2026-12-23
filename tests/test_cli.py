import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from tests.test_conformance import (
    VALID_META,
    VALID_PLANS,
    VALID_SCHEMA,
    addon_class_crd,
    open_map,
    xrd,
)


class ConformanceCommandTest(unittest.TestCase):
    def test_manifest_modes_enforce_api_chart_ownership(self):
        manifest = yaml.safe_dump(addon_class_crd())
        base_command = [sys.executable, "-m", "conformance", "manifests"]

        provider = subprocess.run(
            [*base_command, "--manifest", "-"],
            input=manifest,
            capture_output=True,
            text=True,
        )
        self.assertEqual(provider.returncode, 1)
        self.assertIn("api chart", provider.stderr)

        api = subprocess.run(
            [*base_command, "--mode", "api", "--manifest", "-"],
            input=manifest,
            capture_output=True,
            text=True,
        )
        self.assertEqual(api.returncode, 0, api.stderr)
        self.assertIn("1 resources", api.stdout)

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

    def test_malformed_manifest_containers_return_deterministic_errors(self):
        malformed_documents = {}

        versions = xrd()
        versions["spec"]["versions"] = [None]
        malformed_documents["versions-null"] = versions

        parameters = xrd()
        schema = parameters["spec"]["versions"][0]["schema"][
            "openAPIV3Schema"
        ]["properties"]["spec"]["properties"]
        schema["parameters"] = []
        malformed_documents["parameters-list"] = parameters

        defaults = xrd()
        schema = defaults["spec"]["versions"][0]["schema"]["openAPIV3Schema"][
            "properties"
        ]["spec"]["properties"]
        schema["defaults"] = []
        malformed_documents["defaults-list"] = defaults

        invalid_rule = xrd()
        schema = invalid_rule["spec"]["versions"][0]["schema"]["openAPIV3Schema"][
            "properties"
        ]["spec"]["properties"]["parameters"]["properties"]
        schema.clear()
        schema["env"] = open_map()
        schema["env"]["x-kubernetes-validations"][0]["rule"] = []
        malformed_documents["map-rule-list"] = invalid_rule

        invalid_keywords = xrd()
        properties = invalid_keywords["spec"]["versions"][0]["schema"][
            "openAPIV3Schema"
        ]["properties"]["spec"]["properties"]["parameters"]["properties"]
        properties["replicas"] = {
            "type": "string",
            "maxLength": 10,
            "uniqueItems": True,
            1: "non-string keyword",
        }
        malformed_documents["mixed-keyword-types"] = invalid_keywords

        for name, document in malformed_documents.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                manifest = Path(directory) / "manifest.yaml"
                manifest.write_text(yaml.safe_dump(document), encoding="utf-8")
                command = [
                    sys.executable,
                    "-m",
                    "conformance",
                    "manifests",
                    "--manifest",
                    str(manifest),
                ]
                first = subprocess.run(command, capture_output=True, text=True)
                second = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(first.returncode, 1)
                self.assertEqual(first.stdout, "")
                self.assertTrue(first.stderr.startswith("conformance: error:"))
                self.assertNotIn("Traceback", first.stderr)
                self.assertEqual((first.stdout, first.stderr), (second.stdout, second.stderr))

    def test_oversized_cel_map_key_bound_returns_deterministic_error(self):
        document = xrd()
        parameters = document["spec"]["versions"][0]["schema"][
            "openAPIV3Schema"
        ]["properties"]["spec"]["properties"]["parameters"]
        parameters["properties"] = {"env": open_map()}
        rule = parameters["properties"]["env"]["x-kubernetes-validations"][0]
        rule["rule"] = f"self.all(key, key.size() <= {'9' * 5000})"

        command = [sys.executable, "-m", "conformance", "manifests", "--manifest", "-"]
        manifest = yaml.safe_dump(document)
        first = subprocess.run(command, input=manifest, capture_output=True, text=True)
        second = subprocess.run(command, input=manifest, capture_output=True, text=True)
        self.assertEqual(first.returncode, 1)
        self.assertEqual(first.stdout, "")
        self.assertTrue(first.stderr.startswith("conformance: error:"))
        self.assertIn("map-key bound is outside the Kubernetes int64 range", first.stderr)
        self.assertNotIn("Traceback", first.stderr)
        self.assertEqual((first.stdout, first.stderr), (second.stdout, second.stderr))

    def test_non_scalar_yaml_keys_return_an_error_without_a_traceback(self):
        command = [sys.executable, "-m", "conformance", "manifests", "--manifest", "-"]
        result = subprocess.run(
            command,
            input="? [unhashable, key]\n: value\n",
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.startswith("conformance: error:"))
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
