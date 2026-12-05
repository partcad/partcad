#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Find µcad's command line tool, 'mucad', or build it.

µcad (https://mucad.org; its compiler AGPL-3.0, its standard library MIT) is a
Rust program rather than a Python package, so pip cannot install it into a
sandbox, and its project publishes no build of the command line tool -- only
the desktop application -- so there is nothing to download either: the way to
it is 'cargo install mucad'. In order of preference, the 'mucad' used is:

  1. one on the PATH, or in cargo's own 'bin' directory ('$CARGO_HOME/bin',
     '~/.cargo/bin', which a sandbox's PATH may not reach), *if* it is the
     release this module pins;
  2. the pinned release, built by an earlier part into this package's cache
     directory;
  3. the pinned release, built now with the machine's 'cargo' into that
     directory -- once, which takes a few minutes, with the crate's own
     'Cargo.lock' ('--locked'), so that every build of it is the same program.

A copy on the PATH is held to the pin because the pin is what the parts are
keyed by: 'mucad_part.py' raises its CACHE_VERSION with it, and another release
on the PATH would make the same source into other geometry under the same key.

The same file, run as a program, builds the pinned release and puts it into a
directory, which is how an image would come to carry it:

    python3 mucad_tool.py /usr/local/bin

Runs inside the sandbox, so it uses nothing but the standard library.
"""

import os
import platform
import shutil
import subprocess
import sys
import tempfile

# The crate, and the release of it this package is written against. Moving it
# is a change to what every part is, and to mucad_part.CACHE_VERSION.
CRATE = "mucad"
VERSION = "0.7.0"

PROGRAM = "mucad"

MACHINES = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}

# What 'mucad' is run with, on top of the caller's environment: its diagnostics
# without the terminal colours they are otherwise drawn in, even into a pipe.
QUIET_ENVIRONMENT = {"NO_COLOR": "1"}


class MissingProgram(RuntimeError):
    """No 'mucad' of the pinned release is here, and none can be built."""


def environment():
    """The environment to run 'mucad' in."""
    return {**os.environ, **QUIET_ENVIRONMENT}


def host():
    """This machine: ('linux', 'x86_64') and so on."""
    return platform.system().lower(), MACHINES.get(platform.machine().lower(), platform.machine().lower())


def _suffix():
    return ".exe" if host()[0] == "windows" else ""


def default_cache_dir():
    """This package's own directory, for a PartCAD that hands scripts no 'cache_dir'."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")


def cargo_bin_directories():
    """Where 'cargo install' puts programs: '$CARGO_HOME/bin', then '~/.cargo/bin'."""
    directories = []
    if os.environ.get("CARGO_HOME"):
        directories.append(os.path.join(os.environ["CARGO_HOME"], "bin"))
    home = os.path.expanduser("~")
    if home and home != "~":
        directories.append(os.path.join(home, ".cargo", "bin"))
    return directories


def _find(name):
    """Every '<name>' on the PATH and in cargo's 'bin' directories, the PATH first, each once."""
    found = []
    on_path = shutil.which(name)
    if on_path:
        found.append(on_path)
    for directory in cargo_bin_directories():
        candidate = os.path.join(directory, name + _suffix())
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            found.append(candidate)
    unique = []
    for path in found:
        if os.path.realpath(path) not in [os.path.realpath(p) for p in unique]:
            unique.append(path)
    return unique


def version_of(path):
    """The version the 'mucad' at 'path' says it is ('mucad 0.7.0' on '--version'), or None."""
    try:
        result = subprocess.run(
            [path, "--version"], capture_output=True, text=True, timeout=60, check=False, env=environment()
        )
    except (OSError, subprocess.SubprocessError):
        return None
    words = (result.stdout or "").split()
    return words[1] if result.returncode == 0 and len(words) >= 2 and words[0] == PROGRAM else None


def build_root(cache_dir):
    """The directory the pinned release is built into, in 'cache_dir', for this machine."""
    system, machine = host()
    return os.path.join(cache_dir, "mucad", VERSION, "%s-%s" % (system, machine))


def _built(root):
    return os.path.join(root, "bin", PROGRAM + _suffix())


def install_hint():
    """What a person does to give this package its program."""
    return (
        "install µcad %s's command line tool with 'cargo install %s --version %s --locked' "
        "(Rust, and so cargo, from https://rustup.rs)" % (VERSION, CRATE, VERSION)
    )


def executable(cache_dir=None, build=True):
    """The path of a 'mucad' of the pinned release to run, building it if need be and 'build' allows."""
    for candidate in _find(PROGRAM):
        if version_of(candidate) == VERSION:
            return candidate
    root = build_root(cache_dir or default_cache_dir())
    if os.path.isfile(_built(root)) and version_of(_built(root)) == VERSION:
        return _built(root)
    if not build:
        raise MissingProgram("µcad %s is not installed: %s" % (VERSION, install_hint()))
    return compile_into(root)


class _Lock:
    """An exclusive lock on a file, held across processes, so that two parts never build µcad at once."""

    def __init__(self, path):
        self.path = path
        self.handle = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.handle = open(self.path, "a+b")
        try:
            import fcntl

            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        except ImportError:  # Windows
            import msvcrt

            self.handle.seek(0)
            while True:
                try:
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue
        return self

    def __exit__(self, *exc):
        try:
            try:
                import fcntl

                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            except ImportError:
                import msvcrt

                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self.handle.close()


def cargo():
    """The 'cargo' to build with, or None."""
    found = _find("cargo")
    return found[0] if found else None


def compile_into(root):
    """Build the pinned release into 'root' (its program at 'root/bin/mucad') and return the program's path.

    Built beside 'root' and moved into place in one rename, under a lock, so
    that two parts built at once never see half a build: the second waits for
    the first, and finds its program.
    """
    program = _built(root)
    with _Lock(root + ".lock"):
        if os.path.isfile(program) and version_of(program) == VERSION:
            return program
        tool = cargo()
        if tool is None:
            raise MissingProgram(
                "µcad %s is not installed, and there is no cargo to build it with: %s" % (VERSION, install_hint())
            )
        sys.stderr.write("Building µcad %s with cargo, once, into %s: this takes a few minutes\n" % (VERSION, root))
        staging = tempfile.mkdtemp(prefix=".build-", dir=os.path.dirname(root))
        try:
            command = [tool, "install", CRATE, "--version", "=" + VERSION, "--locked", "--root", staging]
            environment_ = {**os.environ, "CARGO_TARGET_DIR": os.path.join(staging, "target")}
            result = subprocess.run(command, capture_output=True, text=True, check=False, env=environment_)
            if result.returncode != 0:
                lines = (result.stderr or result.stdout or "").strip().splitlines()
                raise MissingProgram(
                    "cargo could not build µcad %s (%s); %s"
                    % (VERSION, lines[-1] if lines else "exit %d" % result.returncode, install_hint())
                )
            shutil.rmtree(os.path.join(staging, "target"), ignore_errors=True)
            if os.path.isdir(root):
                shutil.rmtree(root)  # a build of something else, which the version check refused
            os.replace(staging, root)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    if version_of(program) != VERSION:
        raise MissingProgram("cargo built a 'mucad' that is not %s: %s" % (VERSION, program))
    return program


def install(directory):
    """Build the pinned release and put its program into 'directory', whatever the PATH holds; return its path."""
    with tempfile.TemporaryDirectory(prefix="mucad-") as scratch:
        program = compile_into(build_root(scratch))
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, PROGRAM + _suffix())
        shutil.copyfile(program, target)
        os.chmod(target, 0o755)
    return target


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 mucad_tool.py <directory>")
    print(install(os.path.abspath(sys.argv[1])))
