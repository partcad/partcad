#!/usr/bin/env bash
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Builds the PartCAD IDE: a VSCodium build, rebranded, carrying the PartCAD
# extension and the extensions this repository recommends, and -- when it is
# given one -- the standalone PartCAD command line tools, so that the result
# needs nothing else on the user's machine.
#
# Usage (from anywhere):
#
#   ide/standalone/build.sh
#   ide/standalone/build.sh --with-cli-bundle dist/standalone/partcad
#   ide/standalone/build.sh --no-archive       # leave it unpacked
#   ide/standalone/build.sh --record           # pin what it downloaded
#
# Output (relative to the repository root):
#
#   dist/ide/partcad-ide/                              the application (Linux, Windows)
#   dist/ide/PartCAD IDE.app/                          the application (macOS)
#   dist/ide/partcad-ide-<version>-<platform>.<ext>    the archive, and its .sha256
#   dist/ide/partcad-ide-<version>-<platform>-setup.exe  Windows only, the installer
#   dist/ide/partcad-ide-<version>-<platform>.dmg      macOS only, with --dmg
#
# Everything the build does to the VSCodium it downloads is in this file and in
# `tools/`; `README.md` says why each of those steps exists.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Two levels up: this script is <repo>/ide/standalone/build.sh. The component
# used to sit one level shallower, at <repo>/partcad-ide-standalone/.
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
# On Windows this runs in Git Bash while the tools it drives (Python, npm, the
# VSCodium command line) are native Windows programs, which read "/d/a/partcad"
# as the nonexistent "\d\a\partcad". Same treatment as in
# `dev-tools/pyinstaller/build.sh`, for the same reason.
if command -v cygpath >/dev/null 2>&1; then
  SCRIPT_DIR="$(cygpath -m "${SCRIPT_DIR}")"
  REPO_ROOT="$(cygpath -m "${REPO_ROOT}")"
fi

OUTPUT_DIR="${REPO_ROOT}/dist/ide"
CACHE_DIR="${REPO_ROOT}/build/vscodium"
STAGE_DIR="${REPO_ROOT}/build/ide"
# Everything the build produces for its own use rather than for the application:
# the extension plan, the extension staging directories, the rendered icons, the
# packaged bootstrap extension. It has to live outside `STAGE_DIR`, because on
# Linux and Windows the VSCodium archive unpacks flat and `STAGE_DIR` *is* the
# application root -- so anything written into it is moved into the application
# further down, shipped inside the release, and gone from where it was written.
# That is not a tidiness point: `verify_bundle.py` reads the plan after the move
# and every Linux and Windows IDE build failed on the plan not being there.
WORK_DIR="${REPO_ROOT}/build/ide-work"
PYTHON="${PYTHON:-python3}"
PIN_FILE="${SCRIPT_DIR}/vscodium.json"

VSCODIUM_REPOSITORY="${VSCODIUM_REPOSITORY:-VSCodium/vscodium}"
VSCODIUM_VERSION="${VSCODIUM_VERSION:-}"
CLI_BUNDLE=""
EXTENSION_VSIX=""
CREATE_ARCHIVE=1
CREATE_DMG=0
CREATE_INSTALLER=1
INSTALL_EXTENSIONS=1
BRAND_ICONS=1
PREBUILT_ICONS=""
RECORD_PIN=0

usage() {
  sed -n '7,26p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  cat <<'EOF'

Options:
  --with-cli-bundle <dir>  Embed the standalone PartCAD command line tools from
                           this directory (what `dev-tools/pyinstaller/build.sh`
                           leaves in `dist/standalone/partcad`). Without it the
                           IDE is built without them, and asks the user to
                           download them on first use.
  --vsix <path>            The PartCAD extension to install. Defaults to
                           `ide/vscode/partcad.vsix`, built with `npm`
                           if it is not there yet.
  --vscodium-version <tag> Build from this VSCodium release instead of the one
                           `vscodium.json` pins (or the latest, when it pins
                           none).
  --no-extensions          Skip installing extensions. For iterating on the
                           branding; the result is not shippable.
  --icons <dir>            Take the icons `tools/make_icons.py` left in this
                           directory, on any machine, instead of rendering them
                           here. They are the same on every platform, and a
                           machine without cairo cannot render them.
  --no-icons               Keep VSCodium's icons.
  --no-archive             Stop after the application, skip the archive.
  --no-installer           Skip the Windows installer (Windows only). Without
                           this it is built whenever Inno Setup is installed.
  --dmg                    Also produce a .dmg (macOS only).
  --record                 Write the VSCodium version and checksum that were
                           used into `vscodium.json`, to be committed as a pin.
  --help                   Show this message.
EOF
}

log() { printf '%s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
fail() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

# An option that takes a value must be given one: an empty '--with-cli-bundle'
# would otherwise take the "no tools given" path and only warn, and the released
# IDE would ship without the command line tools the operator asked for. A missing
# one would fail in `shift 2` with the shell's message rather than ours.
require_value() {
  [ -n "${2:-}" ] || fail "$1 needs a value (try --help)"
}

while [ $# -gt 0 ]; do
  case "$1" in
  --with-cli-bundle)
    require_value "$1" "${2:-}"
    CLI_BUNDLE="$2"
    shift 2
    ;;
  --vsix)
    require_value "$1" "${2:-}"
    EXTENSION_VSIX="$2"
    shift 2
    ;;
  --vscodium-version)
    require_value "$1" "${2:-}"
    VSCODIUM_VERSION="$2"
    shift 2
    ;;
  --no-extensions)
    INSTALL_EXTENSIONS=0
    shift
    ;;
  --icons)
    require_value "$1" "${2:-}"
    PREBUILT_ICONS="$2"
    # Now, and not after the editor has been downloaded and patched.
    for icon in partcad-ide.png partcad-ide.ico partcad-ide.icns; do
      [ -s "${PREBUILT_ICONS}/${icon}" ] || fail "--icons ${PREBUILT_ICONS}: there is no ${icon} in it"
    done
    PREBUILT_ICONS="$(cd "${PREBUILT_ICONS}" && pwd)"
    shift 2
    ;;
  --no-icons)
    BRAND_ICONS=0
    shift
    ;;
  --no-archive)
    CREATE_ARCHIVE=0
    shift
    ;;
  --no-installer)
    CREATE_INSTALLER=0
    shift
    ;;
  --dmg)
    CREATE_DMG=1
    shift
    ;;
  --record)
    RECORD_PIN=1
    shift
    ;;
  -h | --help)
    usage
    exit 0
    ;;
  *) fail "unknown option '$1' (try --help)" ;;
  esac
done

################################################  PLATFORM  ##################################################

# The archive name says what the application runs on, in the same words as the
# command line bundles in `dev-tools/pyinstaller/build.sh` and the names
# `install.sh` derives from `uname`. Keep the three in sync.
case "$(uname -s)" in
Linux*) OS_NAME="linux" ;;
Darwin*) OS_NAME="macos" ;;
MINGW* | MSYS* | CYGWIN*) OS_NAME="windows" ;;
*) fail "unsupported operating system '$(uname -s)'" ;;
esac

case "$(uname -m)" in
x86_64 | amd64 | AMD64) ARCH_NAME="x86_64" ;;
arm64 | aarch64) ARCH_NAME="arm64" ;;
*) fail "unsupported architecture '$(uname -m)'" ;;
esac

PLATFORM="${OS_NAME}-${ARCH_NAME}"

