#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/gcp-fleet.sh <project> <domain> <certificate>
# From a machine in 'PC_LIVE_CIDR' (10.0.0.0/8), whose network leads to the one that is made; 'domain' leads to the
# output 'address' once that is known, which is what the script waits for.
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=gcp-fleet
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"

PROJECT="${1:?the project}"
DOMAIN="${2:?the name of the servers}"

forget_token() { gcloud secrets delete "$SECRET" --project "$PROJECT" --quiet; }

make_token default
SECRET="partcad-$REMOTE"
gcloud secrets create "$SECRET" --project "$PROJECT" --data-file "$WORK/tokens"
# shellcheck disable=SC2034  # 'common.sh' reads it.
CLEAN_AFTER=forget_token
apply -var "project=$PROJECT" -var "domain=$DOMAIN" -var "certificate=${3:?the certificate}" \
  -var "tokens_secret=$SECRET" -var "allowed_cidrs=[\"${PC_LIVE_CIDR:-10.0.0.0/8}\"]"
echo "Lead $DOMAIN to $(output address)" >&2
use '' own_token "https://$DOMAIN"
