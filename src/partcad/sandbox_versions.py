#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Default versions of the CAD packages installed into Python sandboxes.

Every factory that renders a part or a sketch through a sandboxed interpreter
installs the same handful of packages into it. Spelling the versions out here
rather than in each factory means a stack upgrade is one edit instead of a
dozen, and it makes it impossible for two factories to disagree about which
OCP a shared sandbox gets -- a disagreement that surfaces as a native crash
with no Python traceback at all (see runtime_python.PIP_CONSTRAINTS).

They are what a package gets when it names no version, and no more than that. A
version a package does name is what it gets, or it gets an error: it is never
exchanged for one of these. 'Default' is what tells the two apart, and
'linked_requirements' and 'own_requirements' are what is installed for them.
"""

import platform
import re
import sys
from typing import Dict, Iterable, Optional, Tuple


class Default(str):
    """A version PartCAD chose because nobody named one: of a package, or of Python.

    A string like any other to whatever installs it, prints it or keys on it.
    What the type says is that it may give way: to a version somebody asked for,
    and -- a Python's -- to the one a machine has. A plain string is a request,
    which gives way to nothing: it is met, or it is an error.

    Whatever makes another string of it ('str()', '%') makes a plain one, and so
    a request. That is the side to err on: it can fail, and cannot be ignored.

    'minimum' is the oldest that would still do, for a default chosen within a
    range somebody gave ("pythonVersion: '>=3.12'"). 'maximum' is the newest that
    what it was chosen for is built for, where that is not what the rest of the
    stack is built for (see DEFAULT_PYTHON_VERSION_CADQUERY).
    """

    minimum: Optional[str]
    maximum: Optional[str]

    def __new__(cls, value: str, minimum: Optional[str] = None, maximum: Optional[str] = None):
        self = super().__new__(cls, value)
        self.minimum = minimum
        self.maximum = maximum
        return self


# 'cadquery-ocp' and the 'cadquery-ocp-novtk' that build123d 0.12 depends on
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
CADQUERY_OCP = Default("cadquery-ocp==7.9.3.1.1")
CADQUERY_OCP_NOVTK = Default("cadquery-ocp-novtk==7.9.3.1.1")
OCP = CADQUERY_OCP_NOVTK
OCPSVG = Default("ocpsvg==0.6.0")
BUILD123D = Default("build123d==0.12.0")
CADQUERY = Default("cadquery==2.8.0")
OCP_TESSELLATE = Default("ocp-tessellate==3.7.0")
TYPING_EXTENSIONS = Default("typing_extensions==4.16.0")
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
# up to cp313 only, so a 3.14 sandbox there still finds no candidate, and is made
# without it (see 'unavailable' and runtime_python.base_requirements). Only CadQuery
# calls it, which has the same gap there: see MAX_PYTHON_VERSION_CADQUERY.
NLOPT = Default("nlopt>=2.9.1,<=2.11.0")
# No single numpy release covers Python 3.10 through 3.14 (2.3 dropped 3.10),
# so this one stays a range and pip picks per interpreter.
NUMPY = Default("numpy>=2.2,<3")

# The wrapper protocol compresses the BREP payloads it packs, so a sandbox has
# to be able to decompress what the host sends it and vice versa (see
# wrappers/ocp_serialize.py). Python 3.14 has zstd in the standard library as
# 'compression.zstd'; below that this backport of that very module provides it,
# so both ends speak identical frames.
#
# A lower bound rather than a pin: it is a self-contained backport of a standard
# library module, nothing else in the sandbox links against it, and what it
# reads and writes is the zstd frame format itself.
ZSTD = Default("backports.zstd>=1.6.0")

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
URDF_PARSER_PY = Default("urdf-parser-py==0.0.4")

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
DRACOPY = Default("DracoPy==2.2.0")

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
IFCOPENSHELL = Default("ifcopenshell==0.8.5")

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
SVGLIB = Default("svglib==1.5.1")
REPORTLAB = Default("reportlab==4.4.3")
RLPYCAIRO = Default("rlpycairo==0.3.0")
EZDXF = Default("ezdxf==1.4.4")

# What decodes the image a colour is drawn with (a texture, see
# 'partcad.cmf_texture') where a shaded picture is drawn: every frame of a video
# (the video file types of '//builtin/render' declare it). A PNG and a JPEG get
# it through reportlab already. The version PartCAD itself is locked to, which
# is the one that read the image's size and mean colour in the first place.
PILLOW = Default("pillow==12.2.0")

# The FFmpeg a video is encoded with where GStreamer is missing: the
# 'imageio-ffmpeg' wheel, which carries an 'ffmpeg' binary of its own. Every
# video file type of '//builtin/render' declares it - a design's and a run's
# alike - so that a machine with neither GStreamer nor an FFmpeg of its own
# still writes one ('video_encode.backend').
IMAGEIO_FFMPEG = Default("imageio-ffmpeg==0.6.0")

# What the readers and the route of the built-in packages install for one type
# each, pinned here beside the rest so that a test holds the packages to them
# (as it holds every 'pythonRequirements' under 'src/partcad/builtin'): the
# offsets of a printed part's route ('//builtin/cam'), and the part types of
# '//builtin/import' that read a stage, a point cloud, a raster and a medical
# volume. usd-core 26.11 is Python 3.11 and newer; 25.11 the last for 3.10.
PYCLIPPER = Default("pyclipper==1.4.0")
USD_CORE = (
    Default('usd-core==26.11; python_version >= "3.11"'),
    Default('usd-core==25.11; python_version < "3.11"'),
)
RASTERIO = Default("rasterio==1.4.4")
LASPY = Default("laspy==2.7.0")
LAZRS = Default("lazrs==0.8.2")
PYE57 = Default("pye57==0.4.19")
NIBABEL = Default("nibabel==5.3.2")
PYNRRD = Default("pynrrd==1.1.3")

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
GUARD_INVALIDATED_BY: Dict[str, Tuple[str, ...]] = {
    BUILD123D: (CADQUERY_OCP,),
    CADQUERY_OCP_NOVTK: (CADQUERY_OCP,),
}

# The CAD stack PartCAD installs where no version is asked for. These packages
# are a single, co-dependent generation: 'cadquery' 2.8 calls OCP 7.9 APIs that
# OCP 7.7 does not have ("type object 'OCP.TopoDS.TopoDS' has no attribute
# 'Vertex'"), 'ocp-tessellate' tracks the same generation, and
# build123d/cadquery-ocp write the same native module. Installing any one of them
# at a different version beside the rest breaks the others.
#
# So one that is asked for at another version is not installed beside the rest:
# it takes the whole stack with it, into an environment of its own (see
# 'departs_from_defaults' and 'own_requirements').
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
    or 'cadquery--ocp==7.7.2' name a part of the CAD stack while slipping past
    the lookups below.
    """
    name = requirement.strip()
    for separator in ("[", "=", "<", ">", "!", "~", ";", " ", "@"):
        name = name.split(separator, 1)[0]
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


