#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/gcp-gke.sh <context> <project>
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=gcp-gke
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
# shellcheck source=server/tests/live/cluster.sh
. "$HERE/cluster.sh"

# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
CONTEXT="${1:?the cluster, as kubectl knows it}"
in_cluster -var "project=${2:?the project}"