# VSCodium names its release assets after the platform triple Electron uses.
case "${PLATFORM}" in
linux-x86_64) VSCODIUM_PLATFORM="linux-x64" ;;
linux-arm64) VSCODIUM_PLATFORM="linux-arm64" ;;
macos-x86_64) VSCODIUM_PLATFORM="darwin-x64" ;;
macos-arm64) VSCODIUM_PLATFORM="darwin-arm64" ;;
windows-x86_64) VSCODIUM_PLATFORM="win32-x64" ;;
windows-arm64) VSCODIUM_PLATFORM="win32-arm64" ;;
*) fail "no VSCodium build for '${PLATFORM}'" ;;
esac

if [ "${OS_NAME}" = "linux" ]; then
  VSCODIUM_EXT="tar.gz"
else
  VSCODIUM_EXT="zip"
fi

if [ "${OS_NAME}" = "windows" ]; then
  ARCHIVE_EXT="zip"
  EXE_SUFFIX=".exe"
else
  ARCHIVE_EXT="tar.gz"
  EXE_SUFFIX=""
fi

# Every `python -c` below takes its values through `sys.argv`. Interpolating them
# into the source would break the program on a path or a version that contains a
# quote or a backslash, and would run whatever such a value spelled out.
VERSION="$("${PYTHON}" -c "
import re, pathlib, sys
source = pathlib.Path(sys.argv[1]).read_text()
print(re.search(r'__version__: str = \"([^\"]+)\"', source).group(1))
" "${REPO_ROOT}/src/partcad/__init__.py")"

log "==> Building the PartCAD IDE ${VERSION} for ${PLATFORM}"

#################################################  FETCH  ####################################################

# `read_api` is for api.github.com and `download` is for everything else, and
# the difference is the rate limit. An anonymous API call is counted against the
# source IP, and the hosted macOS runners share theirs with enough other builds
# to sit over the limit for minutes at a time: the IDE build then died on
# `curl: (56) The requested URL returned error: 403` a second after it started,
# before it had downloaded anything. A token counts the call against the account
# instead, which raises the limit by three orders of magnitude -- so use one when
# the environment offers it. Retry either way: the limit is a moving target
# rather than a permanent state, and curl does not retry a 403 unless told to.
#
# Release assets are served from a different host that does not rate limit this
# way, so `download` needs neither the token nor the retries.
GITHUB_API_TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
if command -v curl >/dev/null 2>&1; then
  download() { curl -fsSL "$1" -o "$2"; }
  read_api() {
    if [ -n "${GITHUB_API_TOKEN}" ]; then
      curl -fsSL --retry 3 --retry-delay 5 --retry-all-errors \
        -H "Authorization: Bearer ${GITHUB_API_TOKEN}" "$1"
    else
      curl -fsSL --retry 3 --retry-delay 5 --retry-all-errors "$1"
    fi
  }
elif command -v wget >/dev/null 2>&1; then
  download() { wget -q "$1" -O "$2"; }
  read_api() {
    if [ -n "${GITHUB_API_TOKEN}" ]; then
      wget -q --tries=3 --waitretry=5 --retry-on-http-error=403,429 \
        --header="Authorization: Bearer ${GITHUB_API_TOKEN}" "$1" -O -
    else
      wget -q --tries=3 --waitretry=5 --retry-on-http-error=403,429 "$1" -O -
    fi
  }
else
  fail "neither curl nor wget is available"
fi

if [ -z "${VSCODIUM_VERSION}" ]; then
  VSCODIUM_VERSION="$("${PYTHON}" -c "
import sys
sys.path.insert(0, sys.argv[1])
import jsonc
print(jsonc.load(sys.argv[2]).get('version') or '')
" "${SCRIPT_DIR}/tools" "${PIN_FILE}")"
fi

if [ -z "${VSCODIUM_VERSION}" ]; then
  log "==> Looking up the latest VSCodium release (nothing is pinned in vscodium.json)"
  # The response is captured before it is parsed, rather than piped straight into
  # `sed`, so that a failed call is told apart from a call that returned
  # something unexpected. Piped, the status of the substitution is the pipeline's
  # and the two read the same.
  LATEST_RELEASE="$(read_api "https://api.github.com/repos/${VSCODIUM_REPOSITORY}/releases/latest")" ||
    fail "could not reach the GitHub API for ${VSCODIUM_REPOSITORY}.
       An anonymous call is rate limited per source IP, which is what a 403 here means.
       Set GITHUB_TOKEN (or GH_TOKEN), or pin a version in vscodium.json so that no call
       is needed at all -- which is what makes this build reproducible anyway."
  VSCODIUM_VERSION="$(printf '%s\n' "${LATEST_RELEASE}" |
    sed -n 's/.*"tag_name" *: *"\([^"]*\)".*/\1/p' | head -n 1)"
  [ -n "${VSCODIUM_VERSION}" ] || fail "could not determine the latest release of ${VSCODIUM_REPOSITORY}"
fi

VSCODIUM_ASSET="VSCodium-${VSCODIUM_PLATFORM}-${VSCODIUM_VERSION}.${VSCODIUM_EXT}"
VSCODIUM_URL="https://github.com/${VSCODIUM_REPOSITORY}/releases/download/${VSCODIUM_VERSION}/${VSCODIUM_ASSET}"
VSCODIUM_ARCHIVE="${CACHE_DIR}/${VSCODIUM_ASSET}"

mkdir -p "${CACHE_DIR}"
if [ -f "${VSCODIUM_ARCHIVE}" ]; then
  log "==> Using the cached ${VSCODIUM_ASSET}"
else
  log "==> Downloading ${VSCODIUM_URL}"
  download "${VSCODIUM_URL}" "${VSCODIUM_ARCHIVE}.part" ||
    fail "could not download ${VSCODIUM_ASSET}.
       Check that ${VSCODIUM_VERSION} is a release of ${VSCODIUM_REPOSITORY} and that it
       publishes a build for ${VSCODIUM_PLATFORM}: https://github.com/${VSCODIUM_REPOSITORY}/releases"
  mv "${VSCODIUM_ARCHIVE}.part" "${VSCODIUM_ARCHIVE}"
fi

ACTUAL_SHA256="$("${PYTHON}" -c "
import hashlib, pathlib, sys
print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())
" "${VSCODIUM_ARCHIVE}")"

EXPECTED_SHA256="$("${PYTHON}" -c "
import sys
sys.path.insert(0, sys.argv[1])
import jsonc
print(jsonc.load(sys.argv[2]).get('checksums', {}).get(sys.argv[3]) or '')
" "${SCRIPT_DIR}/tools" "${PIN_FILE}" "${VSCODIUM_ASSET}")"

if [ -n "${EXPECTED_SHA256}" ]; then
  [ "${EXPECTED_SHA256}" = "${ACTUAL_SHA256}" ] ||
    fail "${VSCODIUM_ASSET} does not match the checksum pinned in vscodium.json.
       expected ${EXPECTED_SHA256}
       actual   ${ACTUAL_SHA256}
       Either the download is corrupted, or upstream replaced the asset. Do not
       build a released IDE from it until you know which."
  log "==> Checksum matches the pin in vscodium.json"
else
  warn "no checksum pinned for ${VSCODIUM_ASSET}; it is verified only by HTTPS.
         Run this script with --record and commit vscodium.json to pin it."
fi

if [ "${RECORD_PIN}" = "1" ]; then
  "${PYTHON}" -c "
import json, sys
sys.path.insert(0, sys.argv[1])
import jsonc

