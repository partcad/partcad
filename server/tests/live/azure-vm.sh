#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/azure-vm.sh <file of an SSH public key>
# Needs the Azure CLI with its 'bastion' and 'ssh' extensions.
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=azure-vm
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"

KEY="$(cat "${1:?the file of an SSH public key}")"

open() {
  # The output is the command, whole, and of our own module's making.
  exec bash -c "exec $(output tunnel)"
}
token() {
  az keyvault secret show --vault-name "$(output token_secret)" --name partcad-token --query value --output tsv
}

apply -var "subscription_id=$(az account show --query id --output tsv)" \
  -var "me=$(az ad signed-in-user show --query id --output tsv)" -var "ssh_public_key=$KEY"
use open token
