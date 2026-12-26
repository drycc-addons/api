#!/usr/bin/env bash
set -Eeuo pipefail

cluster_name="${KIND_CLUSTER_NAME:-api-e2e}"
context="kind-${cluster_name}"
created=false
tmpdir="$(mktemp -d)"

cleanup() {
  local status=$?
  if [[ "$status" -ne 0 ]]; then
    for log in "$tmpdir"/*.log; do
      [[ -f "$log" ]] || continue
      printf '\n--- %s ---\n' "${log##*/}" >&2
      grep -H '^' "$log" >&2 || true
    done
  fi
  rm -rf "$tmpdir"
  if [[ "$created" == true ]]; then
    kind delete cluster --name "$cluster_name"
  fi
  exit "$status"
}
trap cleanup EXIT

for command in helm kubectl kind; do
  command -v "$command" >/dev/null || {
    echo "$command is required" >&2
    exit 2
  }
done

existing_clusters="$(kind get clusters)"
if grep -Fxq "$cluster_name" <<<"$existing_clusters"; then
  echo "kind cluster $cluster_name already exists; refusing to modify it" >&2
  exit 2
fi

create_args=(create cluster --name "$cluster_name" --wait 120s)
if [[ -n "${KIND_NODE_IMAGE:-}" ]]; then
  create_args+=(--image "$KIND_NODE_IMAGE")
fi
created=true
kind "${create_args[@]}"

helm --kube-context "$context" upgrade --install drycc-addons-api charts/api \
  --namespace drycc-addons --create-namespace --wait
kubectl --context "$context" wait --for=condition=Established \
  --timeout=60s crd/addonclasses.addons.drycc.dev

# A repeated installation must reconcile the same shared API without changes.
helm --kube-context "$context" upgrade --install drycc-addons-api charts/api \
  --namespace drycc-addons --create-namespace --wait

# A representative generated schema must be structural, retain open env/config
# maps, and enforce map-key bounds through Kubernetes CEL admission.
kubectl --context "$context" apply -f _tests/fixtures/structural-crd.yaml
kubectl --context "$context" wait --for=condition=Established \
  --timeout=60s crd/structuraltests.conformance.drycc.dev
cat <<'YAML' | kubectl --context "$context" apply -f -
apiVersion: conformance.drycc.dev/v1
kind: StructuralTest
metadata:
  name: valid
  namespace: default
spec:
  parameters:
    env:
      KEY: value
    config:
      key: value
    replicas: 2
    names: [one]
    settings:
      enabled: true
      mode: fast
YAML
long_key="$(printf 'a%.0s' {1..64})"
if kubectl --context "$context" apply -f - >"$tmpdir/long-map-key.log" 2>&1 <<YAML
apiVersion: conformance.drycc.dev/v1
kind: StructuralTest
metadata:
  name: long-map-key
  namespace: default
spec:
  parameters:
    env:
      ${long_key}: value
    config:
      key: value
    replicas: 2
    names: [one]
    settings:
      enabled: true
      mode: fast
YAML
then
  echo "admission accepted an open-map key longer than its CEL bound" >&2
  exit 1
fi
grep -q 'map keys must be at most 63 characters' "$tmpdir/long-map-key.log"

cat <<'YAML' | kubectl --context "$context" apply -f -
apiVersion: addons.drycc.dev/v1
kind: AddonClass
metadata:
  name: valkey
spec:
  description: Valkey data store
  storageModel: bundle
  visiblePaths: [name, description, allowCreate, allowUpdate]
  targetResource:
    apiVersion: addons.drycc.dev/v1
    kind: Valkey
    plural: valkeys
  plans:
    - name: small
      description: Small instance
      defaults: {}
      overrides: {}
      allowCreate: []
      allowUpdate: []
YAML

test "$(kubectl --context "$context" get addonclass valkey \
  -o jsonpath='{.spec.targetResource.plural}')" = "valkeys"
kubectl --context "$context" patch addonclass valkey --type=merge \
  -p '{"spec":{"description":"Updated Valkey data store"}}'
test "$(kubectl --context "$context" get addonclass valkey \
  -o jsonpath='{.spec.description}')" = "Updated Valkey data store"