pin = jsonc.load(sys.argv[2])
pin['version'] = sys.argv[3]
pin.setdefault('checksums', {})[sys.argv[4]] = sys.argv[5]
with open(sys.argv[2], 'w', encoding='utf-8') as handle:
    json.dump(pin, handle, indent=2, sort_keys=True)
    handle.write('\n')
" "${SCRIPT_DIR}/tools" "${PIN_FILE}" "${VSCODIUM_VERSION}" "${VSCODIUM_ASSET}" "${ACTUAL_SHA256}"
  # The comments explaining the file are lost when it is rewritten as plain
  # JSON, and putting them back by hand is the point of showing this.
  warn "vscodium.json was rewritten without its comments; restore them before committing."
  log "==> Recorded ${VSCODIUM_VERSION} and the checksum of ${VSCODIUM_ASSET} in vscodium.json"
fi

################################################  UNPACK  ####################################################

rm -rf "${STAGE_DIR}" "${WORK_DIR}"
mkdir -p "${STAGE_DIR}" "${WORK_DIR}"
log "==> Unpacking ${VSCODIUM_ASSET}"
case "${VSCODIUM_EXT}" in
tar.gz) tar -xzf "${VSCODIUM_ARCHIVE}" -C "${STAGE_DIR}" ;;
zip)
  if [ "${OS_NAME}" = "macos" ]; then
    # `unzip` drops the symlinks and the permission bits an application bundle
    # is made of; `ditto` is what Apple ships for exactly this.
    ditto -x -k "${VSCODIUM_ARCHIVE}" "${STAGE_DIR}"
  else
    # Python's own zipfile rather than `unzip`, which the Windows runner
    # image's Git Bash stopped carrying (20261207) -- the same answer as the
    # workflow's "Unpack the command line tools". This script needs Python
    # anyway, and only the Windows build is a .zip here: Windows keeps no
    # executable bits for `unzip` to have restored.
    "${PYTHON}" -m zipfile -e "${VSCODIUM_ARCHIVE}" "${STAGE_DIR}"
  fi
  ;;
esac

# Some releases wrap the application in a directory and some do not, and the
# macOS bundle spells the same directory "Resources". Find the application by
# the one file that is always in it, rather than by a layout that varies.
PRODUCT_JSON="$(find "${STAGE_DIR}" -maxdepth 5 -type f -ipath "*/resources/app/product.json" | head -n 1)"
[ -n "${PRODUCT_JSON}" ] || fail "no resources/app/product.json under ${STAGE_DIR}: this is not a VSCodium build"

RESOURCES_DIR="$(cd -- "$(dirname -- "$(dirname -- "${PRODUCT_JSON}")")" && pwd)"
if [ "${OS_NAME}" = "macos" ]; then
  # <bundle>.app/Contents/Resources/app/product.json
  APP_ROOT="$(cd -- "$(dirname -- "$(dirname -- "${RESOURCES_DIR}")")" && pwd)"
else
  # <directory>/resources/app/product.json
  APP_ROOT="$(cd -- "$(dirname -- "${RESOURCES_DIR}")" && pwd)"
fi

##############################################  EXTENSIONS  ##################################################

if [ "${OS_NAME}" = "macos" ]; then
  LAUNCHER_DIR="${RESOURCES_DIR}/app/bin"
else
  LAUNCHER_DIR="${APP_ROOT}/bin"
fi

if [ "${OS_NAME}" = "windows" ]; then
  VSCODIUM_CLI="${LAUNCHER_DIR}/codium.cmd"
else
  VSCODIUM_CLI="${LAUNCHER_DIR}/codium"
fi
[ -f "${VSCODIUM_CLI}" ] || fail "no command line launcher at ${VSCODIUM_CLI}"

# Where the extensions end up: the application's own extensions directory, the
# one VS Code calls "built-in". They travel with the application, which is what
# lets a macOS user drag the bundle to /Applications and keep them, and what
# keeps them out of an existing `~/.vscode` on the same machine. A user can
# still install a newer version of any of them from the Extensions view; an
# installed version wins over the one shipped here.
BUILTIN_EXTENSIONS_DIR="${RESOURCES_DIR}/app/extensions"

PLAN_FILE="${WORK_DIR}/extensions-plan.json"

build_bootstrap_vsix() {
  local staging="${WORK_DIR}/bootstrap"
  rm -rf "${staging}"
  cp -R "${SCRIPT_DIR}/bootstrap" "${staging}"
  cp "${REPO_ROOT}/LICENSE.txt" "${staging}/LICENSE.txt"
  # The icon `package.json` names, copied in here rather than kept in
  # `bootstrap/` so that there is one PartCAD icon in this repository and not
  # two that can disagree. It is what the Extensions view shows this extension
  # as, and what the welcome window draws beside "Start with PartCAD" -- the
  # first thing anyone opening the IDE sees, and until now a grey placeholder.
  # `vsce` takes a `.png` and refuses an `.svg`, which is why this is the
  # rendered one rather than `logo.svg`.
  cp "${REPO_ROOT}/ide/vscode/resources/logo_128x128.png" "${staging}/icon.png"
  # The examples the welcome window offers, taken from `examples/` in this
  # repository rather than kept as a second copy of them: those are rendered and
  # compared byte for byte by CI, so what the IDE hands a user is what the
  # project publishes. Which ones, and what each brings with it, is
  # `bootstrap/examples.json`; a manifest that does not match what is in
  # `examples/` fails here rather than in a user's Explorer.
  "${PYTHON}" "${SCRIPT_DIR}/tools/copy_examples.py" \
    --repo-root "${REPO_ROOT}" \
    --manifest "${staging}/examples.json" \
    --output "${staging}/examples"
  # The bootstrap extension has no version of its own: it is part of the IDE,
  # and saying so makes an installed IDE self-describing in the Extensions view.
  "${PYTHON}" -c "
import json, pathlib, sys
manifest = pathlib.Path(sys.argv[1])
package = json.loads(manifest.read_text(encoding='utf-8'))
package['version'] = sys.argv[2]
manifest.write_text(json.dumps(package, indent=2) + '\n', encoding='utf-8')
" "${staging}/package.json" "${VERSION}"
  (cd "${staging}" && npx --yes @vscode/vsce package --no-dependencies --out "${WORK_DIR}/partcad-ide-bootstrap.vsix" >/dev/null)
}

