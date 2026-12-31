#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-12-30
#
# Licensed under Apache License, Version 2.0.

import asyncio
import contextlib
import contextvars
import copy
import hashlib
import os
import pathlib
import platform
import subprocess
import sys
import time
import typing

from partcad_utils import net_retry

from . import logging as pc_logging
from . import (
    process_crash,
    runtime,
    sandbox_coverage,
    sandbox_layer,
    sandbox_lock,
    sandbox_versions,
    sandbox_zygote,
    telemetry,
)
from .process_crash import (  # noqa: F401  (re-exported)
    describe_exit_code,
    describe_termination,
    faulted_after_answering,
    killed_by_signal,
)
from .process_output import answer as stdout_of
from .process_output import decode as decode_output
from .process_output import loggable
from .sandbox_layer import (  # noqa: F401  (re-exported)
    BASE_SITE_DIRS_COMMAND,
    LAYER_PTH,
    LINK_LAYER_COMMAND,
    layer_created,
    layer_linked,
    read_site_dirs,
)

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# A sandbox is layered. Its own environment -- the conda prefix, the venv, the
# image's interpreter -- holds what nearly every wrapper imports (see
# base_requirements) and is written only while the sandbox is first provisioned.
# Anything a run needs beyond that goes into a *layer*: a v-env inside the
# sandbox that sees the base's site-packages through a .pth file, after its own,
# so a layer carries only what differs from the base and anything it installs
# comes first. A layer is named after what it adds, so every run asking for the
# same additions shares one; it is written only while it is being provisioned,
# and read by any number of runs at once afterwards.
#
# What the base holds is what PartCAD chose, and it is shared only by runs that
# can do with it. One that asks for the CAD stack at another version, or for
# something the base does not go with, gets a layer that does not see the base at
# all (see 'sandbox_layer', which is how a layer is provisioned).
#
# Why not '--system-site-packages': a v-env made by an interpreter that is
# itself a venv's -- the 'venv' and 'docker' sandboxes -- would see the system
# interpreter's site-packages through it rather than the sandbox's.
#
# Every layer directory is named this way, which is what lets the environment
# lock recover the layer's hash from the path alone.
VENV_PREFIX = "v-env-"

# The guard recording that a layer holds everything it is for. Written once, when
# the last step of provisioning it has succeeded, so a layer whose provisioning
# was interrupted or failed is provisioned again. One guard and not one per
# requirement: a layer is named after everything it is to hold ('place_session')
# and everything is installed in it together, so it is either done or it is not.
LAYER_GUARD = "partcad:layer"


# How much of what a failed pip said a failure quotes: its last lines, which is
# where pip says what went wrong ("ERROR: No matching distribution found ...").
_SAID_LINES = 20


def _said_last(stderr) -> str:
    """The last lines of what a process wrote, without the blank ones: what a failure quotes of it."""
    lines = [line for line in str(stderr or "").splitlines() if line.strip()]
    return "\n".join(lines[-_SAID_LINES:])


# Part of every Python sandbox's directory name. A sandbox laid out another way is
# left as it is -- a PartCAD of the release that made it may still be running out
# of it -- and this one is built beside it. Before 'layered' a sandbox held
# CadQuery's OCP in its own environment and was written to by every render.
# Before 'layered-2' one named after a Python version could have been built from
# another, a layer was recorded as linked before anything was installed in it, and
# what was installed in it was what PartCAD chose, whatever had been asked for.
SANDBOX_LAYOUT = "layered-2"


def get_local_partcad_pkg(dep: str) -> str:
    """Use local partcad package instead of the deployed one (specifically intended to be used during testing so that tests are applied on the latest changes corresponding to a PR)"""
    sub = os.environ.get("PC_PARTCAD_PACKAGE_SUB")
    if sub is not None:
        return os.path.normpath(sub)
    return dep


# What the default CAD stack is held to, in the base and in what is linked over it.
# The base is installed one "pip install" invocation at a time, so pip never sees
# all of it at once and cannot detect a conflict within it. That matters most for
# OCP: loading two OCP builds into one interpreter crashes the wrapper process
# with no Python traceback and no stderr at all. So these are passed to every
# "pip install" that has the base in sight.
#
# And to no other: they bound what PartCAD chose. A layer of its own, which is
# where a version somebody asked for goes, is given SUPPORTED_CONSTRAINTS.
#
# Since 7.9 both 'cadquery-ocp' (what cadquery depends on) and
# 'cadquery-ocp-novtk' (what build123d 0.12 depends on) declare
# 'cadquery-ocp-proxy' at the exact same version, so bounding the proxy is what
# keeps a single OCP generation in the sandbox -- capping only 'cadquery-ocp'
# would leave the novtk edge free to pull a different one.
#
# Note this does NOT decide which of the two builds wins: they ship the same
# native module and overwrite each other. That is handled by keeping them in
# different environments (see base_requirements), and in the 'remote' sandbox,
# which has only one, by install ordering (see
# sandbox_versions.GUARD_INVALIDATED_BY).
#
# ocpsvg is bounded for the same reason: it depends on the proxy directly and
# build123d's own bound on it is wide.
#
# PLATFORM_CONSTRAINTS is a different problem that lands in the same file: a platform
# gap, the one sandbox_versions.NLOPT documents, one layer further down and with
# the opposite failure mode. 'cadquery' 2.8 depends on numba, numba depends on
# llvmlite, and the two dropped macOS x86_64 wheels in lockstep -- numba 0.62.1
# and llvmlite 0.45.1 are the last releases that publish one (cp310 through
# cp313), and from numba 0.63.0 / llvmlite 0.46.0 there are none at all.
#
# Unlike nlopt, both still publish an sdist. So pip does not run out of
# candidates and fall back to an older release; it takes the newest and tries to
# *build* it, and building llvmlite needs an LLVM the runner does not have:
# "CMake Error at CMakeLists.txt:21 (find_package): Could not find a package
# configuration file provided by 'LLVM'", which fails the whole
# "pip install cadquery==2.8.0" and leaves the sandbox with no CAD stack. A bare
# version range cannot fix that the way NLOPT's does -- the bound has to be one
# pip applies on Intel macOS and nowhere else, which is what the marker is for.
#
# Capping numba alone is enough: numba 0.62.1 declares 'llvmlite<0.46', so the
# llvmlite installed beside it is 0.45.1 by construction. Its other bound,
# 'numpy<2.4', still intersects sandbox_versions.NUMPY ('numpy>=2.2,<3').
#
# Every other platform is left entirely unconstrained, which is the point of the
# marker: the resolve on Linux, Windows and Apple silicon is unchanged.
#
# The residual gap NLOPT describes applies here too: Intel macOS wheels stop at
# cp313, so CadQuery's sandboxes are on 3.13 on that platform; see
# sandbox_versions.MAX_PYTHON_VERSION_CADQUERY.
PLATFORM_CONSTRAINTS = [
    'numba<=0.62.1; sys_platform == "darwin" and platform_machine == "x86_64"',
]
PIP_CONSTRAINTS = [
    "cadquery-ocp-proxy>=7.9,<8.0",
    "ocpsvg>=0.6,<0.7",
    *PLATFORM_CONSTRAINTS,
]

# What a layer of its own is held to: the releases PartCAD's wrappers run on.
# They call OCCT themselves, whatever binding of it and version there is (see
# 'wrappers/occt_compat'), so one they cannot run on is one nothing can be built
# with, and pip saying that it is out of bounds is said sooner and better than an
# import failing in the middle of a wrapper.
SUPPORTED_CONSTRAINTS = [
    "cadquery-ocp>=7.7,<8.1",
    "cadquery-ocp-novtk>=7.7,<8.1",
    "nanocct>=8.0.2,<8.1",
    "build123d<0.16",
    *PLATFORM_CONSTRAINTS,
]


# How long a client waits on one install into a sandbox -- one 'pip install',
# or creating a sandbox or a layer, which 'venv --upgrade-deps' and 'conda
# create' do by downloading -- before it gives up on the daemon (see
# 'partcad_utils.timeouts').
#
# pip says nothing while it downloads, and the base's first install brings
# build123d, OCP, scipy and the rest of ~40 wheels, about 150 MB. On a slow
# network that outlasted the client's default five minutes of silence, and the
# command ended in "the PartCAD service stopped responding" while the daemon was
# still installing, before pip could say what was wrong. So the install says how
# long it may take instead, and pip's own error -- a host it cannot resolve, a
# download it gave up on after its retries -- is what the user reads.
#
# Long enough for a slow download to finish and for a package pip has to build
# from source; short enough that a pip which will never return is still given
# up on. It bounds the client's wait and nothing else: the install itself is
# deliberately unbounded (see 'run_async_onced').
INSTALL_WINDOW_SECONDS = 1800.0

# Whether the install running in this context is one of a set said already, in
# one line, by 'PythonRuntime.installing' -- so that its own window says nothing.
# A context variable rather than an attribute: two requests of one daemon install
# into one runtime at once, each in a task (or thread) of its own.
_INSTALLS_SAID = contextvars.ContextVar("partcad_installs_said", default=False)


# pip treats an already-recorded distribution as satisfied and leaves its files
# alone, so re-asserting cadquery-ocp over a novtk install is a no-op without
# this.
#
# Deliberately without "--no-deps": the VTK-enabled OCP module is linked
# against VTK, so it fails to load at all ("libvtkWrappingPythonCore*.so:
# cannot open shared object file") unless the 'vtk' it depends on is installed
# alongside it. Skipping deps trades one broken sandbox for another.
FORCE_REINSTALL_FLAGS = ["--force-reinstall"]


