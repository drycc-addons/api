import json
import re
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator


API_VERSION = "addons.drycc.cc/v1"
GROUP = "addons.drycc.cc"
RESERVED_VALUES = {"addon", "instance"}
SCHEMA_ROOT = Path(__file__).resolve().parents[1] / "schemas"
PATH_SEGMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


class ConformanceError(ValueError):
    """A provider declaration or rendered resource violates the contract."""


class UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_unique_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"duplicate YAML key {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def load_yaml(text, source):
    try:
        return yaml.load(text, Loader=UniqueKeyLoader)
    except (ValueError, yaml.YAMLError) as error:
        raise ConformanceError(f"{source}: invalid YAML: {error}") from error


def load_yaml_file(path):
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConformanceError(f"{path}: {error.strerror}") from error
    return load_yaml(text, str(path))


def _json_schema(filename):
    with (SCHEMA_ROOT / filename).open(encoding="utf-8") as stream:
        return json.load(stream)


def _validate_json(instance, schema, label):
    errors = sorted(
        Draft202012Validator(schema).iter_errors(instance),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        error = errors[0]
        path = ".".join(str(part) for part in error.absolute_path)
        location = f"{label}.{path}" if path else label
        raise ConformanceError(f"{location}: {error.message}")


def _first_segment(path):
    return path.split(".", 1)[0]


def _check_reserved_path(path, label):
    if _first_segment(path) in RESERVED_VALUES:
        raise ConformanceError(f"{label}: {path!r} uses a reserved dispatch value")


def _check_reserved_map(value, label):
    if not isinstance(value, dict):
        raise ConformanceError(f"{label}: expected an object")
    reserved = RESERVED_VALUES.intersection(value)
    if reserved:
        name = sorted(reserved)[0]
        raise ConformanceError(f"{label}: {name!r} is a reserved dispatch value")


def _is_integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _reject_schema_references(value, label):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"$ref", "$dynamicRef", "$recursiveRef"}:
                raise ConformanceError(f"{label}: schema references are not allowed")
            _reject_schema_references(child, label)
    elif isinstance(value, list):
        for child in value:
            _reject_schema_references(child, label)


def _validate_parameter_node(schema, label):
    if not isinstance(schema, dict):
        raise ConformanceError(f"{label}: schema must be an object")
    if schema.get("x-kubernetes-preserve-unknown-fields") is True:
        raise ConformanceError(f"{label}: unbounded unknown fields are not allowed")

    value_type = schema.get("type")
    if value_type == "string":
        if not _is_integer(schema.get("maxLength")) or schema["maxLength"] < 1:
            raise ConformanceError(f"{label}: string requires a positive maxLength")
    elif value_type == "array":
        if not _is_integer(schema.get("maxItems")) or schema["maxItems"] < 0:
            raise ConformanceError(f"{label}: array requires maxItems")
        if "items" not in schema:
            raise ConformanceError(f"{label}: array requires an item schema")
        _validate_parameter_node(schema["items"], f"{label}.items")
    elif value_type == "object":
        if not _is_integer(schema.get("maxProperties")) or schema["maxProperties"] < 0:
            raise ConformanceError(f"{label}: object requires maxProperties")
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties")
        if not isinstance(properties, dict):
            raise ConformanceError(f"{label}: properties must be an object")
        if properties and "additionalProperties" in schema:
            raise ConformanceError(
                f"{label}: structural objects cannot combine properties and "
                "additionalProperties"
            )
        for name, child in properties.items():
            if not isinstance(name, str) or not PATH_SEGMENT.fullmatch(name):
                raise ConformanceError(f"{label}: invalid property name {name!r}")
            _validate_parameter_node(child, f"{label}.{name}")
        if not properties:
            if additional is False:
                pass
            elif isinstance(additional, dict):
                property_names = schema.get("propertyNames", {})
                if (
                    not isinstance(property_names, dict)
                    or not _is_integer(property_names.get("maxLength"))
                    or property_names["maxLength"] < 1
                ):
                    raise ConformanceError(
                        f"{label}: open objects require propertyNames.maxLength"
                    )
                _validate_parameter_node(additional, f"{label}.additionalProperties")
            else:
                raise ConformanceError(
                    f"{label}: object requires properties or bounded additionalProperties"
                )
    elif value_type in {"integer", "number"}:
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if isinstance(minimum, bool) or not isinstance(minimum, (int, float)):
            raise ConformanceError(f"{label}: {value_type} requires minimum")
        if isinstance(maximum, bool) or not isinstance(maximum, (int, float)):
            raise ConformanceError(f"{label}: {value_type} requires maximum")
        if minimum > maximum:
            raise ConformanceError(f"{label}: minimum exceeds maximum")
    elif value_type == "boolean":
        pass
    else:
        raise ConformanceError(f"{label}: unsupported or missing type {value_type!r}")

    if "default" in schema:
        errors = list(Draft202012Validator(schema).iter_errors(schema["default"]))
        if errors:
            raise ConformanceError(f"{label}: default does not satisfy its schema")


