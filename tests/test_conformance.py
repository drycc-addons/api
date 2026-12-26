import copy
import tempfile
import unittest
from pathlib import Path

import yaml

from conformance.validator import (
    ConformanceError,
    resolve_multiplier,
    validate_manifest_documents,
    validate_provider,
    validate_providers,
)


VALID_META = {
    "kind": "Valkey",
    "plural": "valkeys",
    "description": "Valkey data store",
    "storageModel": "bundle",
    "visiblePaths": ["name", "description", "allowCreate", "allowUpdate"],
}

VALID_SCHEMA = {
    "replicas": {
        "type": "integer",
        "minimum": 1,
        "maximum": 7,
    }
}

VALID_PLANS = [
    {
        "name": "small",
        "description": "Small instance",
        "defaults": {"replicas": 1},
        "overrides": {},
        "allowCreate": ["replicas"],
        "allowUpdate": ["replicas"],
    }
]


def parameter_schema(properties=None):
    properties = copy.deepcopy(VALID_SCHEMA) if properties is None else properties
    return {
        "type": "object",
        "maxProperties": len(properties),
        "properties": properties,
    }


def open_map(max_key_length=63):
    return {
        "type": "object",
        "maxProperties": 16,
        "additionalProperties": {"type": "string", "maxLength": 128},
        "x-kubernetes-validations": [
            {
                "rule": f"self.all(key, key.size() <= {max_key_length})",
                "message": f"map keys must be at most {max_key_length} characters",
            }
        ],
    }


def addon_class(name="valkey", kind="Valkey", plural="valkeys"):
    return {
        "apiVersion": "addons.drycc.dev/v1",
        "kind": "AddonClass",
        "metadata": {"name": name},
        "spec": {
            "description": "Valkey data store",
            "storageModel": "bundle",
            "visiblePaths": ["name", "description", "allowCreate", "allowUpdate"],
            "targetResource": {
                "apiVersion": "addons.drycc.dev/v1",
                "kind": kind,
                "plural": plural,
            },
            "plans": copy.deepcopy(VALID_PLANS),
        },
    }


def xrd(kind="Valkey", plural="valkeys"):
    return {
        "apiVersion": "apiextensions.crossplane.io/v2",
        "kind": "CompositeResourceDefinition",
        "metadata": {"name": f"{plural}.addons.drycc.dev"},
        "spec": {
            "group": "addons.drycc.dev",
            "scope": "Namespaced",
            "names": {"kind": kind, "plural": plural},
            "defaultCompositionRef": {"name": "valkey.addons.drycc.dev"},
            "versions": [
                {
                    "name": "v1",
                    "served": True,
                    "referenceable": True,
                    "schema": {
                        "openAPIV3Schema": {
                            "type": "object",
                            "properties": {
                                "spec": {
                                    "type": "object",
                                    "required": ["parameters"],
                                    "properties": {
                                        "defaults": {
                                            "type": "object",
                                            "x-kubernetes-preserve-unknown-fields": True,
                                        },
                                        "parameters": parameter_schema(),
                                        "overrides": {
                                            "type": "object",
                                            "x-kubernetes-preserve-unknown-fields": True,
                                        },
                                    },
                                }
                            },
                        }
                    },
                }
            ],
        },
    }


def addon_class_crd():
    path = (
        Path(__file__).resolve().parents[1]
        / "charts"
        / "api"
        / "templates"
        / "addonclasses.addons.drycc.dev.yaml"
    )
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def composition(kind="Valkey"):
    return {
        "apiVersion": "apiextensions.crossplane.io/v1",
        "kind": "Composition",
        "metadata": {"name": "valkey.addons.drycc.dev"},
        "spec": {
            "compositeTypeRef": {
                "apiVersion": "addons.drycc.dev/v1",
                "kind": kind,
            }
        },
    }


