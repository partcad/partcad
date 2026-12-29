#!/usr/bin/env bash
#
# Runs on the HOST, before the dev container is created or started.
#
# Resolves the host sockets this workspace wants to reach through, into fixed
# paths devcontainer.json can bind. Four of them, and the X display's cookie:
#
#   docker.sock     -- for the hosts whose Docker daemon is not at
#                      /var/run/docker.sock: rootless Docker, a unix://
#                      DOCKER_HOST, Colima. devcontainer.json binds the standard
#                      path directly -- it is the only one Docker Desktop
#                      understands on macOS and Windows -- and binds the link
#                      this script writes as a second candidate, which the
#                      container side falls back to.
#
#   ssh-agent.sock  -- the running SSH agent, so that a git clone over SSH from
#                      inside the container authenticates with the host's keys
#                      and the private half never enters the container. The
#                      VS Code Dev Containers extension forwards the agent by
#                      itself; `devcontainer up` does not, which is why an agent
#                      opened this way -- an agent in CI, or one in a terminal
#                      following AGENTS.md -- had no agent at all.
#
#   spnav.sock      -- spacenavd, the daemon that owns a 3Dconnexion SpaceMouse
#                      on a Linux host. The PartCAD extension reads it from the
#                      extension host, which in a dev container is in here,
#                      while the device and the daemon are out there; without
#                      this the viewer's SpaceMouse does nothing at all. See
#                      "A SpaceMouse" in ide/vscode/docs/partcad-viewer.md.
#
#   X11-unix        -- the directory of the X server's sockets, so that what
#                      `pc ide open` starts from in here -- FreeCAD, in a
#                      container of its own on the host's daemon -- opens its
#                      window on the host's screen. A directory rather than one
#                      socket, because DISPLAY says which socket in it.
#
#   Xauthority      -- the X server's cookie for that display, for a server that
#                      lets in only the holders of one. A copy rather than a
#                      link: the host's entries are for the host's name, which
#                      neither this container nor the ones PartCAD starts goes
#                      by, so the copy has them made valid from any machine.
#                      Each start replaces its own display's entries only.
#
# Docker resolves each link host-side, so the container receives the socket
# itself.
#
# Nothing here may fail: a failing initializeCommand aborts `devcontainer up`,
# and a host with no daemon and no agent at all is a supported way to open this
# workspace. So every step that can fail gives up quietly instead, leaving no
# link behind and the container with nothing to fall back to.

# Shell options for maximum safety:
# -e: Exit on error
# -u: Error on undefined variables
# -o pipefail: Exit on pipe failures
set -euo pipefail

# Kept in step with the "-v" sources in devcontainer.json, which spell the same
# path with ${localEnv:USER}. Per user, because /tmp is shared: a fixed name is
# a link somebody else on this host could have planted first, and it would be
# bind-mounted into a privileged container as if it were the Docker socket.
link_dir="/tmp/partcad-devcontainer-${USER:-}"

mkdir -p "${link_dir}" 2>/dev/null || exit 0
# Somebody else's directory of the same name: leave it alone, and leave the
# container to the standard path.
[[ -O "${link_dir}" ]] || exit 0
chmod 700 "${link_dir}" 2>/dev/null || exit 0

# Points "${link_dir}/$1" at the first of the remaining arguments that is a
# socket, and at nothing at all if none of them is.
link_first_socket() {
  local link="${link_dir}/$1"
  shift

  rm -f "${link}" 2>/dev/null || return 0

  local candidate
  for candidate in "$@"; do
    if [[ -S "${candidate}" ]]; then
      ln -s "${candidate}" "${link}" 2>/dev/null || true
      return 0
    fi
  done

  # Nothing of this kind on this machine, so no link. devcontainer.json binds
  # this path with "-v", which creates an empty directory rather than failing
  # the way a "mounts" entry would, and the container side reads that as "not
  # here".
  return 0
}