if [ "${INSTALL_EXTENSIONS}" = "1" ]; then
  command -v npx >/dev/null 2>&1 || fail "npx is needed to package the extensions; install Node.js"

  if [ -z "${EXTENSION_VSIX}" ]; then
    EXTENSION_VSIX="${REPO_ROOT}/ide/vscode/partcad.vsix"
    if [ ! -f "${EXTENSION_VSIX}" ]; then
      log "==> Building the PartCAD extension (no ${EXTENSION_VSIX} yet)"
      # The same command ".github/workflows/vsix.yml" runs for the package that
      # goes on the release, so the extension inside the IDE and the released one
      # are built the same way.
      #
      # This used to be `nox --session build_package`, because the extension
      # carried a Python language server whose vendored dependencies
      # (`bundled/libs`) only the nox session populated -- and, since those were
      # compiled wheels, it had to run here per platform rather than reuse the
      # released package. The extension is a JSON-RPC client now: no Python, no
      # compiled content, so this is plain npm and the result is
      # platform-independent.
      (cd "${REPO_ROOT}/ide/vscode" && npm ci && npm run vsce-package)
    fi
  fi
  [ -f "${EXTENSION_VSIX}" ] || fail "no PartCAD extension at ${EXTENSION_VSIX}"

  log "==> Packaging the IDE bootstrap extension"
  build_bootstrap_vsix

  log "==> Resolving which extensions to install"
  "${PYTHON}" "${SCRIPT_DIR}/tools/resolve_extensions.py" \
    --repo-root "${REPO_ROOT}" \
    --policy "${SCRIPT_DIR}/extensions.json" \
    --local "PartCAD.partcad-official=${EXTENSION_VSIX}" \
    --local "PartCAD.partcad-ide-bootstrap=${WORK_DIR}/partcad-ide-bootstrap.vsix" \
    --output "${PLAN_FILE}" \
    --explain

  STAGING_EXTENSIONS="${WORK_DIR}/extensions"
  STAGING_USER_DATA="${WORK_DIR}/user-data"
  mkdir -p "${STAGING_EXTENSIONS}" "${STAGING_USER_DATA}"

  # The application installs its own extensions: it resolves them against the
  # gallery in its `product.json`, picks the build that matches this platform,
  # and writes the layout it expects to read back. Reimplementing that here is
  # how an IDE ends up with extensions that are present but not loadable.
  run_vscodium() {
    if [ "${OS_NAME}" = "linux" ] && [ -z "${DISPLAY:-}" ] && command -v xvfb-run >/dev/null 2>&1; then
      xvfb-run -a "${VSCODIUM_CLI}" --extensions-dir "${STAGING_EXTENSIONS}" \
        --user-data-dir "${STAGING_USER_DATA}" "$@"
    else
      "${VSCODIUM_CLI}" --extensions-dir "${STAGING_EXTENSIONS}" \
        --user-data-dir "${STAGING_USER_DATA}" "$@"
    fi
  }

  FAILED_REQUIRED=""
  FAILED_OPTIONAL=""
  # Split on the unit separator rather than on a tab: `read` folds runs of
  # whitespace delimiters together, which silently shifts every field after an
  # empty one -- and `url` and `path` are empty for most entries.
  while IFS=$'\x1f' read -r identifier source url path required version; do
    # Python on Windows ends each line it prints with "\r\n", and Git Bash's
    # `read` leaves the "\r" on the last field. That field was `required` once,
    # so a required extension that failed only warned on Windows; then it became
    # `version`, every unversioned gallery id was asked for as `<id>@`, and the
    # Windows IDE was built without any of them, with nothing but a warning to
    # say so. Git Bash's `$(...)` strips the "\r"; its `read` does not.
    version="${version%$'\r'}"
    case "${source}" in
    # A version held in extensions.json is asked for by name: the editor's own
    # `<id>@<version>`, resolved against the gallery like any other.
    gallery) target="${identifier}${version:+@${version}}" ;;
    local) target="${path}" ;;
    vsix)
      target="${WORK_DIR}/$(basename "${url}")"
      log "==> Downloading ${url}"
      download "${url}" "${target}" || target=""
      ;;
    *) fail "unknown extension source '${source}'" ;;
    esac

    log "==> Installing ${identifier}"
    if [ -n "${target}" ] && run_vscodium --install-extension "${target}" --force; then
      continue
    fi
    if [ "${required}" = "True" ]; then
      FAILED_REQUIRED="${FAILED_REQUIRED} ${identifier}"
    else
      FAILED_OPTIONAL="${FAILED_OPTIONAL} ${identifier}"
    fi
  done < <("${PYTHON}" -c "
import json, sys
plan = json.load(open(sys.argv[1], encoding='utf-8'))
for entry in plan['install']:
    print('\x1f'.join([entry['id'], entry['source'], entry['url'] or '', entry.get('path', ''), str(entry['required']), entry.get('version') or '']))
" "${PLAN_FILE}")

  [ -z "${FAILED_REQUIRED}" ] || fail "these extensions are required and could not be installed:${FAILED_REQUIRED}"
  if [ -n "${FAILED_OPTIONAL}" ]; then
    warn "these extensions could not be installed and the IDE ships without them:${FAILED_OPTIONAL}
         Each one is a recommendation from .vscode/extensions.json that the gallery does
         not carry. Add it to extensions.json with a \"url\", or record why it is absent."
  fi

  log "==> Moving the extensions into the application"
  # What the editor lists as installed, not every directory in the staging one:
  # installing a held version over one a dependency brought in (as
  # `ms-python.black-formatter` brings in the newest `ms-python.python`) leaves
  # the replaced version's directory behind until the editor next starts, and
  # copying that shipped the very version the hold keeps out. See the tool.
  INSTALLED_LISTING="${WORK_DIR}/installed-extensions.txt"
  run_vscodium --list-extensions --show-versions >"${INSTALLED_LISTING}"
  INSTALLED_DIRECTORIES="$("${PYTHON}" "${SCRIPT_DIR}/tools/installed_extensions.py" \
    --extensions "${STAGING_EXTENSIONS}" --listed "${INSTALLED_LISTING}")"
  mkdir -p "${BUILTIN_EXTENSIONS_DIR}"
  while IFS= read -r extension; do
    extension="${extension%$'\r'}"
    [ -n "${extension}" ] || continue
    rm -rf "${BUILTIN_EXTENSIONS_DIR:?}/${extension}"
    cp -R "${STAGING_EXTENSIONS}/${extension}" "${BUILTIN_EXTENSIONS_DIR}/"
  done <<<"${INSTALLED_DIRECTORIES}"
fi

###############################################  BRANDING  ###################################################

log "==> Rebranding"
"${PYTHON}" "${SCRIPT_DIR}/tools/brand.py" product \
  --path "${RESOURCES_DIR}/app/product.json" \
  --overlay "${SCRIPT_DIR}/product.overlay.json" \
  --version "${VERSION}"

# ---------------------------------------------------------------------------
# Software WebGL, so the 3D view works on a machine with no working GPU driver.
#
# The Digital Thread renders with WebGL. Chromium refuses to back WebGL with
# SwiftShader unless asked (since M136), so on a machine whose GPU process fails
# to start -- no driver, a confined package that cannot see one, a VM, a remote
# display -- there is no WebGL at all and the 3D view is dead. That is not a
# rare configuration, and this IDE is the download for people who have no editor
# set up: they are the least able to diagnose "webgl: disabled_off".
#
# The switch only permits the software fallback. Chromium still uses a real GPU
# wherever there is one, so this costs nothing on a machine that was fine.
#
# It goes in an entry point of our own rather than in a launcher, because the
# launchers do not cover every way the application starts: the Linux desktop
# entry runs the binary directly (not `bin/partcad-ide`), and nothing passes
# arguments to a macOS bundle opened from Finder. `package.json`'s `main` is the
# one path all of them go through.
#
# ESM with a *dynamic* import, because the application is `"type": "module"` and
# a static import would be hoisted above the call it has to follow. Neither this
# file nor `package.json` is listed in `product.json`'s `checksums`, so this does
# not trip the "installation appears corrupt" warning; `out/main.js` is left
# untouched.
#
# Workspace trust is turned off in the same place, for the same reason: every
# way of starting the application goes through here. This IDE exists for
# PartCAD, and PartCAD runs the code in the package it opens -- a Restricted
# Mode window is a PartCAD IDE with PartCAD turned off, and the "Render" command
# `pc init` writes into `.vscode/launch.json` is a debug configuration, which
# Restricted Mode blocks as well. So every folder is trusted, for the whole
# editor: trust cannot be granted to one extension. It is `--disable-workspace-trust`
# pushed onto the command line `main.js` parses, not `security.workspace.trust.enabled`
# in `product.overlay.json`'s `configurationDefaults`: the editor decides a
# window's trust before product defaults apply, and that default was tried and
# left the window restricted. A second launch that hands its folder to the
# running instance goes through this file too, so the flag travels with it.
log "==> Writing the PartCAD entry point"
APP_MAIN_WRAPPER="${RESOURCES_DIR}/app/out/partcad-main.js"
cat >"${APP_MAIN_WRAPPER}" <<'WRAPPER_EOF'
// Added by the PartCAD IDE build (ide/standalone/build.sh). See the note there.
import { app } from 'electron';

app.commandLine.appendSwitch('enable-unsafe-swiftshader');

if (!process.argv.includes('--disable-workspace-trust')) {
    process.argv.push('--disable-workspace-trust');
}

await import('./main.js');
WRAPPER_EOF

"${PYTHON}" -c "
import json, pathlib, sys
manifest = pathlib.Path(sys.argv[1])
package = json.loads(manifest.read_text(encoding='utf-8'))
previous = package.get('main')
if previous is None:
    raise SystemExit('no \'main\' in %s: this is not an Electron application' % manifest)
if 'partcad-main' not in previous:
    # Idempotent: a rebuild over an already-patched staging directory must not
    # point the wrapper at itself.
    package['main'] = sys.argv[2]
    manifest.write_text(json.dumps(package, indent=2) + '\n', encoding='utf-8')
" "${RESOURCES_DIR}/app/package.json" "./out/partcad-main.js" \
  || fail "could not point the application at the PartCAD entry point"

# The PartCAD workbench goes at the top of the activity bar, above Explorer, and
# its icon is drawn in colour rather than as the flat grey the editor makes of
# every extension's. Neither is anything an extension can ask for, so this
# patches the workbench and recomputes the checksums `product.json` keeps for
# it; the docstring of `patch_workbench.py` has how, and why each part is
# needed. It fails the build when an upstream release has changed the code it
# patches, rather than shipping an IDE where PartCAD is grey and sixth again.
log "==> Putting the PartCAD workbench first on the activity bar, in colour"
"${PYTHON}" "${SCRIPT_DIR}/tools/patch_workbench.py" \
  --app "${RESOURCES_DIR}/app" \
  --icon "${REPO_ROOT}/ide/vscode/resources/logo.svg" ||
  fail "could not patch the workbench; the message above says which part"

ICON_DIR="${WORK_DIR}/icons"
ICONS_BUILT=0
if [ "${BRAND_ICONS}" = "1" ] && [ -n "${PREBUILT_ICONS}" ]; then
  ICON_DIR="${PREBUILT_ICONS}"
  ICONS_BUILT=1
  log "    using the icons in ${ICON_DIR}"
elif [ "${BRAND_ICONS}" = "1" ]; then
  if "${PYTHON}" "${SCRIPT_DIR}/tools/make_icons.py" \
    --svg "${REPO_ROOT}/ide/vscode/resources/logo.svg" \
    --output-dir "${ICON_DIR}"; then
    ICONS_BUILT=1
  else
    warn "could not render the icons; the IDE keeps VSCodium's.
         Install the renderers with: ${PYTHON} -m pip install cairosvg pillow"
  fi
fi

# The Windows icon is the one icon this repository keeps as a binary, and this
# is why: rendering needs `cairosvg`, which needs `cairocffi`, which needs a
# `libcairo-2.dll` that no wheel ships -- so `make_icons.py` fails on every
# Windows machine, the runner included, with `no library called "cairo-2" was
# found`. With nothing to fall back on the Windows IDE ships wearing VSCodium's
# icon in its window, on its executable and in its installer, and the build only
# warns about it. `resources/partcad-ide.ico` is exactly what `make_icons.py`
# writes from the logo in git; regenerate it when that logo changes, with the
# command in README.md.
if [ "${BRAND_ICONS}" = "1" ] && [ "${OS_NAME}" = "windows" ] &&
  [ ! -f "${ICON_DIR}/partcad-ide.ico" ] &&
  [ -f "${SCRIPT_DIR}/resources/partcad-ide.ico" ]; then
  mkdir -p "${ICON_DIR}"
  cp "${SCRIPT_DIR}/resources/partcad-ide.ico" "${ICON_DIR}/partcad-ide.ico"
  log "    using the checked-in Windows icon, since the renderers are unavailable here"
fi

if [ "${ICONS_BUILT}" = "1" ]; then
  # The window and launcher icon, on the two platforms that read it from a file.
  if [ -f "${RESOURCES_DIR}/app/resources/linux/code.png" ]; then
    cp "${ICON_DIR}/partcad-ide.png" "${RESOURCES_DIR}/app/resources/linux/code.png"
  fi
  if [ "${OS_NAME}" = "macos" ]; then
    cp "${ICON_DIR}/partcad-ide.icns" "${RESOURCES_DIR}/partcad-ide.icns"
  else
    # Beside the executable, where `install.sh` picks it up for the desktop
    # entry it writes.
    cp "${ICON_DIR}/partcad-ide.png" "${APP_ROOT}/partcad-ide.png"
  fi
fi

# Guarded on the file rather than on ICONS_BUILT, because on Windows the icon
# comes from git and ICONS_BUILT is 0 there.
if [ "${OS_NAME}" = "windows" ] && [ -f "${ICON_DIR}/partcad-ide.ico" ]; then
  cp "${ICON_DIR}/partcad-ide.ico" "${APP_ROOT}/partcad-ide.ico"
fi

# Rename the executable, so that the process, the task bar and `ps` all say
# PartCAD IDE. Done after the extensions are installed, because installing them
# runs the launcher that this breaks until the shim below is rewritten.
case "${OS_NAME}" in
linux | windows)
  [ -f "${APP_ROOT}/codium${EXE_SUFFIX}" ] || [ -f "${APP_ROOT}/VSCodium${EXE_SUFFIX}" ] ||
    fail "no VSCodium executable in ${APP_ROOT}; the layout changed upstream"
  for candidate in "codium" "VSCodium"; do
    if [ -f "${APP_ROOT}/${candidate}${EXE_SUFFIX}" ]; then
      mv "${APP_ROOT}/${candidate}${EXE_SUFFIX}" "${APP_ROOT}/partcad-ide${EXE_SUFFIX}"
      break
    fi
  done
  EXECUTABLE="${APP_ROOT}/partcad-ide${EXE_SUFFIX}"
  ;;
