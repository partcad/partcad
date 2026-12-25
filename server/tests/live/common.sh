# Sourced by the scripts beside it. Each makes the example of one module in **your own cloud
# account, for money**, uses the server there from this machine, and destroys it again.
#
# No test runs these, and PartCAD's CI has no account to: see section 14.4 of
# docs/design/server.md. Whoever runs one writes the date down in server/README.md.
# shellcheck shell=bash
set -euo pipefail

if [ "${PC_TEST_SERVER_LIVE:-}" != "in-my-own-account" ]; then
  echo "This makes a machine, a disk and a network in the cloud account you are logged in to." >&2
  echo "Set PC_TEST_SERVER_LIVE=in-my-own-account to say that it is to." >&2
  exit 2
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="$(mktemp -d)"
REMOTE="live-$$"
TUNNEL=''
export TF_DATA_DIR="$WORK/data"

example() { terraform -chdir="$HERE/../../terraform/examples/$MODULE" "$@"; }

finish() {
  local status=$?
  trap - EXIT
  [ -z "$TUNNEL" ] || kill "$TUNNEL" 2>/dev/null || true
  pc remote logout "$REMOTE" 2>/dev/null || true
  pc remote remove "$REMOTE" 2>/dev/null || true
  if example destroy -auto-approve -input=false -state="$WORK/state" "${VARIABLES[@]}"; then
    rm -rf "$WORK"
  else
    echo "NOT EVERYTHING IS DESTROYED: Terraform's state is in $WORK/state" >&2
    status=1
  fi
  [ "$status" = 0 ] && echo "$MODULE: verified on $(date -u +%F)"
  exit "$status"
}

# The example as it is: nobody reaches the server but through the cloud's own tunnel.
apply() {
  VARIABLES=(-var "repository=${PC_LIVE_REPOSITORY:-https://github.com/partcad/partcad-index.git}" "$@")
  trap finish EXIT
  example init -input=false
  example apply -auto-approve -input=false -state="$WORK/state" "${VARIABLES[@]}"
}

output() { example output -raw -state="$WORK/state" "$1"; }

# $1 opens the tunnel, $2 writes the token: both once the machine is up, which takes minutes.
use() {
  local open=$1 token=$2 found=''
  for _ in $(seq 60); do
    if [ -z "$TUNNEL" ] || ! kill -0 "$TUNNEL" 2>/dev/null; then
      "$open" &
      TUNNEL=$!
    fi
    sleep 15
    if curl -sf -o /dev/null http://localhost:8017/readyz; then found=1 && break; fi
  done
  [ -n "$found" ] || { echo "The server does not answer" >&2; return 1; }
  curl -sf http://localhost:8017/v1/info && echo

  pc remote add "$REMOTE" http://localhost:8017 --workspace robot
  "$token" | pc remote login "$REMOTE"
  pc --no-ansi --remote "$REMOTE" version
  pc --no-ansi --remote "$REMOTE" list packages
  # Nobody without the token.
  [ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8017/v1/connect)" = 401 ]
}