class ProviderConformanceTest(unittest.TestCase):
    def write_provider(self, root, classes):
        for class_name, declaration in classes.items():
            class_dir = root / class_name
            class_dir.mkdir(parents=True)
            for filename, value in (
                ("meta.yaml", declaration.get("meta", VALID_META)),
                ("plans.yaml", declaration.get("plans", VALID_PLANS)),
                ("schema.yaml", declaration.get("schema", VALID_SCHEMA)),
            ):
                (class_dir / filename).write_text(yaml.safe_dump(value), encoding="utf-8")

    def validate(self, classes):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_provider(root, classes)
            return validate_provider("provider-test", root)

    def test_valid_provider_class_files_pass(self):
        self.assertEqual(self.validate({"valkey": {}}), 1)

    def test_class_directory_must_be_lower_cased_kind(self):
        declaration = {"meta": {**VALID_META, "kind": "Redis"}}
        with self.assertRaisesRegex(ConformanceError, "kind.lower"):
            self.validate({"valkey": declaration})

    def test_plan_names_must_be_unique(self):
        plans = copy.deepcopy(VALID_PLANS)
        plans.append(copy.deepcopy(plans[0]))
        with self.assertRaisesRegex(ConformanceError, "duplicate plan"):
            self.validate({"valkey": {"plans": plans}})

    def test_allow_paths_must_exist_in_the_parameter_schema(self):
        plans = copy.deepcopy(VALID_PLANS)
        plans[0]["allowCreate"] = ["missing"]
        plans[0]["allowUpdate"] = ["missing"]
        with self.assertRaisesRegex(ConformanceError, "not declared"):
            self.validate({"valkey": {"plans": plans}})

    def test_update_paths_must_also_be_create_paths(self):
        plans = copy.deepcopy(VALID_PLANS)
        plans[0]["allowCreate"] = []
        with self.assertRaisesRegex(ConformanceError, "allowUpdate"):
            self.validate({"valkey": {"plans": plans}})

    def test_schema_root_fields_must_be_reachable_through_allow_paths(self):
        plans = copy.deepcopy(VALID_PLANS)
        plans[0]["allowCreate"] = []
        plans[0]["allowUpdate"] = []
        with self.assertRaisesRegex(ConformanceError, "allow paths"):
            self.validate({"valkey": {"plans": plans}})

    def test_open_maps_with_cel_key_bounds_are_valid(self):
        schema = {"env": open_map(), "config": open_map(max_key_length=32)}
        plans = copy.deepcopy(VALID_PLANS)
        plans[0].update(
            defaults={"env": {"KEY": "value"}},
            allowCreate=["env", "config"],
            allowUpdate=["env"],
        )
        self.assertEqual(
            self.validate({"valkey": {"schema": schema, "plans": plans}}),
            1,
        )

    def test_user_input_schemas_require_finite_limits(self):
        invalid_schemas = {
            "string": {"type": "string"},
            "array": {"type": "array", "items": {"type": "string", "maxLength": 10}},
            "object": {"type": "object", "additionalProperties": False},
            "integer": {"type": "integer", "minimum": 1},
            "map": {
                "type": "object",
                "maxProperties": 5,
                "additionalProperties": {"type": "string", "maxLength": 10},
            },
            "preserve-unknown": {
                "type": "object",
                "maxProperties": 5,
                "x-kubernetes-preserve-unknown-fields": True,
            },
            "preserve-unknown-false": {
                "type": "object",
                "maxProperties": 1,
                "properties": {"name": {"type": "string", "maxLength": 10}},
                "x-kubernetes-preserve-unknown-fields": False,
            },
            "property-names": {
                **open_map(),
                "propertyNames": {"maxLength": 63},
            },
            "unique-items": {
                "type": "array",
                "maxItems": 5,
                "uniqueItems": True,
                "items": {"type": "string", "maxLength": 10},
            },
            "open-map-without-cel": {
                "type": "object",
                "maxProperties": 5,
                "additionalProperties": {"type": "string", "maxLength": 10},
            },
            "fixed-object-with-additional-properties": {
                "type": "object",
                "maxProperties": 1,
                "properties": {
                    "name": {"type": "string", "maxLength": 10},
                },
                "additionalProperties": False,
            },
            "boolean-limit": {"type": "string", "maxLength": True},
            "external-reference": {
                "type": "string",
                "maxLength": 20,
                "$ref": "https://example.invalid/schema.json",
            },
        }
        for name, schema in invalid_schemas.items():
            with self.subTest(name=name):
                with self.assertRaises(ConformanceError):
                    self.validate({"valkey": {"schema": {"replicas": schema}}})

    def test_numeric_bounds_and_plan_values_must_be_kubernetes_json_numbers(self):
        invalid_schemas = {
            "nan-minimum": {
                "type": "number",
                "minimum": float("nan"),
                "maximum": 10,
            },
            "infinite-maximum": {
                "type": "integer",
                "minimum": 0,
                "maximum": float("inf"),
            },
            "out-of-float64-range": {
                "type": "number",
                "minimum": 0,
                "maximum": 10 ** 400,
            },
            "out-of-int64-count": {
                "type": "array",
                "maxItems": 2 ** 63,
                "items": {"type": "string", "maxLength": 10},
            },
        }
        for name, schema in invalid_schemas.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(ConformanceError, "finite|range"):
                    self.validate({"valkey": {"schema": {"replicas": schema}}})

        null_minimum_items = {
            "type": "array",
            "minItems": None,
            "maxItems": 2,
            "items": {"type": "string", "maxLength": 10},
        }
        with self.assertRaisesRegex(ConformanceError, "minItems.*integer"):
            self.validate({"valkey": {"schema": {"replicas": null_minimum_items}}})

        for field in ("defaults", "overrides"):
            for name, value in (
                ("nan", float("nan")),
                ("negative-infinity", float("-inf")),
                ("out-of-int64", 2 ** 63),
            ):
                with self.subTest(field=field, name=name):
                    plans = copy.deepcopy(VALID_PLANS)
                    plans[0][field] = {"nested": [{"value": value}]}
                    with self.assertRaisesRegex(ConformanceError, "finite|range"):
                        self.validate({"valkey": {"plans": plans}})

    def test_plural_enforces_dns_label_and_xrd_name_lengths(self):
        label_63 = "a" * 63
        valid_plurals = [label_63, ".".join((label_63, label_63, label_63, "a" * 44))]
        invalid_plurals = ["a" * 64, ".".join((label_63, label_63, label_63, "a" * 45))]
        for plural in valid_plurals:
            with self.subTest(plural_length=len(plural)):
                self.assertLessEqual(len(plural), 236)
                self.assertEqual(
                    self.validate({"valkey": {"meta": {**VALID_META, "plural": plural}}}),
                    1,
                )
        for plural in invalid_plurals:
            with self.subTest(plural_length=len(plural)):
                with self.assertRaisesRegex(ConformanceError, "plural"):
                    self.validate({"valkey": {"meta": {**VALID_META, "plural": plural}}})

    def test_storage_models_are_custom_or_bundle(self):
        for model in ("custom", "bundle"):
            with self.subTest(model=model):
                self.assertEqual(
                    self.validate({"valkey": {"meta": {**VALID_META, "storageModel": model}}}),
                    1,
                )
        with self.assertRaises(ConformanceError):
            self.validate({"valkey": {"meta": {**VALID_META, "storageModel": "external"}}})

    def test_reserved_dispatch_values_are_rejected_everywhere_users_can_reach_them(self):
        declarations = []
        for path in ("addon", "addon.name", "instance", "instance.image"):
            plans = copy.deepcopy(VALID_PLANS)
            plans[0]["allowCreate"] = [path]
            plans[0]["allowUpdate"] = []
            declarations.append((f"allow {path}", {"plans": plans}))
        for field in ("defaults", "overrides"):
            for reserved in ("addon", "instance"):
                plans = copy.deepcopy(VALID_PLANS)
                plans[0][field] = {reserved: {}}
                declarations.append((f"{field} {reserved}", {"plans": plans}))
        declarations.append(
            (
                "schema addon",
                {
                    "schema": {
                        "addon": {"type": "string", "maxLength": 20},
                    }
                },
            )
        )
        for name, declaration in declarations:
            with self.subTest(name=name):
                with self.assertRaisesRegex(ConformanceError, "reserved"):
                    self.validate({"valkey": declaration})

    def test_duplicate_provider_class_and_plural_identities_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first"
            second = root / "second"
            self.write_provider(first, {"valkey": {}})
            self.write_provider(second, {"valkey": {}})
            with self.assertRaisesRegex(ConformanceError, "duplicate AddonClass"):
                validate_providers([("first", first), ("second", second)])

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first"
            second = root / "second"
            self.write_provider(first, {"valkey": {}})
            self.write_provider(
                second,
                {
                    "redis": {
                        "meta": {**VALID_META, "kind": "Redis", "plural": "valkeys"}
                    }
                },
            )
            with self.assertRaisesRegex(ConformanceError, "duplicate target plural"):
                validate_providers([("first", first), ("second", second)])


