# The image 'vmesh' runs in: the MPEG V-DMC reference software (MPEGGroup/mpeg-vdmc-tm),
# built at a pinned commit, and the Python PartCAD's wrapper and this package's script
# run with. Built from this directory: 'docker build -t ghcr.io/partcad/partcad-render-vdmc:tmm-v14.0 .'
#
# The reference software is under a BSD licence, (c) ISO/IEC; it fetches and builds HM
# and other dependencies under their own licences. Every licence text of what goes into
# the binaries is kept beside them, in /opt/vdmc/licenses (README.md).

FROM ubuntu:24.04 AS build

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# v14.0, the commit its tag names: built, not trusted by name.
ARG TMM_COMMIT=ecffe4212e5e956761c4fa14a17c453ae916b0b1

# Ubuntu's packages are not pinned: a version string is one the archive drops as
# soon as a point release replaces it, which would 404 the build; what is pinned
# is the reference software, which is what this image is of.
# hadolint ignore=DL3008
RUN apt-get update \
  && apt-get install --yes --no-install-recommends \
  ca-certificates git cmake g++ make python3 \
  libx11-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev libgl-dev \
  && rm -rf /var/lib/apt/lists/*

# CMake fetches and patches its dependencies as it configures: HM from
# vcgit.hhi.fraunhofer.de, the rest (the metric and its GLFW, UVAtlas, DirectX-Mesh,
# Schroedinger, tinyply...) from github.com and gitlab.com. It applies the patches
# of DirectXMath, DirectX-Mesh, UVAtlas and Draco with 'git am', which makes a
# commit of each and refuses ("Committer identity unknown") where git has no
# identity - and a fresh image has none. This one is the build's, for this stage
# only: nothing it commits leaves it.
ENV GIT_AUTHOR_NAME="partcad-render-vdmc image build" \
    GIT_AUTHOR_EMAIL="image-build@partcad.invalid" \
    GIT_COMMITTER_NAME="partcad-render-vdmc image build" \
    GIT_COMMITTER_EMAIL="image-build@partcad.invalid"
RUN git clone https://github.com/MPEGGroup/mpeg-vdmc-tm.git /src \
  && git -C /src checkout --quiet "${TMM_COMMIT}" \
  && cmake -DCMAKE_BUILD_TYPE=Release -S /src -B /src/build/Release \
  && cmake --build /src/build/Release --parallel "$(nproc)" --target encode decode

# The licence of the reference software and of every dependency its build fetched
# (HM, the metric and its GLFW, UVAtlas, DirectX-Mesh, Schroedinger...), each named
# by where it was: 'mmetric.dependencies.glfw.LICENSE.md'. Four keep theirs in a
# source file instead, which is kept whole: nanoflann, tinyply, libmd5 and
# program-options-lite.
RUN mkdir -p /out/licenses \
  && cp /src/COPYING /out/licenses/mpeg-vdmc-tm.COPYING \
  && found="$(find /src/dependencies -maxdepth 5 -type f \( -iname 'COPYING*' -o -iname 'LICEN[CS]E*' \) -printf '%P\n')" \
  && for f in ${found} nanoflann/nanoflann.hpp tinyply/readme.md libmd5/MD5.h program-options-lite/program_options_lite.h; do \
       cp "/src/dependencies/${f}" "/out/licenses/${f//\//.}"; \
     done

FROM ubuntu:24.04

# What 'vmesh' runs: PartCAD's wrapper and this package's script, in this Python,
# with NumPy; and the encoder and decoder, which need libX11 at run time (the
# metric library they link draws with GLFW). Unpinned, for the reason above.
# hadolint ignore=DL3008
RUN apt-get update \
  && apt-get install --yes --no-install-recommends python3 python3-numpy libx11-6 \
  && rm -rf /var/lib/apt/lists/*

COPY --from=build /src/build/Release/source/app/encode /src/build/Release/source/app/decode /opt/vdmc/bin/
COPY --from=build /out/licenses /opt/vdmc/licenses
ENV PC_VDMC_BIN=/opt/vdmc/bin
