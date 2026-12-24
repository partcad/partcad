#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Updating the PartCAD installation itself.

PartCAD ships in two shapes and both have to be updatable by the same gesture:
the Python wheel on PyPI (`pip install -U partcad`) and the standalone
PyInstaller bundle that carries its own interpreter (installed by `install.sh`,
or downloaded by the VS Code extension). This module is the one place that knows
the difference.

It lives in `partcad-client` because **updating an installation is a
client-side operation**: it is *this* machine's copy of PartCAD that gets
replaced, by the process that runs from it. A daemon must not do it -- a daemon
can be remote, where "update PartCAD" would mean updating somebody else's
installation.

Even so, nothing here knows what a daemon is. A caller passes ``before_install``,
which runs once a newer version is confirmed and before the first byte is
written; `pc upgrade` uses it to stop every daemon running locally (through
:mod:`partcad_client.daemon`) and wait for them, because they are all
executing the files about to be replaced.

The other rule is **never write over the running installation**. The standalone
bundle is installed side by side, under ``<install-dir>/<version>/``, exactly the
layout ``install.sh`` produces; the launcher symlinks are then repointed. That is
what makes the update safe on Windows, where overwriting a running executable
fails outright, what lets the frozen `pc` update itself, and what leaves a daemon
that outlived the stop still serving from intact files.

Which standalone bundle to download is **not** a question about this machine
alone. The bundles are named after the OS version they were frozen on
(``ubuntu-24.04-x86_64``, not ``linux-x86_64``), because a frozen bundle links
against the C library of its builder and runs on that release and newer. Which
of those a given release carries is a property of the release, so the release
says: ``platforms.json`` beside the archives lists them, best first, and
:func:`select_platforms` narrows that list to the builds this machine can run --
the same policy ``install.sh`` applies to its own hardcoded lists.