def _validate_parameter_schema(schema, label):
    if not isinstance(schema, dict):
        raise ConformanceError(f"{label}: parameter schema must be an object")
    _reject_schema_references(schema, label)
    if len(schema) > 50:
        raise ConformanceError(f"{label}: at most 50 top-level parameters are allowed")
    for name, child in schema.items():
        if not isinstance(name, str) or not PATH_SEGMENT.fullmatch(name):
            raise ConformanceError(f"{label}: invalid parameter name {name!r}")
        _check_reserved_path(name, f"{label}.{name}")
        _validate_parameter_node(child, f"{label}.{name}")


def _path_exists(schema, path):
    current = schema
    for segment in path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return False
        node = current[segment]
        current = node.get("properties", {}) if isinstance(node, dict) else {}
    return True


def _validate_plans(plans, schema, label):
    names = set()
    allowed_roots = set()
    for index, plan in enumerate(plans):
        plan_label = f"{label}[{index}]"
        name = plan["name"]
        if name in names:
            raise ConformanceError(f"{plan_label}: duplicate plan name {name!r}")
        names.add(name)
        _check_reserved_map(plan["defaults"], f"{plan_label}.defaults")
        _check_reserved_map(plan["overrides"], f"{plan_label}.overrides")

        create = set(plan["allowCreate"])
        update = set(plan["allowUpdate"])
        if not update.issubset(create):
            raise ConformanceError(f"{plan_label}: allowUpdate must be a subset of allowCreate")
        for path in sorted(create | update):
            _check_reserved_path(path, f"{plan_label}.allow paths")
            allowed_roots.add(_first_segment(path))
            if schema is not None and not _path_exists(schema, path):
                raise ConformanceError(
                    f"{plan_label}: allow path {path!r} is not declared in schema.yaml"
                )

    if schema is not None and allowed_roots != set(schema):
        raise ConformanceError(
            f"{label}: schema root fields must exactly match the allow paths"
        )


def _validate_class(class_name, meta, plans, schema, label):
    _validate_json(meta, _json_schema("meta.schema.json"), f"{label}.meta")
    _validate_json(plans, _json_schema("plans.schema.json"), f"{label}.plans")
    expected_name = meta["kind"].lower()
    if class_name != expected_name:
        raise ConformanceError(
            f"{label}: class name {class_name!r} must equal kind.lower() ({expected_name!r})"
        )
    if meta.get("multiplierFrom"):
        _check_reserved_path(meta["multiplierFrom"], f"{label}.meta.multiplierFrom")
    if schema is not None:
        _validate_parameter_schema(schema, f"{label}.schema")
    _validate_plans(plans, schema, f"{label}.plans")


def _new_identities():
    return {"classes": {}, "kinds": {}, "plurals": {}}


def _register_identity(identities, category, value, origin, description):
    previous = identities[category].get(value)
    if previous is not None:
        raise ConformanceError(
            f"duplicate {description} {value!r} in {origin}; already declared by {previous}"
        )
    identities[category][value] = origin


def _register_class(identities, class_name, meta, origin):
    _register_identity(identities, "classes", class_name, origin, "AddonClass")
    _register_identity(identities, "kinds", meta["kind"], origin, "target kind")
    _register_identity(identities, "plurals", meta["plural"], origin, "target plural")