kubectl --context "$context" delete addonclass valkey --wait=true
if kubectl --context "$context" get addonclass valkey >/dev/null 2>&1; then
  echo "AddonClass deletion did not complete" >&2
  exit 1
fi

# Missing plural must be rejected by structural schema admission.
if kubectl --context "$context" apply -f - >"$tmpdir/missing-plural.log" 2>&1 <<'YAML'
apiVersion: addons.drycc.dev/v1
kind: AddonClass
metadata:
  name: missingplural
spec:
  description: Missing plural
  targetResource:
    apiVersion: addons.drycc.dev/v1
    kind: MissingPlural
  plans:
    - name: small
      description: Small instance
      defaults: {}
      overrides: {}
      allowCreate: []
      allowUpdate: []
YAML
then
  echo "admission accepted an AddonClass without targetResource.plural" >&2
  exit 1
fi
grep -q 'plural' "$tmpdir/missing-plural.log"

# The current Controller lookup requires metadata.name == kind.lower().
if kubectl --context "$context" apply -f - >"$tmpdir/class-name.log" 2>&1 <<'YAML'
apiVersion: addons.drycc.dev/v1
kind: AddonClass
metadata:
  name: redis
spec:
  description: Wrong class name
  targetResource:
    apiVersion: addons.drycc.dev/v1
    kind: Valkey
    plural: valkeys
  plans:
    - name: small
      description: Small instance
      defaults: {}
      overrides: {}
      allowCreate: []
      allowUpdate: []
YAML
then
  echo "admission accepted an AddonClass whose name does not match kind.lower()" >&2
  exit 1
fi
grep -q 'kind.lower' "$tmpdir/class-name.log"

# Plan names are map keys and must be unique at admission time.
if kubectl --context "$context" apply -f - >"$tmpdir/duplicate-plan.log" 2>&1 <<'YAML'
apiVersion: addons.drycc.dev/v1
kind: AddonClass
metadata:
  name: valkey
spec:
  description: Duplicate plans
  targetResource:
    apiVersion: addons.drycc.dev/v1
    kind: Valkey
    plural: valkeys
  plans:
    - name: small
      description: First plan
      defaults: {}
      overrides: {}
      allowCreate: []
      allowUpdate: []
    - name: small
      description: Duplicate plan
      defaults: {}
      overrides: {}
      allowCreate: []
      allowUpdate: []
YAML
then
  echo "admission accepted duplicate plan names" >&2
  exit 1
fi
grep -qi 'duplicate' "$tmpdir/duplicate-plan.log"

reject_addon_class() {
  local log_name=$1
  local expected=$2
  local class_name=$3
  local target_kind=$4
  local plural=$5
  local target_api_version=$6
  if kubectl --context "$context" apply -f - >"$tmpdir/$log_name.log" 2>&1 <<YAML
apiVersion: addons.drycc.dev/v1
kind: AddonClass
metadata:
  name: $class_name
spec:
  description: Admission regression
  targetResource:
    apiVersion: $target_api_version
    kind: $target_kind
    plural: $plural
  plans:
    - name: small
      description: Small instance
      defaults: {}
      overrides: {}
      allowCreate: []
      allowUpdate: []
YAML
  then
    echo "admission accepted invalid AddonClass case $log_name" >&2
    exit 1
  fi
  grep -q "$expected" "$tmpdir/$log_name.log"
}

# The target API version is a fixed part of the API contract.
reject_addon_class wrong-target-api 'apiVersion' wrongapi WrongAPI wrongapis example.io/v1

# Every DNS label is 1-63 characters and the complete plural is at most 236.
label_63="$(printf 'a%.0s' {1..63})"
reject_addon_class long-plural-label 'plural' longlabel LongLabel \
  "$(printf 'a%.0s' {1..64})" addons.drycc.dev/v1
label_46="$(printf 'b%.0s' {1..45})"
reject_addon_class long-plural-total 'plural' totallength TotalLength \
  "$label_63.$label_63.$label_63.$label_46" addons.drycc.dev/v1

echo "API kind E2E passed: install, structural schemas, lifecycle, and admission"
