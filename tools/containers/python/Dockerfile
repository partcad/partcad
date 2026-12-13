# The runtime the `docker` Python sandbox is built in, and the image a plugin
# that needs something pip cannot install builds `FROM`.
#
# It carries an interpreter and the service that runs commands in it, and
# deliberately nothing else. The CAD stack is NOT baked in: PartCAD creates a
# virtual environment in a directory it mounts and installs into that, so what a
# package renders against is the package's own `pythonRequirements` at the
# version it asked for, not whatever was frozen into an image months ago. An
# image that carried the stack would also have to be rebuilt for every change to
# it, and would be a gigabyte before anybody added anything.
#
# Neither are PartCAD's own wrapper scripts, for a different reason: an image is
# built once and used for releases afterwards, so a wrapper baked in here would
# be run against a later release's protocol. They are mounted instead -- see
# "Why the wrappers are mounted and not baked in" in the README.
#
# What that leaves here is the floor under every derived image, which is why it
# is `python:*-slim` and not a dev container: the `docker` sandbox is the default
# where a container runtime answers, and a default that costs more to provision
# than conda does is one people turn off.
#
# See `tools/containers/README.md` for the contract this promises and a derived
# image inherits.
ARG PYTHON_VERSION=3.11

# A wheel for `pycairo`, built here and thrown away with this stage.
#
# PNG and JPEG renders go through reportlab's `renderPM`, whose only backend now
# is `rlPyCairo` -> `pycairo` -> cairo. `rlPyCairo` is pure Python; `pycairo` is
# a C extension that publishes **no Linux wheel**, so pip has to compile it
# against a system cairo -- and a sandbox provisioned in the final image would
# find neither the headers nor a compiler, and every PNG in a container failed
# with "cannot import desired renderPM backend rlPyCairo".
#
# The conda sandbox has the same problem and solves it by taking `pycairo` from
# conda-forge, which ships cairo with it (see `runtime_python_conda.py`). The
# equivalent here is to build the wheel once, in a stage that keeps the
# toolchain, and carry only the wheel into the image -- which is what the README
# asks for: "prefer a wheel to a toolchain". The toolchain is ~200 MB and this
# image is the floor under every derived one.
FROM python:${PYTHON_VERSION}-slim AS pycairo-wheel
# DL3008 asks for `=<version>` on each package. This Dockerfile is built for
# every supported Python, and those base images span two Debian releases
# (bookworm for the older ones, trixie for the newer), so there is no one
# version string that exists in both archives -- a pinned one would 404 the
# fetch on whichever half of the matrix it was not written for. The same reason
# the runtime stage below carries this, and the reason `.devcontainer/Dockerfile`
# does. `tools/containers/kicad/Dockerfile` can pin because it is built `FROM`
# one fixed image.
# hadolint ignore=DL3008
RUN apt-get update \
  && apt-get install --yes --no-install-recommends build-essential libcairo2-dev pkg-config \
  && rm -rf /var/lib/apt/lists/*
# Deliberately unpinned: what has to match is whatever `rlPyCairo` asks for at
# sandbox-provision time, and a version fixed here that stopped satisfying it
# would be a wheel pip ignores -- back to compiling, in an image with no
# compiler. `--no-deps` keeps it to the one extension that needs building.
#
# Pillow beside it, which every sandbox in a container installs into its base
# (see `EXTRA_BASE_REQUIREMENTS` in `runtime_python_remote.py`): what decodes an
# image that is not a PNG -- a JPEG metallic-roughness image a 3MF export
# splits, a texture a shaded picture draws. The environment is not this image's
# interpreter (see the top of this file), so it is carried the way `pycairo` is,
# as a wheel pip finds here rather than downloads, for this image's interpreter
# and architecture. Pinned, unlike `pycairo`: it has to be the very version
# `sandbox_versions.PILLOW` asks for, and a test holds the two together. One
# `RUN` for both, as hadolint asks of consecutive ones (DL3059).
#
# Not above `sandbox_versions.MAX_PYTHON_VERSION_CAD` (the "3, 14" below, which
# a test holds to it): the pin has no wheel there, and no sandbox there is given
# Pillow, because a sandbox above the ceiling carries neither the CAD stack nor
# these extras (`sandbox_base_requirements` in `runtime_python.py`). The image
# of such a Python is a sandbox for a plugin, a simulation or a check.
# hadolint ignore=DL3013
RUN pip wheel --no-deps --wheel-dir /wheels pycairo \
  && if python3 -c 'import sys; sys.exit(sys.version_info[:2] > (3, 14))'; then \
       pip download --no-deps --only-binary=:all: --dest /wheels pillow==12.2.0; \
     fi

FROM python:${PYTHON_VERSION}-slim AS runtime

# Repeated because an ARG before FROM is out of scope after it.
ARG PYTHON_VERSION=3.11
ARG PARTCAD_VERSION=dev

# What `pc system prune` recognises. Without these an image cannot be told from
# the rest of what a machine has installed, and cleaning up after ourselves would
# mean deleting somebody else's images. Third-party images are asked to carry
# them too; see the README.
LABEL partcad.image="1"
LABEL partcad.version="${PARTCAD_VERSION}"
LABEL partcad.python="${PYTHON_VERSION}"

ENV DEBIAN_FRONTEND=noninteractive

# The `lib*` names are what an OpenCASCADE wheel dlopen()s and does not bundle:
# OCCT is a visualization toolkit as much as a modelling one, so it links GL, X
# and fontconfig even where nothing is ever drawn. They are named here rather
# than left to chance because the failure without them is an ImportError deep
# inside a sandbox rather than a missing package a user could act on -- and
# every CAD sandbox PartCAD builds installs OCP, so this is not a niche case.
#
# `libcairo2` is what the `pycairo` wheel built in the stage above links against
# at run time. The `-dev` package it was compiled with stayed in that stage;
# this is the library itself, about a megabyte.
#
# `git` is here because a package may name a dependency by repository, and pip
# shells out to it.
#
# glib is asked for twice because it is named differently on the two Debian
# releases this matrix spans: the images for the older Python versions are built
# on bookworm, the newer ones on trixie, and trixie's 64-bit `time_t` transition
# renamed the package to `libglib2.0-0t64`. Asking for the new name and falling
# back is what lets one Dockerfile serve every version, rather than a
# conditional on a base image that will move again.
#
# And the same split is why nothing here is version-pinned; see DL3008 above.
# hadolint ignore=DL3008
RUN apt-get update \
  && apt-get install --yes --no-install-recommends \
    ca-certificates \
    git \
    libgl1 \
    libglu1-mesa \
    libgomp1 \
    libfontconfig1 \
    libfreetype6 \
    libice6 \
    libsm6 \
    libx11-6 \
    libxext6 \
    libxrender1 \
    libcairo2 \
  && (apt-get install --yes --no-install-recommends libglib2.0-0t64 \
      || apt-get install --yes --no-install-recommends libglib2.0-0) \
  && rm -rf /var/lib/apt/lists/*

# Not root. What the sandbox writes goes into mounted directories and has to
# stay usable outside the container -- and on Linux PartCAD runs the container
# as the host's own uid, which needs a home directory that is not `/root`.
RUN useradd --create-home --uid 1000 --shell /bin/bash pc

# Writable by whichever uid ends up running here, not only by `pc`. PartCAD
# runs the container as the *host's* uid on Linux, and that is 1000 on one
# laptop and 501 on the next; a state directory only `pc` can write is a
# sandbox that fails for everybody else. Sticky, so one uid cannot remove
# another's files.
RUN mkdir -p /dot-partcad && chown pc:pc /dot-partcad && chmod 1777 /dot-partcad
ENV PC_INTERNAL_STATE_DIR=/dot-partcad

# Where pip looks before it goes to an index. It only *adds* a source, so
# nothing else resolves differently -- but a sandbox asking for `rlPyCairo`
# finds the `pycairo` it needs already built for this image's interpreter and
# architecture, instead of trying to compile it and failing.
COPY --from=pycairo-wheel /wheels /opt/pc-wheels
ENV PIP_FIND_LINKS=/opt/pc-wheels

WORKDIR /pc
COPY _common/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY _common/pc-container-json-rpc.py ./

# cadmpeg, the converter PartCAD reads native CAD files with -- the `fcstd`,
# `f3d`, `sldprt`, `iges` ... part types and the `f3d` and `pvz` assemblies. It
# is a native program, so a sandbox cannot pip-install it, and without it every
# container that reads such a file downloads it into its cache first: once per
# container, and not at all in one with no network.
#
# Installed by the very file that pins it, so the release, the checksum it is
# verified against and the download are PartCAD's own rather than a second
# spelling of them here. `_common/cadmpeg_tool.py` is a byte-for-byte copy of
# `src/partcad/builtin/import/cadmpeg_tool.py`, because a build cannot reach
# outside this context, and a test fails when the two differ -- which is also
# what makes a new pin a change under `tools/containers/`, and so an image
# rebuilt with it. PartCAD uses the copy on `PATH` only when it is the release it
# pins, so an image of another release falls back to the download rather than
# reading files into other geometry under the same cache key.
#
# Linked against glibc 2.35, which both Debian releases this matrix spans have.
COPY _common/cadmpeg_tool.py ./
RUN python3 cadmpeg_tool.py /usr/local/bin && rm cadmpeg_tool.py && cadmpeg --version

# What a caller may run. The whole of the RPC service's isolation, and per-image
# on purpose: a caller names a command and the image decides whether it exists.
# A derived image adding a native tool of its own adds it here.
#
# It does not gate the `docker` sandbox, which reaches the interpreter through
# `docker exec` -- that is PartCAD running a command on its own machine, in a
# container it started, and there is no boundary there to enforce.
ENV PC_CONTAINER_ALLOWED_COMMANDS='{"python": "/usr/local/bin/python3"}'

# Kept in the image rather than removed after the build, unlike the check the
# CalculiX runtime runs: a derived image is supposed to run this to find out it
# broke the contract, and it cannot do that if the build that produced its base
# deleted it.
COPY python/verify.py ./verify.py
RUN python3 verify.py

EXPOSE 5000

USER pc
CMD ["python3", "pc-container-json-rpc.py"]


# The GStreamer flavour: this image, with what the video file types of
# '//builtin/render' encode with. They name it as their 'dockerImage', so a
# machine rendering in the 'docker' sandbox renders a video here, and nothing
# else ever pulls it.
#
# A stage of this Dockerfile rather than an image built 'FROM' a published tag,
# because it is this image plus a layer: one build, one cache, and no question
# of which base tag a branch's flavour was built on. It is built for the
# default Python version alone ('sandbox_versions.DEFAULT_PYTHON_VERSION'),
# which is the only one '//builtin/render' runs in, and tagged
# '<release>-py<version>-gstreamer' -- see 'dev-tools/ci/build-sandbox-image.sh'
# and "Build the Python sandbox images" in '.github/workflows/test.yml'.
#
# The plugin sets are what 'video_encode.CONTAINERS' writes: 'good' for MP4,
# QuickTime, Matroska, WebM, AVI, VP8/VP9 and the logo overlay, 'ugly' for
# x264, 'bad' for the ASF muxer, 'libav' for AAC and Windows Media, 'x' for the
# Pango text overlay, and 'base-apps' for 'gst-discoverer-1.0', which reads back
# where an appended video's turn stopped. And a font for the text to be set in.
FROM runtime AS gstreamer

USER root
# hadolint ignore=DL3008
RUN apt-get update \
  && apt-get install --yes --no-install-recommends \
    fonts-dejavu-core \
    gstreamer1.0-libav \
    gstreamer1.0-plugins-bad \
    gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-base-apps \
    gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-ugly \
    gstreamer1.0-tools \
    gstreamer1.0-x \
  && rm -rf /var/lib/apt/lists/*

LABEL partcad.flavor="gstreamer"

# The elements a video is written with, asked for by name: a Debian release
# that moves one of them to another package is a build that fails here rather
# than a video that fails in a sandbox.
RUN for element in x264enc vp9enc theoraenc avenc_wmv2 avenc_aac opusenc vorbisenc lamemp3enc \
      mp4mux qtmux matroskamux webmmux avimux asfmux oggmux \
      textoverlay gdkpixbufoverlay subparse rawvideoparse tcpclientsrc concat taginject; do \
      gst-inspect-1.0 --exists "${element}" || { echo "missing GStreamer element: ${element}"; exit 1; }; \
    done \
  && command -v gst-discoverer-1.0
RUN python3 verify.py

USER pc


# The default target is the plain image, and has to be last: a build that names
# no '--target' builds the last stage, and every build of this Dockerfile but
# the flavour's names none.
FROM runtime
