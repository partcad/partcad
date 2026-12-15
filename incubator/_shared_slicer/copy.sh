#!/usr/bin/env bash
#
# Copies the shared part of the slicer route packages into every directory named
# on the command line -- the checkout of each package's repository -- and writes
# the digest each package's tests hold its copy to.
#
#   incubator/_shared_slicer/copy.sh ../partcad-prusa ../partcad-cura ../partcad-orca
#
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

targets=()
for package in "$@"; do
	targets+=("$(cd "${package}" && pwd)")
done

for package in "${targets[@]}"; do
	for file in slicer.py conftest.py test_slicer.py; do
		cp "${here}/${file}" "${package}/${file}"
	done
	# sha256sum is GNU coreutils; macOS has shasum. Both write "<digest>  <file>".
	if command -v sha256sum >/dev/null 2>&1; then
		(cd "${package}" && sha256sum slicer.py >slicer.sha256)
	else
		(cd "${package}" && shasum -a 256 slicer.py >slicer.sha256)
	fi
	echo "$(basename "${package}"): $(cut -c1-12 "${package}/slicer.sha256")"
done