macos)
  # Nothing to rename: the macOS launcher finds the executable through the
  # bundle, whose name comes from Info.plist and whose directory is renamed as a
  # whole further down.
  BUNDLE_EXECUTABLE="$("${PYTHON}" -c "
import plistlib, sys
with open(sys.argv[1], 'rb') as handle:
    print(plistlib.load(handle)['CFBundleExecutable'])
" "${APP_ROOT}/Contents/Info.plist")"
  EXECUTABLE="${APP_ROOT}/Contents/MacOS/${BUNDLE_EXECUTABLE}"
  # Read here because it is read *before* the plist is branded further down, and
  # what the helper applications are named after is the application's name, not
  # its executable's. VSCodium spells both "VSCodium" and so the two are
  # interchangeable today; they are different fields and only one of them is the
  # one Electron resolves a helper from.
  UPSTREAM_BUNDLE_NAME="$("${PYTHON}" -c "
import plistlib, sys
with open(sys.argv[1], 'rb') as handle:
    print(plistlib.load(handle)['CFBundleName'])
" "${APP_ROOT}/Contents/Info.plist")"
  ;;
esac

for shim in "${LAUNCHER_DIR}"/codium*; do
  [ -f "${shim}" ] || continue
  suffix="${shim##*/codium}"
  target="${LAUNCHER_DIR}/partcad-ide${suffix}"
  mv "${shim}" "${target}"
  "${PYTHON}" "${SCRIPT_DIR}/tools/brand.py" shim --path "${target}" \
    --from "codium" --to "partcad-ide" --allow-missing
  "${PYTHON}" "${SCRIPT_DIR}/tools/brand.py" shim --path "${target}" \
    --from "VSCodium.exe" --to "partcad-ide.exe" --allow-missing
