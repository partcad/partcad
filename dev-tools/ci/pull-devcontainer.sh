#!/bin/sh
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Put the image ".devcontainer/devcontainer.json" pins into the local Docker
# daemon, whether or not the registry has it.
#
#     dev-tools/ci/pull-devcontainer.sh ghcr.io/partcad/partcad-devcontainer:0.10.151-my_branch
#
# The argument is the image this run built itself ("Build: Dev Container").
#
# The pinned image is the release's, and one job of one run publishes it: the
# "CI-Dev" run of the version bump. When that job failed (0.10.142, on a
# download) or its push hung (0.10.151), the release had no dev container image,
# and every job that starts the dev container failed on every branch holding that
# version. Retrying makes that rarer; not needing the image is what ends it.
#
# So, in order: the pinned image; the one this run built, under the pinned name;
# and, where this run could not publish what it built -- a pull request from a
# fork -- one built here from the same Dockerfile. The dev container's CLI looks
# for the image locally before it asks the registry, so whichever it was is what
# it starts.
#
#   PC_PULL_DELAYS   optional. The seconds to wait before each further attempt
#                    at a pull, space separated, so also how many there are.
#   PC_PULL_TIMEOUT  optional. The seconds one attempt may take.
#
set -eu

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
  echo "usage: $0 <the image this run built>" >&2
  exit 2
fi

own="$1"
root="$(cd "$(dirname "$0")/../.." && pwd)"
pinned="$(sed -n 's/^ *"image": *"\([^"]*\)".*/\1/p' "${root}/.devcontainer/devcontainer.json")"
if [ -z "${pinned}" ]; then
  echo "::error::.devcontainer/devcontainer.json names no image." >&2
  exit 1
fi

output="$(mktemp)"
trap 'rm -f "${output}"' EXIT

# Pull "$1". An image the registry says it does not have is not asked for again;
# any other failure is.
pull() {
  for delay in ${PC_PULL_DELAYS-5 15 30} last; do
    if timeout --kill-after=10 "${PC_PULL_TIMEOUT:-240}" docker pull "$1" >"${output}" 2>&1; then
      return 0
    fi
    cat "${output}"
    if grep -qiE "manifest unknown|not found" "${output}" || [ "${delay}" = last ]; then
      return 1
    fi
    echo "Could not pull $1. Trying again in ${delay}s."
    sleep "${delay}"
  done
}

if pull "${pinned}"; then
  echo "Using ${pinned}."
  exit 0
fi

if [ "${own}" != "${pinned}" ] && pull "${own}"; then
  echo "::warning::${pinned} is not to be had. Using ${own}, which this run built, in its place."
  docker tag "${own}" "${pinned}"
  exit 0
fi

echo "::warning::Neither ${pinned} nor ${own} is to be had. Building the dev container here."
docker build --tag "${pinned}" "${root}/.devcontainer"
