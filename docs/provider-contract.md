# Addon provider contract

The global platform boundaries are defined by
[`workflow/docs/specs/2026-12-23-addon-platform-design.md`](../../workflow/docs/specs/2026-12-23-addon-platform-design.md).
This document is the authoritative field contract for every addon provider.

## Ownership and resources

The `api` chart is the only owner of the cluster-scoped
`addonclasses.addons.drycc.dev` CustomResourceDefinition. Provider charts must not
package or template that CRD. Each provider owns its AddonClass,
CompositeResourceDefinition (XRD), Composition, and provider configuration.

Every addon XR and its AddonClass target uses `addons.drycc.dev/v1`. XRs are
Namespaced and are created in the application namespace.

Runtime-managed upstream `Provider` resources carry
`app.kubernetes.io/instance: drycc-addons-runtime`. Every provider-owned XRD
carries `app.kubernetes.io/instance` set to its Helm release name,
`drycc-addons-provider-<provider>` (for example,
`drycc-addons-provider-helm`). Native providers follow the same convention.
Installation health gates select exactly these labels and reject an empty XRD
selection instead of treating an absent catalog as healthy.

## Class declarations

A provider class directory contains exactly these declaration inputs:

```text
<class-name>/
  meta.yaml
  plans.yaml
  schema.yaml
```

`meta.yaml` supports this contract:

```yaml
kind: Valkey
plural: valkeys
description: Valkey data store
storageModel: bundle
visiblePaths: [name, description, allowCreate, allowUpdate]
multiplierFrom: replicas
providerConfigRef: drycc-addons
```

- `kind`, `plural`, and `description` are required.
- The class directory and rendered `AddonClass.metadata.name` equal
  `kind.lower()`. Kinds start with an uppercase letter and contain only ASCII
  letters and digits.
- `plural` is an explicit DNS subdomain. Each dot-separated label is 1-63
  characters and the complete value is at most 236 characters, leaving room for
  the `.addons.drycc.dev` suffix within the XRD's 253-character name limit.
  Consumers must never infer it from the kind. Render exactly
  `addons.drycc.dev/v1`, `kind`, and `plural` under `spec.targetResource`.
- `storageModel` defaults to `bundle` when omitted.
- `visiblePaths` selects public plan fields from `name`, `description`,
  `allowCreate`, and `allowUpdate`.
- `multiplierFrom` and `providerConfigRef` are optional. The provider config
  reference names platform-managed identity; it does not identify user
  credentials.
- Chart registry, chart name, and chart version are release wiring, not class
  metadata. Providers must not add `registry`, `chart`, or `chartVersion` to
  `meta.yaml`.

The JSON Schemas in `schemas/meta.schema.json` and `schemas/plans.schema.json`
are authoritative for source field types and bounds.

## Plans and write permissions

Every plan has all six fields, including empty maps or lists:

```yaml
- name: small
  description: Small instance
  defaults:
    replicas: 1
  overrides: {}
  allowCreate: [replicas]
  allowUpdate: [replicas]
```

Plan names are unique within a class. `defaults` and `overrides` are objects.
Allow paths use dot-separated schema property names. Every allow path must be
declared by `schema.yaml`; `allowUpdate` is a subset of `allowCreate`. The root
properties in `schema.yaml` exactly match the root fields reachable through the
union of create and update paths.

Plan values merge into an XR in this order, from lowest to highest priority:

1. `defaults` into `spec.defaults`;
2. filtered user input into `spec.parameters`;
3. `overrides` into `spec.overrides`.

A backend merges those maps in the same order. Users cannot write
`spec.overrides`, and an upsert replaces `spec.parameters` completely rather
than retaining removed fields.

`storageModel` identifies the metering source, not the storage technology:

- `custom`: meter storage from a Kubernetes resource such as a PVC;
- `bundle`: include storage in the plan.

`multiplierFrom` is a dot-separated path. Resolve its value from plan
`overrides`, then user `parameters`, then plan `defaults`, then the literal `1`.
The first map containing the complete path wins. An absent `multiplierFrom`
also resolves to `1`.