done

if [ "${OS_NAME}" = "windows" ]; then
  LAUNCHER="${LAUNCHER_DIR}/partcad-ide.cmd"
else
  LAUNCHER="${LAUNCHER_DIR}/partcad-ide"
fi
[ -f "${LAUNCHER}" ] || fail "the command line launcher was not renamed; nothing at ${LAUNCHER}"

##############################################  THE TOOLS  ###################################################

if [ -n "${CLI_BUNDLE}" ]; then
  [ -d "${CLI_BUNDLE}" ] || fail "no PartCAD command line bundle at ${CLI_BUNDLE}"
  [ -f "${CLI_BUNDLE}/partcad-json-rpc${EXE_SUFFIX}" ] ||
    fail "${CLI_BUNDLE} holds no partcad-json-rpc${EXE_SUFFIX}: it is not a PartCAD bundle.
       Build one with dev-tools/pyinstaller/build.sh --no-archive."
  log "==> Embedding the PartCAD command line tools"
  # Beside `app/`, not inside it: `resources/app` is the editor, and a 900MB
  # payload inside it is walked by every extension scan. The bootstrap extension
  # finds it here, relative to `appRoot`, on all three platforms.
  rm -rf "${RESOURCES_DIR}/partcad-cli"
  cp -R "${CLI_BUNDLE}" "${RESOURCES_DIR}/partcad-cli"
else
  warn "built without the PartCAD command line tools (--with-cli-bundle was not given).
         The IDE will offer to download them the first time it is used."
fi

#############################################  THE BUNDLE  ###################################################

mkdir -p "${OUTPUT_DIR}"
if [ "${OS_NAME}" = "macos" ]; then
  APP_NAME="PartCAD IDE.app"
  PLIST_ARGS=(
    --path "${APP_ROOT}/Contents/Info.plist"
    --name "PartCAD IDE"
    --identifier "org.partcad.ide"
    --version "${VERSION}"
  )
  if [ "${ICONS_BUILT}" = "1" ]; then
    PLIST_ARGS+=(--icon "partcad-ide")
  fi
  "${PYTHON}" "${SCRIPT_DIR}/tools/brand.py" plist "${PLIST_ARGS[@]}"
else
  APP_NAME="partcad-ide"
fi

rm -rf "${OUTPUT_DIR:?}/${APP_NAME}"
# Windows will not rename a directory while anything holds a file inside it
# open, and for a few seconds after the extensions are installed and copied in,
# something does: this `mv` failed with "Permission denied" on seven of twelve
# Windows builds that reached it within four seconds of the last install, and on
# none of those that reached it after six or more. A failed rename moves nothing,
# so it is safe to try again; what is running out of the directory is shown each
# time, so that the next failure names what held it.
attempt=1
until mv "${APP_ROOT}" "${OUTPUT_DIR}/${APP_NAME}"; do
  [ "${OS_NAME}" = "windows" ] || fail "could not move ${APP_ROOT} to ${OUTPUT_DIR}/${APP_NAME}"
  warn "could not move ${APP_ROOT} (attempt ${attempt}); running out of it:"
  # The `$` in there are PowerShell's, and the path reaches it through the
  # environment rather than spliced into the source, like the `python -c` above.
  # shellcheck disable=SC2016
  APP_ROOT_WINDOWS="$(cygpath -w "${APP_ROOT}")" powershell.exe -NoProfile -Command '
    Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($env:APP_ROOT_WINDOWS, [StringComparison]::OrdinalIgnoreCase) } |
      Format-Table -AutoSize Id, ProcessName, StartTime, Path | Out-String -Width 400' >&2 || true
  [ "${attempt}" -lt 6 ] || fail "could not move ${APP_ROOT} to ${OUTPUT_DIR}/${APP_NAME}; see above"
  sleep $((attempt * 2))
  attempt=$((attempt + 1))
done
APP_ROOT="${OUTPUT_DIR}/${APP_NAME}"
if [ "${OS_NAME}" = "macos" ]; then
  RESOURCES_DIR="${APP_ROOT}/Contents/Resources"
  LAUNCHER="${RESOURCES_DIR}/app/bin/partcad-ide"
  EXECUTABLE="${APP_ROOT}/Contents/MacOS/${BUNDLE_EXECUTABLE}"
else
  RESOURCES_DIR="${APP_ROOT}/resources"
  EXECUTABLE="${APP_ROOT}/partcad-ide${EXE_SUFFIX}"
  if [ "${OS_NAME}" = "windows" ]; then
    LAUNCHER="${APP_ROOT}/bin/partcad-ide.cmd"
  else
    LAUNCHER="${APP_ROOT}/bin/partcad-ide"
  fi
fi

