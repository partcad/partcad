#!/bin/sh
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Push an image the local Docker daemon holds, and try again when it fails.
#
#     dev-tools/ci/push-image.sh ghcr.io/partcad/partcad-container-kicad:0.10.121
#
# For the two images "devcontainers/ci" builds: the KiCad sandbox
# ("container-kicad.yml") and the dev container ("test-dev.yml"). That action
# can push as well, but it runs "docker push" once, and once is not enough:
#
# After each layer it uploads, "docker push" asks the registry whether the
# layer is there. ghcr.io has been seen to accept a layer and then, for a
# moment, answer that question with 404. Docker reports that as "unknown blob",
# does not retry it, and abandons the whole push. On 2026-12-22 that took five
# of the six pushes of two version bumps, and since a release's tag is pushed
# by the run that bumps the version and by nothing else, 0.10.120 and 0.10.121
# had no KiCad image, and every test that starts one failed on every branch.
#
# Trying again converges rather than rolling the same dice: the layers that
# did arrive are skipped ("Layer already exists"), and the one that was asked
# about too early has been in the registry for a while by then.
#
# The Python sandbox images need none of this. "build-sandbox-image.sh" pushes
# them out of buildx, which does not ask that question.
#
# Every failure is retried, not only that one: what a registry says when it is
# having a bad moment is not a list worth keeping. A push that can never work
# (no permission, no such image) costs the delays below and still fails.
#
# A push that hangs is one that failed, too. On 2026-12-27 every layer of the
# dev container for 0.10.151 had arrived, and "docker push" then said nothing
# for seven minutes, until the job was cancelled, so that release had no dev
# container image. A push takes one to three minutes.
#
#   PC_PUSH_TIMEOUT  optional. The seconds one attempt may take. Not applied
#                    where there is no "timeout" command, as on macOS.
#   PC_PUSH_DELAYS   optional. The seconds to wait before each further attempt,
#                    space separated, so also how many there are.
#
set -eu

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
  echo "usage: $0 <image>:<tag>" >&2
  exit 2
fi

image="$1"
attempt=1
status=0

push() {
  if command -v timeout >/dev/null 2>&1; then
    timeout --kill-after=10 "${PC_PUSH_TIMEOUT:-300}" docker push "${image}"
  else
    docker push "${image}"
  fi
}

push || status=$?

for delay in ${PC_PUSH_DELAYS-5 5 10 10 20 20 30 30}; do
  if [ "${status}" -eq 0 ]; then
    break
  fi
  echo "::warning::Attempt ${attempt} to push ${image} failed (${status}). Trying again in ${delay}s."
  sleep "${delay}"
  attempt=$((attempt + 1))
  status=0
  push || status=$?
done

if [ "${status}" -ne 0 ]; then
  echo "::error::Could not push ${image} in ${attempt} attempts." >&2
fi
exit "${status}"