def validate_provider(provider_name, class_root, identities=None):
    if not provider_name:
        raise ConformanceError("provider name must not be empty")
    class_root = Path(class_root)
    if not class_root.is_dir():
        raise ConformanceError(f"{provider_name}: {class_root} is not a class directory")
    identities = _new_identities() if identities is None else identities
    class_directories = sorted(path for path in class_root.iterdir() if path.is_dir())
    if not class_directories:
        raise ConformanceError(f"{provider_name}: no provider classes found in {class_root}")

    for class_dir in class_directories:
        label = f"{provider_name}/{class_dir.name}"
        meta = load_yaml_file(class_dir / "meta.yaml")
        plans = load_yaml_file(class_dir / "plans.yaml")
        schema = load_yaml_file(class_dir / "schema.yaml")
        _validate_class(class_dir.name, meta, plans, schema, label)
        _register_class(identities, class_dir.name, meta, label)
    return len(class_directories)


def validate_providers(providers):
    identities = _new_identities()
    names = set()
    total = 0
    for provider_name, class_root in providers:
        if provider_name in names:
            raise ConformanceError(f"duplicate provider name {provider_name!r}")
        names.add(provider_name)
        total += validate_provider(provider_name, class_root, identities)
    return total


def _manifest_parts(document, label):
    if not isinstance(document, dict):
        raise ConformanceError(f"{label}: manifest must be an object")
    metadata = document.get("metadata", {})
    if not isinstance(metadata, dict) or not isinstance(metadata.get("name"), str):
        raise ConformanceError(f"{label}: metadata.name must be a string")
    spec = document.get("spec")
    if not isinstance(spec, dict):
        raise ConformanceError(f"{label}: spec must be an object")
    return metadata["name"], spec


def _class_from_manifest(document, label):
    if document.get("apiVersion") != API_VERSION:
        raise ConformanceError(f"{label}: apiVersion must be {API_VERSION}")
    name, spec = _manifest_parts(document, label)
    target = spec.get("targetResource")
    if not isinstance(target, dict):
        raise ConformanceError(f"{label}: spec.targetResource must be an object")
    missing = {"apiVersion", "kind", "plural"}.difference(target)
    if missing:
        field = sorted(missing)[0]
        raise ConformanceError(f"{label}: missing required targetResource.{field}")
    meta = {
        "kind": target["kind"],
        "plural": target["plural"],
        "description": spec.get("description"),
    }
    for field in ("storageModel", "multiplierFrom", "visiblePaths"):
        if field in spec:
            meta[field] = spec[field]
    return name, meta, spec.get("plans")


def _xrd_from_manifest(document, label):
    if document.get("apiVersion") != "apiextensions.crossplane.io/v2":
        raise ConformanceError(f"{label}: XRD apiVersion must be apiextensions.crossplane.io/v2")
    name, spec = _manifest_parts(document, label)
    if spec.get("group") != GROUP or spec.get("scope") != "Namespaced":
        raise ConformanceError(f"{label}: XRD must use {GROUP} and Namespaced scope")
    names = spec.get("names", {})
    if not isinstance(names, dict) or not {"kind", "plural"}.issubset(names):
        raise ConformanceError(f"{label}: XRD requires spec.names.kind and plural")
    kind = names["kind"]
    plural = names["plural"]
    if name != f"{plural}.{GROUP}":
        raise ConformanceError(f"{label}: XRD name must be {plural}.{GROUP}")
    versions = spec.get("versions")
    if not isinstance(versions, list) or len(versions) != 1:
        raise ConformanceError(f"{label}: XRD must contain exactly one v1 version")
    version = versions[0]
    if (
        version.get("name") != "v1"
        or version.get("served") is not True
        or version.get("referenceable") is not True
    ):
        raise ConformanceError(f"{label}: XRD version must be served and referenceable v1")
    default_ref = spec.get("defaultCompositionRef", {})
    if not isinstance(default_ref, dict) or not isinstance(default_ref.get("name"), str):
        raise ConformanceError(f"{label}: XRD requires spec.defaultCompositionRef.name")
    try:
        xr_spec = version["schema"]["openAPIV3Schema"]["properties"]["spec"]
        parameters = xr_spec["properties"]["parameters"]
        defaults = xr_spec["properties"]["defaults"]
        overrides = xr_spec["properties"]["overrides"]
    except (KeyError, TypeError) as error:
        raise ConformanceError(
            f"{label}: XRD spec schema requires defaults, parameters, and overrides"
        ) from error
    for field, value in (("defaults", defaults), ("overrides", overrides)):
        if value.get("x-kubernetes-preserve-unknown-fields") is not True:
            raise ConformanceError(f"{label}: XRD {field} must preserve platform values")
    if (
        parameters.get("type") != "object"
        or "additionalProperties" in parameters
        or not isinstance(parameters.get("properties"), dict)
    ):
        raise ConformanceError(f"{label}: XRD parameters must be a structural object")
    properties = parameters["properties"]
    if parameters.get("maxProperties") != len(properties):
        raise ConformanceError(f"{label}: XRD parameters maxProperties must bound the root")
    _validate_parameter_schema(properties, f"{label}.parameters")
    return {
        "name": name,
        "kind": kind,
        "plural": plural,
        "defaultComposition": default_ref["name"],
        "schema": properties,
    }


