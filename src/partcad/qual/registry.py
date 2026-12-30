#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-01-03
#
# Licensed under Apache License, Version 2.0.
#
"""Which qualifications there are, and which of them are asked of an object.

The built-in checks are one list, built once and shared by every caller, in
the order they run -- the cheapest questions first, and the ones every other
presumes before them. Each is of a subtype ('Qualification.SUBTYPE'), which
is how a run of one subtype selects them ('select()').

A plugin's check is not in that list: it is declared by the object it is asked
of, under 'qual: <subtype>:', and made for it ('declared()'), so that a run over
a package asks each object exactly what it declares beside what every object is
asked.
"""

import hashlib
import json
import threading
import typing

from . import config as qual_config
from .basic.cad import CadTest
from .basic.cam import CamTest
from .basic.cfd import CfdTest
from .basic.cmf import CmfTest
from .basic.connect import ConnectTest
from .basic.connectivity import ConnectivityTest
from .basic.degenerate import DegenerateTest
from .basic.dynamic import DynamicTest
from .basic.fea import FeaTest
from .basic.manufacturability import ManufacturabilityTest
from .basic.manufacturability_additive_solid import ManufacturabilityAdditiveSolidTest
from .basic.manufacturability_cut import ManufacturabilityCutTest
from .basic.manufacturability_drill import ManufacturabilityDrillTest
from .basic.manufacturability_forming import ManufacturabilityFormingTest
from .basic.manufacturability_laser import ManufacturabilityLaserTest
from .basic.manufacturability_sheet_metal import ManufacturabilitySheetMetalTest
from .basic.manufacturability_subtractive import ManufacturabilitySubtractiveTest
from .basic.materialize import MaterializeTest
from .basic.print_time import PrintTimeTest
from .basic.requirements import RequirementsTest
from .basic.shell import ShellTest
from .basic.solidity import SolidityTest
from .basic.thermal import ThermalTest
from .basic.validation import ValidationTest
from .basic.validity import ValidityTest
from .basic.warpage import WarpageTest
from .qualification import Qualification
from .sim import SimTest
from .topology.defects import DefectsTest
from .topology.interference import InterferenceTest
from .topology.printability import PrintabilityTest
from .topology.tolerance import ToleranceEdgesTest, ToleranceSurfacesTest

if typing.TYPE_CHECKING:
    from ..shape import Shape

_global_tests: list[Qualification] = []
_global_tests_lock = threading.Lock()

# The one check an interface is asked. It has no geometry, so of the questions
# below only the first can be put to it -- whether it builds -- and building it
# is the whole of qualifying one ('Interface.test'). Named after that check so
# that what selects the checks of a run ('-f', '--basic', '--topology', ...)
# selects interfaces with it, and only with it.
INTERFACE_CHECK = "cad"


def check_of(name: str) -> typing.Any:
    """The built-in check called 'name', for one that depends on it: of the kind that name says it is."""
    for test in builtin():
        if test.name == name:
            return test
    raise ValueError("There is no check '%s'" % name)