# Built once: distribution name -> the requirement PartCAD installs for it where
# no version is asked for.
_DEFAULT_BY_DISTRIBUTION = {
    distribution_name(requirement): requirement for requirement in (*PINNED_REQUIREMENTS, CADQUERY_OCP_NOVTK)
}

# The distributions that are one generation or nothing: the native module, what
# is compiled against it, and what calls it. One of these at another version
# cannot be laid over a sandbox holding the default ones -- pip would find half
# of the stack there, already installed, and the interpreter would load one
# half of each. 'cadquery-ocp-proxy' is how the two OCP builds agree on theirs, and
# 'nanocct' is the other binding of OCCT, which build123d is on from 0.15: asked for
# by name, it is asked for with the build123d that is on it.
_ONE_GENERATION = frozenset(
    distribution_name(requirement)
    for requirement in (CADQUERY_OCP, CADQUERY_OCP_NOVTK, OCPSVG, BUILD123D, CADQUERY, OCP_TESSELLATE)
) | {"cadquery-ocp-proxy", "nanocct"}

# The two builds of the OCP native module, and the libraries that bring the one
# they were built against.
_OCP_BUILDS = frozenset((distribution_name(CADQUERY_OCP), distribution_name(CADQUERY_OCP_NOVTK)))
_BRINGS_OCP = frozenset((distribution_name(CADQUERY), distribution_name(BUILD123D)))