class MultiplierTest(unittest.TestCase):
    def test_multiplier_precedence_is_overrides_parameters_defaults_then_one(self):
        plan = copy.deepcopy(VALID_PLANS)[0]
        plan["overrides"] = {"replicas": 5}
        self.assertEqual(resolve_multiplier("replicas", plan, {"replicas": 3}), 5)
        plan["overrides"] = {}
        self.assertEqual(resolve_multiplier("replicas", plan, {"replicas": 3}), 3)
        self.assertEqual(resolve_multiplier("replicas", plan, {}), 1)
        plan["defaults"] = {"replicas": 2}
        self.assertEqual(resolve_multiplier("replicas", plan, {}), 2)
        plan["defaults"] = {}
        self.assertEqual(resolve_multiplier("replicas", plan, {}), 1)
        self.assertEqual(resolve_multiplier("", plan, {"replicas": 3}), 1)


class ManifestConformanceTest(unittest.TestCase):
    def test_valid_rendered_catalog_passes(self):
        documents = [addon_class(), xrd(), composition()]
        self.assertEqual(validate_manifest_documents(documents), 3)

    def test_provider_mode_rejects_the_api_owned_crd_in_a_valid_catalog(self):
        documents = [addon_class(), xrd(), composition(), addon_class_crd()]
        with self.assertRaisesRegex(ConformanceError, "api chart"):
            validate_manifest_documents(documents)

    def test_xrd_plural_and_metadata_name_have_independent_length_checks(self):
        label_63 = "a" * 63
        plural_236 = ".".join((label_63, label_63, label_63, "a" * 44))
        documents = [xrd(plural=plural_236), addon_class(plural=plural_236), composition()]
        self.assertEqual(len(documents[0]["metadata"]["name"]), 253)
        self.assertEqual(validate_manifest_documents(documents), 3)

        plural_238 = ".".join((label_63, label_63, label_63, "a" * 46))
        invalid_plural = xrd(plural=plural_238)
        invalid_plural["metadata"]["name"] = "short"
        with self.assertRaisesRegex(ConformanceError, "plural.*236"):
            validate_manifest_documents([invalid_plural, addon_class(plural=plural_238)])

        invalid_name = xrd()
        invalid_name["metadata"]["name"] = "a" * 254
        with self.assertRaisesRegex(ConformanceError, "metadata.name.*253"):
            validate_manifest_documents([invalid_name, addon_class()])

        mismatched_name = xrd()
        mismatched_name["metadata"]["name"] = "wrong.addons.drycc.dev"
        with self.assertRaisesRegex(ConformanceError, "XRD name must be valkeys.addons.drycc.dev"):
            validate_manifest_documents([mismatched_name, addon_class()])

    def test_target_resource_requires_plural(self):
        resource = addon_class()
        del resource["spec"]["targetResource"]["plural"]
        with self.assertRaisesRegex(ConformanceError, "plural"):
            validate_manifest_documents([resource])

    def test_target_resource_requires_exact_api_version(self):
        invalid_values = {
            "missing": None,
            "wrong": "example.io/v1",
            "wrong-type": ["addons.drycc.dev/v1"],
        }
        for name, value in invalid_values.items():
            with self.subTest(name=name):
                resource = addon_class()
                if name == "missing":
                    del resource["spec"]["targetResource"]["apiVersion"]
                else:
                    resource["spec"]["targetResource"]["apiVersion"] = value
                with self.assertRaisesRegex(ConformanceError, "targetResource.apiVersion"):
                    validate_manifest_documents([resource])

    def test_open_map_xrd_schema_with_cel_key_bounds_is_valid(self):
        schema = {"env": open_map(), "config": open_map(max_key_length=32)}
        addon = addon_class()
        addon["spec"]["plans"][0].update(
            defaults={"env": {"KEY": "value"}},
            allowCreate=["env", "config"],
            allowUpdate=["env"],
        )
        resource = xrd()
        parameters = resource["spec"]["versions"][0]["schema"][
            "openAPIV3Schema"
        ]["properties"]["spec"]["properties"]["parameters"]
        parameters["maxProperties"] = len(schema)
        parameters["properties"] = schema
        self.assertEqual(
            validate_manifest_documents([addon, resource, composition()]),
            3,
        )

    def test_unknown_only_manifests_are_rejected(self):
        unknown_resources = {
            "config-map": {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {"name": "unrelated"},
            },
            "wrong-crd": {
                "apiVersion": "apiextensions.k8s.io/v1",
                "kind": "CustomResourceDefinition",
                "metadata": {"name": "widgets.example.io"},
            },
        }
        for name, resource in unknown_resources.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(ConformanceError, "no supported"):
                    validate_manifest_documents([resource])

    def test_class_name_must_match_lower_cased_kind(self):
        with self.assertRaisesRegex(ConformanceError, "kind.lower"):
            validate_manifest_documents([addon_class(name="redis")])

    def test_duplicate_manifest_identities_are_rejected(self):
        with self.assertRaisesRegex(ConformanceError, "duplicate AddonClass"):
            validate_manifest_documents([addon_class(), addon_class()])

        second = addon_class(name="redis", kind="Redis", plural="valkeys")
        with self.assertRaisesRegex(ConformanceError, "duplicate target plural"):
            validate_manifest_documents([addon_class(), second])

    def test_default_composition_must_match_the_xrd(self):
        resource = xrd()
        resource["spec"]["defaultCompositionRef"]["name"] = "missing"
        with self.assertRaisesRegex(ConformanceError, "defaultCompositionRef"):
            validate_manifest_documents([addon_class(), resource, composition()])


if __name__ == "__main__":
    unittest.main()
