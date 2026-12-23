# Provider conformance

The conformance command validates source declarations and already-rendered
manifests. It performs no provider installation, dependency download, package
manager operation, Kubernetes request, or cloud request. The Make targets run
it in a container with networking disabled.

## Test environment

The repository builds `Dockerfile.test` from
`${DEV_REGISTRY}/drycc/python-dev:${CODENAME}` and installs the pinned
`requirements-test.txt` into that image. Both variables are required and have
no repository default:

```bash
export DEV_REGISTRY=<development-registry>
export CODENAME=<base-image-codename>
make test
```

`make test-style` runs Python style checks, shell parsing, strict Helm lint,
and whitespace checks. `make test-unit` runs the hermetic Python suite.
`make test` additionally renders and validates the API chart. No target edits
tracked source files.

For a prepared image that already contains the test dependencies, set
`TEST_IMAGE` and, when needed, `TEST_PYTHON`. The image must provide an
`init-stack` script compatible with the standard development image.

## Source command

Each `--provider` value names a provider and a directory containing one
subdirectory per class. Repeat the option to check identities across providers:

```bash
python3 -m conformance sources \
  --provider provider-helm=../provider-helm/charts/provider-helm/files \
  --provider provider-aws=../provider-aws/charts/provider-aws/files
```

The equivalent Make shortcut is:

```bash
make conformance PROVIDERS='provider-helm=../provider-helm/charts/provider-helm/files'
```

Source validation checks:

- metadata and plan JSON Schemas, including required target plural and storage
  models;
- class directory `kind.lower()` naming and DNS-compatible plurals bounded to
  237 characters for the API group;
- unique plan names, allow-path syntax, schema coverage, and update subsets;
- the supported Kubernetes structural keyword subset, finite string, array,
  object, CEL map-key, and numeric input limits, with no schema references that
  could cause external resolution;
- reserved `addon` and `instance` values in schemas, plans, allow paths, and
  multiplier paths;
- duplicate provider names, AddonClass names, XR kinds, and XR plurals across
  every supplied provider.

## Rendered manifest command

Render provider charts locally without dependency downloads, then pass all
catalogs that will coexist to one invocation. Use `-` for standard input or
repeat `--manifest` for files:

```bash
helm template drycc-addons-helm ../provider-helm/charts/provider-helm \
  | python3 -m conformance manifests --manifest -

python3 -m conformance manifests \
  --manifest /tmp/provider-helm.yaml \
  --manifest /tmp/provider-aws.yaml
```

Manifest validation defaults to `--mode provider`. Provider mode validates
AddonClasses, XRDs, and Compositions, and rejects the API-owned
`addonclasses.addons.drycc.cc` CRD even when the rest of the catalog is valid.
Use `--mode api` only for the API chart; that mode explicitly validates the
shared CRD. Unrelated provider configuration and RBAC resources are allowed
beside a supported resource and left to provider-specific tests. An input
containing no supported API or provider resource is an error rather than a
successful empty catalog.

Both modes check the exact AddonClass target API version, kind, plural, and
class name, plan semantics, XRD scope and identity, bounded parameter schemas,
matching AddonClass/XRD identities, one default Composition per XRD, and
duplicate class, kind, plural, and Composition identities. XRD plurals are DNS
subdomains of at most 237 characters. Every rendered XRD `metadata.name` must
be exactly `<plural>.addons.drycc.cc` and at most 253 characters; these checks
do not rely on a matching AddonClass being present.

The API chart itself is checked with:

```bash
make test-chart
helm template drycc-addons-api charts/api \
  | python3 -m conformance manifests --mode api --manifest -
```

The rendered API chart contains only the shared AddonClass CRD.

## Results and determinism

Success prints a stable summary and exits `0`. A contract, malformed container,
or YAML error prints `conformance: error:` to standard error and exits `1`
without a traceback. Command-line usage errors exit `2`. Class directories and
validation errors are processed in a stable order; output contains no
timestamps, random identifiers, network results, or cluster state.

Unit tests must not open sockets or invoke package managers. Real Kubernetes
behavior belongs to `make test-e2e`; real cloud acceptance requires separate
authorization and is never part of this command.
