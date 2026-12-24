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

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# UpPart has no releases, so what is pinned is a commit. Twin of UPPART_REV in
# 'partdown_part.py': a test holds the two together.
ARG UPPART_REV=ae36e5355917d935195341b9d9c9820191a03b41

# UpPart's licence and those of everything linked into it are kept beside it,
# each named by the crate it is of.
RUN git clone --quiet https://github.com/pzfreo/uppart.git /src \
  && git -C /src checkout --quiet "${UPPART_REV}" \
  && cargo build --manifest-path /src/Cargo.toml --release --locked \
  && strip /src/target/release/uppart \
  && mkdir -p /out/licenses \
  && cp /src/LICENSE /out/licenses/uppart.LICENSE \
  && cd /usr/local/cargo/registry/src/* \
  && find . -maxdepth 2 -type f \( -iname 'LICEN[CS]E*' -o -iname 'COPYING*' -o -iname 'NOTICE*' \) -printf '%P\n' \
  | while read -r file; do cp "${file}" "/out/licenses/${file//\//.}"; done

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
  && uppart info /tmp/blank.part --json | grep -q '"volume_mm3":2368\.0' \
  && rm /tmp/blank.part

USER pc