def get_guard_path(path: str, python_package: str) -> str:
    """Path of the marker file recording that a package is installed."""
    python_package_hash = hashlib.sha256(python_package.encode()).hexdigest()[:16]
    return os.path.join(path, ".partcad.installed." + python_package_hash)


def get_reassert_path(path: str, python_package: str) -> str:
    """Path of the marker file demanding that a package be re-installed."""
    python_package_hash = hashlib.sha256(python_package.encode()).hexdigest()[:16]
    return os.path.join(path, ".partcad.reassert." + python_package_hash)


def invalidate_dependent_guards(path: str, python_package: str) -> None:
    """Flag the packages whose files this install has just overwritten.

    Installing build123d pulls 'cadquery-ocp-novtk', which writes the very same
    OCP native module as 'cadquery-ocp' and replaces it with a build compiled
    without VTK -- after which "import cadquery" fails inside the sandbox (see
    sandbox_versions.GUARD_INVALIDATED_BY).

    Dropping the install guard alone does not fix it: pip still considers
    'cadquery-ocp' satisfied and leaves the files alone. So a second marker is
    left behind to say the next install of that package has to be forced.
    """
    for clobbered in sandbox_versions.GUARD_INVALIDATED_BY.get(python_package, ()):
        with contextlib.suppress(OSError):
            os.remove(get_guard_path(path, clobbered))
        with contextlib.suppress(OSError):
            pathlib.Path(get_reassert_path(path, clobbered)).touch()


def needs_reassert(path: str, python_package: str) -> bool:
    """Whether this package has to be re-installed over a clobbered copy."""
    return os.path.exists(get_reassert_path(path, python_package))


def clear_reassert(path: str, python_package: str) -> None:
    with contextlib.suppress(OSError):
        os.remove(get_reassert_path(path, python_package))


def package_requirements(project: "Project") -> list[str]:
    """What a package declares its Python sandbox needs.

    Shared by PythonRuntime.prepare_for_package() and by the cache key the
    factories build (see part_factory_python.PartFactoryPython), so the two
    cannot come to different conclusions about what a sandbox holds.

    A module-level function rather than a static method on the runtime:
    telemetry.instrument() rewrites every callable in a class body, and a
    'staticmethod' object is callable, so it would come back out as a plain
    function and turn into a bound method on the way through an instance.
    """
    # TODO(clairbee): expire the guard file after a certain time
    dependencies = []
    if "pythonRequirements" in project.config_obj:
        reqs = project.config_obj["pythonRequirements"]
        if isinstance(reqs, str):
            reqs = reqs.strip().split("\n")
        for req in reqs:
            # Skip blanks and comments, the way the requirements.txt branch
            # below does: a multiline 'pythonRequirements' can carry both, and
            # they are neither installable nor part of the environment.
            req = req.strip()
            if req and not req.startswith("#"):
                dependencies.append(req)
    else:
        # TODO-218: @alexanderilyin: Add support for --hash=... in requirements.txt
        requirements_path = os.path.join(project.path, "requirements.txt")
        if os.path.exists(requirements_path):
            with open(requirements_path, encoding="utf-8") as f:
                requirements_text = f.read()
            requirements_lines = requirements_text.strip().split("\n")
            for line in requirements_lines:
                line = line.strip()
                if line.startswith("#"):
                    continue
                dependencies.append(line)
    return [dep for dep in dependencies if dep]


def shape_docker_image(config, project: "Project"):
    """The image one shape's sandbox is built from.

    The shape's own declaration, then the package's. Same order as
    'pythonVersion' and 'pythonRequirements', and for the same reason: what a
    shape needs is nearer to it than what its package needs, and a package-wide
    image is the fallback rather than the answer. Reading only the package's
    meant a part naming an image was rendered without it -- in an environment
    that could be missing exactly the native library the part named it for.

    Module-level for the same reason 'shape_requirements' is.
    """
    return (config or {}).get("dockerImage") or getattr(project, "docker_image_declared", None)


def shape_requirements(config) -> list[str]:
    """What one shape declares its Python sandbox needs.

    Module-level for the same reason package_requirements() is.
    """
    if "pythonRequirements" not in config:
        return []
    reqs = config["pythonRequirements"]
    if isinstance(reqs, str):
        reqs = reqs.strip().split("\n")
    return [req.strip() for req in reqs if req and req.strip()]


def environment_requirements(project, config) -> list[str]:
    """Everything installed into the sandbox a shape renders in (see 'sandbox_versions.environment_requirements').

    The CAD stack PartCAD supplies comes first: every sandbox carries it, the
    base or a layer over it, so a bump moves every sandboxed shape - which is the
    point, since those versions are what produced it. A shape that asks for
    another version of it carries what it asked for instead.
    """
    return sandbox_versions.environment_requirements(package_requirements(project) + shape_requirements(config))


@telemetry.instrument()
def base_requirements(version: str, here: bool = True) -> list:
    """What every Python sandbox has installed before anything runs in it, in order.

    One list, read by every sandbox, because two were how the ``remote`` sandbox
    came to install none of it: it collected each package's and each shape's own
    requirements and never this, so the first wrapper to deserialize a shape died
    on "No module named 'OCP'" -- in the remote sandbox, and in the ``docker``
    sandbox in ``upload`` mode, which is the same code.

    It is what a sandbox's own environment holds, and all it holds: build123d,
    the OCP build without VTK that build123d depends on, and what the wrappers
    read a request with. That is everything a wrapper imports except CadQuery,
    which needs the OCP build *with* VTK -- the two write the same native module,
    so they cannot share an environment -- and so runs in a layer over this one
    (see VENV_PREFIX). nlopt is here although only CadQuery uses it: with it,
    every CadQuery run adds the same two requirements to the base and shares one
    layer, rather than one layer for parts and another for the 3MF export.

    The 'remote' sandbox installs this into its one environment and CadQuery's
    OCP after it when asked; see sandbox_versions.GUARD_INVALIDATED_BY. zstd is
    not here; see 'ensure_zstd_onced_locked'.

    'version' is the one the sandbox was asked for, and above
    sandbox_versions.MAX_PYTHON_VERSION_CAD the answer is nothing: no wheel of
    the stack exists there, and only what exchanges no shapes with PartCAD is
    given such a sandbox (see sandbox_versions.carries_cad_stack). A wrapper
    still runs in one, because 'ocp_serialize' imports OCP only to read or write
    a shape. Nor is one of them there where only it has no wheel, which is nlopt
    on Intel macOS: 'here' is whether the sandbox's interpreter is this machine's.
    """
    if not sandbox_versions.carries_cad_stack(version):
        return []
    stack = [
        sandbox_versions.OCP_TESSELLATE,
        sandbox_versions.NLOPT,
        sandbox_versions.NUMPY,
        sandbox_versions.TYPING_EXTENSIONS,
        sandbox_versions.OCPSVG,
        sandbox_versions.BUILD123D,
        sandbox_versions.OCP,
    ]
    return [each for each in stack if not sandbox_versions.unavailable(each, version, here=here)]


def provisioning_flags(version: str) -> list:
    """The interpreter flags provisioning ("-m venv", "-m pip") runs with on 'version'.

    "-I" below 3.11, where PYTHONSAFEPATH does not exist; see the note in
    'PythonRuntime.__init__' for why it is confined to provisioning.

    'version' is the version of the interpreter that runs the command, which is
    the one asked for in every sandbox but 'venv' (see
    'PythonRuntime.interpreter_version').
    """
    try:
        has_safe_path = sandbox_versions.is_at_least(version, sandbox_versions.MIN_PYTHON_VERSION_SAFE_PATH)
    except ValueError:
        # A 'pythonVersion' the schema permits but neither this nor the
        # sandbox naming can read -- ">=3.12", which 'pc init' writes into
        # every new package (see Context.get_python_runtime). Unreadable
        # means "cannot be shown to have PYTHONSAFEPATH", so it isolates the
        # way an old interpreter does rather than trusting a variable that
        # may be ignored.
        has_safe_path = False
    return ["-sOOu"] if has_safe_path else ["-sOOIu"]


def _indexes(index_urls) -> dict:
    """The 'index_urls' a pip command is given: only where there are any, so it is built as it always was otherwise."""
    urls = list(index_urls or ())
    return {"index_urls": urls} if urls else {}


def _next_step(steps, answer):
    """The step of provisioning a layer that follows the one 'answer' is of ('sandbox_layer.Layer.steps'); None at the end."""
    try:
        return steps.send(answer)
    except StopIteration:
        return None


# The environments this process has provisioned, or found provisioned, by whichever
# context's runtime was first ('PythonRuntime.found_provisioned').
_PROVISIONED: set = set()