Superseded bundles are then removed -- all of them, including the one this
process is running from, which cannot delete itself and is handed to a detached
reaper that waits for this process to exit first. See :func:`_reap_after_exit`.
"""

import contextlib
import glob
import json
import ntpath
import os
import platform
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from hashlib import sha256
from typing import Callable, List, Optional

from partcad_utils import app_image

from . import __version__

# How PartCAD was installed.
KIND_STANDALONE = "standalone"  # the frozen PyInstaller bundle
KIND_WHEEL = "wheel"  # `pip install partcad`
KIND_SOURCE = "source"  # an editable install of a source checkout
KIND_IDE_MANAGED = "ide-managed"  # a bundle an editor extension downloaded and owns
KIND_IMAGE = "image"  # the PartCAD container image, `ghcr.io/partcad/partcad`

# Set by the PartCAD extension on the terminals it opens, beside the PATH entry
# that puts these tools there in the first place. An extension-managed bundle is
# replaced by updating the extension, so `pc upgrade` inside one has to refuse:
# it would install a second copy the extension does not know about, and the
# extension would go on running the old one.
#
# The variable is the exact signal for the case it covers -- a terminal the
# extension opened -- and `_is_extension_managed()` below is the fallback for a
# bundle reached any other way.
MANAGED_BY_ENV = app_image.MANAGED_BY_ENV
MANAGED_BY_EXTENSION = "vscode-extension"

DEFAULT_REPOSITORY = "partcad/partcad"

# The distributions this repository publishes, in the order that matters here.
# `partcad` first: it is the wheel, every package is inside it, so it is what a
# version lookup should ask PyPI about and what an installation with nothing
# recognisable in it should get. `partcad-cli` second: the compatibility shim,
# no code of its own, only an `==` pin on `partcad` at the same version. It is
# listed so that an installation which arrived through the old name is upgraded
# through it too -- upgrading only `partcad` would leave the shim pinning the
# version just replaced, and pip would put that version back.
DISTRIBUTIONS = (
    "partcad",
    "partcad-cli",
)

# The executables a standalone bundle contains, which is also what `install.sh`
# links into the bin directory.
BUNDLE_EXECUTABLES = ("pc", "partcad", "partcad-json-rpc")

# The release manifest: which platform builds a release actually carries, and in
# which order to try them. Published beside the archives by
# "dev-tools/release/platforms-manifest.sh".
MANIFEST_NAME = "platforms.json"

USER_AGENT = "partcad-selfupdate"
NETWORK_TIMEOUT = 30.0


class SelfUpdateError(RuntimeError):
    """The installation cannot be updated, with a message saying what to do."""


class _NotPublished(SelfUpdateError):
    """A release asset is not there. Not fatal on its own: try the next build."""


def _noop(_message: str) -> None:
    pass


# ---------------------------------------------------------------------------
# What is installed, and where
# ---------------------------------------------------------------------------


def _is_extension_managed() -> bool:
    """Is this a bundle the PartCAD editor extension downloaded and owns?

    Two signals, because they cover different ways of arriving here. The
    environment variable is set by the extension on the terminals it opens, so it
    is exact and works in any editor built on VS Code. The path check catches a
    bundle reached from somewhere else -- a plain OS terminal, a script -- by the
    one thing every such install has in common: the extension downloads into its
    own `globalStorageUri`, and no other installer writes there. Both segments
    are required, so an unrelated `globalStorage` directory is not enough.
    """
    if os.environ.get(MANAGED_BY_ENV) == MANAGED_BY_EXTENSION:
        return True
    if not getattr(sys, "frozen", False):
        return False
    parts = os.path.abspath(sys.executable).split(os.sep)
    return "globalStorage" in parts and "partcad-bundle" in parts


def installation_kind() -> str:
    """Classify this installation as standalone, wheel, source, extension-managed, or the image."""
    if _is_extension_managed():
        return KIND_IDE_MANAGED
    # The image's PartCAD is a wheel in `site-packages`, so without this it would
    # read as `KIND_WHEEL` and `pc upgrade` would pip-install a newer one into a
    # container -- gone the next time the image is run, and meanwhile replacing
    # the PartCAD that image was tested with. A newer PartCAD is a newer image.
    if app_image.running_in_image():
        return KIND_IMAGE
    if getattr(sys, "frozen", False):
        return KIND_STANDALONE
    module_path = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
    # A wheel lands in site-packages/dist-packages; anything else (an editable
    # install, a repository checkout on PYTHONPATH) is a working copy that pip
    # must not overwrite.
    if any(part in ("site-packages", "dist-packages") for part in module_path.split(os.sep)):
        return KIND_WHEEL
    return KIND_SOURCE


def current_version() -> str:
    """The version of the running installation.

    Every component in the monorepo is released under one version, so this
    package's own is the installation's.
    """
    return __version__


def bundle_dir() -> str:
    """Directory of the running standalone bundle (its executables live in it).

    ``sys.executable`` may be reached through the ``~/.local/bin`` symlink that
    ``install.sh`` creates, so it is resolved: the update has to reason about
    where the bundle *is*, not about how it was invoked.
    """
    return os.path.dirname(os.path.realpath(sys.executable))


def install_dir() -> str:
    """Directory holding the versioned bundle directories."""
    return os.path.dirname(bundle_dir())


def repository() -> str:
    """The GitHub repository releases are downloaded from.

    ``PARTCAD_REPOSITORY`` overrides it, as it does for ``install.sh``, so a fork
    or a staging repository is exercised the same way everywhere.
    """
    return os.environ.get("PARTCAD_REPOSITORY") or DEFAULT_REPOSITORY


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------


def _parse_version(value: str):
    """A sortable version key. Falls back to a numeric split without packaging."""
    try:
        from packaging.version import InvalidVersion, Version

        try:
            return Version(value)
        except InvalidVersion:
            return None
    except ImportError:  # pragma: no cover - packaging is a hard dependency
        parts = re.findall(r"\d+", value)
        return tuple(int(p) for p in parts) if parts else None


def is_newer(candidate: str, than: str) -> bool:
    """True if ``candidate`` is a strictly newer version than ``than``.

    Unparseable versions compare as "different means newer": a user who pinned a
    version PartCAD cannot parse still gets to install it.
    """
    left, right = _parse_version(candidate), _parse_version(than)
    if left is None or right is None or type(left) is not type(right):
        return candidate != than
    return left > right  # pyright: ignore[reportOperatorIssue]  # one type, checked above


def latest_version(kind: Optional[str] = None, repo: Optional[str] = None) -> str:
    """The newest version published for this kind of installation."""
    kind = kind or installation_kind()
    if kind == KIND_STANDALONE:
        return _latest_release_tag(repo or repository())
    return _latest_pypi_version()


def _latest_release_tag(repo: str) -> str:
    """The tag of the latest GitHub release, which is also the bundle version."""
    body = _http_get(
        "https://api.github.com/repos/%s/releases/latest" % repo, {"Accept": "application/vnd.github+json"}
    )
    tag = json.loads(body.decode("utf-8")).get("tag_name")
    if not tag:
        raise SelfUpdateError("could not determine the latest release of %s" % repo)
    return tag


def _latest_pypi_version() -> str:
    """The newest version on PyPI of whichever distribution is installed."""
    for dist in _installed_distributions() or [DISTRIBUTIONS[0]]:
        body = _http_get("https://pypi.org/pypi/%s/json" % dist, {"Accept": "application/json"})
        version = json.loads(body.decode("utf-8")).get("info", {}).get("version")
        if version:
            return version
    raise SelfUpdateError("could not determine the latest PartCAD version on PyPI")


def _installed_distributions() -> List[str]:
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as dist_version

    installed = []
    for dist in DISTRIBUTIONS:
        try:
            dist_version(dist)
        except PackageNotFoundError:
            continue
        installed.append(dist)
    return installed


def check(repo: Optional[str] = None, to_version: Optional[str] = None) -> dict:
    """Report what is installed and whether something newer is available.

    Never touches the installation and never stops a daemon: this is the half of
    the update a caller can run whenever it likes.

    ``to_version`` names a specific version instead of looking one up. It is an
    instruction, not a candidate: any version other than the installed one counts
    as "available", so pinning to an older one downgrades rather than silently
    doing nothing.
    """
    kind = installation_kind()
    current = current_version()
    if kind == KIND_IDE_MANAGED:
        return {
            "kind": kind,
            "current": current,
            "latest": None,
            "pinned": to_version,
            "update_available": False,
            "reason": (
                "This PartCAD was installed by the PartCAD editor extension, which owns it. "
                "Update the extension instead -- your editor's Extensions view, or "
                '"Update PartCAD" in the PartCAD Explorer -- and it will bring a matching '
                "PartCAD with it. Upgrading from here would install a second copy the "
                "extension does not know about."
            ),
        }
    if kind == KIND_IMAGE:
        return {
            "kind": kind,
            "current": current,
            "latest": None,
            "pinned": to_version,
            "update_available": False,
            "reason": (
                "This PartCAD is the PartCAD container image, and is replaced by pulling a newer one: "
                "`docker pull %s:%s` on the machine that runs it. Upgrading from inside the container would "
                "change only this container, and the next `docker run` would start the old PartCAD again."
                % (app_image.image(), to_version or "latest")
            ),
        }
    if kind == KIND_SOURCE:
        return {
            "kind": kind,
            "current": current,
            "latest": None,
            "pinned": to_version,
            "update_available": False,
            "reason": (
                "PartCAD runs from a source checkout (an editable install); "
                "update it with git rather than with `pc upgrade`"
            ),
        }
    latest = to_version or latest_version(kind, repo)
    available = latest != current if to_version else is_newer(latest, current)
    return {
        "kind": kind,
        "current": current,
        "latest": latest,
        "pinned": to_version,
        "update_available": available,
        "reason": None,
    }


# ---------------------------------------------------------------------------
# Updating
# ---------------------------------------------------------------------------


def update(
    repo: Optional[str] = None,
    to_version: Optional[str] = None,
    log: Callable[[str], None] = _noop,
    before_install: Optional[Callable[[], None]] = None,
) -> dict:
    """Update the PartCAD installation in place. Returns the :func:`check` report.

    The report carries ``updated``: False means there was nothing newer to
    install (the common case), not that anything failed. Raises
    :class:`SelfUpdateError` when the installation cannot be updated at all.

    ``before_install`` runs once a newer version has been confirmed and before
    anything is written, and only then -- so a caller can put whatever it needs
    to quiesce there (`pc upgrade` stops every local daemon and waits for them)
    without a no-op update costing anybody anything.
    """
    status = check(repo, to_version)
    if status["reason"]:
        raise SelfUpdateError(status["reason"])
    if not status["update_available"]:
        log("PartCAD %s is up to date." % status["current"])
        return {**status, "updated": False}

    log("Updating PartCAD from %s to %s..." % (status["current"], status["latest"]))

    if before_install is not None:
        before_install()

    if status["kind"] == KIND_STANDALONE:
        location = _install_standalone(status["latest"], repo or repository(), log)
    else:
        location = _install_wheels(status["pinned"], log)

    log("PartCAD %s is installed in %s." % (status["latest"], location))
    return {**status, "updated": True, "location": location}


# ---------------------------------------------------------------------------
# The standalone bundle
# ---------------------------------------------------------------------------


def host_platform() -> tuple:
    """``(os, arch)`` of this machine, in the names the release manifest uses."""
    os_names = {"linux": "linux", "darwin": "macos", "win32": "windows"}
    machine_names = {
        "x86_64": "x86_64",
        "amd64": "x86_64",
        "arm64": "arm64",
        "aarch64": "arm64",
    }
    os_name = os_names.get(sys.platform)
    arch = machine_names.get(platform.machine().lower())
    if not os_name or not arch:
        raise SelfUpdateError(
            "no standalone PartCAD bundle is published for %s/%s" % (sys.platform, platform.machine())
        )
    return os_name, arch


def archive_extension(os_name: str) -> str:
    """The archive format the bundles are published in for ``os_name``.

    ``dev-tools/pyinstaller/build.sh`` is what writes these names, and xz is
    what it compresses with everywhere but Windows: the bundle is native code
    and an unpacked OpenSCAD, on which xz is worth about a quarter of the
    download over gzip. ``_extract`` reads the compression out of the archive
    rather than out of this name, so the two can only disagree about which file
    to fetch.
    """
    return "zip" if os_name == "windows" else "tar.xz"


def host_release() -> Optional[str]:
    """This machine's OS release as ``"<name>-<version>"``, or None if unknown.

    The same question ``install.sh`` asks, and the same two answers it can give:
    an Ubuntu version out of ``/etc/os-release``, or a macOS major version. Every
    other machine is deliberately "unknown" -- a non-Ubuntu Linux cannot be lined
    up against a build named after an Ubuntu release, and Windows builds are
    named after the runner image, which is not a version this machine has.
    """
    if sys.platform.startswith("linux"):
        return _linux_release()
    if sys.platform == "darwin":
        # The major version is the compatibility boundary; the point release is
        # not, which is why the builds are named "macos-15" and not "macos-15.3".
        major = (platform.mac_ver()[0] or "").split(".")[0]
        return "macos-%s" % major if major else None
    return None


def _linux_release() -> Optional[str]:
    try:
        fields = {}
        with open("/etc/os-release", "r", encoding="utf-8") as stream:
            for line in stream:
                key, separator, value = line.strip().partition("=")
                if separator:
                    fields[key] = value.strip().strip('"').strip("'")
    except OSError:
        return None
    if fields.get("ID") != "ubuntu":
        return None
    version = fields.get("VERSION_ID")
    return "ubuntu-%s" % version if version else None


def _version_tuple(value: str) -> tuple:
    """A comparable version. Non-digits are dropped, missing fields count as 0."""
    fields = []
    for field in value.split("."):
        digits = "".join(character for character in field if character.isdigit())
        fields.append(int(digits) if digits else 0)
    return tuple(fields)


def _version_le(left: tuple, right: tuple) -> bool:
    """True when ``left <= right``, padding the shorter one with zeroes.

    ``(24,) <= (24, 0)`` has to hold both ways round, which plain tuple
    comparison does not give: Python orders the shorter tuple first.
    """
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) <= right + (0,) * (width - len(right))


def _split_release(value: str) -> Optional[tuple]:
    """``("ubuntu", (24, 4))`` for ``"ubuntu-24.04"``; None without a version."""
    name, _, version = value.partition("-")
    if not name or not version:
        return None
    return name, _version_tuple(version)


def _platform_release(platform_name: str) -> Optional[tuple]:
    """The OS release a build was frozen on, from its platform id.

    ``"ubuntu-24.04-x86_64"`` is ``("ubuntu", (24, 4))``; ``"linux-x86_64"`` --
    an IDE archive, built once per operating system rather than per OS version
    -- carries no release and is None.
    """
    head, _, _arch = platform_name.rpartition("-")
    return _split_release(head) if head else None


def _manifest_object(value: object, where: str) -> dict:
    """One level of ``manifest[kind][os][arch]``, as an object.

    Missing and malformed are not the same answer. A release that publishes
    nothing for this kind or this operating system simply says nothing about it,
    and the caller reports that against the release. A level that is there but is
    not an object means the manifest does not have the shape every client reads
    it by, and that has to be said here: walking on would raise an
    ``AttributeError`` from somewhere with no idea which file was wrong.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SelfUpdateError(
            "the release manifest is malformed: %s is %s, not an object" % (where, type(value).__name__)
        )
    return value


