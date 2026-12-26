import copy
import unittest
from pathlib import Path

import yaml

from conformance.validator import ConformanceError, validate_manifest_documents


ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts" / "api"


class ChartTest(unittest.TestCase):
    def test_chart_is_named_api_and_owns_only_the_addonclass_crd(self):
        chart = yaml.safe_load((CHART / "Chart.yaml").read_text(encoding="utf-8"))
        self.assertEqual(chart["name"], "api")
        self.assertNotIn("engine", chart)

        template_paths = sorted((CHART / "templates").glob("*.yaml"))
        self.assertEqual(len(template_paths), 1)
        resource = yaml.safe_load(template_paths[0].read_text(encoding="utf-8"))
        self.assertEqual(resource["kind"], "CustomResourceDefinition")
        self.assertEqual(resource["metadata"]["name"], "addonclasses.addons.drycc.dev")
        self.assertEqual(resource["spec"]["names"]["kind"], "AddonClass")
        self.assertEqual(resource["spec"]["scope"], "Cluster")

    def test_manifest_conformance_explicitly_validates_the_owned_crd(self):
        resource = yaml.safe_load(
            (CHART / "templates" / "addonclasses.addons.drycc.dev.yaml").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(validate_manifest_documents([resource], mode="api"), 1)

        wrong_api = copy.deepcopy(resource)
        target = wrong_api["spec"]["versions"][0]["schema"]["openAPIV3Schema"][
            "properties"
        ]["spec"]["properties"]["targetResource"]
        target["properties"]["apiVersion"]["enum"] = ["example.io/v1"]
        with self.assertRaisesRegex(ConformanceError, "targetResource.apiVersion"):
            validate_manifest_documents([wrong_api], mode="api")

    def test_crd_requires_complete_target_identity(self):
        resource = yaml.safe_load(
            (CHART / "templates" / "addonclasses.addons.drycc.dev.yaml").read_text(
                encoding="utf-8"
            )
        )
        version = resource["spec"]["versions"][0]
        target = version["schema"]["openAPIV3Schema"]["properties"]["spec"][
            "properties"
        ]["targetResource"]
        self.assertEqual(
            set(target["required"]),
            {"apiVersion", "kind", "plural"},
        )
        self.assertEqual(target["properties"]["plural"]["maxLength"], 236)
        self.assertEqual(version["schema"]["openAPIV3Schema"]["properties"]["spec"][
            "properties"
        ]["plans"]["x-kubernetes-list-map-keys"], ["name"])

    def test_crd_uses_kubernetes_structural_collection_rules(self):
        resource = yaml.safe_load(
            (CHART / "templates" / "addonclasses.addons.drycc.dev.yaml").read_text(
                encoding="utf-8"
            )
        )
        schema = resource["spec"]["versions"][0]["schema"]["openAPIV3Schema"]

        def check_node(node):
            if isinstance(node, dict):
                self.assertFalse(
                    "properties" in node and "additionalProperties" in node,
                    "structural objects cannot combine properties and additionalProperties",
                )
                self.assertNotEqual(node.get("uniqueItems"), True)
                for child in node.values():
                    check_node(child)
            elif isinstance(node, list):
                for child in node:
                    check_node(child)

        check_node(schema)
        spec = schema["properties"]["spec"]["properties"]
        self.assertEqual(spec["visiblePaths"]["x-kubernetes-list-type"], "set")
        plan = spec["plans"]["items"]["properties"]
        self.assertEqual(plan["allowCreate"]["x-kubernetes-list-type"], "set")
        self.assertEqual(plan["allowUpdate"]["x-kubernetes-list-type"], "set")


if __name__ == "__main__":
    unittest.main()