# What the defaults of the stack are asked for as once they have given way: by
# name, for pip to find the release that goes with what was asked for. The
# others - what rasterizes a drawing, what reads a point cloud - are no part of
# the stack and stay as they are.
_GIVES_WAY = _ONE_GENERATION | {distribution_name(r) for r in (NLOPT, NUMPY, TYPING_EXTENSIONS)}


def default_for(requirement: str) -> Optional[str]:
    """The default that satisfies 'requirement', or None if none of them does.

    A name alone, or a range the default is in, is satisfied by it, and is
    installed as it: that is the version PartCAD would have chosen, and choosing
    it is what lets the package share the environment everything else uses. The
    extras and the environment marker of the request are carried over, since they
    are part of what was asked for.

    None for anything PartCAD has no default for, and for a version it does not
    have: then the request is what is installed, as it was written.
    """
    from packaging.requirements import InvalidRequirement, Requirement

    default = _DEFAULT_BY_DISTRIBUTION.get(distribution_name(requirement))
    if default is None:
        return None
    try:
        asked = Requirement(requirement)
    except InvalidRequirement:
        return None
    # Every version the default names has to be one the request allows: the one
    # of an exact pin, and both ends of a range.
    pinned = Requirement(default)
    named = [clause.version for clause in pinned.specifier]
    if asked.url or not all(asked.specifier.contains(version, prereleases=True) for version in named):
        return None
    if not asked.extras and asked.marker is None:
        return default
    extras = "[%s]" % ",".join(sorted(asked.extras)) if asked.extras else ""
    marker = "; %s" % asked.marker if asked.marker is not None else ""
    return pinned.name + extras + default[len(pinned.name) :] + marker


def resolve_requirement(requirement: str) -> str:
    """'requirement' as it is installed: the default it is satisfied by, and otherwise the request itself."""
    return default_for(requirement) or requirement


def departs_from_defaults(requirement: str) -> bool:
    """Whether 'requirement' asks for a part of the CAD stack at a version the default stack does not have."""
    return distribution_name(requirement) in _ONE_GENERATION and default_for(requirement) is None


def _is_conditional(requirement: str) -> bool:
    """Whether a requirement carries an environment marker, and so may not apply where it is installed."""
    return ";" in requirement


def _asked_for(requirements: Iterable[str]) -> set:
    """The distributions somebody asked for, whatever the machine: what a default of the same name gives way to."""
    return {
        distribution_name(requirement)
        for requirement in requirements
        if not isinstance(requirement, Default) and not _is_conditional(requirement)
    }


def linked_requirements(requirements: Iterable[str]) -> list:
    """What is installed over the default stack for 'requirements', once each: the requests, and the defaults beside them.

    A default is left out where the same distribution was asked for: 'numpy' at
    a version of the package's own is the only 'numpy' to install.
    """
    requirements = [resolve_requirement(requirement) for requirement in requirements]
    asked_for = _asked_for(requirements)
    return list(
        dict.fromkeys(
            requirement
            for requirement in requirements
            if not isinstance(requirement, Default) or distribution_name(requirement) not in asked_for
        )
    )


