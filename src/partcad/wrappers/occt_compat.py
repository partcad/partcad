#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""OCCT by the names the wrappers call it by, whichever binding of it a sandbox has.

A sandbox holds the release of build123d or CadQuery that was asked for, and with
it the OCCT that release was built on: 'cadquery-ocp' for OCCT 7.7, 7.8, 7.9 or 8.0,
or 'nanocct', which binds OCCT 8 and is what build123d is on from 0.15. They hold
the same classes under the same names, all but these:

* OCCT 8 dropped the names OCCT 7 gave its collections ('TopTools_ListOfShape'),
  and each binding spells the templates behind them its own way;
* the casts of a shape are 'TopoDS.Edge_s' in OCP 7 and 'TopoDS.Edge' in both
  others;
* the bounds of a box are six numbers in OCP 7 and a structure in both others;
* what C++ writes into a stream or an argument, nanocct returns.

So a wrapper takes what is in that list from here, in OCCT 7's spelling:

    from occt_compat import Bnd_Box, TopoDS, TopTools_IndexedMapOfShape

and anything else from the binding or, where it has to run on nanocct, from here
as well: any other name is looked up in the binding there is, in the package its
prefix names ('gp_Pnt' in 'gp'). What has to run on nanocct is what runs beside a
package's own script, where that release of build123d can be: see 'docs/notes/core/occt.md'.

