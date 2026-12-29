#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/azure-aks.sh <context> <resource group>
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=azure-aks
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
# shellcheck source=server/tests/live/cluster.sh
. "$HERE/cluster.sh"

# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
CONTEXT="${1:?the cluster, as kubectl knows it}"
in_cluster -var "resource_group=${2:?the resource group}" \
  -var "subscription_id=$(az account show --query id --output tsv)"