def own_requirements(requirements: Iterable[str]) -> list:
    """What is installed for 'requirements' in an environment that holds no default stack, once each.

    Every request as it was written -- pip meets all of them or says which of
    them cannot be met together -- and every default of the stack by its name
    alone, for pip to find the release that goes with them.

    An OCP build is left out where a library that brings its own is there.
    CadQuery and build123d each depend on the build they were compiled for, and a
    second one, whose version nothing ties to the first, writes the same files.
    """
    requirements = list(requirements)
    asked_for = _asked_for(requirements)
    brings_ocp = any(
        name in _BRINGS_OCP or (name in _OCP_BUILDS and name in asked_for)
        for name in map(distribution_name, requirements)
    )
    installed = []
    for requirement in requirements:
        if isinstance(requirement, Default):
            name = distribution_name(requirement)
            if name in asked_for or (name in _OCP_BUILDS and brings_ocp):
                continue
            if name in _GIVES_WAY:
                requirement = Default(name)
        installed.append(requirement)
    return list(dict.fromkeys(installed))


def ocp_build_constraints(requirements: Iterable[str]) -> list:
    """The version of OCP asked for under one build's name, said of the other build.

    The two are one module under two names, and pip knows them as two unrelated
    packages: asked for 'cadquery-ocp==7.8.1' and a build123d that brings
    'cadquery-ocp-novtk', it would install both, each at a version of its own,
    and the files of whichever came last.
    """
    from packaging.requirements import InvalidRequirement, Requirement

    constraints = []
    for requirement in requirements:
        name = distribution_name(requirement)
        if name not in _OCP_BUILDS or isinstance(requirement, Default):
            continue
        try:
            asked = Requirement(requirement)
        except InvalidRequirement:
            continue
        if asked.specifier:
            marker = "; %s" % asked.marker if asked.marker is not None else ""
            constraints += [other + str(asked.specifier) + marker for other in sorted(_OCP_BUILDS - {name})]
    return constraints


# What goes with each generation of OCP, for the packages compiled against it whose
# own releases do not always say. The releases for OCP 7.9 and later depend on
# 'cadquery-ocp-proxy' and are tied to a generation by it; the OCP builds before
# 7.9 do not carry one, so nothing ties what is loaded with them to them, and
# build123d 0.10 and older bound neither of these from above.
OCP_COMPANIONS = {
    "7.7": ("ocpsvg<0.4",),
    "7.8": ("ocpsvg>=0.4,<0.6", "ocp-gordon<0.2"),
    "7.9": ("ocpsvg>=0.6,<0.7", "ocp-gordon>=0.2,<0.3"),
    "8.0": ("ocpsvg>=0.7,<0.8", "ocp-gordon>=0.3,<0.4"),
}


# And the releases that take any OCP there will ever be, with the ones they run on:
# build123d bounds it from above since 0.9, and what came before calls
# 'TopoDS_Shape.HashCode', which OCP 7.7 was the last to have.
UNBOUNDED_ON_OCP = {
    "build123d<0.9": tuple("%s<7.8" % name for name in sorted(_OCP_BUILDS)),
}


def companions_out_of_step(installed: dict) -> list:
    """The bounds above that what is installed, '{distribution: version}', is outside of."""
    from packaging.requirements import Requirement

    def outside(bound):
        version = installed.get(distribution_name(bound))
        return version and not Requirement(bound).specifier.contains(version, prereleases=True)

    # The library first: it is the OCP that has to change then, and what goes with it follows.
    for library, bounds in UNBOUNDED_ON_OCP.items():
        if installed.get(distribution_name(library)) and not outside(library) and any(map(outside, bounds)):
            return list(bounds)

    ocp = next((installed[name] for name in sorted(_OCP_BUILDS) if installed.get(name)), None)
    if ocp is None:
        return []
    # On nanocct, where build123d is: the OCP beside it is CadQuery's alone. With an
    # older build123d, nanocct only came along with a companion that is on it.
    if installed.get("nanocct") and not outside("build123d>=0.15"):
        return []
    return [bound for bound in OCP_COMPANIONS.get(".".join(ocp.split(".")[:2]), ()) if outside(bound)]