def builtin() -> list[Qualification]:
    """Every built-in check, built once and shared by every caller.

    Under a lock: a daemon serves several requests at once, and two of them that
    ask first would otherwise each add the list to the list. How many checks run
    at once is not said here - it is the process's to say
    ('concurrency.default_limit'), and not the caller's.
    """
    with _global_tests_lock:
        if not _global_tests:
            _global_tests.extend(
                [
                    CadTest(),
                    ManufacturabilityTest(),
                    ManufacturabilityAdditiveSolidTest(),
                    ManufacturabilitySubtractiveTest(),
                    ManufacturabilityFormingTest(),
                    ManufacturabilitySheetMetalTest(),
                    ManufacturabilityLaserTest(),
                    ManufacturabilityDrillTest(),
                    ManufacturabilityCutTest(),
                    # Whether a part with a geometry of its own is what its machine
                    # makes by following its instructions (see 'pc cam
                    # --materialize').
                    MaterializeTest(),
                    ConnectTest(),
                    ConnectivityTest(),
                    # What the object was required to be: its ports, its interfaces
                    # and its physical properties, against what 'requirements:'
                    # says. A read of the declarations, plus what the solid
                    # weighs where a physical property is required.
                    RequirementsTest(),
                    # Whether what is to be made has its colour, material and finish
                    # specified: a read of the summary the payload's CMF section was
                    # recorded with, so it costs nothing beyond the build the 'cad'
                    # check already made (docs/design/cmf.md, section 8).
                    CmfTest(),
                    DegenerateTest(),
                    # Costs no sandbox at all: the verdict is read off the envelope
                    # the core already holds (see partcad.brep_inspect), so it goes
                    # with the nearly-free checks rather than the measured ones.
                    # Before solidity, which has nothing to say about a shape with no
                    # solid in it - this is what says why there is none.
                    ShellTest(),
                    # Before interference, deliberately: a part that is inside out
                    # makes every boolean against it meaningless, so knowing which
                    # parts those are is what makes the interference result mean
                    # anything.
                    SolidityTest(),
                    # Reports rather than fails: the parts it has most to say about
                    # are ones nothing is functionally wrong with.
                    ValidityTest(),
                    # Whether a part measures what its source says it measured: a
                    # STEP product's validation properties, or a 'validation:' a
                    # part declares. Reads the measurements the build took.
                    ValidationTest(),
                    # Where the two above have something to say, which pieces of the
                    # part are the reason: its free edges, its slivers, and the faces
                    # and edges OCCT rejects. A sandbox run per part, after the
                    # whole-part checks that cost next to nothing.
                    DefectsTest(),
                    # Realizes the assembly and intersects the pairs whose boxes
                    # meet, so it is the most expensive of the geometry checks and
                    # goes after the ones that are nearly free.
                    InterferenceTest(),
                    # Whether every face and every edge of a part that is to be
                    # made says how precisely: covered by the part's general
                    # tolerance, or by a tolerance of its own in the file the part
                    # is read from. Topology checks, because what is missing is a
                    # place on the part, and it is shown there. A sandbox of their
                    # own, after the nearly free checks; nothing for a part nobody
                    # makes.
                    ToleranceSurfacesTest(),
                    ToleranceEdgesTest(),
                    # A printed part's layers: where they hang over air, span too
                    # far or are too thin to print, and how long the print takes.
                    # One sandbox run per printed part -- the route, sectioned once
                    # -- which the two share through the route cache, so after the
                    # nearly free checks and side by side. Nothing for a part that
                    # is not printed. Both names start with 'print', so 'pc qual
                    # test -f print' selects the pair.
                    PrintabilityTest(),
                    PrintTimeTest(),
                    # Only ever run for an object that declares the matching
                    # section; see 'qual/basic/cae.py' and 'qual/basic/cam.py'. A package with
                    # no 'cam:' and no analysis section in it pays nothing for
                    # these being here.
                    #
                    # 'cam' is the route -- can this object's post-processor produce
                    # the program a machine cuts it with -- and emphatically not the
                    # 'manufacturability' checks at the top of this list, which ask
                    # whether it can be made or bought at all. That one answered to
                    # the name 'cam' until 'pc cam' existed.
                    CamTest(),
                    FeaTest(),
                    DynamicTest(),
                    ThermalTest(),
                    CfdTest(),
                    # The most a part of these asks for: its print, solved bead by
                    # bead. Only for one that says 'warpage:' too, though every
                    # filament print can be asked with 'pc cae warpage'.
                    WarpageTest(),
                    # The same gate again, on 'multibody:', for a part, an assembly or
                    # a scene: an object that declares none pays nothing. Last,
                    # because a simulation builds the object and a scene around it
                    # and starts a simulator, and is the most expensive question
                    # here; and because what it asks -- does this do what it says
                    # once the world is switched on -- presumes everything above.
                    SimTest(),
                ]
            )
    return _global_tests


def interface_identity() -> dict:
    """What 'INTERFACE_CHECK' is as an interface is asked it, as 'Qualification.identity_async' says it of a shape.

    Whether it builds, which nothing but the interface itself decides.
    """
    text = json.dumps({"test": INTERFACE_CHECK, "of": "interface", "version": CadTest.VERSION}, sort_keys=True)
    return {"version": CadTest.VERSION, "hash": hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]}


def select(quals: list, subtypes=None, prefix: typing.Optional[str] = None) -> list:
    """The ones of 'quals' of the subtypes 'subtypes' names (all for none), whose names start with 'prefix'."""
    chosen = qual_config.subtypes_of(subtypes)
    return [qual for qual in quals if qual.SUBTYPE in chosen and named_by(qual.name, prefix)]


def named_by(name: str, prefix: typing.Optional[str]) -> bool:
    """Whether '-f <prefix>' selects the check 'name': the ones it starts, every one for none.

    'sim' is what 'multibody' was called, and goes on naming it.
    """
    if not prefix:
        return True
    if name == "multibody":
        return name.startswith(prefix) or "sim".startswith(prefix)
    return name.startswith(prefix)


def asks(quals: list, name: str) -> bool:
    """Whether a run of 'quals' (already selected) asks the check 'name'."""
    return any(qual.name == name for qual in quals)


def asks_interfaces(quals: list) -> bool:
    """Whether a run of 'quals' (already selected) qualifies interfaces: whether it asks 'INTERFACE_CHECK'."""
    return any(qual.name == INTERFACE_CHECK for qual in quals)


def builtin_names(subtype: str) -> list:
    """The names of the built-in checks of 'subtype', which an object's 'qual:' may tune but not take."""
    return [qual.name for qual in builtin() if qual.SUBTYPE == subtype]


def declared(shape: "Shape", subtypes=None, prefix: typing.Optional[str] = None) -> list:
    """The checks plugins supply that 'shape' declares, of the subtypes 'subtypes' names.

    One 'PluginQualification' per declaration, made afresh for the object it
    belongs to. A simulation is not one of them: the built-in 'multibody' check runs
    every simulation an object declares.
    """
    from .plugin import PluginQualification

    result = []
    for subtype in qual_config.subtypes_of(subtypes):
        if subtype not in qual_config.PLUGIN_SUBTYPES:
            continue
        for declaration in qual_config.declared(shape, subtype, builtin_names(subtype)):
            if not named_by(declaration.name, prefix):
                continue
            result.append(PluginQualification(declaration))
    return result


def for_shape(quals: list, shape, subtypes=None, prefix: typing.Optional[str] = None) -> list:
    """What is asked of 'shape': 'quals' (already selected), then what it declares itself."""
    from ..shape import Shape

    if not isinstance(shape, Shape):
        return list(quals)
    return list(quals) + declared(shape, subtypes, prefix)
