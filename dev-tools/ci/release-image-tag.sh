#!/bin/sh
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Point a moving image tag at a release's, in the registry, once the release's is there.
#
#     dev-tools/ci/release-image-tag.sh <image>:py3.12-arm64 <image>:0.10.152-py3.12-arm64
#
# "main" is moved to the version bump on "devel", and the run of that bump is
# what publishes the second tag. It takes three quarters of an hour, so a
# release made in the meantime asks for an image that is still being built. On
# 2026-12-27 that left 0.10.152 with its last three moving tags on the release
# before, two minutes before "devel" had published them all. So an image that
# is not there yet is waited for; one that never comes still fails the job.
#
#   PC_IMAGE_WAIT  optional. The seconds to wait for the release's tag.
#   PC_IMAGE_POLL  optional. The seconds between two looks at the registry.
#
set -eu

if [ "$#" -ne 2 ] || [ -z "$1" ] || [ -z "$2" ]; then
  echo "usage: $0 <moving image>:<tag> <release's image>:<tag>" >&2
  exit 2
fi

moving="$1"
release="$2"
wait="${PC_IMAGE_WAIT:-3600}"
poll="${PC_IMAGE_POLL:-30}"
deadline=$(($(date +%s) + wait))
said=""

# Any failure to look is taken as "not there yet": a registry having a bad
# moment is worth another look too, and the last one's reason is printed.
until reason=$(docker buildx imagetools inspect "${release}" 2>&1 >/dev/null); do
  if [ "$(date +%s)" -ge "${deadline}" ]; then
    echo "::error::${release} is not in the registry after ${wait}s: ${reason}" >&2
    echo "The run of the version bump on 'devel' publishes it: see whether that run failed." >&2
    exit 1
  fi
  if [ -z "${said}" ]; then
    echo "Waiting up to ${wait}s for ${release}, which the version bump on 'devel' publishes: ${reason}"
    said=yes
  fi
  sleep "${poll}"
done

docker buildx imagetools create --tag "${moving}" "${release}"