Nothing is imported until a name is asked for: PartCAD's own process imports
modules that import this one, and has no kernel to load.
"""

import importlib
import importlib.util
import sys
from typing import Any

# The bindings there are, by the name each is imported by.
BINDINGS = ("OCP", "nanocct")

# The one in use, once something was asked of it ('binding').
_binding = None

# OCCT 7's name of a collection, and what 'OCP.collections' calls it in OCP 8.
_BY_SHAPE = "_TopTools_ShapeMapHasher"
_IN_OCP_8 = {
    "Poly_Array1OfTriangle": "Array1_Poly_Triangle",
    "StepRepr_HArray1OfRepresentationItem": "HArray1_StepRepr_RepresentationItem",
    "TColStd_Array1OfInteger": "Array1_int",
    "TColStd_Array1OfReal": "Array1_double",
    "TColStd_IndexedDataMapOfStringString": "IndexedDataMap_TCollection_AsciiString_TCollection_AsciiString",
    "TColgp_Array1OfPnt": "Array1_gp_Pnt",
    "TColgp_Array1OfPnt2d": "Array1_gp_Pnt2d",
    "TColgp_Array2OfPnt": "Array2_gp_Pnt",
    "TDF_LabelSequence": "Sequence_TDF_Label",
    "TopTools_HSequenceOfShape": "HSequence_TopoDS_Shape",
    "TopTools_IndexedDataMapOfShapeListOfShape": "IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape" + _BY_SHAPE,
    "TopTools_IndexedMapOfShape": "IndexedMap_TopoDS_Shape" + _BY_SHAPE,
    "TopTools_ListOfShape": "List_TopoDS_Shape",
    "TopTools_MapOfShape": "Map_TopoDS_Shape" + _BY_SHAPE,
    "XCAFPrs_IndexedDataMapOfShapeStyle": "IndexedDataMap_TopoDS_Shape_XCAFPrs_Style" + _BY_SHAPE,
}

# And the template it is of in nanocct, with what it is of. A name is a class of
# OCCT's; one in a tuple is another template.
_LIST_OF_SHAPE = ("NCollection_List", "TopoDS_Shape")
_IN_NANOCCT = {
    "Poly_Array1OfTriangle": ("NCollection_Array1", "Poly_Triangle"),
    "StepRepr_HArray1OfRepresentationItem": ("NCollection_HArray1", "StepRepr_RepresentationItem"),
    "TColStd_Array1OfInteger": ("NCollection_Array1", int),
    "TColStd_Array1OfReal": ("NCollection_Array1", float),
    "TColStd_IndexedDataMapOfStringString": (
        "NCollection_IndexedDataMap",
        "TCollection_AsciiString",
        "TCollection_AsciiString",
    ),
    "TColgp_Array1OfPnt": ("NCollection_Array1", "gp_Pnt"),
    "TColgp_Array1OfPnt2d": ("NCollection_Array1", "gp_Pnt2d"),
    "TColgp_Array2OfPnt": ("NCollection_Array2", "gp_Pnt"),
    "TDF_LabelSequence": ("NCollection_Sequence", "TDF_Label"),
    "TopTools_HSequenceOfShape": ("NCollection_HSequence", "TopoDS_Shape"),
    "TopTools_IndexedDataMapOfShapeListOfShape": (
        "NCollection_IndexedDataMap",
        "TopoDS_Shape",
        _LIST_OF_SHAPE,
        "TopTools_ShapeMapHasher",
    ),
    "TopTools_IndexedMapOfShape": ("NCollection_IndexedMap", "TopoDS_Shape", "TopTools_ShapeMapHasher"),
    "TopTools_ListOfShape": _LIST_OF_SHAPE,
    "TopTools_MapOfShape": ("NCollection_Map", "TopoDS_Shape", "TopTools_ShapeMapHasher"),
    "XCAFPrs_IndexedDataMapOfShapeStyle": (
        "NCollection_IndexedDataMap",
        "TopoDS_Shape",
        "XCAFPrs_Style",
        "TopTools_ShapeMapHasher",
    ),
}

_CASTS = ("Vertex", "Edge", "Wire", "Face", "Shell", "Solid", "CompSolid", "Compound")

# The bounds of a box, in the order OCCT 7 gives them in.
_BOUNDS = {
    "Bnd_Box": ("Xmin", "Ymin", "Zmin", "Xmax", "Ymax", "Zmax"),
    "Bnd_Box2d": ("Xmin", "Ymin", "Xmax", "Ymax"),
}


def use(name: str) -> None:
    """Take the binding called 'name', 'OCP' or 'nanocct', whatever else is installed.

    For a wrapper whose script is written against one of them: CadQuery is on OCP
    even where a build123d that is on nanocct is installed beside it. Before
    anything of the binding is asked for, as what was taken from another one
    stays of that one.
    """
    global _binding
    if name not in BINDINGS:
        raise ValueError("The binding is one of %s and not '%s'" % (", ".join(BINDINGS), name))
    if _binding != name:
        _binding = name
        for found in _found:
            globals().pop(found, None)
        _found.clear()


def binding() -> str:
    """The name of the binding in use, 'OCP' or 'nanocct': the one 'use' said, or the one there is.

    Where there are both, the one build123d is on: what is not CadQuery's is a
    script of build123d's, or no library's at all.
    """
    global _binding
    if _binding is None:
        installed = [name for name in BINDINGS if name in sys.modules or importlib.util.find_spec(name) is not None]
        if not installed:
            raise ImportError("There is no binding of OCCT in this environment: neither OCP nor nanocct is installed")
        _binding = "nanocct" if len(installed) > 1 and _build123d_is_on_nanocct() else installed[0]
    return _binding


def _build123d_is_on_nanocct() -> bool:
    """Whether the build123d that is installed is one that depends on nanocct, as it does from 0.15."""
    import importlib.metadata

    try:
        needed = importlib.metadata.requires("build123d") or []
    except importlib.metadata.PackageNotFoundError:
        return False
    return any(each.lower().startswith("nanocct") for each in needed)


def is_nanocct() -> bool:
    """Whether the binding in use is nanocct."""
    return binding() == "nanocct"


def package(name: str):
    """The module of one of OCCT's packages: 'package("gp")' is 'OCP.gp' or 'nanocct.gp'."""
    return importlib.import_module("%s.%s" % (binding(), name))


def is_occt(value) -> bool:
    """Whether 'value' is an object of either binding."""
    return type(value).__module__.split(".")[0] in BINDINGS


# Which names this module made, and holds from then on.
_found: set = set()


