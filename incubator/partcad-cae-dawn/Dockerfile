# The runtime the warpage analysis runs best in: PartCAD's Python base image with
# Dawn in it, which pip cannot install.
#
# amd64 only, because Dawn is distributed for 64-bit x86 Linux only, and on a
# Python whose base image is Debian 13: Dawn needs glibc 2.38.
ARG PYTHON_VERSION=3.13
ARG ARCH=amd64
FROM ghcr.io/partcad/partcad-container-python:py${PYTHON_VERSION}-${ARCH}

LABEL partcad.image="1"
LABEL org.opencontainers.image.source="https://github.com/partcad/partcad-cae-dawn"

USER root

# Dawn, by the tag of its release: its branches ('latest', 'main') are rewritten
# by every release, so neither names one. The tag is held to the commit it was
# when this was written. Its program finds its libraries in '../lib', so the two
# stay together, and its licenses stay with them. Its documentation and examples
# are left out. The packages are not pinned to a version, as in the base image's
# own Dockerfile: Debian drops a version from its mirrors once it has a newer one.
# hadolint ignore=DL3008
RUN set -eu; \
    DAWN_VERSION=2026.12; \
    DAWN_COMMIT=ebf59fc7d178d092700a2c4bb9ce141f0028ae82; \
    apt-get update; \
    apt-get install --yes --no-install-recommends ca-certificates git; \
    git clone --quiet --depth 1 --branch "${DAWN_VERSION}" https://github.com/jjcremmers/dawn.git /tmp/dawn; \
    test "$(git -C /tmp/dawn rev-parse HEAD)" = "${DAWN_COMMIT}" \
      || { echo "Dawn ${DAWN_VERSION} is no longer the release this was written for" >&2; exit 1; }; \
    mkdir -p /opt/dawn; \
    cp -r /tmp/dawn/bin /tmp/dawn/lib /tmp/dawn/licenses /tmp/dawn/LICENSE /tmp/dawn/LICENSE_RELEASE.md \
      /tmp/dawn/THIRD_PARTY_NOTICES.md /opt/dawn/; \
    rm -rf /tmp/dawn; \
    apt-get purge --yes --auto-remove git; \
    rm -rf /var/lib/apt/lists/*

# Where the script looks even when PATH says nothing: not a symlink, which would
# have the program look for its libraries beside the link.
ENV PARTCAD_DAWN=/opt/dawn/bin/dawn

COPY verify_image.py /tmp/verify_image.py
RUN python3 /pc/verify.py \
  && python3 /tmp/verify_image.py \
  && rm /tmp/verify_image.py

USER pc