if [ "${OS_NAME}" = "macos" ]; then
  # Electron resolves the four helper applications it spawns -- the renderer, the
  # GPU process, the plugin host and the generic one -- by name, from the outer
  # bundle's `CFBundleName`. Branding the plist above therefore renames what
  # Electron looks for, and a bundle whose helpers are still VSCodium's dies in
  # `electron_main_delegate_mac.mm` with "Unable to find helper app" -- before it
  # opens a window, creates a user data directory or writes one line of log.
  # 0.8.33 and 0.8.49 shipped that way: unlaunchable on every Mac, and silent
  # about why, which is what left "Start it once" below blaming the runner.
  #
  # Three names change per helper, not one. The directory is what Electron looks
  # up; the executable inside it has to follow, because a helper's `Info.plist`
  # carries no `CFBundleExecutable` and macOS falls back to the bundle's base
  # name; and `CFBundleName` follows so the process does not report itself as
  # the editor this was built from.
  log "==> Renaming the Electron helper applications"
  FRAMEWORKS_DIR="${APP_ROOT}/Contents/Frameworks"
  for helper_suffix in "" " (GPU)" " (Plugin)" " (Renderer)"; do
    helper_old="${FRAMEWORKS_DIR}/${UPSTREAM_BUNDLE_NAME} Helper${helper_suffix}.app"
    helper_new="${FRAMEWORKS_DIR}/PartCAD IDE Helper${helper_suffix}.app"
    if [ ! -d "${helper_old}" ]; then
      # Not the name this build expected. There is exactly one helper per suffix
      # in the bundle, so if upstream has renamed them, say what is there and use
      # it rather than failing a build over a name -- but only when it is
      # unambiguous, because renaming the wrong directory produces the same dead
      # application this whole block exists to prevent.
      helper_found=""
      for candidate in "${FRAMEWORKS_DIR}"/*" Helper${helper_suffix}.app"; do
        [ -d "${candidate}" ] || continue
        [ -z "${helper_found}" ] || fail "more than one helper application matches
       '* Helper${helper_suffix}.app' in ${FRAMEWORKS_DIR}; expected ${helper_old}"
        helper_found="${candidate}"
      done
      [ -n "${helper_found}" ] ||
        fail "no helper application at ${helper_old}, and nothing matching
       '* Helper${helper_suffix}.app' beside it. The VSCodium bundle layout
       changed; renaming has to follow it, or the IDE does not start on macOS."
      warn "expected ${helper_old##*/}, found ${helper_found##*/}; renaming that instead"
      helper_old="${helper_found}"
    fi
    helper_old_executable="$(basename "${helper_old}" .app)"
    rm -rf "${helper_new}"
    mv "${helper_old}" "${helper_new}"
    mv "${helper_new}/Contents/MacOS/${helper_old_executable}" \
      "${helper_new}/Contents/MacOS/PartCAD IDE Helper${helper_suffix}"
    # The signature seals the names that just changed, so it cannot survive them.
    # The whole bundle is re-signed below, which covers these.
    rm -rf "${helper_new}/Contents/_CodeSignature"
    helper_id="$(printf '%s' "${helper_suffix}" | tr -d ' ()' | tr '[:upper:]' '[:lower:]')"
    "${PYTHON}" "${SCRIPT_DIR}/tools/brand.py" plist \
      --path "${helper_new}/Contents/Info.plist" \
      --name "PartCAD IDE Helper${helper_suffix}" \
      --identifier "org.partcad.ide.helper${helper_id}" \
      --version "${VERSION}"
  done

  # Everything above edited files inside a signed bundle, which invalidates the
  # signature: macOS then refuses to open the application at all. Ad-hoc signing
  # makes it launchable again. It is not a Developer ID signature and does not
  # make the application notarized -- `install.sh` clears the quarantine flag
  # for a user who installs it, and README.md says what to do otherwise.
  if command -v codesign >/dev/null 2>&1; then
    log "==> Signing the application bundle (ad-hoc)"
    codesign --force --deep --sign - "${APP_ROOT}" >/dev/null ||
      fail "ad-hoc signing failed; macOS will refuse to open this bundle"
  else
    fail "no codesign; macOS will refuse to open this bundle"
  fi
fi

if [ "${OS_NAME}" = "windows" ] && [ -f "${APP_ROOT}/partcad-ide.ico" ]; then
  # Looked up by three names, and then asked of npm directly, because
  # `command -v rcedit` says no on machines that have it: Git Bash resolves a
  # command name trying no extension and then `.exe`, never `.cmd`, and what
  # npm installs is `rcedit.cmd`. The CI build said "no rcedit on PATH" one
  # step after `npm install -g rcedit` reported success.
  RCEDIT=""
  for candidate in rcedit rcedit.cmd rcedit.exe; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      RCEDIT="${candidate}"
      break
    fi
  done
  if [ -z "${RCEDIT}" ]; then
    # ... and if npm's global directory is not on PATH at all, npm knows where
    # it is. Three Windows details decide whether that works, and the first
    # attempt at this got two of them wrong -- it still said "no rcedit found"
    # on a runner where `npm install -g rcedit` had just succeeded:
    #
    #   - `npm` is `npm.cmd` here, which `command -v` will not find by its bare
    #     name for the same reason it will not find `rcedit`;
    #   - `npm prefix -g` answers with a *Windows* path, `C:\npm\prefix`, and
    #     this shell cannot open one until `cygpath` converts it -- a `[ -f ]`
    #     on it is simply false, silently;
    #   - and that answer arrives with a trailing CR, which becomes part of the
    #     path if it is not stripped.
    #
    # On Windows the executables sit in the prefix itself, not in `bin`.
    NPM=""
    for candidate in npm npm.cmd; do
      if command -v "${candidate}" >/dev/null 2>&1; then
        NPM="${candidate}"
        break
      fi
    done
    if [ -n "${NPM}" ]; then
      NPM_PREFIX="$("${NPM}" prefix -g 2>/dev/null | tr -d '\r')"
      if [ -n "${NPM_PREFIX}" ] && command -v cygpath >/dev/null 2>&1; then
        NPM_PREFIX="$(cygpath -u "${NPM_PREFIX}")"
      fi
      if [ -n "${NPM_PREFIX}" ]; then
        for candidate in "${NPM_PREFIX}/rcedit.cmd" "${NPM_PREFIX}/rcedit"; do
          if [ -f "${candidate}" ]; then
            RCEDIT="${candidate}"
            break
          fi
        done
      fi
    fi
  fi
  if [ -n "${RCEDIT}" ]; then
    "${RCEDIT}" "${EXECUTABLE}" --set-icon "${APP_ROOT}/partcad-ide.ico" ||
      warn "could not set the executable's icon"
  else
    warn "no rcedit found; partcad-ide.exe keeps VSCodium's icon.
         Install it with: npm install -g rcedit"
  fi
fi

##############################################  SMOKE TEST  ##################################################

# `--version` through `bin/partcad-ide` says the *command line* runs. It does not
# say the application starts: that launcher ends in `ELECTRON_RUN_AS_NODE=1`,
# which is Electron being Node -- no browser process, no helper applications, no
# window. It printed a version out of a macOS bundle that could not launch at all
# for two releases. Kept, because a broken CLI is worth catching too, and no
# longer described as more than it is.
log "==> Checking the command line runs"
IDE_VERSION="$("${LAUNCHER}" --version | head -n 1)" ||
  fail "${LAUNCHER} does not run"
log "    ${LAUNCHER} --version -> ${IDE_VERSION}"

if [ "${INSTALL_EXTENSIONS}" = "1" ]; then
  log "==> Verifying the bundle"
  VERIFY_ARGS=(
    --resources "${RESOURCES_DIR}"
    --plan "${PLAN_FILE}"
    --executable "${EXECUTABLE}"
    --launcher "${LAUNCHER}"
  )
  if [ "${OS_NAME}" = "macos" ]; then
    VERIFY_ARGS+=(--app-root "${APP_ROOT}")
  fi
  if [ -n "${CLI_BUNDLE}" ]; then
    VERIFY_ARGS+=(--expect-tools)
  fi
  "${PYTHON}" "${SCRIPT_DIR}/tools/verify_bundle.py" "${VERIFY_ARGS[@]}"
fi

##############################################  THE ARCHIVE  #################################################

# Write "<sha256>  <name>" beside the file, the format `sha256sum -c` reads and
# the one `install.sh` verifies with.
checksum() {
  (cd "$(dirname "$1")" && "${PYTHON}" -c "
import hashlib, pathlib, sys
name = sys.argv[1]
digest = hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest()
pathlib.Path(name + '.sha256').write_text(f'{digest}  {name}\n', encoding='utf-8')
print(digest)
" "$(basename "$1")")
}

PRODUCED=""

if [ "${CREATE_ARCHIVE}" = "1" ]; then
  ARCHIVE="${OUTPUT_DIR}/partcad-ide-${VERSION}-${PLATFORM}.${ARCHIVE_EXT}"
  log "==> Packing ${ARCHIVE}"
  rm -f "${ARCHIVE}" "${ARCHIVE}.sha256"
  case "${ARCHIVE_EXT}" in
  tar.gz) tar -czf "${ARCHIVE}" -C "${OUTPUT_DIR}" "${APP_NAME}" ;;
  zip)
    # Windows is the only platform that packs a .zip, and Git Bash there ships
    # no `zip`: this used to die with "zip: command not found" -- but one step
    # after the verifier, which failed first, so nothing ever got here to say so.
    # Packed with the interpreter this script already requires for the checksum
    # and the branding, rather than by asking the runner to install a tool.
    # Entries are sorted, so the order does not follow whatever the filesystem
    # hands back. That pins the order only: a zip stores each entry's mtime, so
    # this is not a reproducible archive and nothing here claims to check one.
    # Symlinks are followed rather than stored, which the `zip -y` this replaces
    # would have preserved: a Windows VSCodium tree has none, and the platforms
    # whose bundles do are the ones packed by `tar` above.
    "${PYTHON}" -c "
