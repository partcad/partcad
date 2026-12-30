#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/aws-eks.sh <context> <region>
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=aws-eks
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
# shellcheck source=server/tests/live/cluster.sh
. "$HERE/cluster.sh"

# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
CONTEXT="${1:?the cluster, as kubectl knows it}"
in_cluster -var "region=${2:?the region}"