def defaults_given_way(own: Iterable[str], installed: dict) -> list:
    """Those of the defaults a layer of its own was given that it holds at another version: '(default, version)'.

    'own' is what it was given ('own_requirements'), where a default is a bare
    name, and 'installed' is what came of it: '{distribution: version}'.
    """
    from packaging.requirements import Requirement

    given_way = []
    for requirement in own:
        name = distribution_name(requirement)
        default = _DEFAULT_BY_DISTRIBUTION.get(name)
        if requirement != name or default is None or name not in installed:
            continue
        if not Requirement(default).specifier.contains(installed[name], prereleases=True):
            given_way.append((str(default), installed[name]))
    return given_way


def environment_requirements(declared: Iterable[str]) -> list:
    """What an environment holds for the requirements a package and a shape declare, for a cache to be keyed on.

    The default stack, and what was declared as it is installed over it; or,
    where that departs from the stack, what the environment of its own is given.
    Worked out from the declarations alone, so that every machine and every kind
    of sandbox comes to the same answer.
    """
    declared = list(declared)
    if any(departs_from_defaults(requirement) for requirement in declared):
        return own_requirements([*PINNED_REQUIREMENTS, *declared])
    return [*PINNED_REQUIREMENTS, *(resolve_requirement(requirement) for requirement in declared)]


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

    Requirements are compared as 'resolve_requirement' would install them, and
    handed back as they were written. A cycle - two that overwrite each other -
    has no such order, and is left in the order it came in.
    """
    ordered = []
    seen = set()
    for requirement in requirements:
        key = resolve_requirement(requirement)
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


# What a sandbox gets when the package does not ask for a specific interpreter:
# the newest Python the whole default stack is built for. What runs best is what
# is chosen for whoever did not choose, and a newer one is supported for longer.
#
# A factory whose sandbox cannot be on it says which it can be on instead, and is
# the only one to: see DEFAULT_PYTHON_VERSION_CADQUERY.
DEFAULT_PYTHON_VERSION = Default("3.14")

# cadquery 2.8 requires Python 3.11 or newer.
MIN_PYTHON_VERSION_CADQUERY = "3.11"

# Where "-P" (and the PYTHONSAFEPATH that spells it as a variable) arrived:
# don't put the script's directory -- or, for a "-m" command, the current one --
# on sys.path. Below this the variable is silently ignored, so a sandbox
# interpreter that old has to be isolated with the "-I" flag instead. See
# PythonRuntime.__init__ for what that costs.
MIN_PYTHON_VERSION_SAFE_PATH = "3.11"

# The newest Python the pinned CAD stack is built for. cadquery-ocp 7.9.3.1.1,
# cadquery 2.8.0, build123d 0.12.0 and nlopt 2.11.0 publish cp310 through cp314
# and nothing above; a sandbox newer than this has no wheel for pip to find.
#
# Not a claim about what PartCAD supports: it is what *these pins* are built for,
# and it moves with them. A package that asks for a newer Python gets it, with
# none of the stack in its sandbox (see carries_cad_stack()), and an error where
# it needs a library there is none of for that Python (see unavailable()) and
# named no version that there is one of. The floor above is a different kind of
# thing: it belongs to CadQuery alone.
#
# One number for every platform; CadQuery's is another on one of them, and is
# MAX_PYTHON_VERSION_CADQUERY.
#
# Bump this together with PINNED_REQUIREMENTS, not separately. There is a test
# that it stays at or above MIN_PYTHON_VERSION_CADQUERY, which is the only part
# of "keep it honest" a test can check; the rest is reading the wheel lists.
MAX_PYTHON_VERSION_CAD = "3.14"


def is_intel_macos() -> bool:
    """Whether this interpreter is a macOS x86_64 one, which is what decides the wheels pip looks for.

    True of an Intel interpreter under Rosetta on Apple silicon as well: it is
    given Intel wheels.
    """
    return sys.platform == "darwin" and platform.machine() == "x86_64"


# The newest Python CadQuery is built for: the stack's, except on Intel macOS.
# Three of the things it installs stop at cp313 there: nlopt (see NLOPT above),
# and numba and llvmlite, which runtime_python.PLATFORM_CONSTRAINTS caps there for
# the same reason. It is those three and not the CAD kernel: cadquery-ocp
# 7.9.3.1.1 does publish a cp314 Intel macOS wheel. That is worth knowing before
# reaching for the obvious-looking fix of building and shipping a wheel of our own
# for the gap, because one such wheel would move the failure from the first of the
# three to the second, which is precisely what capping nlopt alone did.
MAX_PYTHON_VERSION_CADQUERY_INTEL_MACOS = "3.13"
MAX_PYTHON_VERSION_CADQUERY = MAX_PYTHON_VERSION_CADQUERY_INTEL_MACOS if is_intel_macos() else MAX_PYTHON_VERSION_CAD

# What the factories that run CadQuery are given where no Python was asked for:
# the newest it is built for on this machine. In a container as well, which on an
# Intel Mac could be on 3.14: one answer for a machine, whichever sandbox it uses.
DEFAULT_PYTHON_VERSION_CADQUERY = (
    Default(MAX_PYTHON_VERSION_CADQUERY, maximum=MAX_PYTHON_VERSION_CADQUERY)
    if MAX_PYTHON_VERSION_CADQUERY != DEFAULT_PYTHON_VERSION
    else DEFAULT_PYTHON_VERSION
)

# The oldest Python these pins have a wheel for, which is ocp-tessellate's floor
# (3.7.0 declares 3.10 and newer). Below it a sandbox is given none of the stack,
# for the reason above the ceiling is: there is nothing for pip to find, and
# since a failed install fails the sandbox (review U3 of stage 5), asking for it
# was a 3.9 sandbox that could not even run 'python --version'.
MIN_PYTHON_VERSION_CAD = "3.10"

# The first Python CPython publishes a free-threaded ("no-GIL") build of, and so
# the first for which conda-forge carries two ABI variants of one and the same
# release. See python_abi_requirement() for why that has to be disambiguated.
MIN_PYTHON_VERSION_FREE_THREADING = "3.13"


def _parsed(version: str):
    return tuple(int(part) for part in version.split("."))


def major_minor(version: str) -> str:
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


# How 'pythonVersion' is written: a version, or the oldest that would do.
_PYTHON_ASKED = re.compile(r"(>=|>|==?)?\s*([0-9]+\.[0-9]+(?:\.[0-9]+)?)")


def resolve_python_version(asked: Optional[str], default: str = DEFAULT_PYTHON_VERSION) -> str:
    """The Python a sandbox is asked for at, where 'asked' is what somebody wrote and 'default' what runs best.

    A version somebody named is that version, as a plain string: a request, met
    or refused and never exchanged for another. Where they gave only the oldest
    that would do ("'>=3.12'", which is how 'pc init' writes it), the default is
    taken if it is one of those, and that oldest if not; where they said nothing,
    the default is. Each of these is a 'Default', which may give way to what a
    machine has, and never to one older than the 'minimum' it carries.

    A 'Default' resolved once is resolved again against another default, so that
    what a package's is can be narrowed by a script that cannot run on it (see
    DEFAULT_PYTHON_VERSION_CADQUERY).
    """
    minimum = asked.minimum if isinstance(asked, Default) else None
    if asked is None or isinstance(asked, Default):
        pass
    else:
        read = _PYTHON_ASKED.fullmatch(str(asked).strip())
        if read is None:
            raise ValueError(
                "'%s' is not a Python version PartCAD can look for: write one as '3.12', or the oldest that would do as"
                " '>=3.12'" % asked
            )
        relation, version = read.groups()
        if relation not in (">", ">="):
            return version
        minimum = version
        if relation == ">":
            components = _parsed(version)
            minimum = ".".join(str(each) for each in (*components[:-1], components[-1] + 1))
    if minimum is None or is_at_least(default, minimum):
        return Default(default, minimum=minimum, maximum=getattr(default, "maximum", None))
    return Default(minimum, minimum=minimum)


def python_is(asked: str, actual: str) -> bool:
    """Whether 'actual' is the Python 'asked' names, which may leave out its last component: '3.12' is any 3.12."""
    components = _parsed(asked)
    return tuple(_parsed(actual)[: len(components)]) == tuple(components)


def carries_cad_stack(python_version: str) -> bool:
    """Whether a sandbox asked for at 'python_version' is given the CAD stack these pins make up.

    Every sandbox at or below MAX_PYTHON_VERSION_CAD is, the base or a layer
    over it (see runtime_python.base_requirements), whatever runs in it: a
    plugin shares one with the parts it serves. Above the ceiling there is no
    wheel of the stack for pip to find, so a sandbox there holds none of it,
    and what needs it there is told so ('unavailable'). Below
    MIN_PYTHON_VERSION_CAD there is none either.
    """
    try:
        version = major_minor(python_version)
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

    That is also why both halves of the spec are derived from major_minor()
    rather than from the caller's string: a "3.13.1" would otherwise ask for a
    python_abi release that does not exist and for a "*_cp3131" build that names
    no ABI. See major_minor() for how such a version gets here.
    """
    if not is_at_least(python_version, MIN_PYTHON_VERSION_FREE_THREADING):
        return None
    equality = "==" if exact else "="
    abi_version = major_minor(python_version)
    return "python_abi%s%s=*_cp%s" % (equality, abi_version, abi_version.replace(".", ""))