def _manifest_platform_list(value: object, where: str) -> List[str]:
    """The platform ids one level of the manifest lists, validated.

    A string is rejected rather than accepted as a one-element list, which is the
    whole point of checking: iterating a string yields its characters, and the
    installer would go looking for archives named "a", "b" and "c" instead of
    saying the manifest was wrong.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise SelfUpdateError(
            "the release manifest is malformed: %s is %s, not a list of platform ids" % (where, type(value).__name__)
        )
    for entry in value:
        if not isinstance(entry, str) or not entry:
            raise SelfUpdateError("the release manifest is malformed: %s lists %r, not a platform id" % (where, entry))
    return list(value)


def select_platforms(manifest: dict, kind: str, os_name: str, arch: str, release: Optional[str] = None) -> List[str]:
    """The builds in ``manifest`` worth trying on this machine, best first.

    ``manifest[kind][os][arch]`` is what the release actually published, newest
    build first. This applies the policy ``install.sh`` applies to its own
    hardcoded lists, and for the same reason: a frozen bundle needs the C library
    of the machine that froze it or newer, so a build newer than this machine is
    dropped rather than offered and left to fail at first start. A machine whose
    release cannot be established -- Windows, a non-Ubuntu Linux -- gets the list
    backwards instead, oldest and therefore most portable build first. An OS
    older than every build gets the oldest one anyway, as the only candidate with
    a chance.
    """
    by_os = _manifest_object(manifest.get(kind), kind)
    by_arch = _manifest_object(by_os.get(os_name), "%s.%s" % (kind, os_name))
    published = _manifest_platform_list(by_arch.get(arch), "%s.%s.%s" % (kind, os_name, arch))
    if not published:
        return []
    host = _split_release(release) if release else None
    releases = [(entry, _platform_release(entry)) for entry in published]
    if host is None or not any(found and found[0] == host[0] for _, found in releases):
        return list(reversed(published))
    usable = [entry for entry, found in releases if found and found[0] == host[0] and _version_le(found[1], host[1])]
    return usable or [published[-1]]


def fetch_manifest(base_url: str) -> dict:
    """The release manifest published beside the archives.

    Which builds a release carries is a property of the release, not of this
    machine: the bundles are named after the OS version they were frozen on, and
    that set changes as builders come and go. So the release says, and this
    reads it, rather than a client guessing a name that may not exist.
    """
    url = "%s/%s" % (base_url, MANIFEST_NAME)
    try:
        body = _http_get(url)
    except SelfUpdateError as e:
        raise SelfUpdateError(
            "%s is not published, so there is no way to tell which standalone bundles "
            "this release carries. Releases made before the manifest existed cannot be "
            "installed by `pc upgrade`; install one with install.sh, or update to a "
            "release that publishes %s." % (url, MANIFEST_NAME)
        ) from e
    try:
        manifest = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise SelfUpdateError("%s is not valid JSON: %s" % (url, e)) from e
    if not isinstance(manifest, dict):
        raise SelfUpdateError("%s does not contain a release manifest" % url)
    return manifest


def release_platforms(base_url: str, kind: str = "bundle") -> List[str]:
    """The platform ids to try for this machine, best first."""
    os_name, arch = host_platform()
    platforms = select_platforms(fetch_manifest(base_url), kind, os_name, arch, host_release())
    if not platforms:
        raise SelfUpdateError("the release at %s publishes no standalone bundle for %s/%s" % (base_url, os_name, arch))
    return platforms


def _install_standalone(version: str, repo: str, log: Callable[[str], None]) -> str:
    """Download the release bundle and install it beside the running one."""
    os_name, _arch = host_platform()
    ext = archive_extension(os_name)
    base_url = os.environ.get("PARTCAD_BASE_URL") or "https://github.com/%s/releases/download/%s" % (repo, version)
    candidates = release_platforms(base_url)

    root = install_dir()
    target = os.path.join(root, version)
    running = bundle_dir()
    if os.path.exists(target) and os.path.realpath(target) == os.path.realpath(running):
        # Only reachable if the running bundle sits in a directory named after a
        # version it is not -- a hand-assembled installation. Refuse: unpacking
        # into it would nest a bundle inside the one being executed.
        raise SelfUpdateError(
            "the running PartCAD bundle is installed at %s, which is where %s belongs; "
            "reinstall it with install.sh" % (running, version)
        )

    with tempfile.TemporaryDirectory(prefix="partcad-update-", dir=_staging_parent(root)) as staging:
        archive_path = _download_bundle(base_url, version, candidates, ext, staging, log)

        log("Unpacking...")
        _extract(archive_path, staging, ext)
        unpacked = os.path.join(staging, "partcad")
        if not os.path.isdir(unpacked):
            raise SelfUpdateError("the archive does not look like a PartCAD bundle")

        os.makedirs(root, exist_ok=True)
        # Move an existing copy of the same version aside first, so a failure
        # here cannot leave a half-deleted installation behind (as install.sh
        # does). It is never the running bundle: that was refused above.
        if os.path.exists(target):
            shutil.rmtree(target + ".old", ignore_errors=True)
            os.replace(target, target + ".old")
        shutil.move(unpacked, target)
        shutil.rmtree(target + ".old", ignore_errors=True)

    _make_executable(target)
    _relink_launchers(target, root, log)
    _prune_old_versions(root, keep=target, running=running, log=log)
    return target


def _download_bundle(
    base_url: str,
    version: str,
    candidates: List[str],
    ext: str,
    staging: str,
    log: Callable[[str], None],
) -> str:
    """Download the first candidate the release actually has. Returns its path.

    The manifest says what was published, so the first candidate is normally the
    one that arrives. It can still be absent -- a builder that failed after the
    manifest was written, a mirror behind ``PARTCAD_BASE_URL`` that carries part
    of a release -- and every later candidate is a bundle this machine can run
    too, so a missing one moves on the way ``install.sh`` does.
    """
    last_error = None
    for platform_name in candidates:
        archive = "partcad-%s-%s.%s" % (version, platform_name, ext)
        url = "%s/%s" % (base_url, archive)
        archive_path = os.path.join(staging, archive)
        log("Downloading %s..." % url)
        try:
            _download(url, archive_path)
        except _NotPublished as e:
            log("Warning: %s" % e)
            last_error = e
            continue
        _verify_checksum(url, archive_path, log)
        return archive_path
    raise SelfUpdateError(
        "no build of %s at %s for this machine. Tried: %s%s"
        % (version, base_url, ", ".join(candidates), (" (%s)" % last_error) if last_error else "")
    )


def _staging_parent(root: str) -> Optional[str]:
    """Where to unpack before the move: the install directory when it is writable.

    ``shutil.move`` across filesystems degrades to a ~180MB copy, and the system
    temp directory is a separate (often much smaller) filesystem on exactly the
    machines this runs on. Falling back to the default keeps a read-only install
    directory failing on the move rather than on the staging.
    """
    with contextlib.suppress(OSError):
        os.makedirs(root, exist_ok=True)
        if os.access(root, os.W_OK):
            return root
    return None


def _make_executable(target: str) -> None:
    for name in BUNDLE_EXECUTABLES:
        path = os.path.join(target, name + (".exe" if os.name == "nt" else ""))
        if os.path.isfile(path):
            with contextlib.suppress(OSError):
                os.chmod(path, 0o755)


def _relink_launchers(target: str, root: str, log: Callable[[str], None]) -> None:
    """Repoint the ``pc``/``partcad`` symlinks at the version just installed.

    Only links that already point into this installation directory are touched:
    anything else on PATH by that name -- a wheel's ``pc`` above all -- belongs
    to somebody else, the same rule ``install.sh --uninstall`` follows.
    """
    if os.name == "nt":  # pragma: no cover - install.sh does not run on Windows
        return
    relinked = []
    for bin_dir in _bin_dirs():
        for name in BUNDLE_EXECUTABLES:
            link = os.path.join(bin_dir, name)
            if not os.path.islink(link):
                continue
            if not os.path.realpath(link).startswith(os.path.realpath(root) + os.sep):
                continue
            new_target = os.path.join(target, name)
            if not os.path.isfile(new_target):
                continue
            with contextlib.suppress(OSError):
                os.remove(link)
                os.symlink(new_target, link)
                relinked.append(link)
    if relinked:
        log("Updated the launchers: %s" % ", ".join(sorted(relinked)))


def _bin_dirs() -> List[str]:
    """Directories that may hold the launcher symlinks, in install.sh's order."""
    dirs = []
    configured = os.environ.get("PARTCAD_BIN_DIR")
    if configured:
        dirs.append(configured)
    dirs.append(os.path.join(os.path.expanduser("~"), ".local", "bin"))
    dirs.extend(entry for entry in (os.environ.get("PATH") or "").split(os.pathsep) if entry)
    seen, unique = set(), []
    for entry in dirs:
        resolved = os.path.abspath(os.path.expanduser(entry))
        if resolved not in seen and os.path.isdir(resolved):
            seen.add(resolved)
            unique.append(resolved)
    return unique


