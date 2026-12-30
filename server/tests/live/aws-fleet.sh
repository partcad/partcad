#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/aws-fleet.sh <domain> <certificate ARN> <zone id> [<region>]
# From a machine in 'PC_LIVE_CIDR' (10.0.0.0/8), whose network leads to the VPC that is made.
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=aws-fleet
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"

DOMAIN="${1:?the name of the cluster}"
export AWS_REGION="${4:-eu-central-1}"

forget_token() { aws secretsmanager delete-secret --secret-id "$SECRET" --force-delete-without-recovery >/dev/null; }

make_token ci
SECRET="partcad-$REMOTE"
aws secretsmanager create-secret --name "$SECRET" --secret-string "file://$WORK/tokens" >/dev/null
# shellcheck disable=SC2034  # 'common.sh' reads it.
CLEAN_AFTER=forget_token
apply -var "region=$AWS_REGION" -var "domain=$DOMAIN" -var "certificate_arn=${2:?the certificate}" \
  -var "zone_id=${3:?the zone}" -var "tokens_secret=$SECRET" -var "allowed_cidrs=[\"${PC_LIVE_CIDR:-10.0.0.0/8}\"]"
use '' own_token "https://$DOMAIN"
