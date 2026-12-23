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
  --timeout=60s crd/addonclasses.addons.drycc.cc

# A repeated installation must reconcile the same shared API without changes.
helm --kube-context "$context" upgrade --install drycc-addons-api charts/api \
  --namespace drycc-addons --create-namespace --wait

cat <<'YAML' | kubectl --context "$context" apply -f -
apiVersion: addons.drycc.cc/v1
kind: AddonClass
metadata:
  name: valkey
spec:
  description: Valkey data store
  storageModel: bundle
  visiblePaths: [name, description, allowCreate, allowUpdate]
  targetResource:
    apiVersion: addons.drycc.cc/v1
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
apiVersion: addons.drycc.cc/v1
kind: AddonClass
metadata:
  name: missingplural
spec:
  description: Missing plural
  targetResource:
    apiVersion: addons.drycc.cc/v1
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
apiVersion: addons.drycc.cc/v1
kind: AddonClass
metadata:
  name: redis
spec:
  description: Wrong class name
  targetResource:
    apiVersion: addons.drycc.cc/v1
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
apiVersion: addons.drycc.cc/v1
kind: AddonClass
metadata:
  name: valkey
spec:
  description: Duplicate plans
  targetResource:
    apiVersion: addons.drycc.cc/v1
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

echo "API kind E2E passed: install, reinstall, create/read/update/delete, and admission"