docker_candidates=()
# An explicit DOCKER_HOST wins, but only a local socket can be bind-mounted:
# a tcp:// or ssh:// daemon is somebody else's machine.
if [[ "${DOCKER_HOST:-}" == unix://* ]]; then
  docker_candidates+=("${DOCKER_HOST#unix://}")
fi
# Rootless Docker.
if [[ -n "${XDG_RUNTIME_DIR:-}" ]]; then
  docker_candidates+=("${XDG_RUNTIME_DIR}/docker.sock")
fi
if [[ -n "${HOME:-}" ]]; then
  # Docker Desktop with the default socket turned off, and Colima.
  docker_candidates+=("${HOME}/.docker/run/docker.sock")
  docker_candidates+=("${HOME}/.colima/default/docker.sock")
fi
# Last, the standard path -- already bound directly, so reaching it here only
# means the fallback duplicates the primary, which costs nothing.
docker_candidates+=("/var/run/docker.sock")

link_first_socket docker.sock "${docker_candidates[@]}"

# The agent has one candidate and no conventional path: SSH_AUTH_SOCK is where
# it says it is, and an unset one means no agent is running for this session.
ssh_candidates=()
if [[ -n "${SSH_AUTH_SOCK:-}" ]]; then
  ssh_candidates+=("${SSH_AUTH_SOCK}")
fi

link_first_socket ssh-agent.sock "${ssh_candidates[@]+"${ssh_candidates[@]}"}"

# Leaves an empty file at "${link_dir}/$1" when nothing was linked there.
#
# For a socket that comes and goes with a daemon the user can stop. Docker
# refuses to start a container when a bind source has turned from a directory
# into anything else, or back, since the container was created ("Are you trying
# to mount a directory onto a file (or vice-versa)?"), and "-v" makes a
# directory of a source that is missing. So a socket that was there when the
# container was made and is gone at a later start -- spacenavd stopped, or
# uninstalled -- would be a container that no longer starts. An empty file binds
# as a socket does, and connecting to it is refused, which is what a daemon that
# is not running looks like anyway.
#
# Not for the two links above: a container made before this existed may have
# had a directory bound there, and the same refusal would stop that one instead.
placehold() {
  local link="${link_dir}/$1"
  if [[ -e "${link}" || -L "${link}" ]]; then
    return 0
  fi
  : >"${link}" 2>/dev/null || true
}

# Where libspnav looks, in its order -- and the extension's, see 'socketPaths'
# in ide/vscode/src/viewer/spacenav.ts: the default of every packaged
# spacenavd, then the runtime directory of one started without root.
spnav_candidates=("/var/run/spnav.sock")
if [[ -n "${XDG_RUNTIME_DIR:-}" ]]; then
  spnav_candidates+=("${XDG_RUNTIME_DIR}/spnav.sock")
fi

link_first_socket spnav.sock "${spnav_candidates[@]}"
placehold spnav.sock

# Points "${link_dir}/X11-unix" at the X server's directory of sockets, and at
# nothing on a machine with none -- which "-v" turns into an empty directory,
# and an X client into "no display here". That directory, left from a start
# before there was an X server, is taken away first: a link would otherwise be
# made inside it.
link_x11_sockets() {
  local link="${link_dir}/X11-unix"
  if [[ -L "${link}" ]]; then
    rm -f "${link}" 2>/dev/null || return 0
  elif [[ -d "${link}" ]]; then
    rmdir "${link}" 2>/dev/null || return 0
  fi
  if [[ -d /tmp/.X11-unix ]]; then
    ln -s /tmp/.X11-unix "${link}" 2>/dev/null || true
  fi
  return 0
}

# Prints the number of the display DISPLAY names, in hex as `xauth nlist` has
# it, when that display is on this machine -- which is what the sockets above
# serve: the cookie of one reached over TCP is for whoever runs that X server.
# Fails for any other, and when DISPLAY is unset.
local_display_hex() {
  local display="${DISPLAY:-}"
  [[ "${display}" == *:* ]] || return 1
  local host="${display%:*}"
  local number="${display##*:}"
  number="${number%%.*}"
  [[ -z "${host}" || "${host}" == unix ]] || return 1
  [[ "${number}" =~ ^[0-9]+$ ]] || return 1
  printf '%s' "${number}" | od -An -tx1 | tr -d ' \n'
}

# Prints the entries of the cookie file "$1" for display "$2" (in hex), as
# `xauth nlist` prints them but with the family made FamilyWild ("ffff"),
# which matches any machine's name; nothing when there are none. That form is
# fields separated by single spaces, any of them possibly empty: the family,
# then the length and hex of the address, of the display number, and so on.
# An entry the host holds for itself is FamilyLocal ("0100") with the host's
# name as its address; one already wild is taken as it is. One whose number is
# empty is for every display -- Mutter writes Xwayland's so, and both families
# -- and is made this display's: as it was, it would be another display's too,
# and that display's start would replace it with its own.
x11_cookie_entries() {
  local host_hex
  host_hex="$(printf '%s' "$(uname -n)" | od -An -tx1 | tr -d ' \n')" || return 1
  xauth -f "$1" nlist 2>/dev/null |
    awk -F '[ ]' -v OFS=' ' -v host="${host_hex}" -v number="$2" '
      ($1 == "ffff" || ($1 == "0100" && $3 == host)) && ($5 == "" || $5 == number) {
        $1 = "ffff"; $4 = sprintf("%04x", length(number) / 2); $5 = number
        if (!seen[$0]++) print
      }
    '
}

# Writes "${link_dir}/Xauthority": the entries above, in place of the ones it
# held for that display before. An X client finding none connects without a
# cookie, as it would have anyway.
#
# One file for every workspace of this user, like the links, so what is in it
# for any other display stays: a workspace opened from another session -- on
# :1, say -- is a container still reading its own entries here. And with
# nothing to go on -- no display on this machine, no xauth, no cookie file --
# the file is left as it is, rather than emptied: a `devcontainer up` from an
# SSH session, with no DISPLAY, would otherwise take the cookie away from every
# container started from the desktop, its own among them.
#
# Written in place rather than replaced, because Docker binds the file itself:
# a container started before, this one among them, would go on reading the old
# contents of a file replaced under it. xauth only ever writes a new file and
# renames it over the old one, so it writes a scratch file here instead.
copy_x11_cookie() {
  local cookie="${link_dir}/Xauthority"
  # A link is somebody else's doing, and a directory is what "-v" made of a
  # missing file before this existed: neither is ours to write through.
  if [[ -L "${cookie}" ]] || [[ -e "${cookie}" && ! -f "${cookie}" ]]; then
    return 0
  fi
  : >>"${cookie}" 2>/dev/null || return 0
  chmod 600 "${cookie}" 2>/dev/null || true

  local number source
  number="$(local_display_hex)" || return 0
  command -v xauth >/dev/null 2>&1 || return 0
  source="${XAUTHORITY:-${HOME:-}/.Xauthority}"
  [[ -r "${source}" ]] || return 0

  local entries="" others=""
  entries="$(x11_cookie_entries "${source}" "${number}")" || return 0
  # Without a lock ("-i"): nothing that writes this file takes one, and a lock
  # left behind would make xauth give up, and every other display's entries
  # with it.
  others="$(
    xauth -i -f "${cookie}" nlist 2>/dev/null | awk -F '[ ]' -v number="${number}" '$5 != "" && $5 != number'
  )" || others=""

  if [[ -z "${entries}${others}" ]]; then
    : >"${cookie}" 2>/dev/null || true
    return 0
  fi
  local scratch
  scratch="$(mktemp "${link_dir}/Xauthority.XXXXXX" 2>/dev/null)" || return 0
  if printf '%s\n' ${others:+"${others}"} ${entries:+"${entries}"} | xauth -q -f "${scratch}" nmerge - 2>/dev/null; then
    cat "${scratch}" >"${cookie}" 2>/dev/null || true
  fi
  rm -f "${scratch}" "${scratch}-c" "${scratch}-l" "${scratch}-n" 2>/dev/null || true
  return 0
}

link_x11_sockets
copy_x11_cookie

exit 0