class PythonRuntime(runtime.Runtime):
    # Whether a wrapper this sandbox runs may be forked from a zygote of its
    # environment instead of starting an interpreter of its own (see
    # 'sandbox_zygote'). True for the sandboxes whose interpreter is on this
    # machine and is the one a wrapper's command names; a sandbox that runs it
    # somewhere else, or runs another interpreter, says False.
    FORK_WRAPPERS = True

    def __init__(self, ctx: "Context", sandbox, version=None):
        if version is None:
            version = "%d.%d" % (sys.version_info.major, sys.version_info.minor)
        super().__init__(ctx, "py-" + sandbox + "-" + version + "-" + SANDBOX_LAYOUT)
        self.sandbox = sandbox
        self.version = version
        self.is_mamba = False

        # Where the base keeps its packages, as its own interpreter reports
        # them: what every linked layer's LAYER_PTH names. Asked once per runtime.
        self.base_site_dirs = []

        # Whether once() has run to completion in this process. The sandbox
        # itself is provisioned once and for all, but every run_async(),
        # ensure_async() and prepare_for_*() used to re-enter once() to find
        # that out -- taking the runtime lock, and, under conda, spawning an
        # interpreter to ask the prefix its version -- several times for every
        # single file rendered.
        self.provisioned = False

        # The path to the Python executable
        self.exec_path = None
        # The name of the Python executable to search for in bin folders
        self.exec_name = "python" if os.name != "nt" else "python.exe"

        # Isolate this sandbox environment from the rest of the system.
        #
        # "-s" keeps the user's site-packages out; the rest of what isolation
        # takes now comes from the environment, which PartCAD sanitized at
        # startup (see python_env). This used to be "-I", which additionally
        # implied "-E" (ignore every PYTHON* variable) and "-P" -- but "-E"
        # cannot be selective, so it also made PartCAD unable to *set* a
        # PYTHON* variable for the sandbox, PYTHONHASHSEED above all. Dropping
        # the variables once, at startup, isolates just as well and leaves that
        # channel open; PYTHONSAFEPATH stands in for "-P".
        #
        # Except below 3.11, where PYTHONSAFEPATH does not exist and is ignored
        # in silence. There what "-P" stands for has to be had from "-I"
        # instead -- but only on the commands that need it, which is not every
        # command a sandbox runs:
        #
        # * Provisioning ("-m venv", "-m pip") inherits the directory PartCAD
        #   itself was started in, and for a "-m" command sys.path[0] is that
        #   directory. A "venv.py" or "pip.py" sitting in it is imported instead
        #   of the module meant, so provisioning keeps "-I" below 3.11.
        # * Everything else is a wrapper, run by path. For a script sys.path[0]
        #   is the *script's* directory -- PartCAD's own 'wrappers/', never a
        #   directory a user writes to -- so there is nothing there for "-P" to
        #   keep out, and "-I" adds no isolation that "-s" and the sanitized
        #   environment do not already provide.
        #
        # Keeping the two apart is what lets an old interpreter have both. "-I"
        # implies "-E", so a command carrying it ignores PYTHONHASHSEED and
        # hashes with a random seed; confined to provisioning that costs
        # nothing, as pip and venv have no output whose order anyone compares.
        # Carried by the wrapper runs as well -- as it was until this split --
        # it cost every sandbox below 3.11 its reproducibility, and bought
        # protection for a directory that was never on sys.path to begin with.
        self.python_flags = ["-sOOu"]
        self.python_provisioning_flags = provisioning_flags(self.version)

        # TODO(clairbee): To improve portability, warn about uses of default encoding
        # self.python_flags += ["-X", "warn_default_encoding=1"]

        self.pip_flags = []
        # The newest release a requirement allows that has a wheel for this
        # machine, rather than the newest release. pip ranks a newer sdist above
        # an older wheel, so the day a project stops publishing wheels for a
        # platform, every sandbox there starts compiling it -- with no compiler,
        # or without the native library the build looks for -- and fails. That
        # is the numba gap in PIP_CONSTRAINTS, which PartCAD can bound because the
        # CAD stack is its own; a plugin's 'pythonRequirements' are not, and this
        # covers them. MuJoCo is the case in point: its last Intel macOS wheel is
        # 3.10.0, and 'mujoco>=3.2,<4' built 3.14.0 there and stopped on
        # "MUJOCO_PATH environment variable is not set".
        #
        # Only a preference: a requirement with no wheel at all for this machine
        # is still built from its sdist, which is what works where there is a
        # compiler.
        self.pip_install_flags = ["--prefer-binary"]
        if platform.system() == "Windows":
            self.pip_install_flags += ["--no-warn-script-location"]

        self.constraints_path = None

    def flags_for(self, cmd):
        """The interpreter flags a sandbox command line runs with.

        Below 3.11 provisioning is isolated with "-I" and everything else is
        not (see __init__ for why), and provisioning is exactly the set of
        commands spelled "-m venv" / "-m pip". Reading that off the command
        rather than off the caller keeps the two from drifting apart: a
        provisioning call site added later is isolated without anyone having to
        remember to ask for it, and a wrapper run cannot acquire "-I" -- and
        with it a random hash seed -- by accident.

        At 3.11 and above the two are the same list, since PYTHONSAFEPATH
        covers both.
        """
        return self.python_provisioning_flags if cmd and cmd[0] == "-m" else self.python_flags

    @property
    def carries_cad_stack(self) -> bool:
        """Whether this sandbox holds the CAD stack PartCAD pins (see sandbox_versions.carries_cad_stack)."""
        return sandbox_versions.carries_cad_stack(self.version)

    def interpreter_version(self) -> str:
        """The 'major.minor' of the interpreter this sandbox really runs.

        What a sandbox installs is decided from this rather than from the
        version asked for, because it is the interpreter pip resolves against:
        asked for 3.11 and handed 3.14, the backport of 'compression.zstd' has
        no release that installs.

        The version asked for, here: 'conda' provisions exactly that
        interpreter. A sandbox made of one that is there already asks it.
        """
        return self.version

    def zstd_requirement(self) -> str | None:
        """What this sandbox has to install for zstd (see 'sandbox_versions.zstd_requirement')."""
        return sandbox_versions.zstd_requirement(self.interpreter_version())

    def version_here(self) -> str:
        """The default this sandbox was asked for, as the version it is of here (see 'runtime_python_all.version_here').

        The version its interpreter is, where that will do; and the default as it
        was where not, for making the sandbox to say why.
        """
        if not isinstance(self.version, sandbox_versions.Default):
            return self.version
        actual = self.interpreter_version()
        if not self._is_asked_for(actual, self.exec_path):
            return self.version
        return sandbox_versions.Default(actual, minimum=self.version.minimum)

    def _is_asked_for(self, actual: str, interpreter: str | None = None) -> bool:
        """Whether a sandbox asked for at 'self.version' may run on Python 'actual', which 'interpreter' is.

        Only the very version, where somebody named one, down to the patch
        release if they named that; any that is not too old, where it is a
        default.
        """
        default = isinstance(self.version, sandbox_versions.Default)
        asked = getattr(self.version, "minimum", None) if default else self.version
        if asked is None:
            return True
        if asked.count(".") > actual.count(".") and interpreter is not None:
            actual = self._probe_version(interpreter, components=3) or actual
        if asked.count(".") > actual.count("."):
            # It would not say its patch release, so it is taken at its minor one.
            asked = sandbox_versions.major_minor(asked)
        return sandbox_versions.is_at_least(actual, asked) if default else sandbox_versions.python_is(asked, actual)

    def refuse_version(self, actual: str, interpreter: str | None, of: str, on_path: str = "a Python %s") -> None:
        """Fail where the interpreter of this machine's that the sandbox would run is not the Python asked for.

        'of' says which interpreter that is, and 'on_path' what would have to be on PATH for it to be the right one.
        """
        if self._is_asked_for(actual, interpreter):
            return
        minimum = getattr(self.version, "minimum", None)
        raise RuntimeError(
            "Python %s was asked for and this host has %s: the '%s' sandbox %s, and is never of another version than"
            " the one asked for. Have %s on PATH, or use a sandbox that brings its own: 'conda' or 'docker'"
            " ('pythonSandbox').%s"
            % (
                "%s or newer" % minimum if minimum else self.version,
                actual,
                self.sandbox,
                of,
                on_path % (minimum or self.version),
                (
                    ""
                    if minimum
                    else " Any newer one will do for a package that says so: 'pythonVersion: \">=%s\"'." % self.version
                ),
            )
        )

    def _probe_version(self, interpreter: str, components: int = 2) -> str | None:
        """Ask 'interpreter' its 'major.minor' (or as many components as said), or None if it would not say."""
        try:
            return (
                subprocess.run(
                    [interpreter, "-c", "import sys; print('.'.join(map(str, sys.version_info[:%d])))" % components],
                    capture_output=True,
                    text=True,
                    # Python prints in the locale's encoding, which text mode reads it
                    # in; a byte that comes out wrong is no reason to fail.
                    errors="replace",
                    timeout=60,
                ).stdout.strip()
                or None
            )
        except Exception as e:
            pc_logging.debug("Could not ask %s its version: %s" % (interpreter, e))
            return None

    def get_constraints_flags(self):
        """Return the pip flags that apply PIP_CONSTRAINTS to an install.

        The constraints file lives in the runtime sandbox and is shared by the
        runtime environment and every v-env created under it.
        """
        if self.constraints_path is None:
            constraints_path = os.path.join(self.path, "partcad-constraints.txt")
            try:
                os.makedirs(self.path, exist_ok=True)
                with open(constraints_path, "w", encoding="utf-8") as f:
                    f.write("\n".join(PIP_CONSTRAINTS) + "\n")
                self.constraints_path = constraints_path
            except OSError as e:
                # Not being able to write constraints must not stop the install;
                # it only means we fall back to the previous ordering-dependent
                # behavior, so warn loudly instead of failing.
                pc_logging.warning("Failed to write pip constraints to %s: %s" % (constraints_path, e))
                return []
        return ["--constraint", self.constraints_path]

    def report_dependency_conflicts(self, exitcode, stdout, stderr, path=None):
        """Log whatever "pip check" reported. Never raises."""
        if exitcode == 0:
            return
        report = (stdout or stderr or "").strip()
        if not report:
            return
        # Must stay a warning, not an error. pc_logging.error() sets the global
        # had_errors flag that the CLI turns into a non-zero exit code, so
        # reporting a pre-existing conflict at error level fails runs that
        # otherwise pass. Whether the conflict is fatal is for the caller that
        # actually uses the environment to decide; this is only a diagnostic.
        pc_logging.warning("Dependency conflicts in %s:\n%s" % (path if path else self.path, report))

    def check_deps_onced_locked(self, path=None):
        """Report dependency conflicts in a freshly provisioned environment."""
        exitcode, stdout, stderr = self.run_onced_locked(["-m", "pip", "check"], path=path)
        self.report_dependency_conflicts(exitcode, stdout, stderr, path=path)

    async def check_deps_async_onced_locked(self, path=None):
        """Report dependency conflicts in a freshly provisioned environment."""
        exitcode, stdout, stderr = await self.run_async_onced_locked(["-m", "pip", "check"], path=path)
        self.report_dependency_conflicts(exitcode, stdout, stderr, path=path)

    # ------------------------------------------------------------- layers --
    #
    # What the steps are is 'sandbox_layer''s to say; here they are run, in the
    # two flavours the rest of this class does. The caller holds the layer's
    # lock for writing. See VENV_PREFIX for what a layer is.

    def layer_of(self, session) -> sandbox_layer.Layer:
        """The layer a session runs in, and what it is to hold."""
        asked_for = session["deps"]
        own = [*self.own_base_requirements(), *asked_for]
        return sandbox_layer.Layer(
            session["path"],
            None if session["own"] else sandbox_versions.linked_requirements([*asked_for, *self._offered(session)]),
            sandbox_versions.own_requirements(own),
            linked_constraints=PIP_CONSTRAINTS,
            own_constraints=[*SUPPORTED_CONSTRAINTS, *sandbox_versions.ocp_build_constraints(asked_for)],
            index_urls=session.get("index_urls") or (),
            pip_flags=self.pip_flags,
            install_flags=self.pip_install_flags,
            said=_said_last,
            conflicts=lambda *answer: self.report_dependency_conflicts(*answer, path=session["path"]),
            gave_way=lambda departed: pc_logging.info(
                "%s: %s" % (session["name"], sandbox_layer.gave_way_said(self._said_by_somebody(session), departed))
            ),
            constraints_path=os.path.join(session["path"], sandbox_layer.CONSTRAINTS_FILE),
            advice=self._python_advice(),
        )

    def _python_advice(self) -> str:
        """What is said besides where what was asked for could not be installed on a Python nobody asked for."""
        if not isinstance(self.version, sandbox_versions.Default):
            return ""
        return (
            "This was for Python %s, which is what PartCAD chose, no 'pythonVersion' being set. A release that is built"
            " for older ones only can be had on one of those: set 'pythonVersion', as in 'pythonVersion: \"3.12\"'."
            % self.interpreter_version()
        )

    def own_base_requirements(self) -> list:
        """What every layer of its own is given besides what its session asks for.

        What the base has and such a layer does not see: what a wrapper reads its
        request and the shapes in it with, and what this kind of sandbox adds to
        its base. Nothing here is named by a version unless it is: see
        'sandbox_versions.own_requirements'.
        """
        zstd = self.zstd_requirement()
        requirements = [zstd] if zstd else []
        if self.carries_cad_stack:
            requirements += [sandbox_versions.OCP, sandbox_versions.NUMPY, *self.EXTRA_BASE_REQUIREMENTS]
        return requirements

    def provision_layer_onced_locked(self, session) -> None:
        """Make a session's layer hold what the session asks for."""
        with self._provisioning(session) as steps:
            answer = None
            while (step := _next_step(steps, answer)) is not None:
                attempt = 0
                while True:
                    with self._running_step(session, step, attempt):
                        answer = self.run_onced_locked(step.command, path=self._path_of_step(session, step))
                    patience = self._patience_with_step(step, attempt, answer)
                    if patience is None:
                        break
                    time.sleep(patience)
                    attempt += 1

    async def provision_layer_async_onced_locked(self, session) -> None:
        """The asynchronous twin of provision_layer_onced_locked()."""
        with self._provisioning(session) as steps:
            answer = None
            while (step := _next_step(steps, answer)) is not None:
                attempt = 0
                while True:
                    with self._running_step(session, step, attempt):
                        answer = await self.run_async_onced_locked(step.command, path=self._path_of_step(session, step))
                    patience = self._patience_with_step(step, attempt, answer)
                    if patience is None:
                        break
                    await asyncio.sleep(patience)
                    attempt += 1

    @contextlib.contextmanager
    def _provisioning(self, session):
        """The steps that provision a session's layer, said once; the layer is recorded as provisioned after the last."""
        path = session["path"]
        self.refuse_unavailable(session["missing"] if not session["own"] else ())
        with self.installing(session["missing"], path, made=self.layer_made(path)):
            yield self.layer_of(session).steps(os.path.exists(path), self.base_site_dirs)
        pathlib.Path(get_guard_path(path, LAYER_GUARD)).touch()
        # A zygote of this environment imported what was there before.
        sandbox_zygote.retire(path)

    @contextlib.contextmanager
    def _running_step(self, session, step, attempt):
        """Around one command of provisioning a layer: what it is said to be, and whose its failure is to say.

        Never this command's own: 'sandbox_layer' raises what a failure means, or
        goes another way, and an error logged as well would fail a command whose
        layer was then provisioned.
        """
        path = session["path"]
        if step.installs:
            label = "%s in %s" % (", ".join(self.install_label(each, None) for each in step.installs), path)
            said = [
                pc_logging.Action("PipInst", self.version, label),
                self.install_window(label, "installing " + label),
            ]
        elif step.command[:2] == ["-m", "venv"]:
            pc_logging.debug("Creating a layer: %s" % path)
            said = [
                pc_logging.Action("v-env", self.version, session["name"]),
                self.install_window(session["name"], "creating the layer " + path),
            ]
        else:
            said = []
        with contextlib.ExitStack() as stack:
            for each in said:
                stack.enter_context(each)
            stack.enter_context(process_crash.failure_said_by_caller())
            yield

    @staticmethod
    def _path_of_step(session, step):
        """The environment whose interpreter runs a step, as 'run_onced_locked' takes it."""
        return session["path"] if step.by == sandbox_layer.LAYER else None

    def _patience_with_step(self, step, attempt, answer):
        """How long to wait before running a step that failed again; None where it is not to be run again."""
        if not step.installs:
            return None
        exitcode, _, stderr = answer
        label = ", ".join(self.install_label(each, None) for each in step.installs)
        return self.install_patience(label, attempt, exitcode, stderr)

    def layer_made(self, path):
        """What 'installing' says is made for a layer at 'path': the layer, if it is not there yet."""
        return None if os.path.exists(path) else "the layer " + path

    def refuse_unavailable(self, requirements) -> None:
        """Fail where a default has no release for the Python this sandbox was asked for, saying what to ask for instead.

        pip would say only that it found no version of it. That is somebody's
        request that cannot be met -- of a Python -- and it is not met by
        rendering on another one.
        """
        for requirement in requirements:
            reason = sandbox_versions.unavailable(requirement, self.interpreter_version(), here=not self.CONTAINED)
            if reason:
                raise RuntimeError(reason)

    def environment_path(self, session=None, path=None) -> str:
        """The environment a command with these arguments runs out of.

        The same three-way choice get_venv_python_path() makes, and it has to
        stay that way: this is what the environment lock is keyed on, so a
        command that locks one environment and runs in another is a command
        running unlocked.
        """
        if path is not None:
            return path
        if session is not None and session["dirty"]:
            return session["path"]
        return self.path

    def environment_lock(self, session=None, path=None):
        """The lock over the environment a command runs out of.

        A layer's lock is named by the hash in its directory name, and the
        sandbox's own environment's is "default".

        What has changed is which of them a given command takes -- the
        environment it runs in, rather than the session it was asked for, which
        for every package without requirements of its own was a lock over an
        environment nobody used.
        """
        environment_path = self.environment_path(session, path)
        name = os.path.basename(os.path.normpath(environment_path))
        if name.startswith(VENV_PREFIX):
            name = name[len(VENV_PREFIX) :]
        elif os.path.normpath(environment_path) == os.path.normpath(self.path):
            name = "default"
        else:
            name = hashlib.sha256(environment_path.encode()).hexdigest()[:16]
        lock_path = os.path.join(self.ctx.user_config.internal_state_dir, f".{self.sandbox_dir}.{name}.lock")
        return sandbox_lock.get(lock_path)

    @contextlib.contextmanager
    def sync_lock(self, session=None, path=None, write=False):
        """Hold the environment a command runs out of.

        'write' for anything that installs into the environment or creates it,
        which excludes everyone else; without it the environment is only being
        read, and any number of wrappers may read it at once. That is the whole
        of the difference between this and the single per-runtime mutex it
        replaces, which held every wrapper of every environment in one queue.
        """
        with self.environment_lock(session, path).acquire(write=write):
            yield

    @contextlib.asynccontextmanager
    async def async_lock(self, session=None, path=None, write=False):
        """The asynchronous twin of sync_lock()."""
        async with self.environment_lock(session, path).acquire_async(write=write):
            yield

    @contextlib.contextmanager
    def sync_lock_install(self, session=None):
        """Lock the runtime and the venv environment for installation of packages"""
        yield

    @contextlib.asynccontextmanager
    async def async_lock_install(self, session=None):
        """Lock the runtime and the venv environment for installation of packages"""
        yield

    def ensure_zstd_onced_locked(self):
        """Install what the sandbox needs to read a compressed BREP payload.

        Every wrapper needs this one, including those that install nothing else:
        the request the host writes to their stdin carries zstd-compressed BREP
        (see wrappers/ocp_serialize.py).

        The install guard makes this a single stat() once it has run.
        """
        zstd = self.zstd_requirement()
        if zstd:
            self.ensure_onced_locked(zstd)

    async def ensure_zstd_onced_locked_async(self):
        """Asynchronous counterpart of ensure_zstd_onced_locked()."""
        zstd = self.zstd_requirement()
        if zstd:
            await self.ensure_async_onced_locked(zstd)

    def _provisioned_key(self) -> tuple:
        return (type(self), self.path, self.version, getattr(self, "image", None))

    def _adopt(self) -> bool:
        """Take the environment as another runtime of this process left it; whether it is there to be taken.

        What a kind of sandbox finds out as it provisions, and keeps on the
        runtime -- which interpreter to run -- is found out here without the
        environment's lock.
        """
        return os.path.exists(self.path)

    def found_provisioned(self) -> bool:
        """Whether this environment was provisioned already, by this runtime or by any other of this process.

        A runtime is a context's, and an environment is every context's that
        asks for it. To provision one takes its lock for writing, which waits
        for every script running in it, and holds up every script that comes
        after -- so a runtime that had to do that only to find that nothing is
        missing made the first build of a workspace wait for the longest one
        running in any other. The guards say what is installed, and are written
        when it is ('installed_onced'), so they are read as they are.
        """
        if self.provisioned:
            return True
        if self._provisioned_key() not in _PROVISIONED or not self._adopt():
            return False
        if self.missing_of(self.base_set(), self.path):
            # Emptied since ('pc system reset'), or a base that has gained a package.
            return False
        self.initialized = True
        self.provisioned = True
        return True

    def once(self):
        if self.found_provisioned():
            return
        with self.sync_lock(write=True):
            with self.sync_lock_install(), self.installing(self.base_set(), self.path):
                self.ensure_zstd_onced_locked()
                # Asked of the guards every time rather than only of a sandbox
                # directory that did not exist yet: each is a stat() once it is
                # installed, and a sandbox whose provisioning was interrupted
                # is completed by the next process to use it -- rather than
                # left short of part of its base, which every layer over it
                # would then install a copy of.
                #
                # The version asked for, not the interpreter's: whether the
                # stack belongs here is a question about what runs in this
                # sandbox (see sandbox_versions.carries_cad_stack).
                for requirement in self.sandbox_base_requirements(self.version):
                    self.ensure_onced_locked(requirement)
                self.initialized = True
        self.provisioned = True
        _PROVISIONED.add(self._provisioned_key())

    async def once_async(self):
        if self.found_provisioned():
            return
        async with self.async_lock(write=True):
            async with self.async_lock_install():
                with self.installing(self.base_set(), self.path):
                    await self.ensure_zstd_onced_locked_async()
                    # See the note beside the same lines in 'once'.
                    for requirement in self.sandbox_base_requirements(self.version):
                        await self.ensure_async_onced_locked(requirement)
                self.initialized = True
        self.provisioned = True
        _PROVISIONED.add(self._provisioned_key())

    # Whether the interpreter is a Linux container's, rather than one this machine
    # runs itself: what decides which wheels there are for it.
    CONTAINED = False

    # What this kind of sandbox holds beyond 'base_requirements', installed with
    # it. Nothing, unless the sandbox runs in one of PartCAD's own containers.
    EXTRA_BASE_REQUIREMENTS = ()

    def base_set(self) -> list:
        """Everything 'once' installs into the sandbox's own environment, in the order it does."""
        zstd = self.zstd_requirement()
        return ([zstd] if zstd else []) + list(self.sandbox_base_requirements(self.version))

    def sandbox_base_requirements(self, version: str) -> list:
        """'base_requirements', and what this kind of sandbox adds to it (EXTRA_BASE_REQUIREMENTS).

        Neither above sandbox_versions.MAX_PYTHON_VERSION_CAD, in a sandbox
        without the CAD stack: what the extras are for is drawing what the stack
        made (Pillow decodes a texture), and their pins have no wheel there
        either (see sandbox_versions.carries_cad_stack).
        """
        if not sandbox_versions.carries_cad_stack(version):
            return []
        return base_requirements(version, here=not self.CONTAINED) + list(self.EXTRA_BASE_REQUIREMENTS)

    def _subprocess_env(self):
        """Environment for a spawned sandbox process, or None to inherit ours.

        The base runtime inherits the parent environment unchanged. Subclasses
        whose interpreter needs help locating its own shared libraries override
        this (see CondaPythonRuntime).
        """
        return None

    def run(self, cmd, stdin: runtime.Stdin = "", cwd=None, session=None):
        self.once()
        return self.run_onced(cmd, stdin=stdin, cwd=cwd, session=session)

    def run_onced(self, cmd, stdin: runtime.Stdin = "", cwd=None, session=None, path=None):
        # Hold the lock of the environment the run reads -- its layer, or the
        # sandbox's own -- across both provisioning and execution, so that no
        # interpreter starts in a layer while something is being installed into
        # it: a package half written is a package that fails to import, with an
        # error that names neither the install nor the run.
        #
        # It is taken for writing only while that is still ahead: a run whose
        # layer has been provisioned, and every run out of the sandbox's own
        # environment, is only reading what is installed, and any number of
        # those may read it at once. See run_async_onced() for
        # the async twin.
        with self.sync_lock(session, path=path, write=self.session_needs_install(session)):
            if self.session_needs_install(session):
                # We already hold the layer's lock, so take the install lock
                # inside it; the resulting order (layer lock, then the conda
                # global lock) matches once()/ensure and cannot deadlock.
                with self.sync_lock_install():
                    self.provision_layer_onced_locked(session)

            python_path = self.get_venv_python_path(session, path)
            cmd = [python_path, *self.flags_for(cmd), *cmd]
            shown = runtime.loggable_command(cmd)
            pc_logging.debug("Running: %s", shown)
            # pc_logging.debug("stdin: %s", stdin)
            with (
                sandbox_lock.process_slots.slot(),
                telemetry.start_as_current_span("PythonRuntime.run_onced.*{subprocess.Popen}") as span,
            ):
                # Strip user home directory from the path, if any
                sanitized_cmd = copy.copy(shown)
                sanitized_cmd[0] = os.path.join("...", os.path.basename(sanitized_cmd[0]))
                span.set_attribute("cmd", " ".join(sanitized_cmd))
                argv, spawn_cwd, spawn_env = self._spawn(
                    cmd, cwd, sandbox_coverage.applied(cmd, self._subprocess_env())
                )
                # Bytes rather than text, like 'run_async_onced' beside it: the
                # output is decoded by 'process_output.decode', which replaces a
                # byte it cannot read instead of raising on it. Asking Popen for
                # 'encoding="utf-8"' would decode strictly, before that ever ran
                # -- and it also made 'communicate' reject the encoded stdin two
                # lines below, so this path raised on the way in as well as out.
                # Written before the process starts: a request that cannot be written
                # then fails with no child left waiting on its standard input.
                data = runtime.stdin_bytes(stdin)
                with runtime.output_capture(self.OUTPUT_TO_FILES) as capture:
                    p = subprocess.Popen(
                        argv,
                        stdin=subprocess.PIPE,
                        stdout=capture.stdout,
                        stderr=capture.stderr,
                        shell=False,
                        env=spawn_env,
                        # TODO(clairbee): creationflags=subprocess.CREATE_NO_WINDOW,
                        cwd=spawn_cwd,
                    )
                    # Over when the interpreter is, not when the last process
                    # holding its output lets go (see 'runtime.communicate').
                    stdout, stderr = capture.collect(*runtime.communicate_sync(p, data))

            # A wrapper's answer stays the frame of bytes it is; see 'process_output.answer'.
            stdout = stdout_of(stdout)
            stderr = decode_output(stderr)
            returncode, stderr = self._ended(p.returncode, stderr)
            stderr = runtime.loggable_output(cmd, stderr)

            if stdout:
                pc_logging.debug("Output of %s: %s", shown, runtime.loggable_output(cmd, loggable(stdout)))
            if stderr:
                if returncode == 0:
                    pc_logging.warning(process_crash.stderr_said(shown, stderr))
                    stderr = ""
                else:
                    runtime.log_failure_output(shown, stderr, returncode)

            # TODO(clairbee): remove the below when a better troubleshooting mechanism is introduced
            # f = open("/tmp/log", "w")
            # f.write("Completed: %s\n" % cmd)
            # f.write(" stdin: %s\n" % stdin)
            # f.write(" stderr: %s\n" % stderr)
            # f.write(" stdout: %s\n" % stdout)
            # f.close()

            # [Temporary Fix] Ignore exit code 3221226356(0xc0000374) and 3221225477(0xc0000005)
            # once the process has answered. This is a known and open issue on Windows related
            # to the cadquery import: https://github.com/CadQuery/cadquery/issues/1564
            exitcode = 0 if faulted_after_answering(returncode, stdout) else returncode

            if exitcode != 0:
                # A negative exit code means the interpreter was killed rather
                # than that it failed, and the caller reports whatever comes
                # back from here -- left to itself, the raw number, which names
                # neither the signal nor the fact that there was one. So say it
                # here, once, for every caller.
                #
                # Saying nothing at all on the way out is the case worth
                # guessing about: it is what a native crash looks like, and a
                # fault in the CAD kernel and two incompatible OCP builds are
                # the two things that produce it.
                crash = describe_termination(
                    shown,
                    returncode,
                    where=path if path else self.path,
                    silent=not stdout and not stderr,
                )
                if crash:
                    stderr = crash if not stderr else stderr.rstrip() + "\n" + crash

            return exitcode, stdout, stderr

    def run_onced_locked(self, cmd, stdin: runtime.Stdin = "", cwd=None, session=None, path=None):
        if self.session_needs_install(session):
            self.provision_layer_onced_locked(session)

        python_path = self.get_venv_python_path(session, path)
        cmd = [python_path, *self.flags_for(cmd), *cmd]
        shown = runtime.loggable_command(cmd)
        pc_logging.debug("Running: %s", shown)
        # pc_logging.debug("stdin: %s", stdin)
        exitcode, stdout, stderr = super().run(cmd, stdin=stdin, cwd=cwd)
        return exitcode, stdout, stderr

    async def run_async(self, cmd, stdin: runtime.Stdin = "", cwd=None, session=None, timeout=None):
        await self.once_async()
        return await self.run_async_onced(cmd, stdin=stdin, cwd=cwd, session=session, timeout=timeout)

    async def run_async_onced(self, cmd, stdin: runtime.Stdin = "", cwd=None, session=None, path=None, timeout=None):
        # 'timeout' bounds the interpreter run alone, deliberately: everything
        # above it here -- waiting for the environment lock, creating the v-env,
        # installing this session's dependencies -- is provisioning that is
        # shared with every other caller of this sandbox and that legitimately
        # takes minutes on a cold machine. A bound that covered it would fire on
        # a slow install rather than on the script it is meant to bound.
        # Hold the lock of the environment the run reads -- its layer, or the
        # sandbox's own -- across both provisioning and execution, so that no
        # interpreter starts in a layer while something is being installed into
        # it: a package half written is a package that fails to import, with an
        # error that names neither the install nor the run.
        #
        # It is taken for writing only while that is still ahead: a run whose
        # layer has been provisioned, and every run out of the sandbox's own
        # environment, is only reading what is installed, and any number of
        # those may read it at once.
        async with self.async_lock(session, path=path, write=self.session_needs_install(session)):
            if self.session_needs_install(session):
                # See the note beside the same lines in 'run_onced'.
                async with self.async_lock_install():
                    await self.provision_layer_async_onced_locked(session)

            python_path = self.get_venv_python_path(session, path)
            cmd = [python_path, *self.flags_for(cmd), *cmd]
            shown = runtime.loggable_command(cmd)
            pc_logging.debug("Running: %s", shown)
            # pc_logging.debug("stdin: %s", stdin)
            async with sandbox_lock.process_slots.slot_async():
                with telemetry.start_as_current_span("PythonRuntime.run_async_onced.*{subprocess.Popen}") as span:
                    # Strip user home directory from the path, if any
                    sanitized_cmd = copy.copy(shown)
                    sanitized_cmd[0] = os.path.join("...", os.path.basename(sanitized_cmd[0]))
                    span.set_attribute("cmd", " ".join(sanitized_cmd))
                    argv, spawn_cwd, spawn_env = self._spawn(
                        cmd, cwd, sandbox_coverage.applied(cmd, self._subprocess_env())
                    )
                    # See the notes beside the same lines in 'run_onced'.
                    data = runtime.stdin_bytes(stdin)
                    with runtime.output_capture(self.OUTPUT_TO_FILES) as capture:
                        # Forked from the environment's zygote where there is
                        # one, and started afresh where there is not: the two
                        # are read, bounded and killed the same way.
                        p = await self._forked(argv, spawn_cwd, spawn_env, timeout, session, path)
                        span.set_attribute("zygote", p is not None)
                        if p is None:
                            p = await asyncio.create_subprocess_exec(
                                *argv,
                                stdin=subprocess.PIPE,
                                stdout=capture.stdout,
                                stderr=capture.stderr,
                                shell=False,
                                env=spawn_env,
                                # TODO(clairbee): creationflags=subprocess.CREATE_NO_WINDOW,
                                cwd=spawn_cwd,
                                # A bounded run is a process group of its own, so that
                                # the bound stops all of it; see 'bounded_spawn_options'.
                                **runtime.bounded_spawn_options(timeout),
                            )
                        stdout, stderr = capture.collect(*await runtime.communicate(p, data, timeout))

            # A wrapper's answer stays the frame of bytes it is; see 'process_output.answer'.
            stdout = stdout_of(stdout)
            stderr = decode_output(stderr)
            returncode, stderr = await self._ended_async(p.returncode, stderr)
            stderr = runtime.loggable_output(cmd, stderr)
            if getattr(p, "zygote_lost", False):
                # Reported as killed, which it was -- by its zygote going, which
                # it had asked the kernel for, and which is the part worth saying.
                note = (
                    "The sandbox interpreter it was forked from (the zygote of %s) stopped while it ran, "
                    "and took it along." % (path if path else self.environment_path(session))
                )
                stderr = note if not stderr else stderr.rstrip() + "\n" + note

            if stdout:
                pc_logging.debug("Output of %s: %s", shown, runtime.loggable_output(cmd, loggable(stdout)))
            if stderr:
                if returncode == 0:
                    pc_logging.warning(process_crash.stderr_said(shown, stderr))
                    stderr = ""
                else:
                    runtime.log_failure_output(shown, stderr, returncode)

            # TODO(clairbee): remove the below when a better troubleshooting mechanism is introduced
            # f = open("/tmp/log", "w")
            # f.write("Completed: %s\n" % cmd)
            # f.write(" stdin: %s\n" % stdin)
            # f.write(" stderr: %s\n" % stderr)
            # f.write(" stdout: %s\n" % stdout)
            # f.close()

            # [Temporary Fix] Ignore exit code 3221226356(0xc0000374) and 3221225477(0xc0000005)
            # once the process has answered. This is a known and open issue on Windows related
            # to the cadquery import: https://github.com/CadQuery/cadquery/issues/1564
            exitcode = 0 if faulted_after_answering(returncode, stdout) else returncode

            if exitcode != 0:
                # A negative exit code means the interpreter was killed rather
                # than that it failed, and the caller reports whatever comes
                # back from here -- left to itself, the raw number, which names
                # neither the signal nor the fact that there was one. So say it
                # here, once, for every caller.
                #
                # Saying nothing at all on the way out is the case worth
                # guessing about: it is what a native crash looks like, and a
                # fault in the CAD kernel and two incompatible OCP builds are
                # the two things that produce it.
                crash = describe_termination(
                    shown,
                    returncode,
                    where=path if path else self.path,
                    silent=not stdout and not stderr,
                )
                if crash:
                    stderr = crash if not stderr else stderr.rstrip() + "\n" + crash

            return exitcode, stdout, stderr

    async def _forked(self, argv, cwd, env, timeout, session=None, path=None):
        """``argv`` forked from its environment's zygote, or None: then it is started the ordinary way.

        Only a wrapper -- this sandbox's interpreter, its flags, a script --
        run by a sandbox whose interpreter that is (`FORK_WRAPPERS`), on a
        machine that can fork one (`sandbox_zygote.supported`), when the
        configuration has not said otherwise ('pythonSandboxZygote'). A
        configuration that does not know the option -- a test's stand-in --
        asks for none.
        """
        if not self.FORK_WRAPPERS or self.OUTPUT_TO_FILES or self.endpoint is not None:
            return None
        if not sandbox_zygote.supported() or not getattr(self.ctx.user_config, "python_sandbox_zygote", False):
            return None
        script = sandbox_zygote.script_index(argv, self.python_flags)
        if script is None:
            return None
        return await sandbox_zygote.process_async(
            self.environment_path(session, path),
            argv,
            script,
            cwd=cwd,
            env=env,
            new_session=timeout is not None,
            lock=self.environment_lock(session, path),
        )

    async def run_async_onced_locked(self, cmd, stdin: runtime.Stdin = "", cwd=None, session=None, path=None):
        if self.session_needs_install(session):
            await self.provision_layer_async_onced_locked(session)

        python_path = self.get_venv_python_path(session, path)
        cmd = [python_path, *self.flags_for(cmd), *cmd]
        shown = runtime.loggable_command(cmd)
        pc_logging.debug("Running: %s", shown)
        exitcode, stdout, stderr = await super().run_async(cmd, stdin=stdin, cwd=cwd)
        return exitcode, stdout, stderr

    def ensure(self, python_package, session=None, path=None, force=False):
        self.once()
        self.ensure_onced(python_package, session=session, path=path, force=force)

    def _for_the_base(self, python_package) -> str:
        """'python_package' as it is installed into the sandbox's own environment, for an install without a session.

        The default that satisfies it, where one does. A version of the CAD stack
        that departs from the default cannot be installed there at all: every
        other run of the sandbox reads that environment, and would load half of
        one generation and half of another. It takes a session, which puts it in
        a layer of its own, so a caller without one is a mistake to be told of.
        """
        if self.carries_cad_stack and sandbox_versions.departs_from_defaults(python_package):
            raise RuntimeError(
                "'%s' is not the version the %s sandbox holds, and has to be asked for with a session"
                % (python_package, self.sandbox)
            )
        python_package = sandbox_versions.resolve_requirement(python_package)
        self.refuse_unavailable([python_package])
        return python_package

    def ensure_onced(self, python_package, session=None, path=None, force=False):
        if session:
            self.ask_of_session(session, python_package)
            return
        python_package = self._for_the_base(python_package)
        if path is None:
            path = self.path

        force = force or needs_reassert(path, python_package)
        if not self.installed_onced(python_package, path, force):
            self.warn_base_install(python_package, path)
            with self.sync_lock(path=path, write=True):
                with self.sync_lock_install():
                    self.install_onced_locked(python_package, path, force)

    def installed_onced(self, python_package, path, force=False) -> bool:
        """Whether 'path' already holds this package.

        The install guard is the record, and reading it is the whole of the
        fast path: only a requirement that is genuinely missing makes a caller
        take the environment's write lock and so wait behind every wrapper
        running out of it. Every requirement of every file rendered used to
        take that lock to find out there was nothing to do.
        """
        if force:
            return False
        return os.path.exists(get_guard_path(path, python_package))

    def install_label(self, python_package, path):
        item = get_local_partcad_pkg(python_package) if python_package == "partcad" else python_package
        return item if path is None else item + " in " + path

    def say_wait(self, what) -> None:
        """Say that this sandbox is about to be made or added to: a wait the user should know the reason for.

        A sandbox made or added to is a minute or more of 'pip' saying nothing,
        which under '--no-ansi' was a minute of nothing at all before the first
        render in a fresh state directory. So it is said -- under every command,
        the old names' shims included, since it is a wait and not a result --
        but once for what is made and once for each set of packages installed
        together, naming them, and never once per package (review Q7: fifteen
        lines on a fresh state directory). Inside 'installing' a set has been
        said already, and nothing more is.
        """
        if _INSTALLS_SAID.get():
            return
        pc_logging.info("Python %s sandbox: %s, once; later runs use what it installs" % (self.version, what))

    def install_window(self, item, reason):
        """The wait a client allows while this sandbox installs ``item`` (see INSTALL_WINDOW_SECONDS).

        Said as it starts, too, unless it is part of a set of installs said
        already (see 'say_wait').
        """
        self.say_wait(reason)
        return pc_logging.Timeout(INSTALL_WINDOW_SECONDS, self.version, item, reason=reason)

    def missing_of(self, requirements, path) -> list:
        """Those of ``requirements`` that 'path' does not hold yet, once each."""
        missing = []
        for requirement in requirements:
            if requirement in missing:
                continue
            if not self.installed_onced(requirement, path, needs_reassert(path, requirement)):
                missing.append(requirement)
        return missing

    @contextlib.contextmanager
    def installing(self, requirements, path, made=None):
        """Say once what a set of installs into 'path' is about to install, and nothing per package inside it.

        ``made`` is what is created before them, if anything (a layer), said in
        the same line. Nothing is said when nothing is missing and nothing is made.
        """
        missing = self.missing_of(requirements, path)
        if missing or made:
            what = []
            if made:
                what.append("creating " + made)
            if missing:
                what.append(
                    "installing %s into %s"
                    % (", ".join(self.install_label(requirement, None) for requirement in missing), path)
                )
            self.say_wait(" and ".join(what))
        token = _INSTALLS_SAID.set(True)
        try:
            yield missing
        finally:
            _INSTALLS_SAID.reset(token)

    def pip_install_command(self, python_package, force, index_urls=()):
        return [
            "-m",
            "pip",
            *self.pip_flags,
            "install",
            *self.pip_install_flags,
            *self.get_constraints_flags(),
            *(FORCE_REINSTALL_FLAGS if force else []),
            # Besides PyPI, never instead of it: see 'use_index_urls'.
            *[flag for url in index_urls for flag in ("--extra-index-url", url)],
            python_package,
        ]

    def record_install(self, python_package, path):
        """Note that a package is in 'path', and what that install clobbered.

        Only ever called after an install has actually run. The dependent
        guards say "these packages have just had their files overwritten", so
        dropping them when nothing was installed asks for the next render to
        re-install a package that was never touched -- which, since build123d
        invalidates cadquery-ocp and every image file type installs both, is a
        forced re-install of the whole of OCP per rendered file.
        """
        pathlib.Path(get_guard_path(path, python_package)).touch()
        clear_reassert(path, python_package)
        invalidate_dependent_guards(path, python_package)
        # A zygote of this environment imported what was there before, and the
        # files it imported may be the ones just overwritten -- what the guards
        # above are about, one level up. The next wrapper starts a new one.
        sandbox_zygote.retire(path)

    @staticmethod
    def retried_if_passing(attempt):
        """Around one run of pip: its failure is no error yet while there is an attempt left to make good on it."""
        return process_crash.passing_failure_retried() if attempt < net_retry.RETRIES else contextlib.nullcontext()

    @staticmethod
    def install_patience(label, attempt, exitcode, stderr):
        """How long to wait before running a pip that failed again; None where it is not to be run again.

        pip asks again for a request that fails, at once and five times over. It
        does not for a download that stalls once it is under way, which ends it
        with a traceback, and a server slow for a minute outlasts the five (see
        'net_retry').
        """
        if exitcode == 0 or killed_by_signal(exitcode) or not net_retry.says_passing(stderr):
            return None
        return net_retry.again("Installing " + label, attempt, stderr)

    def install_onced_locked(self, python_package, path, force=False, index_urls=()):
        """Install one package. The environment's write lock is already held."""
        if self.installed_onced(python_package, path, force):
            return
        label = self.install_label(python_package, path)
        with pc_logging.Action("PipInst", self.version, label), self.install_window(label, "installing " + label):
            command = self.pip_install_command(python_package, force, **_indexes(index_urls))
            attempt = 0
            while True:
                with self.retried_if_passing(attempt):
                    exitcode, _, stderr = self.run_onced_locked(command, path=path)
                patience = self.install_patience(label, attempt, exitcode, stderr)
                if patience is None:
                    break
                time.sleep(patience)
                attempt += 1
        self.record_install_unless_killed(python_package, path, exitcode, stderr)

    async def install_async_onced_locked(self, python_package, path, force=False, index_urls=()):
        """The asynchronous twin of install_onced_locked()."""
        if self.installed_onced(python_package, path, force):
            return
        label = self.install_label(python_package, path)
        with pc_logging.Action("PipInst", self.version, label), self.install_window(label, "installing " + label):
            command = self.pip_install_command(python_package, force, **_indexes(index_urls))
            attempt = 0
            while True:
                with self.retried_if_passing(attempt):
                    exitcode, _, stderr = await self.run_async_onced_locked(command, path=path)
                patience = self.install_patience(label, attempt, exitcode, stderr)
                if patience is None:
                    break
                await asyncio.sleep(patience)
                attempt += 1
        self.record_install_unless_killed(python_package, path, exitcode, stderr)

    def record_install_unless_killed(self, python_package, path, exitcode, stderr):
        """Record an install that finished -- and raise, recording nothing, for one that did not.

        A pip the out-of-memory killer took in the middle of an install has left
        the environment half written, and recording the install anyway told
        every run after it that the package was there: they failed on an import
        that named nothing about the death, and nothing ever installed it again.
        So the death is the failure of whatever needed the package, said with
        the signal (see 'process_crash'), and nothing is recorded -- the next
        run that needs the package installs it afresh.

        The same holds for a pip that ran to the end and failed: a resolver that
        found no such version, an index it could not reach, a wheel that would
        not build. It used to be recorded all the same, so the sandbox was taken
        for provisioned without the package: the next run died on the import of
        a module nobody had installed ('zstd is not available here', 'No module
        named OCP'), far from the install that failed, and nothing tried it
        again. Now the failure is raised where it happened -- the package, the
        environment, pip's status and the end of what it said -- and the next run
        that needs the package installs it again.
        """
        if killed_by_signal(exitcode):
            raise RuntimeError(
                "Installing '%s' into %s did not finish: %s"
                % (python_package, path, (stderr or "").strip() or describe_exit_code(exitcode))
            )
        if exitcode != 0:
            raise RuntimeError(
                "Installing '%s' into %s failed (pip exited with %s), so it is not taken for installed and the next run"
                " installs it again: %s"
                % (python_package, path, exitcode, _said_last(stderr) or describe_exit_code(exitcode))
            )
        self.record_install(python_package, path)

    def ensure_onced_locked(self, python_package, session=None, path=None, force=False, index_urls=()):
        if session:
            self.ask_of_session(session, python_package)
            return
        python_package = self._for_the_base(python_package)
        if path is None:
            path = self.path

        force = force or needs_reassert(path, python_package)
        self.install_onced_locked(python_package, path, force, index_urls)

    async def ensure_async(self, python_package, session=None, path=None, force=False):
        await self.once_async()
        await self.ensure_async_onced(python_package, session=session, path=path, force=force)

    async def offer_async(self, python_package, session):
        """Give a run something it may use without having asked for it: CadQuery, to a plugin that may model with it.

        It is there wherever it goes with what was asked for, and left out where
        it does not. 'ensure_async' is for what a run cannot do without, which
        fails where it cannot be had.
        """
        await self.once_async()
        self.ask_of_session(session, python_package, offered=True)

    async def ensure_async_onced(self, python_package, session=None, path=None, force=False):
        if session:
            self.ask_of_session(session, python_package)
            return
        python_package = self._for_the_base(python_package)
        if path is None:
            path = self.path

        # TODO(clairbee): expire the guard file after a certain time
        force = force or needs_reassert(path, python_package)
        if not self.installed_onced(python_package, path, force):
            self.warn_base_install(python_package, path)
            async with self.async_lock(path=path, write=True):
                async with self.async_lock_install():
                    await self.install_async_onced_locked(python_package, path, force)

    async def ensure_async_onced_locked(self, python_package, session=None, path=None, force=False, index_urls=()):
        if session:
            self.ask_of_session(session, python_package)
            return
        python_package = self._for_the_base(python_package)
        if path is None:
            path = self.path

        # TODO(clairbee): expire the guard file after a certain time

        force = force or needs_reassert(path, python_package)
        await self.install_async_onced_locked(python_package, path, force, index_urls)

    def installing_unless_layered(self, requirements, session):
        """'installing' for a set installed into the sandbox's own environment; nothing for one a layer takes.

        With a session nothing is installed here: what is missing is asked of
        the session, and its layer says what it installs when it is provisioned.
        """
        if session:
            return contextlib.nullcontext()
        return self.installing([sandbox_versions.resolve_requirement(each) for each in requirements], self.path)

    async def prepare_for_package(self, project: "Project", session=None):
        await self.once_async()

        # Use local partcad package instead of the deployed one (specifically intended to be used during testing)
        deps = [get_local_partcad_pkg(dep) if dep == "partcad" else dep for dep in package_requirements(project)]
        with self.installing_unless_layered(deps, session):
            for dep in deps:
                await self.ensure_async_onced(dep, session=session)

    async def prepare_for_shape(self, config, session=None):
        await self.once_async()

        # Install dependencies of this part
        reqs = list(shape_requirements(config))
        with self.installing_unless_layered(reqs, session):
            for req in reqs:
                await self.ensure_async_onced(req, session)

    def get_venv_python_path(self, session=None, path=None):
        use_venv = False

        if path is None:
            if session is None or not session["dirty"]:
                # Use the full interpreter path if known
                if self.exec_path is not None:
                    return self.exec_path
                # If the full path is not known, use the interpreter name
                path = self.path
            else:
                path = session["path"]
                use_venv = True
        elif str(os.path.basename(path)).startswith(VENV_PREFIX):
            use_venv = True
        elif self.exec_path is not None and os.path.normpath(path) == os.path.normpath(self.path):
            # The runtime's own directory, for a sandbox whose interpreter does
            # not live inside it.
            #
            # 'none' is that sandbox: it runs whatever Python the host has, and
            # its directory holds guard files and a constraints file rather than
            # an environment. Every install defaults to that directory
            # ('ensure_*' fills 'path' in with 'self.path'), so without this the
            # interpreter that installs a package is '<sandbox>/bin/python' -- a
            # file that never existed -- while the interpreter that then runs
            # the wrapper is 'exec_path'. Nothing was installed where anything
            # was looked for, and on a clean machine the install could not even
            # start.
            return self.exec_path
        else:
            # A conda prefix: its interpreter really is inside it.
            use_venv = False

        if os.name == "nt":
            if use_venv:
                python_path = os.path.join(path, "Scripts", self.exec_name)
            else:
                python_path = os.path.join(path, self.exec_name)
        else:
            python_path = os.path.join(path, "bin", self.exec_name)

        return python_path

    def session_needs_install(self, session=None) -> bool:
        """Whether running this session still has to install anything.

        Which is the same question as whether the run needs its layer for
        writing, so the two must be asked the same way: a run that installs
        while holding the layer for reading is a run installing behind the back
        of every wrapper reading it.

        Asked of the layer itself -- its guard, which is written only once
        provisioning it has finished -- rather than of what this session has seen
        installed. Every part has a session of its own, and a session that had
        to find out for itself would take its layer for writing on its first
        run, and so wait for every run of the layer in progress to end; the
        parts sharing a layer would start one after another.
        """
        if not session or not session["dirty"]:
            return False
        return not self.layer_ready(session)

    def layer_ready(self, session) -> bool:
        """Whether a session's layer holds what the session asks for: it is named after all of it, so whether it is done."""
        return os.path.exists(get_guard_path(session["path"], LAYER_GUARD))

    def get_session(self, name: str):
        """What a run needs beyond the base, and so which layer it runs in, if any.

        A session collects what its run asks for ('ensure*(session=...)'), and
        what it is given besides ('offer_async'). What the base already holds
        costs nothing; anything else makes the session 'dirty' and is 'missing',
        and the session has a layer (see 'place_session'). 'name' is what the
        session is for, and is only ever shown.
        """
        return {
            "name": name,
            "hash": None,
            "path": None,
            "dirty": False,
            # Everything asked for, as it was asked for and in that order.
            "deps": [],
            # What it may use without having asked: see 'offer_async'.
            "offered": [],
            # What of them the base does not hold: what the layer adds. All of
            # them, for a layer of its own.
            "missing": [],
            # Whether what is asked for departs from the default CAD stack, and
            # so takes a layer that does not see the base.
            "own": False,
            # Where besides PyPI the layer's requirements may come from: see
            # 'use_index_urls'.
            "index_urls": [],
        }

    def use_index_urls(self, session, index_urls) -> None:
        """Search these package indexes besides PyPI for what a session's layer adds ('pythonIndexUrls').

        Asked before the session's requirements are, so that the layer is named
        after them from the first (see 'place_session'): a layer resolved
        against an index is not the one of the same requirements resolved
        against PyPI alone, and must not be found by a run that named none. The
        base never is: it is shared by every run of the sandbox, and an index
        one implementation names is no business of the others'.
        """
        urls = [url for url in index_urls or () if url]
        session["index_urls"] = list(dict.fromkeys(urls))
        self.place_session(session)

    def place_session(self, session) -> None:
        """Work out what a session's run needs beyond the base, and name the layer it runs in after that.

        Where all of it is PartCAD's own choice the name is a digest of what the
        base lacks, as a set, so every run that adds the same -- every CadQuery
        part, whatever its package, and the 3MF export -- shares one layer, and a
        run that asks for nothing the base lacks has none.

        Where somebody's request is among it, everything the session asks for is
        in the name, what the base holds included: whether the request goes with
        that is what the layer is resolved for, and a run that needs something
        else beside the same request is another question. A request for a Python that
        the default is too new for is one too: the default gives way to it, in a
        layer of its own, as it does to a request for a version.

        And the indexes it may come from, where there are any (see
        'use_index_urls').
        """
        asked_for = session["deps"]
        python = self.interpreter_version()
        session["own"] = any(
            sandbox_versions.departs_from_defaults(requirement)
            or sandbox_versions.gives_way_to_python(requirement, python)
            for requirement in asked_for
        )
        own = sandbox_versions.own_requirements([*self.own_base_requirements(), *asked_for])
        linked = sandbox_versions.linked_requirements([*asked_for, *self._offered(session)])
        if session["own"]:
            session["missing"] = own
            named = ["--own", *sorted(own)]
        else:
            session["missing"] = [each for each in linked if not self.installed_onced(each, self.path)]
            named = sorted(session["missing"])
            if not all(isinstance(requirement, sandbox_versions.Default) for requirement in session["missing"]):
                named = ["--linked", *sorted(linked), "--own", *sorted(own)]
        session["dirty"] = bool(session["missing"])
        if not session["dirty"]:
            session["hash"] = session["path"] = None
            return
        if session["index_urls"]:
            named += ["--extra-index-url", *session["index_urls"]]
        session["hash"] = hashlib.sha256("\n".join(named).encode()).hexdigest()[:16]
        session["path"] = os.path.join(self.path, VENV_PREFIX + session["hash"])

    def ask_of_session(self, session, python_package, offered=False) -> None:
        """Note that a session's run needs a package, or is offered one, and where that has it run."""
        python_package = self._as_installed_here(python_package)
        noted = session["offered" if offered else "deps"]
        # A default and the same words from somebody are two things to ask for.
        is_default = isinstance(python_package, sandbox_versions.Default)
        if any(each == python_package and isinstance(each, sandbox_versions.Default) == is_default for each in noted):
            return
        noted.append(python_package)
        self.place_session(session)

    def _as_installed_here(self, python_package) -> str:
        """A requirement as this sandbox installs it: 'partcad' is the local package during tests (get_local_partcad_pkg)."""
        return get_local_partcad_pkg(python_package) if python_package == "partcad" else python_package

    def _said_by_somebody(self, session) -> list:
        """What of what a session asks for is somebody's request, and not PartCAD's own choice.

        The Python, where that is all that was asked for: a default can give way
        to it too (see 'sandbox_versions.gives_way_to_python').
        """
        said = [each for each in session["deps"] if not isinstance(each, sandbox_versions.Default)]
        return said or ["Python %s" % self.interpreter_version()]

    def _offered(self, session) -> list:
        """What a session is offered that this sandbox's Python can have: one that cannot is not offered, and no error."""
        version = self.interpreter_version()
        return [
            each
            for each in session["offered"]
            if not sandbox_versions.unavailable(each, version, here=not self.CONTAINED)
        ]

    def warn_base_install(self, python_package, path) -> None:
        """Say so when something installs into the base after it was provisioned.

        Nothing PartCAD runs should: what the base lacks belongs in a layer, and
        an install into the base rewrites packages under every wrapper reading
        it. A caller that asks for a package without a session is one that
        meant a package the base has.
        """
        if os.path.normpath(path) != os.path.normpath(self.path):
            return
        pc_logging.warning(
            "Installing '%s' into the %s sandbox's own environment after it was provisioned; "
            "anything the base does not hold belongs in a layer" % (python_package, self.sandbox)
        )
