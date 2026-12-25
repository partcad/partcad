#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/gcp-gke.sh <context> <project>
MODULE=gcp-gke
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
# shellcheck source=server/tests/live/cluster.sh
. "$HERE/cluster.sh"

CONTEXT="${1:?the cluster, as kubectl knows it}"
in_cluster -var "project=${2:?the project}"