def _prune_old_versions(root: str, keep: str, running: str, log: Callable[[str], None]) -> None:
    """Delete every superseded bundle. A bundle is ~180MB unpacked, so all of it.

    ``running`` -- the bundle this process is executing out of -- is superseded
    too, and it is the one directory that cannot simply be removed: on Windows
    deleting a running executable fails outright, and on POSIX a PyInstaller
    bundle loads shared libraries out of its own directory as it goes. It is
    handed to :func:`_reap_after_exit` instead, which removes it once this
    process is gone. Everything else goes now.
    """
    protect = os.path.realpath(keep)
    removed, deferred = [], None
    for entry in sorted(glob.glob(os.path.join(root, "*"))):
        if not os.path.isdir(entry) or os.path.islink(entry):
            continue
        if os.path.realpath(entry) == protect:
            continue
        # Only directories that hold a bundle, so an unrelated neighbour of the
        # installation directory is never touched.
        if not os.path.isfile(os.path.join(entry, "pc" + (".exe" if os.name == "nt" else ""))):
            continue
        if os.path.realpath(entry) == os.path.realpath(running):
            deferred = entry
            continue
        try:
            shutil.rmtree(entry)
            removed.append(os.path.basename(entry))
        except OSError as e:
            log("Warning: could not remove the previous bundle %s: %s" % (entry, e))
    if removed:
        log("Removed the previous bundle(s): %s" % ", ".join(removed))
    if deferred:
        _reap_after_exit(deferred, log)


