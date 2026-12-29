#!/usr/bin/env bash
#
# Copies the shared part of the print service plugins into every package beside
# it, and into every directory named on the command line (the checkout of a
# package that has a repository of its own already), and writes the digest each
# package's tests hold its copy to.
#
#   incubator/_shared_print/copy.sh ../partcad-x3d ../partcad-3dapi
#
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

targets=()
for package in "${here}"/../partcad-x3d "${here}"/../partcad-3dapi; do
	[ -d "${package}" ] && targets+=("$(cd "${package}" && pwd)")
done
for package in "$@"; do
	targets+=("$(cd "${package}" && pwd)")
done

for package in "${targets[@]}"; do
	for file in printing.py conftest.py test_printing.py; do
		cp "${here}/${file}" "${package}/${file}"
	done
	# sha256sum is GNU coreutils; macOS has shasum. Both write "<digest>  <file>".
	if command -v sha256sum >/dev/null 2>&1; then
		(cd "${package}" && sha256sum printing.py >printing.sha256)
	else
		(cd "${package}" && shasum -a 256 printing.py >printing.sha256)
	fi
	echo "$(basename "${package}"): $(cut -c1-12 "${package}/printing.sha256")"
done