import pathlib, sys, zipfile
archive, root, name = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
    for path in sorted((root / name).rglob('*')):
        bundle.write(path, path.relative_to(root).as_posix())
" "${ARCHIVE}" "${OUTPUT_DIR}" "${APP_NAME}"
    ;;
  esac
  checksum "${ARCHIVE}"
  PRODUCED="${PRODUCED} $(basename "${ARCHIVE}")"

  if [ "${OS_NAME}" = "macos" ] && [ "${CREATE_DMG}" = "1" ]; then
    DMG="${OUTPUT_DIR}/partcad-ide-${VERSION}-${PLATFORM}.dmg"
    log "==> Packing ${DMG}"
    rm -f "${DMG}" "${DMG}.sha256"
    DMG_STAGE="${WORK_DIR}/dmg"
    rm -rf "${DMG_STAGE}"
    mkdir -p "${DMG_STAGE}"
    cp -R "${APP_ROOT}" "${DMG_STAGE}/"
    # The /Applications alias is the "drag this there" half of the window every
    # macOS user has seen.
    ln -s /Applications "${DMG_STAGE}/Applications"
    # A few attempts, each saying why it failed. `hdiutil create` on a hosted
    # macOS runner fails now and then and passes when run again -- on 0.10.10 it
    # did on both macOS legs at once, the time before on one -- and it used to
    # run with `-quiet`, so all the log ever held was the exit status. What it
    # prints is kept out of the log while it works and shown when it does not.
    HDIUTIL_LOG="${WORK_DIR}/hdiutil.log"
    attempt=1
    until hdiutil create -volname "PartCAD IDE" -srcfolder "${DMG_STAGE}" -ov -format UDZO "${DMG}" \
      >"${HDIUTIL_LOG}" 2>&1; do
      warn "hdiutil could not create ${DMG} (attempt ${attempt}): $(tr '\n' ' ' <"${HDIUTIL_LOG}")"
      if [ "${attempt}" -ge 3 ]; then
        fail "hdiutil could not create ${DMG}; see above"
      fi
      rm -f "${DMG}"
      sleep $((attempt * 10))
      attempt=$((attempt + 1))
    done
    checksum "${DMG}"
    PRODUCED="${PRODUCED} $(basename "${DMG}")"
  fi
fi

#############################################  THE INSTALLER  ################################################

# Windows has no equivalent of `install.sh`: a .zip to unpack leaves no Start
# menu entry, nothing on PATH and nothing to uninstall. This is that, built with
# Inno Setup, which is what the editors this one is made from use as well.
if [ "${OS_NAME}" = "windows" ] && [ "${CREATE_INSTALLER}" = "1" ]; then
  ISCC=""
  for candidate in \
    "iscc" \
    "ISCC.exe" \
    "/c/Program Files (x86)/Inno Setup 6/ISCC.exe" \
    "/c/Program Files/Inno Setup 6/ISCC.exe"; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      ISCC="${candidate}"
      break
    fi
  done

  if [ -z "${ISCC}" ]; then
    warn "no Inno Setup compiler (ISCC) found; built the .zip but no installer.
         Install it from https://jrsoftware.org/isdl.php, or with:
           choco install innosetup
         Inno Setup 6.3 or newer is needed for the architecture directives."
  else
    INSTALLER_NAME="partcad-ide-${VERSION}-${PLATFORM}-setup"
    INSTALLER="${OUTPUT_DIR}/${INSTALLER_NAME}.exe"
    # Setup cannot install a file whose path is longer than MAX_PATH, and nothing
    # makes it: it is not long-path aware and refuses the \\?\ prefix. One that
    # is stops an installation partway through, on the user's machine, and Setup
    # rolls everything back -- which is how 2026.10.0 of the Python extension
    # broke it. So every file is measured here against where Setup may put it,
    # and against where the compiler reads it from, which is no better off.
    log "==> Checking every path fits under MAX_PATH once installed"
    "${PYTHON}" "${SCRIPT_DIR}/tools/check_install_paths.py" \
      --root "${APP_ROOT}" \
      --location "$(cygpath -w "${APP_ROOT}")"
    log "==> Building ${INSTALLER} with ${ISCC}"
    rm -f "${INSTALLER}" "${INSTALLER}.sha256"
    # MSYS2_ARG_CONV_EXCL stops Git Bash from rewriting the /D and /O switches
    # into paths on the way to a native Windows program, which is what turns
    # "/O<dir>" into "O:\<dir>" and the build into a puzzle.
    ISCC_ARGS=("/Qp" "/DVersion=${VERSION}")
    # The application, named absolutely rather than through the '..\..\' the
    # .iss falls back to. Inno resolves a relative source against the script's
    # own directory and opens it without normalizing it first, so every path it
    # touches carries an extra 'ide\standalone\installer\..\..\' -- 31
    # characters. The deepest file in the application is 245 characters
    # absolute and 276 spelled that way; MAX_PATH is 260, and the compiler is
    # not long-path aware, so it aborted with "The system cannot find the path
    # specified" naming neither a line nor a file. Measured on the runner: a
    # probe compiling that one directory through '..\..\' fails with "No files
    # found matching", and the same files named absolutely compile.
    ISCC_ARGS+=("/DAppDir=$(cygpath -w "${APP_ROOT}")")
    # Absolute for the same reason, and because this one is relative to the
    # .iss rather than to the application: #553 moved that file a level
    # deeper and its '..\..\LICENSE.txt' started resolving inside 'ide/'.
    ISCC_ARGS+=("/DLicenseFile=$(cygpath -w "${REPO_ROOT}/LICENSE.txt")")
    # Where the wizard's two images are, absolute for the same reason. They are
    # named in the source tree rather than in the application: the installer
    # draws them, so there is no reason for every installation to carry a copy.
    ISCC_ARGS+=("/DBranding=$(cygpath -w "${SCRIPT_DIR}/resources")")
    if [ -f "${APP_ROOT}/partcad-ide.ico" ]; then
      ISCC_ARGS+=("/DHaveIcon=1")
    fi
    ISCC_ARGS+=(
      "/O$(cygpath -w "${OUTPUT_DIR}")"
      "/F${INSTALLER_NAME}"
      "$(cygpath -w "${SCRIPT_DIR}/installer/partcad-ide.iss")"
    )
    MSYS2_ARG_CONV_EXCL="*" "${ISCC}" "${ISCC_ARGS[@]}"
    [ -f "${INSTALLER}" ] || fail "Inno Setup reported success but produced no ${INSTALLER}"
    checksum "${INSTALLER}"
    PRODUCED="${PRODUCED} $(basename "${INSTALLER}")"
  fi
fi

log ""
log "The PartCAD IDE ${VERSION} for ${PLATFORM} is in ${OUTPUT_DIR}:"
log "  ${APP_NAME}"
for produced in ${PRODUCED}; do
  log "  ${produced}"
done
