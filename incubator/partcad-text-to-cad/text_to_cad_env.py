#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Find the Python environment text-to-cad's library builds models in, or make it.

text-to-cad (https://github.com/earthtojake/text-to-cad) builds a model with its
library, 'cad' on PyPI, which needs build123d 0.13 and OCP 8.0. PartCAD's
sandbox pins build123d and OCP at releases of its own, and two OCP builds cannot
share an interpreter: whichever is installed last overwrites the other's native
module. So the library gets an environment of its own, beside the sandbox
rather than inside it, and 'build_model.py' runs there.

It is made once, by uv (which the partType's 'pythonRequirements' put into the
sandbox), in the package's cache directory, under a name that says what is in
it: the library's release and the interpreter it was made from. The release
this plugin pins (VERSION) is installed exactly as 'cad-constraints.txt' lists
it; another, asked for with a part's 'cadVersion', with what its own ranges
resolve to. uv takes what it already has from its cache, so someone who
installed text-to-cad with 'uv tool install cad' downloads next to nothing.

Making one is locked, so that parts built at once wait for one install rather
than each starting another, and it is finished only when a marker is written
last: an install that was killed is started again, never used.

Runs inside the sandbox, so it uses nothing but the standard library and uv.
"""

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# The release of text-to-cad's library ('cad' on PyPI) parts are built with,
# unless a part asks for another with 'cadVersion'. Change it together with
# 'cad-constraints.txt' (its header says how) and 'read_model.CACHE_VERSION'.
VERSION = "0.11.22"

# What the pinned release is installed as, exactly.
CONSTRAINTS = os.path.join(HERE, "cad-constraints.txt")

# The oldest interpreter the library supports, and the one asked of uv where
# the sandbox's is older than that: uv finds one on this machine or fetches it.
MIN_PYTHON = (3, 11)
PYTHON = "3.12"

# A release as a part may ask for one: digits and dots, with PEP 440's
# pre-release, post-release and development suffixes. Nothing else reaches the
# command line of an install -- not a URL, not a marker, not another package.
_RELEASE = re.compile(r"[0-9]+(\.[0-9]+)*((a|b|rc)[0-9]+)?(\.post[0-9]+)?(\.dev[0-9]+)?\Z")

# The marker an environment is finished with, written last.
MARKER = ".partcad-text-to-cad.json"

# Variables that would make the environment's interpreter read the sandbox's
# packages, or run anything at start-up: never handed on to it.
_FOREIGN = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__")

# What the library runs with, on top of the caller's environment. Run by
# PartCAD on somebody's behalf, it sends nothing anywhere ('DO_NOT_TRACK',
# 'CAD_TELEMETRY') and asks after no newer release ('CAD_UPDATE_CHECK'); and it
# writes no bytecode beside a script ('PYTHONDONTWRITEBYTECODE').
QUIET_ENVIRONMENT = {
    "DO_NOT_TRACK": "1",
    "CAD_TELEMETRY": "0",
    "CAD_UPDATE_CHECK": "0",
    "PYTHONDONTWRITEBYTECODE": "1",
    # The script's folder is put on the path by the library, after everything
    # installed; the driver's own folder never is.
    "PYTHONSAFEPATH": "1",
}


def release(version):
    """'version' if it is a release a part may ask for; ValueError otherwise."""
    text = str(version).strip()
    if not _RELEASE.match(text):
        raise ValueError("'cadVersion' is a release of text-to-cad's library, such as %s; not %r" % (VERSION, version))
    return text


def interpreter():
    """What the environment is made from: this interpreter where the library supports it, else a version for uv."""
    if sys.version_info[:2] >= MIN_PYTHON:
        return sys.executable
    return PYTHON


def _digest(path):
    found = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            found.update(chunk)
    return found.hexdigest()


def name(version, base):
    """The directory name of the environment of 'version' made from 'base' (an interpreter, or a version).

    Everything that makes two environments differ is in it: the release, the
    constraints it was installed with, and the interpreter -- by its path, since
    a sandbox's interpreter is a path on one machine only (a container's is not
    the host's), and an environment made from one does not run on another.
    """
    pinned = version == VERSION and os.path.isfile(CONSTRAINTS)
    said = "\n".join(
        [version, os.path.realpath(base) if os.path.isabs(base) else base, _digest(CONSTRAINTS) if pinned else ""]
    )
    python = "%d.%d" % sys.version_info[:2] if os.path.isabs(base) else base
    return "cad-%s-py%s-%s" % (version, python, hashlib.sha256(said.encode("utf-8")).hexdigest()[:12])


def python_of(root):
    """The interpreter of the environment at 'root'."""
    if os.name == "nt":
        return os.path.join(root, "Scripts", "python.exe")
    return os.path.join(root, "bin", "python")


def uv():
    """The uv to make the environment with: the sandbox's, which 'pythonRequirements' installs, or one on the PATH."""
    try:
        import uv as uv_package

        return uv_package.find_uv_bin()
    except (ImportError, FileNotFoundError):
        pass
    found = shutil.which("uv")
    if found:
        return found
    raise RuntimeError(
        "uv is not installed in this sandbox, and none is on the PATH: it is what installs text-to-cad's library"
    )


def default_cache_dir():
    """This package's own directory, for a PartCAD that hands scripts no 'cache_dir'."""
    return os.path.join(HERE, ".cache")


@contextlib.contextmanager
def locked(path):
    """Hold an exclusive lock on the file 'path' for the block; the system releases it if the process dies."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+b") as f:
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:  # LK_LOCK gives up after ten seconds; an install takes longer
                    continue
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _run(command, what, cwd):
    """Run uv in 'cwd' -- never the plugin's or a project's folder, whose configuration uv would read."""
    result = subprocess.run(command, capture_output=True, text=True, check=False, cwd=cwd, env=_uv_environment())
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise RuntimeError("%s failed: %s" % (what, "\n".join(detail[-15:]) or "exit %d" % result.returncode))


def _uv_environment():
    """What uv runs with: the caller's environment, without what points it at the sandbox's own environment."""
    found = {key: value for key, value in os.environ.items() if key not in _FOREIGN}
    for key in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_PROJECT_ENVIRONMENT", "UV_SYSTEM_PYTHON"):
        found.pop(key, None)
    found["UV_NO_PROGRESS"] = "1"
    return found


def ready(root):
    """Whether the environment at 'root' was finished: its marker is written, and its interpreter is there."""
    return os.path.isfile(os.path.join(root, MARKER)) and os.path.isfile(python_of(root))


def environment(cache_dir=None, version=VERSION):
    """The interpreter of an environment with text-to-cad's library 'version' installed, made if need be."""
    version = release(version)
    base = interpreter()
    parent = os.path.join(cache_dir or default_cache_dir(), "text-to-cad")
    root = os.path.join(parent, name(version, base))
    if ready(root):
        return python_of(root)
    with locked(root + ".lock"):
        if ready(root):  # made while this waited for the lock
            return python_of(root)
        if os.path.exists(root):  # an install that did not finish
            shutil.rmtree(root)
        os.makedirs(parent, exist_ok=True)
        tool = uv()
        try:
            _run(
                [tool, "venv", "--quiet", "--no-project", "--python", base, root],
                "Making an environment for text-to-cad",
                parent,
            )
            install = [tool, "pip", "install", "--quiet", "--python", python_of(root)]
            if version == VERSION and os.path.isfile(CONSTRAINTS):
                install += ["--constraints", CONSTRAINTS]
            _run(install + ["cad[build123d]==%s" % version], "Installing text-to-cad's library %s" % version, parent)
        except BaseException:
            shutil.rmtree(root, ignore_errors=True)
            raise
        with open(os.path.join(root, MARKER), "w", encoding="utf-8") as f:
            json.dump({"cad": version, "python": base}, f)
    return python_of(root)


def run_environment(root):
    """What 'build_model.py' runs with in the environment at 'root': quiet, and with state of its own.

    The library keeps a registry of models and a cache of what it built
    ('CAD_STATE_DIR', 'CAD_CACHE_DIR'). A build for PartCAD keeps them in the
    environment rather than the person's own, so that it can never disagree
    with a text-to-cad server they run about which script a model's name is.
    """
    found = {key: value for key, value in os.environ.items() if key not in _FOREIGN}
    for key in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        found.pop(key, None)
    found.update(QUIET_ENVIRONMENT)
    found["CAD_STATE_DIR"] = os.path.join(root, "state")
    found["CAD_CACHE_DIR"] = os.path.join(root, "cache")
    return found


def root_of(python):
    """The environment an interpreter 'environment()' answered belongs to."""
    return os.path.dirname(os.path.dirname(python))
