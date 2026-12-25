#!/usr/bin/env bash
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# The Helm chart of the PartCAD server, "server/helm/partcad-server", packaged and, with
# PC_PUSH=true, pushed to oci://ghcr.io/partcad/charts/partcad-server. "publish-chart" in
# deploy.yml runs it: without the push on a version tag, where that is a rehearsal, and with it
# on "main", after the image the chart installs.
#
# Never twice, as for the image: a version somebody has installed is left as it is, so a re-run
# of a release finds its work done and stops. "Not found" is the one answer of the registry's
# that means "push it": anything else fails here, rather than pushing over a chart that a refused
# or timed-out question could not see.
set -euo pipefail

VERSION="${1:?the release}"
REPOSITORY="${PC_CHART_REPOSITORY:-ghcr.io/partcad/charts}"
CHART="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/server/helm/partcad-server"
REF="${REPOSITORY}/partcad-server"

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT

helm lint --strict "${CHART}" --values "${CHART}/ci/default-values.yaml"
helm package "${CHART}" --destination "${work}"
# Both numbers in Chart.yaml are bump-my-version's to write, and this is where a mismatch would
# be published for good.
if [ ! -f "${work}/partcad-server-${VERSION}.tgz" ]; then
  echo "::error::the chart is of $(ls "${work}"), and this release is ${VERSION}" >&2
  exit 1
fi
if [ "$(helm show chart "${CHART}" | sed -n 's/^appVersion: *//p' | tr -d '"')" != "${VERSION}" ]; then
  echo "::error::the chart installs another release than ${VERSION}" >&2
  exit 1
fi
if [ "${PC_PUSH:-}" != "true" ]; then
  echo "Packaged, and not pushed."
  exit 0
fi

if said="$(helm show chart "oci://${REF}" --version "${VERSION}" 2>&1)"; then
  echo "::notice::${REF}:${VERSION} is published already, and is left as it is."
elif [[ "${said}" == *"${REF}:${VERSION}: not found"* ]]; then
  helm push "${work}/partcad-server-${VERSION}.tgz" "oci://${REPOSITORY}"
else
  echo "::error::whether ${REF}:${VERSION} is published cannot be told: ${said}" >&2
  exit 1
fi

# As somebody without credentials asks, because that is who it is for. A package GHCR has never
# seen before is created private, and nothing about the push says so.
if ! HELM_REGISTRY_CONFIG="${work}/nobody.json" DOCKER_CONFIG="${work}" \
  helm show chart "oci://${REF}" --version "${VERSION}" >/dev/null; then
  echo "::error::${REF}:${VERSION} cannot be pulled by anybody: is its package on GHCR public?" >&2
  exit 1
fi
