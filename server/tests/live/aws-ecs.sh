#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/aws-ecs.sh <domain> <certificate ARN> <zone id> [<region>]
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=aws-ecs
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"

DOMAIN="${1:?the name of the server}"
export AWS_REGION="${4:-eu-central-1}"

forget_token() { aws secretsmanager delete-secret --secret-id "$SECRET" --force-delete-without-recovery >/dev/null; }

make_token default
SECRET="$(aws secretsmanager create-secret --name "partcad-$REMOTE" --secret-string "file://$WORK/tokens" \
  --query ARN --output text)"
# shellcheck disable=SC2034  # 'common.sh' reads it.
CLEAN_AFTER=forget_token
apply -var "region=$AWS_REGION" -var "domain=$DOMAIN" -var "certificate_arn=${2:?the certificate}" \
  -var "zone_id=${3:?the zone}" -var "token_secret_arn=$SECRET" \
  -var "allowed_cidrs=[\"$(curl -sf https://checkip.amazonaws.com)/32\"]"
use '' own_token "https://$DOMAIN"
