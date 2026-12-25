#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/azure-aks.sh <context> <resource group>
MODULE=azure-aks
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
# shellcheck source=server/tests/live/cluster.sh
. "$HERE/cluster.sh"

CONTEXT="${1:?the cluster, as kubectl knows it}"
in_cluster -var "resource_group=${2:?the resource group}" \
  -var "subscription_id=$(az account show --query id --output tsv)"
