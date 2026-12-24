# The runtime the part type runs best in: PartCAD's Python base image with UpPart
# in it, which pip cannot install and which publishes no build to download.
#
# It does not carry this package's script: PartCAD mounts the package as it runs
# it, so a newer version of the package is not held to what was baked in here.
ARG PYTHON_VERSION=3.11
ARG ARCH=amd64

# On Debian 12, the oldest the base images are on: a program built against its
# glibc runs on all of them.
FROM rust:1.97-bookworm AS build

# UpPart has no releases, so what is pinned is a commit. Twin of UPPART_REV in
# 'partdown_part.py': a test holds the two together.
ARG UPPART_REV=ae36e5355917d935195341b9d9c9820191a03b41

RUN git clone --quiet https://github.com/pzfreo/uppart.git /src \
  && git -C /src checkout --quiet "${UPPART_REV}" \
  && cargo build --manifest-path /src/Cargo.toml --release --locked \
  && strip /src/target/release/uppart

# UpPart's licence and those of everything it was built with are kept beside it,
# in a directory for each crate.
RUN mkdir -p /out/licenses/uppart \
  && cp /src/LICENSE /out/licenses/uppart/ \
  && find /usr/local/cargo/registry/src -mindepth 3 -maxdepth 3 -type f \
    \( -iname 'LICEN[CS]E*' -o -iname 'COPYING*' -o -iname 'NOTICE*' \) \
    -exec sh -c 'for f; do d="/out/licenses/$(basename "$(dirname "$f")")"; mkdir -p "$d"; cp "$f" "$d/"; done' sh {} +

FROM ghcr.io/partcad/partcad-container-python:py${PYTHON_VERSION}-${ARCH}

LABEL partcad.image="1"
LABEL org.opencontainers.image.source="https://github.com/partcad/partcad-uppart"

USER root

COPY --from=build /src/target/release/uppart /usr/local/bin/uppart
COPY --from=build /out/licenses /usr/local/share/licenses/uppart
ENV PARTCAD_UPPART=/usr/local/bin/uppart

# The base image's own check of what PartCAD needs of it, and that UpPart starts
# here and builds: a design of its own, whose size is known.
RUN python3 /pc/verify.py \
  && uppart example blank > /tmp/blank.part \
  && uppart info /tmp/blank.part --json > /tmp/blank.json \
  && grep -q '"volume_mm3":2368\.0' /tmp/blank.json \
  && rm /tmp/blank.part /tmp/blank.json

USER pc
