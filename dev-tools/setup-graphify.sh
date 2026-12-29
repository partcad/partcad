#!/usr/bin/env bash
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Install Graphify and build its graph of this checkout: what a coding agent
# looks up symbols, callers and imports in instead of reading whole files. How
# to use it here, and which of its answers not to believe, is in
# `docs/notes/graphify.md`.
#
# Run by `dev-tools/setup-native.sh` and by the dev container as it is created
# (`postCreateCommand`), and by hand to upgrade or to rebuild from nothing:
#
#     ./dev-tools/setup-graphify.sh            # install what is missing, build or update the graph
#     ./dev-tools/setup-graphify.sh --install  # the command alone, no graph
#
# Optional, unlike everything else those two set up: no build, test or commit
# needs it. So both callers go on without it when this fails, and this says why
# it did.
#
# Three things it deliberately does not do:
#
#   * Install into the Poetry environment. Graphify needs a newer Python than
#     PartCAD supports (3.11.5, against 3.10) and brings a dependency tree of
#     its own, which has no business deciding which versions PartCAD is tested
#     with. It gets an environment of its own.
#   * Run `graphify install`. That writes into this repository: a section in
#     `AGENTS.md` (through the `CLAUDE.md` symlink), a skill, and a hook that
#     runs before every search and read an agent does. The part of it that is
#     useful here is in `docs/notes/graphify.md`.
#   * Run `graphify hook install`. Its git hooks rebuild the graph behind every
#     commit and checkout, and it adds a merge driver to `.gitattributes`.
#
set -euo pipefail

cd "$(dirname "$0")/.."

# Pinned: the notes describe what this version gets wrong. Check them against
# the next one before moving it.
GRAPHIFY_VERSION="0.9.137"

# Of the package, which is not called what the command is.
GRAPHIFY_PACKAGE="graphifyy==${GRAPHIFY_VERSION}"

BIN_DIR="${HOME}/.local/bin"
VENV_DIR="${XDG_DATA_HOME:-${HOME}/.local/share}/partcad-dev/graphify"

installed_version() {
  # Nothing, rather than an error, where there is no working graphify.
  { "$1" --version 2>/dev/null || true; } | sed -n 's/^graphify \([0-9][0-9.]*\).*/\1/p' | head -n 1
}

find_graphify() {
  # `~/.local/bin` is where both ways below put it, and is not on every PATH.
  local candidate
  for candidate in "${BIN_DIR}/graphify" "$(command -v graphify || true)"; do
    if [ -n "${candidate}" ] && [ -x "${candidate}" ] \
      && [ "$(installed_version "${candidate}")" = "${GRAPHIFY_VERSION}" ]; then
      echo "${candidate}"
      return 0
    fi
  done
  return 1
}

find_python() {
  # The newest interpreter here that Graphify runs on, if any: 3.11.5 up to, and
  # not including, 3.15.
  local candidate
  for candidate in python3.14 python3.13 python3.12 python3.11 python3; do
    if command -v "${candidate}" >/dev/null 2>&1 \
      && "${candidate}" -c 'import sys, venv, ensurepip; sys.exit(not (3, 11, 5) <= sys.version_info[:3] < (3, 15))' 2>/dev/null; then
      command -v "${candidate}"
      return 0
    fi
  done
  return 1
}

find_conda() {
  local candidate
  for candidate in conda "${HOME}/miniforge3/condabin/conda"; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      command -v "${candidate}"
      return 0
    fi
  done
  return 1
}

install_graphify() {
  if command -v uv >/dev/null 2>&1; then
    # Fetches an interpreter too, where this machine has none that is new enough.
    uv tool install --force --python 3.12 "${GRAPHIFY_PACKAGE}"
    BIN_DIR="$(uv tool dir --bin)"
    return
  fi

  local python="" conda=""
  if ! python="$(find_python)" && ! conda="$(find_conda)"; then
    echo "    Graphify needs Python 3.11.5 to 3.14, and there is no such python3 here," >&2
    echo "    nor a uv or a conda to fetch one with. With any of them on PATH, run" >&2
    echo "    ./dev-tools/setup-graphify.sh" >&2
    return 1
  fi

  rm -rf "${VENV_DIR}"
  mkdir -p "$(dirname "${VENV_DIR}")" "${BIN_DIR}"
  if [ -n "${python}" ]; then
    "${python}" -m venv "${VENV_DIR}"
  else
    # The dev container: its Python is 3.10, and conda is what can get another.
    "${conda}" create --yes --quiet --prefix "${VENV_DIR}" python=3.12 pip
  fi
  "${VENV_DIR}/bin/python" -m pip install --quiet --disable-pip-version-check "${GRAPHIFY_PACKAGE}"
  ln -sf "${VENV_DIR}/bin/graphify" "${BIN_DIR}/graphify"
}

install_ripgrep() {
  # `graphify callers` lists the calls its graph has no edge for, which here is
  # most of them, and finds those with `rg`. Without one it says nothing but a
  # note that it did not look.
  local sudo=""
  if [ "$(id -u)" -ne 0 ]; then
    sudo="sudo"
  fi
  if command -v apt-get >/dev/null 2>&1; then
    ${sudo} apt-get update -qq && ${sudo} apt-get install -y -qq --no-install-recommends ripgrep
  elif command -v brew >/dev/null 2>&1; then
    HOMEBREW_NO_AUTO_UPDATE=1 brew install ripgrep
  else
    return 1
  fi
}

echo "==> Graphify ${GRAPHIFY_VERSION}"
if GRAPHIFY="$(find_graphify)"; then
  echo "    already installed: ${GRAPHIFY}"
else
  install_graphify
  if ! GRAPHIFY="$(find_graphify)"; then
    echo "    installed, but '${BIN_DIR}/graphify' is not a working ${GRAPHIFY_VERSION}" >&2
    exit 1
  fi
  echo "    installed: ${GRAPHIFY}"
fi

if [ "$(command -v graphify || true)" != "${GRAPHIFY}" ]; then
  echo "    'graphify' on PATH is not this one: put $(dirname "${GRAPHIFY}") first on it"
fi

if ! command -v rg >/dev/null 2>&1 && ! install_ripgrep; then
  echo "    no ripgrep: 'graphify callers' will not list the calls its graph misses." >&2
  echo "    Install it by hand: https://github.com/BurntSushi/ripgrep#installation" >&2
fi

if [ "${1:-}" = "--install" ]; then
  exit 0
fi

# The parser alone (`--code-only`), and no language model whatever keys this
# environment holds: Graphify picks a provider by the API key it finds, and
# would send it what it reads. Nothing here leaves the machine.
export GRAPHIFY_BACKEND=none

echo "==> the graph of this checkout (graphify-out/, under a minute)"
if [ -f graphify-out/graph.json ]; then
  "${GRAPHIFY}" update .
else
  "${GRAPHIFY}" extract . --code-only
fi
