#!/bin/sh
#
# The tag this package's image is published and pinned under: a hash of what it
# is built from, not a version. A tag is then never published twice, and a pin
# in `partcad.yaml` keeps meaning what it meant when the image is next edited.
#
# Run it after changing the Dockerfile, and put what it prints into
# `partcad.yaml`; a test fails while the two differ.
set -eu

cd "$(dirname "$0")"

PYTHON_VERSION="${PYTHON_VERSION:-3.11}"

# sha256sum on Linux, shasum on macOS, which does not ship the former.
if command -v sha256sum >/dev/null 2>&1; then
    SUM="sha256sum"
elif command -v shasum >/dev/null 2>&1; then
    SUM="shasum -a 256"
else
    echo "image-tag.sh needs sha256sum or shasum" >&2
    exit 1
fi

{ echo "python ${PYTHON_VERSION}"; cat Dockerfile; } | ${SUM} | cut -c1-12
