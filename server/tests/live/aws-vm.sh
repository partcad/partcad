#!/usr/bin/env bash
# PC_TEST_SERVER_LIVE=in-my-own-account server/tests/live/aws-vm.sh [<region>]
# Needs the AWS CLI with its Session Manager plugin.
MODULE=aws-vm
# shellcheck source=server/tests/live/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"

export AWS_REGION="${1:-eu-central-1}"

open() {
  # The output is the command, whole, and of our own module's making.
  exec bash -c "exec $(output tunnel)"
}
token() {
  aws secretsmanager get-secret-value --secret-id "$(output token_secret)" --query SecretString --output text
}

apply -var "region=$AWS_REGION"
use open token