def _composition_from_manifest(document, label):
    if document.get("apiVersion") != "apiextensions.crossplane.io/v1":
        raise ConformanceError(
            f"{label}: Composition apiVersion must be apiextensions.crossplane.io/v1"
        )
    name, spec = _manifest_parts(document, label)
    target = spec.get("compositeTypeRef")
    if not isinstance(target, dict) or target.get("apiVersion") != API_VERSION:
        raise ConformanceError(f"{label}: Composition must target {API_VERSION}")
    if not isinstance(target.get("kind"), str):
        raise ConformanceError(f"{label}: Composition compositeTypeRef.kind must be a string")
    return name, target["kind"]


def validate_manifest_documents(documents):
    documents = [document for document in documents if document is not None]
    if not documents:
        raise ConformanceError("no rendered manifests supplied")

    class_identities = _new_identities()
    xrd_identities = _new_identities()
    classes = {}
    xrds = {}
    compositions = {}
    composition_names = set()

    for index, document in enumerate(documents):
        label = f"manifest[{index}]"
        if not isinstance(document, dict):
            raise ConformanceError(f"{label}: manifest must be an object")
        resource_kind = document.get("kind")
        if resource_kind == "AddonClass":
            name, meta, plans = _class_from_manifest(document, label)
            _validate_class(name, meta, plans, None, label)
            _register_class(class_identities, name, meta, label)
            classes[meta["kind"]] = {
                "name": name,
                "meta": meta,
                "plans": plans,
                "label": label,
            }
        elif resource_kind == "CompositeResourceDefinition":
            parsed = _xrd_from_manifest(document, label)
            _register_identity(
                xrd_identities, "kinds", parsed["kind"], label, "XR kind"
            )
            _register_identity(
                xrd_identities, "plurals", parsed["plural"], label, "XR plural"
            )
            xrds[parsed["kind"]] = parsed
        elif resource_kind == "Composition":
            name, target_kind = _composition_from_manifest(document, label)
            if name in composition_names:
                raise ConformanceError(f"{label}: duplicate Composition name {name!r}")
            if target_kind in compositions:
                raise ConformanceError(f"{label}: duplicate Composition for kind {target_kind!r}")
            composition_names.add(name)
            compositions[target_kind] = name

    if xrds or compositions:
        if set(classes) != set(xrds):
            raise ConformanceError("rendered AddonClass and XRD target kinds must match exactly")
        if set(xrds) != set(compositions):
            raise ConformanceError("each XRD must have exactly one Composition")
        for kind, resource in xrds.items():
            addon = classes[kind]
            if addon["meta"]["plural"] != resource["plural"]:
                raise ConformanceError(f"{resource['name']}: AddonClass plural does not match XRD")
            if resource["defaultComposition"] != compositions[kind]:
                raise ConformanceError(
                    f"{resource['name']}: defaultCompositionRef must name {compositions[kind]}"
                )
            _validate_class(
                addon["name"],
                addon["meta"],
                addon["plans"],
                resource["schema"],
                addon["label"],
            )

    return len(documents)


def resolve_multiplier(multiplier_from, plan, parameters):
    if not multiplier_from:
        return 1
    for values in (plan.get("overrides", {}), parameters, plan.get("defaults", {})):
        current = values
        found = True
        for segment in multiplier_from.split("."):
            if not isinstance(current, dict) or segment not in current:
                found = False
                break
            current = current[segment]
        if found:
            return current
    return 1
