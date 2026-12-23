# Drycc Addons API

This repository publishes the `api` Helm chart, the sole owner of
`addonclasses.addons.drycc.cc`, and the provider-neutral contract and offline
conformance suite.

- [Provider contract](docs/provider-contract.md)
- [Compatibility rules](docs/compatibility.md)
- [Conformance commands](docs/conformance.md)

## Verify

```bash
export DEV_REGISTRY=<development-registry>
export CODENAME=<base-image-codename>
make test
helm template drycc-addons-api charts/api
```

Run real AddonClass lifecycle and admission checks on an isolated kind cluster:

```bash
make test-e2e
```

The harness deletes the cluster it creates. Set `KIND_CLUSTER_NAME` to select a
name or `KIND_NODE_IMAGE` to select an already available node image.

## Package

```bash
make build
```

Packages are written to `_dist/` without changing `Chart.yaml` or other tracked
files. Non-tag CI packages use `<version>-testing.<pipeline-number>` and publish
to `oci://$DRYCC_REGISTRY/$CI_REPO_OWNER/charts-testing`. A tag must be
`v` plus the base `Chart.yaml` version and publishes to `charts` with the
unmodified version. Publication checks the complete OCI reference before login
and push, refuses to overwrite an existing testing or stable tag, and fails
closed when the registry cannot confirm that the tag is absent.