#
# JavaScript (Node.js) sandboxes
#
# The npm counterpart of everything above: one place that decides what a
# JavaScript sandbox gets by default. A JavaScript environment is identified by the
# very set of dependencies it holds (see runtime_javascript.env_dir_name), so a
# part that asks for its own Chili3D gets its own tree and cannot reach anyone
# else's, and the version is a package's or a part's to choose.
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
DEFAULT_NODE_VERSION = Default("22")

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


def gives_way_to_python(requirement: str, python_version: str) -> bool:
    """Whether 'requirement' is a default too new for 'python_version', which an older release can be had for.

    CadQuery on 3.10. The Python is what was asked for, and the release PartCAD's
    own choice, so it is the release that gives way. There is no such way out above
    the newest Python a default is built for: what came before it is built for none
    that new either.
    """
    if not isinstance(requirement, Default) or distribution_name(requirement) != distribution_name(CADQUERY):
        return False
    try:
        version = major_minor(python_version)
        return is_at_least(version, MIN_PYTHON_VERSION_CAD) and not is_at_least(version, MIN_PYTHON_VERSION_CADQUERY)
    except ValueError:
        return False


def unavailable(requirement: str, python_version: str, here: bool = True) -> Optional[str]:
    """Why 'requirement' cannot be had on 'python_version', where it is a default of the CAD stack; None otherwise.

    Only a default, because only what PartCAD chose is known here: what somebody
    asked for is pip's to find or not. 'here' is whether that Python is one of this
    machine's, and not a container's.
    """
    name = distribution_name(requirement)
    if not isinstance(requirement, Default) or name not in _DEFAULT_BY_DISTRIBUTION:
        return None
    oldest, newest = MIN_PYTHON_VERSION_CAD, MAX_PYTHON_VERSION_CAD
    if name == distribution_name(CADQUERY):
        oldest = MIN_PYTHON_VERSION_CADQUERY
    if here and name in (distribution_name(CADQUERY), distribution_name(NLOPT)):
        newest = MAX_PYTHON_VERSION_CADQUERY
    try:
        version = major_minor(python_version)
        if is_at_least(version, oldest) and is_at_least(newest, version):
            return None
    except ValueError:
        return None
    return (
        "There is no '%s' for Python %s: it is what PartCAD installs where no version of %s is asked for, and it is"
        " built for Python %s to %s. Ask for a Python in that range ('pythonVersion'), or for a version of %s"
        " that Python %s can have ('pythonRequirements')."
        % (requirement, python_version, name, oldest, newest, name, python_version)
    )