### Reserved dispatch values

`addon` and `instance` are reserved platform dispatch values for the unified
Helm provider. They must not appear as root keys in plan defaults or overrides,
as user parameter schemas, or as the first segment of an allow or multiplier
path. Native cloud provider charts do not accept these dispatch values.

Only a provider Composition may select `addon` and construct `instance`.
Provider templates must reject unsupported addon selections and must keep
instance rendering separate from catalog rendering.

## Bounded user input

`schema.yaml` is a map of `spec.parameters` properties, not a complete JSON
Schema document. It becomes the XRD's structural `parameters` object. The
rendered object declares `properties`, omits `additionalProperties`, and sets
`maxProperties` to the number of root properties. Kubernetes structural
pruning removes undeclared fields; `properties` and `additionalProperties`
must not be combined. A declaration has at most 50 root properties.

Every nested value has finite limits:

| Type | Required bounds |
| --- | --- |
| string | positive `maxLength` |
| array | `maxItems` and a bounded `items` schema |
| object | `maxProperties`; fixed objects declare `properties` without `additionalProperties`; open maps use a bounded value schema plus the CEL key bound below; an empty closed object may use `additionalProperties: false` |
| integer/number | finite float64 `minimum` and `maximum` |
| boolean | no size bound required |

Open maps remain supported for values such as environment and configuration
keys. Bound their keys with exactly one Kubernetes CEL validation; do not use
`propertyNames`, which Kubernetes structural schemas do not support:

```yaml
env:
  type: object
  maxProperties: 64
  additionalProperties:
    type: string
    maxLength: 256
  x-kubernetes-validations:
    - rule: self.all(key, key.size() <= 63)
      message: map keys must be at most 63 characters
```

The supported user-schema keyword subset is deliberately limited to keywords
accepted in Kubernetes structural schemas:

- every type: `type`, `title`, `description`, `default`, and `enum`;
- strings: `minLength`, `maxLength`, and `pattern`;
- arrays: `minItems`, `maxItems`, and `items`;
- objects: `minProperties`, `maxProperties`, `properties`,
  `additionalProperties`, `required`, and the open-map
  `x-kubernetes-validations` rule shown above;
- integers and numbers: `minimum`, `maximum`, and `multipleOf`.

All count keywords are integers from zero through the signed 64-bit maximum,
except a required `maxLength` is at least one. Minimum counts must not exceed
their corresponding maxima. `uniqueItems` and
`x-kubernetes-preserve-unknown-fields` are not in this subset, including
`x-kubernetes-preserve-unknown-fields: false`. Schema references are forbidden.
Schema defaults and enum values must be finite Kubernetes-compatible JSON, and
defaults must satisfy their own schema. Numeric values in nested plan defaults
and overrides must also be finite; integers must fit the signed 64-bit range.
Providers must choose limits appropriate to the backend rather than accepting
unbounded strings, maps, arrays, or numbers.

Do not expose cloud credentials, arbitrary IAM/RAM policies, cross-namespace
Secret references, or platform-owned overrides as user parameters. Public
network access and deletion behavior require explicit plan policy.

## XRD and Composition identity

XR kinds and plurals are unique across all installed providers. AddonClass
names are also unique. Use provider-specific kinds when a portable kind would
collide.

An XRD has exactly one served and referenceable `v1` version and one default
Composition. Its `spec.defaultCompositionRef.name` identifies the Composition
whose `spec.compositeTypeRef` targets the same kind and API version. Rendered
AddonClass and XRD target kinds and plurals must match. The XRD
`metadata.name` is exactly `<plural>.addons.drycc.dev` and is at most 253
characters; conformance checks this identity and length directly on every
rendered XRD.

A provider publishes connection data in one Secret in the XR namespace and
writes its name to `status.connectionSecretName`. The reference name is
`<xr-name>-connection`. Publish only observed addon connection values; never
copy ProviderConfig, cloud, IAM, or RAM credentials into this Secret.