def _reap_after_exit(path: str, log: Callable[[str], None]) -> None:
    """Remove ``path`` once this process has exited, from a detached helper.

    The helper is a shell loop rather than a PartCAD executable, deliberately:
    it must not run out of the directory it is deleting, and it must outlive
    this process without holding its streams open. `sh` is on every POSIX
    machine and `cmd` on every Windows one, so this needs nothing installed.

    Best effort by design. If the helper cannot be started the directory simply
    stays, is reported, and the next update removes it -- the same place this
    ends up if the machine loses power mid-loop.
    """
    pid = os.getpid()
    try:
        if os.name == "nt":  # pragma: no cover - exercised only on Windows
            # `tasklist` filtered by PID prints a header only once the process
            # is gone, which is what `find` keys on.
            command = (
                'for /l %%x in (1,0,2) do @( tasklist /fi "PID eq {pid}" | find "{pid}" >nul '
                '|| ( rmdir /s /q "{path}" & exit ) ) & timeout /t 1 >nul'
            ).format(pid=pid, path=path)
            subprocess.Popen(  # nosec B603 - argv is built here, not from input
                ["cmd", "/c", command],
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                close_fds=True,
            )
        else:
            script = "while kill -0 %d 2>/dev/null; do sleep 0.2; done; rm -rf %s" % (
                pid,
                shlex.quote(path),
            )
            subprocess.Popen(  # nosec B603 - argv is built here, not from input
                ["/bin/sh", "-c", script],
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
    except OSError as e:
        log("Warning: %s could not be scheduled for removal (%s); the next update will remove it." % (path, e))
        return
    log("The previous bundle %s will be removed when this command exits." % path)


def _download(url: str, dest: str) -> None:
    try:
        with _urlopen(url) as response, open(dest, "wb") as out:
            shutil.copyfileobj(response, out)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise _NotPublished(
                "no build was published at %s. See the releases page for what is available." % url
            ) from e
        raise SelfUpdateError("download failed (HTTP %s): %s" % (e.code, url)) from e
    except (urllib.error.URLError, OSError) as e:
        # A "file://" base URL -- a local mirror, or the archives of a CI run --
        # reports a missing asset as a missing file rather than as a 404.
        if isinstance(getattr(e, "reason", e), FileNotFoundError):
            raise _NotPublished("there is no %s" % url) from e
        raise SelfUpdateError("download failed: %s: %s" % (url, e)) from e


def _http_get(url: str, headers: Optional[dict] = None) -> bytes:
    try:
        with _urlopen(url, headers) as response:
            return response.read()
    except (urllib.error.URLError, OSError) as e:
        raise SelfUpdateError("could not reach %s: %s" % (url, e)) from e


def _urlopen(url: str, headers: Optional[dict] = None):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(request, timeout=NETWORK_TIMEOUT)  # nosec B310 - https URLs built above


def _verify_checksum(url: str, archive_path: str, log: Callable[[str], None]) -> None:
    """Compare the archive against the published checksum.

    HTTPS already authenticates the transfer, so the checksum is here to catch a
    truncated or corrupted download: an *unavailable* checksum is a warning, a
    mismatching one is fatal -- a corrupted bundle must never be unpacked and
    executed.
    """
    try:
        expected = _http_get(url + ".sha256").decode("utf-8").strip().split()[0]
    except (SelfUpdateError, IndexError, UnicodeDecodeError) as e:
        log("Warning: no checksum published next to the archive, skipping verification (%s)" % e)
        return
    digest = sha256()
    with open(archive_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise SelfUpdateError("checksum mismatch, the download is corrupted")
    log("Checksum verified.")


def _extract(archive_path: str, dest: str, ext: str) -> None:
    if ext == "zip":
        with zipfile.ZipFile(archive_path) as zf:
            _reject_traversal(zf.namelist(), dest)
            zf.extractall(dest)  # nosec B202 - members validated above
        # ZIP carries no POSIX mode bits that Python restores, so the
        # executables come out unreadable as programs; _make_executable fixes
        # the launchers and the loader finds the rest through the bundle.
        return
    # "r:*" rather than "r:gz": the compression comes from the archive itself,
    # which keeps this working for a bundle packed either way.
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        _reject_traversal([m.name for m in members], dest)
        _reject_unsafe_links(members, dest)
        # `filter="data"` is the default from Python 3.14 and rejects unsafe
        # members outright; passing it explicitly keeps the newer 3.10-3.13
        # patch releases identical. The older ones have no such parameter at
        # all, and fall back to the path check made above.
        try:
            tf.extractall(dest, members=members, filter="data")  # nosec B202 - members validated above
        except TypeError:
            tf.extractall(dest, members=members)  # nosec B202 - members validated above


def _reject_unsafe_links(members, dest: str) -> None:
    """Refuse an archive whose links would reach outside ``dest``.

    The bundle carries these, which is why link members are extracted rather
    than skipped: ``partcad`` and ``partcad-json-rpc`` are relative symlinks to
    ``pc``, so that one ~38MB payload serves all three names, and on macOS the
    bundled ``OpenSCAD.app`` brings the links a framework bundle is built from
    (``Versions/Current`` -> ``A`` and the like). Those are relative and internal
    too, and have to stay that way: an absolute one anywhere in that app would
    fail ``pc upgrade`` on macOS here, while ``install.sh``, which unpacks with
    the system ``tar``, would not notice.

    What ``filter="data"`` enforces on a modern interpreter is enforced here too,
    for the older ones this falls back to: a link target may be neither absolute
    nor a path that climbs out of the archive.
    """
    for member in members:
        if not (member.issym() or member.islnk()):
            continue
        link = member.linkname
        if _is_absolute_link(link):
            raise SelfUpdateError("the archive contains an absolute link: %s -> %s" % (member.name, link))
        # A symlink resolves against its own directory; a hard link name is
        # relative to the archive root.
        base = os.path.dirname(member.name) if member.issym() else ""
        resolved = os.path.normpath(os.path.join(dest, base, link))
        root = os.path.normpath(dest)
        if resolved != root and not resolved.startswith(root + os.sep):
            raise SelfUpdateError("the archive contains an unsafe link: %s -> %s" % (member.name, link))


def _is_absolute_link(link: str) -> bool:
    """Whether a tar link target names a place of its own rather than one in the archive.

    A tar stores a link target as a POSIX path, whatever host wrote the archive
    and whatever host unpacks it, so :mod:`posixpath` is what decides whether it
    is absolute -- not ``os.path``, which is :mod:`ntpath` on Windows. Python
    3.13 stopped calling a rootless ``/etc/passwd`` absolute there, on the
    grounds that Windows resolves it against the current drive rather than
    against a root, and the caller's guard quietly stopped firing for exactly
    the target it was written for. The archive stayed refused -- the traversal
    check that follows it catches the same member a line later -- but under the
    wrong name, so a Windows 3.13+ user was told a hostile bundle was malformed.

    The Windows anchors are then refused everywhere rather than only where they
    mean something: a drive (``C:\\x``), a UNC root, and a bare leading
    backslash, which names the root of the current drive there and is an
    ordinary filename here. An archive is hostile or it is not, and which host
    happens to unpack it does not change the answer. Nothing legitimate is
    caught either way -- a bundle's links are bare relative names.
    """
    return posixpath.isabs(link) or bool(ntpath.splitdrive(link)[0]) or link.startswith("\\")


def _reject_traversal(names, dest: str) -> None:
    """Refuse an archive whose members would land outside ``dest``."""
    root = os.path.realpath(dest)
    for name in names:
        resolved = os.path.realpath(os.path.join(dest, name))
        if resolved != root and not resolved.startswith(root + os.sep):
            raise SelfUpdateError("the archive contains an unsafe path: %s" % name)


# ---------------------------------------------------------------------------
# The Python wheels
# ---------------------------------------------------------------------------


def _install_wheels(pin: Optional[str], log: Callable[[str], None]) -> str:
    """Upgrade the installed PartCAD distributions with pip.

    Usually that is one distribution, `partcad`. It is two when the
    compatibility shim `partcad-cli` is installed as well, and both are named so
    that the shim's `==` pin on the wheel cannot hold the wheel back.
    """
    distributions = _installed_distributions()
    if not distributions:
        raise SelfUpdateError("no PartCAD distribution is installed in %s" % sys.executable)

    requirements = ["%s==%s" % (dist, pin) if pin else dist for dist in distributions]
    argv = [sys.executable, "-m", "pip", "install", "--no-input", "--upgrade", *_pip_target_flags(), *requirements]
    log("Running: %s" % " ".join(argv))
    # pip is Python, which prints in the locale's encoding - on Windows a code
    # page, in which a path under a home directory named outside it is not
    # printable at all. Told to print UTF-8, and read as UTF-8.
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    result = subprocess.run(  # nosec B603 - argv is built above
        argv, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, check=False
    )
    if result.stdout:
        log(result.stdout.strip())
    if result.returncode != 0:
        raise SelfUpdateError("pip failed to install %s: %s" % (", ".join(requirements), (result.stderr or "").strip()))
    if result.stderr:
        log(result.stderr.strip())
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _pip_target_flags() -> List[str]:
    """``--user``/``--break-system-packages``, when and only when they apply.

    ``--user`` is refused inside a virtual environment and pointless when the
    environment is writable; ``--break-system-packages`` only exists on the pip
    versions that enforce PEP 668, and passing it to an older one is an error.
    """
    flags = []
    if _pip_supports_break_system_packages():
        flags.append("--break-system-packages")
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    if not in_venv and not os.access(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.W_OK):
        flags.append("--user")
    return flags


def _pip_supports_break_system_packages() -> bool:
    try:
        import importlib

        cmdoptions = importlib.import_module("pip._internal.cli.cmdoptions")
    except ImportError:
        return False
    return hasattr(cmdoptions, "override_externally_managed")
