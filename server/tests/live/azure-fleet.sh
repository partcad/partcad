#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/azure-fleet.sh <domain> <vault> <its resource group> <certificate> <file of an SSH public key>
# From a machine in 'PC_LIVE_CIDR' (10.0.0.0/8), whose network leads to the one that is made; 'domain' leads to the
# output 'address' once that is known, which is what the script waits for.
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=azure-fleet
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"

DOMAIN="${1:?the name of the servers}"
VAULT="${2:?the key vault}"

forget_token() { az keyvault secret delete --vault-name "$VAULT" --name "$SECRET" >/dev/null; }

make_token default
SECRET="partcad-$REMOTE"
az keyvault secret set --vault-name "$VAULT" --name "$SECRET" --file "$WORK/tokens" >/dev/null
# shellcheck disable=SC2034  # 'common.sh' reads it.
CLEAN_AFTER=forget_token
apply -var "subscription_id=$(az account show --query id --output tsv)" -var "domain=$DOMAIN" \
  -var "key_vault={name=\"$VAULT\",resource_group_name=\"${3:?its resource group}\"}" \
  -var "certificate=${4:?the certificate}" -var "ssh_public_key=$(cat "${5:?the file of an SSH public key}")" \
  -var "tokens_secret=$SECRET" -var "allowed_cidrs=[\"${PC_LIVE_CIDR:-10.0.0.0/8}\"]"
echo "Lead $DOMAIN to $(output address)" >&2
use '' own_token "https://$DOMAIN"