def __getattr__(name: str) -> Any:
    """'name' in the binding in use; see the top of this module for which of them that is not simply true of."""
    # What Python itself asks a module for ('__path__'), and what is no name of OCCT's.
    if name.startswith("_"):
        raise AttributeError("module '%s' has no attribute '%s'" % (__name__, name))
    made = _made(name)
    if made is None:
        # Not kept: it is the binding's own to say what the name is.
        return _of_its_package(name)
    # Kept, so that there is one of it for whoever compares.
    globals()[name] = made
    _found.add(name)
    return made


def _made(name: str) -> Any:
    """What stands for 'name' here where the binding's own may not do; None for any other name."""
    if name == "TopoDS":
        return _casts()
    if name in _BOUNDS:
        return _box(name)
    if name in _IN_OCP_8:
        return _collection(name)
    return None


def _of_its_package(name: str) -> Any:
    """The class 'name' of the package its prefix names."""
    try:
        return getattr(package(name.split("_", 1)[0]), name)
    except (AttributeError, ModuleNotFoundError) as e:
        raise AttributeError("%s has no '%s': %s" % (binding(), name, e)) from e


def _casts():
    """'TopoDS', whose 'Edge_s' and the rest say which kind of shape a 'TopoDS_Shape' is."""
    found = package("TopoDS")
    # A class in OCP, and in nanocct the module itself.
    casts = getattr(found, "TopoDS", found)
    if hasattr(casts, "Edge_s"):
        return casts
    return type("TopoDS", (), {name + "_s": staticmethod(getattr(casts, name)) for name in _CASTS})


def _box(name: str):
    """A box whose 'Get()' is the numbers, as it is in OCP 7."""
    box = _of_its_package(name)
    fields = _BOUNDS[name]
    # The structure, which OCCT 7 has not.
    if not hasattr(box, "Limits"):
        return box

    def get(self):
        # OCCT 7 refuses, where 8 answers with what a void box was made with.
        if self.IsVoid():
            raise ValueError("%s is void" % name)
        limits = box.Get(self)
        return tuple(getattr(limits, field) for field in fields)

    return type(name, (box,), {"Get": get})


def _collection(name: str):
    """One of OCCT 7's collections, as the binding spells it."""
    if is_nanocct():
        return _template(_IN_NANOCCT[name])
    try:
        return _of_its_package(name)
    except AttributeError:
        return getattr(importlib.import_module("OCP.collections"), _IN_OCP_8[name])


def _template(described) -> Any:
    """An instance of one of nanocct's templates: '(template, what it is of...)'."""
    template, *of = described
    of = [
        _template(each) if isinstance(each, tuple) else _of_its_package(each) if isinstance(each, str) else each
        for each in of
    ]
    return getattr(package("NCollection"), template)[tuple(of) if len(of) > 1 else of[0]]


def check_statuses(read, valid) -> list:
    """What 'read', a method of a 'BRepCheck_Result' that lists statuses, says.

    OCP 8 has no type for that list and raises. What it does say is whether the
    piece is valid, which is what 'valid' asks it: nothing where it is, and
    otherwise the one status that says no more than that something is wrong.
    """
    try:
        return list(read())
    except TypeError:
        return [] if valid() else [_of_its_package("BRepCheck_Status").BRepCheck_CheckFail]


# ---------------------------------------------------------------------------- #
# What nanocct returns, and OCP writes into what it is given                   #
# ---------------------------------------------------------------------------- #


def write_binary(shape, with_triangles: bool, version) -> bytes:
    """'shape' in OCCT's binary BREP, in the 'BinTools_FormatVersion' 'version', and never with normals."""
    BinTools = _of_its_package("BinTools")
    if is_nanocct():
        return BinTools.Write_s(shape, with_triangles, False, version)
    return _written(lambda stream: BinTools.Write_s(shape, stream, with_triangles, False, version))


def write_ascii(shape) -> bytes:
    """'shape' in OCCT's ASCII BREP."""
    BRepTools = _of_its_package("BRepTools")
    if is_nanocct():
        return BRepTools.Write_s(shape).encode("utf-8")
    return _written(lambda stream: BRepTools.Write_s(shape, stream))


def _written(write) -> bytes:
    from io import BytesIO

    with BytesIO() as stream:
        write(stream)
        return stream.getvalue()
