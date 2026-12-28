FROM mcr.microsoft.com/devcontainers/base:bookworm

ARG IMAGE_VERSION=0.10.160

# https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#labelling-container-images
# https://github.com/opencontainers/image-spec/blob/main/annotations.md
LABEL org.opencontainers.image.source "https://github.com/partcad/partcad.git"
LABEL org.opencontainers.image.description "PartCAD: Development Environment [base:bookworm]"
LABEL org.opencontainers.image.version ${IMAGE_VERSION}
LABEL org.opencontainers.image.licenses "Apache 2.0"
LABEL org.opencontainers.image.documentation "https://partcad.readthedocs.io"

# Set environment variables here (before any RUN commands) to keep them cached.
# DISPLAY is not one of them: devcontainer.json passes the host's on, with its
# X sockets. A display baked in here was one nothing served, and `pc ide open`
# sent every containerised application to it.
# TODO: Find a way to use ARG $USER_ID
# https://code.visualstudio.com/remote/advancedcontainers/add-nonroot-user#_creating-a-nonroot-user
ENV XDG_RUNTIME_DIR=/run/user/1000
ENV DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus

# COPY file here
COPY --from=ghcr.io/hadolint/hadolint:v2.12.1-beta-debian /bin/hadolint /usr/local/bin/hadolint
# hadolint ignore=DL3007,DL3008,DL3015
COPY --from=ghcr.io/ankitpokhrel/jira-cli:latest /bin/jira /usr/local/bin/jira

SHELL ["/bin/bash", "-c"]

# TODO(clairbee): merge RUN commands even more? any way to reliably cache docker layes in CI?

# Install app APT packages here
# hadolint ignore=DL3004,DL3008
RUN apt-get update -y \
  && apt-get install --no-install-recommends -y \
  # Python 3.10 requirements
  libgdbm-compat-dev \
  # PartCAD VSCode Extension requirements
  nodejs npm \
  # PartCAD VSCode Extension: bundled Python wheels: pillow
  libtiff5-dev libjpeg62-turbo-dev libopenjp2-7-dev zlib1g-dev \
  libfreetype6-dev liblcms2-dev libwebp-dev tcl8.6-dev tk8.6-dev \
  python3-tk libharfbuzz-dev libfribidi-dev libxcb1-dev \
  # PartCAD VSCode Extension: testing
  libatk1.0-0 libatk-bridge2.0-0 libgtk3.0-cil-dev \
  # PartCAD mandatory requirements
  pkg-config \
  libcairo2-dev \
  python3-dev \
  # PartCAD optional requirements
  openscad \
  pypy3 \
  pypy3-dev \
  # Docker socket forwarding (docker-socket-start.sh) and troubleshooting tools
  socat inetutils-telnet inetutils-ping \
  # Development tools
  file xxd \
  bash-completion \
  cmake \
  graphviz \
  libsm6 \
  libxext6 \
  ripgrep \
  shellcheck \
  time \
  moreutils \
  # xvfb requirements
  libnss3 \
  libatk1.0-0 \
  libatk-bridge2.0-0 \
  libcups2 \
  libdrm2 \
  libgtk-3-0 \
  libgbm1 \
  libasound2 \
  # xvfb requirements
  xvfb \
  # xvfb related, but possible excessive
  libxext6 \
  libx11-xcb1 \
  libxcb-icccm4 \
  libxcb-image0 \
  libxcb-keysyms1 \
  libxcb-randr0 \
  libxcb-render-util0 \
  libxcb-xinerama0 \
  libxcb-xkb1 \
  && rm -rf /var/lib/apt/lists/*

# TODO(clairbee): install Miniforge securely
# TODO(clairbee): install nvm securely
# TODO: @alexanderilyin: error libmamba Could not open lockfile '/home/vscode/miniforge3/pkgs/cache/cache.lock' \
# TODO: @alexanderilyin: Run `mamba init`

# Every download is asked for again when it fails, and "--fail" is what makes an
# error page a failure: without it, 0.10.142 ran one as the Miniforge installer
# and had no dev container image. An installer is written to a file rather than
# piped into a shell, which would have run half of it before a retry.
# hadolint ignore=DL3004,SC1091
RUN fetch() { curl --fail --silent --show-error --location --retry 5 --retry-delay 5 --retry-all-errors --output "$2" "$1"; } \
  && again() { "$@" || { sleep 10; "$@"; } || { sleep 30; "$@"; }; } \
  && fetch "https://github.com/conda-forge/miniforge/releases/download/26.3.2-3/Miniforge3-$(uname)-$(uname -m).sh" /tmp/miniforge.sh \
  && sudo -u vscode bash /tmp/miniforge.sh -b -p /home/vscode/miniforge3 \
  && sudo -u vscode /home/vscode/miniforge3/condabin/conda init \
  && again sudo -u vscode /home/vscode/miniforge3/condabin/conda install -y python=3.10.20 \
  # && sudo -u vscode /home/vscode/miniforge3/condabin/conda config --set auto_activate_base true \
  && again sudo -u vscode /home/vscode/miniforge3/condabin/conda run python -m pip install poetry pre-commit actionlint-py \
  \
  && fetch https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.3/install.sh /tmp/nvm-install.sh \
  && again sudo -u vscode bash /tmp/nvm-install.sh \
  && again sudo -u vscode bash -c "(export NVM_DIR=/home/vscode/.nvm && source /home/vscode/.nvm/nvm.sh && nvm install 22 && nvm use 22 && nvm alias default 22)" \
  && rm -f /tmp/miniforge.sh /tmp/nvm-install.sh

# TODO(clairbee): install Node in the following way?
# RUN \
#   curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
#   && apt-get install -y nodejs

# The Docker CLI, for driving the host's daemon from inside this container --
# see .devcontainer/docker-socket-start.sh, which is what puts the daemon
# within reach. It comes from Docker's own repository rather than Debian's:
# `docker.io` on bookworm is 20.10, and its API version 1.41 is below the 1.44
# that Docker Engine 29 accepts, so it can talk to a current daemon at all.
# Buildx comes along because `docker build` is the modern CLI's front end to it
# (tools/containers/kicad/README.md builds the KiCad sandbox image that way).
ARG DOCKER_CLI_VERSION=5:29.7.2-1~debian.12~bookworm
ARG DOCKER_BUILDX_VERSION=0.36.1-1~debian.12~bookworm
RUN install -m 0755 -d /etc/apt/keyrings \
  && curl -fsSL --retry 5 --retry-delay 5 --retry-all-errors https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
  && chmod a+r /etc/apt/keyrings/docker.asc \
  && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" \
  >/etc/apt/sources.list.d/docker.list \
  && apt-get update -y \
  && apt-get install --no-install-recommends -y \
  "docker-ce-cli=${DOCKER_CLI_VERSION}" \
  "docker-buildx-plugin=${DOCKER_BUILDX_VERSION}" \
  && rm -rf /var/lib/apt/lists/*

# TODO(clairbee): fix the scripts that led to the wrong permissions instead of chmod
# COPY rather than `RUN --mount=type=bind`: the latter is the only instruction
# in this file that BuildKit is required for, and requiring it means the image
# cannot be built by a plain `docker build` on a machine without the buildx
# plugin. The two scripts are ~4 KB and the RUN below deletes them again.
# hadolint ignore=DL3004
COPY ./docker-build-bootstrap.sh ./docker-build-dbus.sh /tmp/
RUN /tmp/docker-build-bootstrap.sh \
  && /tmp/docker-build-dbus.sh \
  && rm -f /tmp/docker-build-bootstrap.sh /tmp/docker-build-dbus.sh
