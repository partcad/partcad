#!/bin/sh
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Leave the local Docker daemon with all that starting the dev container needs:
# the image ".devcontainer/devcontainer.json" pins, whether or not the registry
# has it, and what that file's features add to it.
#
#     dev-tools/ci/prepare-devcontainer.sh ghcr.io/partcad/partcad-devcontainer:0.10.151-my_branch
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
# The features are built by "devcontainers/ci" too, in every job and once per
# job, and they download: the "node" one, which "typescript" brings, pipes nvm's
# installer into a shell without asking whether it got one, and an error page of
# GitHub's ended "Run: behave" of 0.10.151 that way. The code is not ours and the
# action tries once. So they are built here first, as often as it takes, and the
# action finds every layer in the cache.
#
#   PC_BUILD_DELAYS  optional. The same as PC_PULL_DELAYS, for the features.
#   PC_PULL_DELAYS   optional. The seconds to wait before each further attempt
#                    at a pull, space separated, so also how many there are.
#   PC_PULL_TIMEOUT  optional. The seconds one attempt may take.
#   PC_PULL_BUDGET   optional. The seconds all the pulls may take together, so
#                    that a registry that hangs leaves the job time to build.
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

deadline=$(($(date +%s) + ${PC_PULL_BUDGET:-420}))

# Pull "$1", until the deadline. An image the registry says it does not have is not asked for again;
# any other failure is.
pull() {
  for delay in ${PC_PULL_DELAYS-5 15 30} last; do
    limit=$((deadline - $(date +%s)))
    if [ "${limit}" -le 0 ]; then
      echo "Out of time to pull $1."
      return 1
    elif [ "${limit}" -gt "${PC_PULL_TIMEOUT:-240}" ]; then
      limit="${PC_PULL_TIMEOUT:-240}"
    fi
    if timeout --kill-after=10 "${limit}" docker pull "$1" >"${output}" 2>&1; then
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
elif [ "${own}" != "${pinned}" ] && pull "${own}"; then
  echo "::warning::${pinned} is not to be had. Using ${own}, which this run built, in its place."
  docker tag "${own}" "${pinned}"
else
  echo "::warning::Neither ${pinned} nor ${own} is to be had. Building the dev container here."
  docker build --tag "${pinned}" "${root}/.devcontainer"
fi

for delay in ${PC_BUILD_DELAYS-10 30 60} last; do
  if npx --yes @devcontainers/cli build --workspace-folder "${root}"; then
    exit 0
  fi
  if [ "${delay}" != last ]; then
    echo "::warning::Could not build the dev container's features. Trying again in ${delay}s."
    sleep "${delay}"
  fi
done
echo "::error::Could not build the dev container's features." >&2
exit 1
