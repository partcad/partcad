#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/gcp-vm.sh <project>
# shellcheck disable=SC2034  # read by the script this one sources, which a check of this file alone does not see.
MODULE=gcp-vm
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"

PROJECT="${1:?the project}"
ZONE=europe-west4-a

machine() {
  gcloud compute instance-groups managed list-instances partcad \
    --project "$PROJECT" --zone "$ZONE" --format 'value(instance.basename())' | head -1
}
open() {
  exec gcloud compute ssh "$(machine)" --tunnel-through-iap --project "$PROJECT" --zone "$ZONE" --quiet \
    -- -N -L 8017:localhost:8017
}
token() { gcloud secrets versions access latest --project "$PROJECT" --secret "$(output token_secret)"; }

apply -var "project=$PROJECT"
use open token
