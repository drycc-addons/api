# Addon API compatibility

## Stable interface

Consumers use `addons.drycc.dev/v1` and the complete target identity:
`targetResource.apiVersion`, `targetResource.kind`, and
`targetResource.plural`. The plural is explicit in every client and storage
layer. Addon XRs are Namespaced; AddonClasses are cluster-scoped.

The chart version and the Kubernetes API version are independent. The OCI tag
selects the chart package; it does not change the API group or version.
`Chart.yaml` is the only base chart version source.

The AddonClass CRD uses structural schemas, list-map keys, and CEL
`lowerAscii()` admission. Install it on a Kubernetes version that supports
those features and run `make test-e2e` when changing the supported cluster
range.

## Compatible changes

A change is compatible when existing valid classes, plans, XRs, and clients
retain their behavior. Compatible changes include:

- adding an optional class field with a defined default;
- adding a new uniquely named plan;
- adding a new provider with globally unique class, kind, and plural identities;
- tightening provider-internal implementation without changing public values;
- adding optional user parameters with bounded schemas and explicit allow paths.

Update the CRD, source schemas, contract documentation, and conformance tests
together for every contract change.

## Breaking changes

The following require an explicit API compatibility design rather than an
in-place chart upgrade:

- removing or renaming a field, plan, class, kind, or plural;
- changing a field type, merge priority, write permission, or storage model;
- changing a kind or plural while addon instances still exist;
- introducing a storage metering model other than `custom` or `bundle`;
- reusing an identity across providers or changing the default Composition for
  existing XRs without a migration;
- loosening input bounds or reserved-value protections.

Removing an optional user parameter requires a consumer migration because a
complete parameter replacement must not leave an unknown value in the XR.
Changing `targetResource.plural` also requires persisted Controller instances
to be migrated; new writes alone are not sufficient.

## Provider upgrades

A provider bundle advances its chart version when any service changes. Test
and release the complete bundle together. The installed catalog and every
Composition that renders an instance use the same chart version.

Upgrade verification must cover existing XRs, parameter removal, default
Composition resolution, connection Secrets, deletion, and repeated chart
installation. API conformance does not replace provider lifecycle or cloud
acceptance tests.
