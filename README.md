# Drycc Addons API

This repository publishes the `api` Helm chart, the sole owner of
`addonclasses.addons.drycc.dev`, and the provider-neutral contract and offline
conformance suite.

- [Provider contract](docs/provider-contract.md)
- [Compatibility rules](docs/compatibility.md)
- [Conformance commands](docs/conformance.md)

## Verify

```bash
export DEV_REGISTRY=<development-registry>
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
files. Non-tag CI packages use `1.0.0` and publish to
`oci://$DRYCC_REGISTRY/$CI_REPO_OWNER/charts-testing`. Tag packages use the tag
version without its leading `v` and publish to `charts`. Both channels package,
authenticate, and push directly without an existence check, matching other
Drycc components.
