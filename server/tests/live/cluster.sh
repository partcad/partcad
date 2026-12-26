# Sourced by the scripts for a cluster beside it, after 'common.sh'. The cluster is one that is
# there, as 'kubectl' knows it; what is made in it is a namespace, and the disk of a volume.
# shellcheck shell=bash
# shellcheck disable=SC2034  # 'common.sh' reads what is set here.

kube() { kubectl --context "$CONTEXT" --namespace partcad "$@"; }
open() { exec kubectl --context "$CONTEXT" --namespace partcad port-forward service/partcad 8017:8017; }

# The module keeps the state where the server is removed. Here nobody wants it.
forget_state() {
  kube get pvc -o 'jsonpath={.items[*].spec.volumeName}' | xargs -r -n1 -I{} \
    kubectl --context "$CONTEXT" patch pv {} --patch '{"spec":{"persistentVolumeReclaimPolicy":"Delete"}}'
}
remove_namespace() { kubectl --context "$CONTEXT" delete namespace partcad --wait; }

in_cluster() {
  if kubectl --context "$CONTEXT" get namespace partcad >/dev/null 2>&1; then
    echo "The cluster has a namespace 'partcad' already, and this would remove it at the end." >&2
    exit 1
  fi
  CLEAN=forget_state
  CLEAN_AFTER=remove_namespace
  make_token default
  kubectl --context "$CONTEXT" create namespace partcad
  kube create secret generic partcad --from-file=tokens="$WORK/tokens"
  apply -var "context=$CONTEXT" "$@"
  use open own_token
}
