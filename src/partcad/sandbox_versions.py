#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Pinned versions of the CAD packages installed into Python sandboxes.

Every factory that renders a part or a sketch through a sandboxed interpreter
installs the same handful of packages into it. Spelling the versions out here
rather than in each factory means a stack upgrade is one edit instead of a
dozen, and it makes it impossible for two factories to disagree about which
OCP a shared sandbox gets -- a disagreement that surfaces as a native crash
with no Python traceback at all (see runtime_python.PIP_CONSTRAINTS).
"""

import re
from typing import Optional

# 'cadquery-ocp' and the 'cadquery-ocp-novtk' that build123d 0.11 depends on
# are NOT alternatives pip knows about: they are separate distributions that
# both write the very same OCP native module, so whichever pip installs last
# wins. The novtk build is compiled without the VTK-backed modules, and
# "import cadquery" needs them (OCP.IVtkOCC), so an environment holding the
# novtk build fails every CadQuery render with an unrelated-looking ImportError.
#
# So the two never share an environment (see runtime_python.base_requirements):
# a sandbox's own environment holds build123d and the novtk build, which is all
# that anything but CadQuery imports, and CadQuery runs in a layer over it whose
# VTK build comes first on sys.path. CADQUERY_OCP is what asks for that layer;
# OCP is what a wrapper that only needs OCP asks for, and the base has it.
CADQUERY_OCP = "cadquery-ocp==7.9.3.1.1"
CADQUERY_OCP_NOVTK = "cadquery-ocp-novtk==7.9.3.1.1"
OCP = CADQUERY_OCP_NOVTK
OCPSVG = "ocpsvg==0.6.0"
BUILD123D = "build123d==0.11.1"
CADQUERY = "cadquery==2.8.0"
OCP_TESSELLATE = "ocp-tessellate==3.4.1"
TYPING_EXTENSIONS = "typing_extensions==4.16.0"
# A range for the same reason NUMPY below is one, on a different axis: no single
# nlopt release covers every platform PartCAD runs on, so pip picks per platform.
#
# 2.11.0 publishes no macOS x86_64 wheel at all -- five for arm64, none for
# Intel -- and it ships no sdist either, so there is nothing for pip to fall back
# to and build. Pinned exactly at 2.11.0 this left every Intel Mac
# unable to provision a CAD sandbox at all: "Could not find a version that
# satisfies the requirement nlopt==2.11.0", and then every script-defined part
# failing on an import of something that was never installed. It went unnoticed
# because nothing ran a sandbox on that platform until the macos-15-x86_64
# bundle got an "Examples" job in "build-standalone.yml".
#
# 2.9.1 is where Intel macOS support stops: it publishes cp39 through cp313 for
# that platform, and 2.10.0 and 2.11.0 publish none at all. So the range admits
# three releases -- 2.9.1, 2.10.0 and 2.11.0 -- and each platform resolves to the
# newest it can install: 2.11.0 on Linux, Windows and Apple silicon, 2.9.1 on
# Intel macOS. 2.10.0 is never the answer anywhere, having the same platform
# coverage as 2.11.0 and a lower version.
#
# The bound is closed on both ends, which keeps this as deterministic as an exact
# pin: versions only ever go up, so those three are the whole candidate set for
# good. And nlopt is deliberately not in the "pins must be exact" set that
# 'test_cad_pins_are_exact' guards -- that rule exists because two OCP builds in
# one sandbox crash the wrapper with no traceback, and nlopt writes no part of
# the OCP native module.
#
# One gap remains and this does not close it: nlopt publishes Intel macOS wheels
# up to cp313 only, so a 3.14 sandbox there still finds no candidate. The default
# is 3.11 and CAD sandboxes cap at MAX_PYTHON_VERSION_CAD, which is not platform
# aware; see the note there.
NLOPT = "nlopt>=2.9.1,<=2.11.0"
# No single numpy release covers Python 3.10 through 3.14 (2.3 dropped 3.10),
# so this one stays a range and pip picks per interpreter.
NUMPY = "numpy>=2.2,<3"

# The wrapper protocol compresses the BREP payloads it packs, so a sandbox has
# to be able to decompress what the host sends it and vice versa (see
# wrappers/ocp_serialize.py). Python 3.14 has zstd in the standard library as
# 'compression.zstd'; below that this backport of that very module provides it,
# so both ends speak identical frames.
#
# A lower bound rather than a pin: it is a self-contained backport of a standard
# library module, nothing else in the sandbox links against it, and what it
# reads and writes is the zstd frame format itself.
ZSTD = "backports.zstd>=1.6.0"

# The first Python whose standard library makes ZSTD unnecessary.
MIN_PYTHON_VERSION_ZSTD_STDLIB = "3.14"

# The first Python ZSTD can be installed on: no release of the backport at or
# above its floor declares anything older (the newest for 3.9 is 1.3.0). Below
# it there is nothing to install, and asking for it fails pip - which, since a
# failed install fails the sandbox (review U3 of stage 5), was a 3.9 sandbox
# that could not even run 'python --version'.
MIN_PYTHON_VERSION_ZSTD_BACKPORT = "3.10"

# The URDF reader/writer used by the 'urdf' assembly type and by the URDF
# exporter. This is ROS's own URDF parser (github.com/ros/urdf_parser_py), the
# same package 'urdfdom_py'/'ros-*-urdfdom-py' ships as, so PartCAD reads and
# writes exactly what the ROS toolchain does rather than a lookalike of it.
#
# Installed only into the sandboxes that touch URDF, so neither PartCAD nor a
# package that never mentions URDF grows a dependency on the ROS stack.
URDF_PARSER_PY = "urdf-parser-py==0.0.4"

# What decodes a glTF primitive compressed with 'KHR_draco_mesh_compression':
# Python bindings to Google's own Draco decoder (github.com/seung-lab/DracoPy).
# 2.2.0 publishes wheels for CPython 3.10 to 3.13 on Linux (x86_64 and aarch64,
# glibc and musl), macOS (Intel and Apple silicon) and Windows, which is every
# platform a sandbox runs on at DEFAULT_PYTHON_VERSION.
#
# Installed only for a glTF file that uses the extension (see
# 'part_factory_gltf'), so a part read from any other file never needs it. The
# other compression of the web's glTF, meshoptimizer's, has no such package for
# every platform, and is decoded by PartCAD itself ('wrappers/meshopt_decode.py').
DRACOPY = "DracoPy==2.2.0"

# What reads an IFC file (ISO 16739), and builds its elements' geometry as
# OpenCASCADE's own B-rep: IfcOpenShell, for the 'ifc' part type and the 'ifc'
# assembly type of '//builtin/import' alike - one release for both, so that an
# element is read one way whichever of the two reads it. It carries an
# OpenCASCADE of its own, linked into its extension module, beside the OCP the
# sandbox holds, and hands its geometry over as text rather than as an object of
# either. Wheels for Python 3.10 to 3.14 on Linux (x86_64, aarch64), macOS and
# Windows. Installed only into the sandboxes that read IFC.
#
# Not 0.9.0 or 0.9.0.post1: their Linux aarch64 wheels are tagged
# 'manylinux_2_31' and need glibc 2.38, so pip installs them on Ubuntu 22.04
# (2.35), where they cannot be imported. 0.8.5 needs 2.34. Before raising this,
# check what the aarch64 wheel needs ('objdump -T'), and whether
# 'ifc_model._mend_from_pointer' is still wanted.
IFCOPENSHELL = "ifcopenshell==0.8.5"

# Only needed by the sandboxes that rasterize or export 2D formats.
#
# Deliberately held at the versions this repo already shipped, not bumped to the
# newest releases. These run inside a fixed ~3.11 render sandbox, so they gain
# nothing from the 3.10-3.14 widening, and svglib 2.0 is a ground-up rewrite
# (new lxml/tinycss2 stack) whose behaviour change belongs in its own PR rather
# than riding along in a dependency sweep.
#
# NOTE: bumping these is not what makes PNG rendering work. reportlab renders
# PNG through renderPM's rlPyCairo backend (its wheels carry no compiled
# '_renderPM'), so PNG needs pycairo -> cairo. pycairo has no Linux wheel and
# building it against a system cairo is fragile (it broke on the ubuntu-22.04
# runner); that is solved separately by installing pycairo from conda-forge
# into the sandbox -- see runtime_python_conda. These versions are just the
# proven-stable ones.
SVGLIB = "svglib==1.5.1"
REPORTLAB = "reportlab==4.4.3"
RLPYCAIRO = "rlpycairo==0.3.0"
EZDXF = "ezdxf==1.4.4"

# What decodes the image a colour is drawn with (a texture, see
# 'partcad.cmf_texture') where a shaded picture is drawn: every frame of a video
# (the video file types of '//builtin/render' declare it). A PNG and a JPEG get
# it through reportlab already. The version PartCAD itself is locked to, which
# is the one that read the image's size and mean colour in the first place.
PILLOW = "pillow==12.2.0"

# The FFmpeg a video is encoded with where GStreamer is missing: the
# 'imageio-ffmpeg' wheel, which carries an 'ffmpeg' binary of its own. Every
# video file type of '//builtin/render' declares it - a design's and a run's
# alike - so that a machine with neither GStreamer nor an FFmpeg of its own
# still writes one ('video_encode.backend').
IMAGEIO_FFMPEG = "imageio-ffmpeg==0.6.0"

# What the readers and the route of the built-in packages install for one type
# each, pinned here beside the rest so that a test holds the packages to them
# (as it holds every 'pythonRequirements' under 'src/partcad/builtin'): the
# offsets of a printed part's route ('//builtin/cam'), and the part types of
# '//builtin/import' that read a stage, a point cloud, a raster and a medical
# volume. usd-core 26.11 is Python 3.11 and newer; 25.11 the last for 3.10.
PYCLIPPER = "pyclipper==1.4.0"
USD_CORE = ('usd-core==26.11; python_version >= "3.11"', 'usd-core==25.11; python_version < "3.11"')
RASTERIO = "rasterio==1.4.4"
LASPY = "laspy==2.7.0"
LAZRS = "lazrs==0.8.2"
PYE57 = "pye57==0.4.19"
NIBABEL = "nibabel==5.3.2"
PYNRRD = "pynrrd==1.1.3"

# Installing a package on the left overwrites files owned by the packages on
# the right, so those have to be installed again afterwards -- forcibly, since
# pip otherwise considers them satisfied and leaves the clobbered files alone.
# runtime_python.invalidate_dependent_guards() does the bookkeeping.
#
# The one case is the novtk OCP build -- build123d depends on it -- replacing
# the VTK build CadQuery needs. A layered sandbox never meets it: the two builds
# live in different environments. The 'remote' sandbox does, since it keeps one
# environment per image and installs whatever is asked of it there, in the
# order asked; installing CADQUERY_OCP after build123d is what makes the VTK
# build win there, and this is what keeps a later novtk install from undoing it.
GUARD_INVALIDATED_BY = {
    BUILD123D: (CADQUERY_OCP,),
    CADQUERY_OCP_NOVTK: (CADQUERY_OCP,),
}

# The CAD stack this module pins, keyed by distribution name. These packages are
# a single, co-dependent generation: 'cadquery' 2.8 calls OCP 7.9 APIs that OCP
# 7.7 does not have ("type object 'OCP.TopoDS.TopoDS' has no attribute 'Vertex'"),
# 'ocp-tessellate' tracks the same generation, and build123d/cadquery-ocp write
# the same native module. Installing any one of them at a different version
# breaks the others.
#
# A single part asking for its own version of one of these (part_factory_sdf.py
# used to pin cadquery-ocp==7.7.2, ocp-tessellate==3.0.9 and build123d==0.8.0)
# silently downgraded the stack under every other part sharing its environment,
# and their renders then failed with errors that named neither the package nor
# the part that caused it. reconcile_requirement() below makes that impossible:
# it is also what keeps such a part in the environment everything else shares,
# rather than in a layer of its own carrying a whole second CAD stack.
PINNED_REQUIREMENTS = (
    CADQUERY_OCP,
    OCPSVG,
    BUILD123D,
    CADQUERY,
    OCP_TESSELLATE,
    NLOPT,
)


def distribution_name(requirement: str) -> str:
    """The distribution a requirement string names, normalized per PEP 503.

    Only what this module needs: a bare name optionally followed by extras, a
    version specifier or an environment marker. URLs and paths are returned
    unchanged (lowercased), which is enough for them to miss every lookup.

    The normalization is the full PEP 503 rule - lowercase, with every run of
    '.', '-' and '_' collapsed to a single '-' - because pip accepts all of those
    spellings for the same distribution. Anything less lets 'cadquery.ocp==7.7.2'
    or 'cadquery--ocp==7.7.2' name the pinned CAD stack while slipping past the
    lookup below, which is exactly what this guard exists to prevent.
    """
    name = requirement.strip()
    for separator in ("[", "=", "<", ">", "!", "~", ";", " ", "@"):
        name = name.split(separator, 1)[0]
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _split_marker(requirement: str) -> tuple[str, str | None]:
    """Split a requirement into its body and its environment marker, if any."""
    body, separator, marker = requirement.partition(";")
    return body.strip(), (marker.strip() if separator else None)


# Built once: distribution name -> the requirement this module pins for it.
_PINNED_BY_DISTRIBUTION = {distribution_name(requirement): requirement for requirement in PINNED_REQUIREMENTS}


def reconcile_requirement(requirement: str) -> tuple[str, str | None]:
    """Force a CAD-stack requirement to the version this module pins.

    Returns '(requirement_to_install, superseded_requirement)'. The second value
    is the caller's original requirement when it was overridden, and None when
    the requirement was left alone - callers use it to report the substitution.

    An environment marker is carried over onto the pinned requirement: the caller
    asked for the package only under that condition, and dropping the marker
    would install it unconditionally instead. Only the version is overridden.

    Anything outside PINNED_REQUIREMENTS is returned untouched: a package is free
    to install whatever else it needs into its sandbox.
    """
    body, marker = _split_marker(requirement)
    pinned = _PINNED_BY_DISTRIBUTION.get(distribution_name(body))
    if pinned is None:
        return requirement, None
    reconciled = pinned if marker is None else "%s; %s" % (pinned, marker)
    if reconciled == requirement.strip():
        return requirement, None
    return reconciled, requirement


def install_order(requirements) -> list:
    """'requirements' once each, in an order that, installed one by one, leaves every one of them installed.

    Each file type's own list is written in such an order already (see
    GUARD_INVALIDATED_BY), and lists put together are not: one asking for
    'cadquery-ocp' and then one asking for 'build123d', 'cadquery-ocp', each
    taken once where it first appears, install build123d last and leave OCP
    without VTK. That is what a sandbox keeping one environment does with them
    (the 'remote' one, which installs what it is asked in the order asked); a
    layered one keeps the two builds apart anyway. So the order is imposed on
    the union rather than inherited from its parts: whatever another of them
    overwrites goes after it, and the rest stay in the order they came in.

    Requirements are compared as 'reconcile_requirement' would install them, and
    handed back as they were written. A cycle - two that overwrite each other -
    has no such order, and is left in the order it came in.
    """
    ordered = []
    seen = set()
    for requirement in requirements:
        key = reconcile_requirement(requirement)[0]
        if key not in seen:
            seen.add(key)
            ordered.append((key, requirement))

    result = []
    while ordered:
        for index, (key, requirement) in enumerate(ordered):
            # Free to go next when nothing still to come overwrites it.
            if not any(key in GUARD_INVALIDATED_BY.get(other, ()) for other, _ in ordered if other != key):
                result.append(requirement)
                del ordered[index]
                break
        else:
            result.extend(requirement for _key, requirement in ordered)
            break
    return result


# What a sandbox gets when the package does not ask for a specific interpreter.
# One step ahead of the minimum PartCAD itself supports.
DEFAULT_PYTHON_VERSION = "3.11"

# cadquery 2.8 requires Python 3.11 or newer, so a package that asks for 3.10
# still has to be rendered on 3.11.
MIN_PYTHON_VERSION_CADQUERY = "3.11"

# Where "-P" (and the PYTHONSAFEPATH that spells it as a variable) arrived:
# don't put the script's directory -- or, for a "-m" command, the current one --
# on sys.path. Below this the variable is silently ignored, so a sandbox
# interpreter that old has to be isolated with the "-I" flag instead. See
# PythonRuntime.__init__ for what that costs.
MIN_PYTHON_VERSION_SAFE_PATH = "3.11"

# The newest Python the pinned CAD stack is built for. cadquery-ocp 7.9.3.1.1,
# cadquery 2.8.0, build123d 0.11.1 and nlopt 2.11.0 publish cp310 through cp314
# and nothing above; a sandbox newer than this has no wheel for pip to find, so
# every script-defined part in it fails on an import of something that was never
# installed.
#
# This is one number for every platform, and on one of them it is a version too
# high. Three of the things a CAD sandbox installs stop at cp313 on Intel macOS:
# nlopt (see NLOPT above), and numba and llvmlite, which 'cadquery' pulls in and
# which runtime_python.PIP_CONSTRAINTS caps there for the same reason. So a 3.14
# sandbox on that platform hits the missing-candidate failure this ceiling exists
# to prevent. Nothing reaches it by default -- DEFAULT_PYTHON_VERSION is 3.11 --
# so it takes a package that asks for 3.14 by name on an Intel Mac.
#
# Note it is those three and not the CAD kernel: cadquery-ocp 7.9.3.1.1 does
# publish a cp314 Intel macOS wheel. That is worth knowing before reaching for
# the obvious-looking fix of building and shipping a wheel of our own for the
# gap, because one such wheel would not lift the ceiling -- it would move the
# failure from the first of the three to the second, which is precisely what
# capping nlopt alone did.
#
# Making the ceiling platform aware is the fix if this ever bites; it is a
# constant that 'context.get_python_runtime' and two test modules read, so it is
# a change with a blast radius rather than a one-liner, and it is deliberately
# not made here.
#
# The ceiling this is applied as (see Context.get_python_runtime) is not a claim
# about what PartCAD supports - it is what *these pins* are built for, and it
# moves with them. The floor above is a different kind of thing: it belongs to
# CadQuery alone, and is applied only by the factories that need CadQuery, since
# an 'stl' part on a 3.10 sandbox is perfectly fine.
#
# Bump this together with PINNED_REQUIREMENTS, not separately. There is a test
# that it stays at or above MIN_PYTHON_VERSION_CADQUERY, which is the only part
# of "keep it honest" a test can check; the rest is reading the wheel lists.
#
# A ceiling for what renders, not for every sandbox. What exchanges no shapes
# with PartCAD -- a plugin, a simulation, a qualification check, none of whose
# wrappers imports OCP -- gets the Python it asked for above this too, in a
# sandbox with none of the stack in it (see carries_cad_stack()).
MAX_PYTHON_VERSION_CAD = "3.14"

# The oldest Python these pins have a wheel for, which is ocp-tessellate's floor
# (3.4.1 declares 3.10 and newer). Below it a sandbox is given none of the stack,
# for the reason above the ceiling is: there is nothing for pip to find, and
# since a failed install fails the sandbox (review U3 of stage 5), asking for it
# was a 3.9 sandbox that could not even run 'python --version'. Unlike the
# ceiling it holds nothing up: what renders in such a sandbox fails on an import
# of what is missing, and Context.get_python_runtime says why first.
MIN_PYTHON_VERSION_CAD = "3.10"

# The first Python CPython publishes a free-threaded ("no-GIL") build of, and so
# the first for which conda-forge carries two ABI variants of one and the same
# release. See python_abi_requirement() for why that has to be disambiguated.
MIN_PYTHON_VERSION_FREE_THREADING = "3.13"


def _parsed(version: str):
    return tuple(int(part) for part in version.split("."))


def _major_minor(version: str) -> str:
    """The bare "<major>.<minor>" of a version that may carry more components.

    Callers are documented to pass "<major>.<minor>", but nothing enforces it:
    the package schema's 'pythonVersion' pattern accepts "3.13.1" and no layer
    between it and a sandbox trims the patch component off. python_abi is
    versioned by ABI rather than by release -- conda-forge publishes
    "python_abi 3.13.* *_cp313" and no 3.13.1 of it at all -- so a patch version
    reaching python_abi_requirement() unedited yields a spec that matches
    nothing and fails the solve with an error naming neither PartCAD nor the
    setting that caused it.

    Built on _parsed() so the components are validated as numbers here, the same
    way is_at_least() validates them.
    """
    major, minor = _parsed(version)[:2]
    return "%d.%d" % (major, minor)


def major_minor_tuple(version: str) -> tuple:
    """'(major, minor)' of a version that may carry more components, as numbers; ValueError if it is not one."""
    major, minor = _parsed(version)[:2]
    return major, minor


def is_at_least(python_version: str, minimum: str) -> bool:
    """Whether a "<major>.<minor>" version is not older than another.

    Compared numerically: as strings "3.9" sorts after "3.11".
    """
    return _parsed(python_version) >= _parsed(minimum)


def at_least(python_version: str, minimum: str) -> str:
    """Return the newer of two "<major>.<minor>" version strings."""
    return python_version if is_at_least(python_version, minimum) else minimum


def at_most(python_version: str, maximum: str) -> str:
    """Return the older of two "<major>.<minor>" version strings."""
    return python_version if is_at_least(maximum, python_version) else maximum


def carries_cad_stack(python_version: str) -> bool:
    """Whether a sandbox asked for at 'python_version' is given the CAD stack these pins make up.

    Every sandbox at or below MAX_PYTHON_VERSION_CAD is, the base or a layer
    over it (see runtime_python.base_requirements), whatever runs in it: a
    plugin shares one with the parts it serves. Above the ceiling there is no
    wheel of the stack for pip to find, so a sandbox there holds none of it.
    Only what exchanges no shapes with PartCAD is ever given one: everything
    else is held down to the ceiling before a sandbox is chosen (see
    Context.get_python_runtime). Below MIN_PYTHON_VERSION_CAD there is none
    either, and nothing is held up to it.

    Decided from the version asked for, not from the interpreter a sandbox
    comes out with. A 'venv' sandbox asked for 3.11 on a host with only a newer
    Python runs on that one (see VenvPythonRuntime._host_interpreter), and it
    is still a sandbox that renders: installing the stack there fails, naming
    what is missing, where leaving it out would fail later on an import of
    something nobody tried to install.

    A version that cannot be read -- the schema allows ">=3.12" -- is given the
    stack, as every sandbox was before there was a ceiling.
    """
    try:
        version = _major_minor(python_version)
        return is_at_least(MAX_PYTHON_VERSION_CAD, version) and is_at_least(version, MIN_PYTHON_VERSION_CAD)
    except ValueError:
        return True


def zstd_requirement(python_version: str) -> str | None:
    """What a sandbox has to install for zstd, or None if it already has it.

    Installing the backport where 'compression.zstd' exists would be harmless
    but pointless: the backport declares Python < 3.14, so pip would fail to
    resolve it and take the whole sandbox initialization down with it.

    'python_version' is the sandbox interpreter's, which is not always the one
    asked for: the 'venv' sandbox runs whatever the host has (see
    'PythonRuntime.interpreter_version').

    Decided from the version alone, deliberately. A 3.14 interpreter built
    without libzstd would have no 'compression.zstd' either, but probing for it
    here would ask the wrong Python -- this runs in the PartCAD process, and the
    answer is about the sandbox interpreter. Nor would knowing help: the
    backport refuses to install on 3.14, so there would be nothing to install in
    its place. Such a sandbox instead fails where it is unambiguous, in
    wrappers/ocp_serialize, with a message naming what is missing - and so does
    one older than the backport supports ('MIN_PYTHON_VERSION_ZSTD_BACKPORT'),
    which is asked for nothing it cannot have: it runs what needs no BREP.
    """
    if is_at_least(python_version, MIN_PYTHON_VERSION_ZSTD_STDLIB):
        return None
    if not is_at_least(python_version, MIN_PYTHON_VERSION_ZSTD_BACKPORT):
        return None
    return ZSTD


def python_abi_requirement(python_version: str, exact: bool = True) -> str | None:
    """The conda spec that holds a sandbox to the GIL build of its interpreter.

    NOT redundant, however much it looks it. "python==3.14" names a version and
    nothing else, and from 3.13 onwards conda-forge publishes two builds of every
    single release: the ordinary one ("*_cp314") and the free-threaded, no-GIL
    one ("*_cp314t"). Which one an unconstrained solve lands on is the solver's
    business, and on the CI runners it landed on the free-threaded one -- the
    sandbox came out at "lib/python3.14t/site-packages".

    Nothing in PartCAD wants that build, and the whole CAD stack is unusable in
    it: cadquery-ocp and nlopt publish "cp314-cp314" wheels and no "cp314t" ones,
    so pip finds no candidate at all ("Could not find a version that satisfies
    the requirement nlopt>=2.9.1,<=2.11.0"), and every part defined by a script
    then dies with "No module named 'OCP'". Remove this and that comes back.

    The pin goes on 'python_abi' rather than on the 'python' spec itself. A build
    string can only be given in conda's three-field "name=version=build" form, so
    pinning it on 'python' would mean rewriting the version half of the spec the
    caller asked for as well. 'python_abi' is a package the interpreter already
    depends on -- python 3.14 declares "python_abi 3.14.* *_cp314" -- so pinning
    its build string pins the interpreter's without touching the python spec and
    without adding anything to the environment that was not going in anyway.

    None below 3.13: there CPython has no free-threaded build to disambiguate,
    and conda-forge's build strings end in "_cpython" rather than "_cp312", so a
    "*_cp312" pin would match no package at all and fail the solve outright.

    'exact' picks the spelling of the equality: mamba is given "==", conda "=".
    Both select the same package here, since python_abi's version is the bare
    "<major>.<minor>" and there is no patch component for the two to disagree
    about. That is a property of this package alone, and does not carry over to
    the 'python' spec beside it: libmamba reads "python==3.14" as the 3.14
    release exactly, i.e. 3.14.0, so that one is always spelled with a single
    "=" (see CondaPythonRuntime.once_conda_locked_attempt).

    That is also why both halves of the spec are derived from _major_minor()
    rather than from the caller's string: a "3.13.1" would otherwise ask for a
    python_abi release that does not exist and for a "*_cp3131" build that names
    no ABI. See _major_minor() for how such a version gets here.
    """
    if not is_at_least(python_version, MIN_PYTHON_VERSION_FREE_THREADING):
        return None
    equality = "==" if exact else "="
    abi_version = _major_minor(python_version)
    return "python_abi%s%s=*_cp%s" % (equality, abi_version, abi_version.replace(".", ""))


#
# JavaScript (Node.js) sandboxes
#
# The npm counterpart of everything above: one place that decides what a
# JavaScript sandbox gets by default. "By default" is the whole difference from
# the Python side. There, the CAD stack has to be forced (see
# reconcile_requirement) because every part of a package shares one flat
# environment, so one part's choice silently becomes everybody's. A JavaScript
# environment is instead identified by the very set of dependencies it holds
# (see runtime_javascript.env_dir_name), so a part that asks for its own Chili3D
# gets its own tree and cannot reach anyone else's - which means the version can
# simply be a package's or a part's to choose.
#

# Chili3D ships its OCCT kernel as a WebAssembly module ('chili-wasm') plus a
# TypeScript API bundled into 'dist/index.js'. Both live in the one 'chili3d'
# distribution on npm, so a sandbox needs nothing else to model.
#
# An exact version rather than a range: the wrapper reaches into
# 'chili3d/packages/chili-wasm/lib' for the '.wasm' and its Emscripten loader,
# which the package's "exports" map does not expose, so a layout change is a
# breaking change for us even when it is not one for a browser consumer. This is
# the version a package gets when it does not name one - see
# chili3d_requirement().
DEFAULT_CHILI3D_VERSION = "1.1.2"
CHILI3D = "chili3d@" + DEFAULT_CHILI3D_VERSION

# Chili3D's bundle is built for the browser: importing it evaluates modules that
# subclass HTMLElement and register custom elements, so a bare Node process
# fails at import with "HTMLElement is not defined". happy-dom supplies just
# enough DOM for the import to succeed - it is what Chili3D itself uses for its
# own tests - and nothing in the modeling path touches it afterwards.
#
# A range rather than an exact version: it is only a shim for globals whose
# shape has been stable for years, and it carries no native code.
HAPPY_DOM = "happy-dom@^20.11.2"

# What a JavaScript sandbox gets when the package does not ask for a specific
# Node.js. 22 is the active LTS line.
DEFAULT_NODE_VERSION = "22"

# The oldest Node.js the Chili3D wrapper is known to load on: it reads the
# WebAssembly kernel through the Emscripten loader's 'wasmBinary' hook and needs
# 'node:zlib', 'fs.realpathSync' and top-level await, all of which 20 has.
MIN_NODE_VERSION = "20"

# Nothing here pins zstd for the JavaScript side. 'node:zlib' grew the zstd
# helpers in 22.15 and the wrappers feature-detect them: where they are missing
# a wrapper writes BREP uncompressed, which the Python end accepts because it
# sniffs the zstd frame header rather than being told (see
# wrappers/ocp_serialize._decompress).

# What a JavaScript sandbox is provisioned with when nothing asks for anything
# else. Unlike PINNED_REQUIREMENTS above these are defaults, not pins: a package
# or a part that names its own version of one of them gets that version, in an
# environment of its own (see the note at the top of this section).
DEFAULT_JS_REQUIREMENTS = (
    CHILI3D,
    HAPPY_DOM,
)


# What npm accepts that is not "<name>[@<range>]": a URL, a git remote, a
# tarball, or a path. The '@' in one of these is part of the location rather
# than a version separator - 'git+ssh://git@host/org/pkg.git' would otherwise
# come out as 'git+ssh://git', which two unrelated remotes would share.
_NON_REGISTRY_JS_PREFIXES = ("git+", "git:", "http:", "https:", "file:", "./", "../", "/", "~/")
_NON_REGISTRY_JS_SUFFIXES = (".tgz", ".tar.gz", ".git")


def is_registry_js_requirement(requirement: str) -> bool:
    """Whether a requirement names a registry package rather than a location."""
    requirement = requirement.strip()
    if "://" in requirement:
        return False
    if requirement.startswith(_NON_REGISTRY_JS_PREFIXES):
        return False
    return not requirement.endswith(_NON_REGISTRY_JS_SUFFIXES)


def js_package_name(requirement: str) -> str:
    """The npm package a requirement string names.

    Handles the spellings npm accepts for a registry dependency: a bare name, a
    name with a version range ("chili3d@1.1.2"), and a scoped name whose leading
    '@' must not be mistaken for the version separator ("@scope/pkg@1.2.3").

    Anything that names a location rather than a registry package is returned
    untouched, so it stays distinct from every other requirement instead of
    being folded together with them by whatever precedes its first '@'.
    """
    requirement = requirement.strip()
    if not is_registry_js_requirement(requirement):
        return requirement
    if requirement.startswith("@"):
        name, separator, _ = requirement[1:].partition("@")
        return "@" + name if separator else requirement
    return requirement.partition("@")[0] or requirement


def chili3d_requirement(version=None) -> str:
    """The npm requirement for a Chili3D version, or for the default one.

    A bare version ("1.1.2") becomes an exact requirement; anything that already
    looks like a range or a tag ("^1.1", "~1.1.2", "latest") is passed through,
    so a package that wants to float can say so.
    """
    if version is None:
        return CHILI3D
    version = str(version).strip()
    if not version:
        return CHILI3D
    return "chili3d@" + version


def node_major_version(version: str) -> str:
    """The major version of a "<major>[.<minor>...]" Node.js version string.

    Node.js is versioned by major line, and that is the granularity a sandbox is
    provisioned at, so "22", "22.11" and "v22.11.0" all name the same sandbox.
    """
    return str(version).lstrip("v").split(".")[0]


#
# Caching
#


def environment_cache_key(interpreter: str, version: str, requirements, image: Optional[str] = None) -> str:
    """The identity of a sandbox, as the string a shape is cached under.

    '(interpreter, version)' is what runs the script - "python" and "3.11", or
    "nodejs" and "22" - and 'requirements' is everything installed alongside it.

    Sorted and de-duplicated, so the key is decided by *what* the environment
    contains and not by the order the factories happened to ask for it. Empty
    entries are dropped: a package that declares no dependencies of its own has
    to key the same as one that declares an empty list.

    **Everything here is what was declared, never what this machine ran.** The
    sandbox types -- conda, venv, docker, remote, and whatever comes after them
    -- are expected to be reproducible and equivalent, so a shape or an analysis
    produced in one is the one any other produces, and a cache entry written
    under one has to be found under all of them. A key that recorded which
    sandbox ran, the image a 'docker' or 'remote' sandbox happened to be built
    in (PartCAD's own base image carries the release and the architecture in
    its tag), or the interpreter a 'none' sandbox found on the host, would make
    switching sandboxes a full rebuild and a shared tier a set of private ones.

    'image' is therefore the container image the package *declared*
    ('dockerImage', or an implementation's 'container:'), where it declared
    one. It belongs here for the same reason the requirements do: an image is
    named precisely when a package needs something pip cannot install, so a
    package that changes its 'dockerImage' has changed the native stack it says
    it needs -- a different OpenCASCADE, a different solver -- and must not be
    handed back the model the previous image produced. It is the same string on
    a machine that ran the image and on one that could not and installed the
    requirements instead.

    Appended only when there is an image, so a sandbox that has none keys
    exactly as it did before there was such a thing as an image. A key that
    changed shape for everybody would invalidate every cached shape on every
    machine, to record something that is not true of any of them.

    See Shape.set_environment_cache_key() for what this is for.
    """
    unique = sorted({requirement.strip() for requirement in requirements if requirement and requirement.strip()})
    key = "%s==%s;%s" % (interpreter, version, ";".join(unique))
    if image:
        key += ";image=%s" % image
    return key
