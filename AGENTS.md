# Drycc Addons API — Agent Instructions

> Component of the Drycc Workflow platform. `../workflow/AGENTS.md` defines the
> platform-wide rules and integration architecture and applies in full here.
> This file adds only repository-specific rules; update it in the same commit
> that changes them.

## Ownership

- The chart name and repository name are exactly `api`.
- `charts/api` is the only owner of `addonclasses.addons.drycc.dev`. Do not add
  provider XRDs, Compositions, AddonClasses, runtime deployments, or per-service
  resources to this chart.
- `docs/provider-contract.md` owns provider-facing field semantics. Update the
  CRD, source schemas, contract, and conformance tests together.

## Conformance

- Keep `python3 -m conformance` deterministic and offline. It validates local
  class files and rendered YAML only; it must not install dependencies, contact
  Kubernetes, or call a cloud API.
- Run source providers together when checking cross-provider identities. Pass
  every coinstalled rendered catalog to one manifest invocation.
- `addon` and `instance` remain reserved dispatch values. Duplicate AddonClass
  names, XR kinds, or XR plurals are release-blocking errors.
- Every user-writable value requires finite schema bounds. Platform defaults
  and overrides are not user parameter schemas.

## Build and verification

- Keep `test-style`, `test-unit`, and `test` strict; never ignore a failed check.
  Unit and style containers use `--network=none`.
- `Dockerfile.test` and `requirements-test.txt` own the Python test environment.
  Do not install test packages on the host.
- `make test-e2e` uses an isolated kind cluster and must preserve its cleanup
  trap. Never run it against the current non-kind Kubernetes context.
- Package versions are supplied with `helm package --version`; builds must not
  edit tracked files. Non-tag testing packages use `1.0.0`; tag packages use
  the tag version without its leading `v`. Both channels package, authenticate,
  and push directly without an existence check, matching Drycc components.
