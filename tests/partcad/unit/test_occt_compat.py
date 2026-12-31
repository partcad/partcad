#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""OCCT by one set of names in every binding of it: 'wrappers/occt_compat.py'.

The binding installed here is OCP 7.9. The spellings the other two need are held
against stand-ins for them, and that nothing goes around this module against the
source: a wrapper that does runs here, and fails in the sandbox of a package that
asked for a build123d on another binding.
"""

import ast
import importlib.metadata
import importlib.util
import sys
import types
from pathlib import Path

import pytest

import partcad  # noqa: F401 - puts the wrappers on sys.path, as for every test of one

# isort: split
import occt_compat

SOURCES = Path(partcad.__file__).parent
WRAPPERS = SOURCES / "wrappers"

# What runs in a package's own environment, beside its script: one that builds a
# shape, or a plugin's that writes, draws, reads or analyses one.
BESIDE_A_SCRIPT = (
    "appearance",
    "cae_support",
    "cmf_3mf",
    "cmf_capture",
    "cmf_export",
    "flow_cavity",
    "instances",
    "ocp_serialize",
    "shape_measure",
    "texture_mapping",
    "utils_ocp",
    "wrapper_build123d",
    "wrapper_cadquery",
    "wrapper_common",
    "wrapper_export",
    "wrapper_import",
    "wrapper_part_type",
    "wrapper_plugin",
    "wrapper_simulate",
    "wrapper_transform",
)


@pytest.fixture
def compat():
    """'occt_compat' as a wrapper finds it, and left as it was."""
    spec = importlib.util.spec_from_file_location("occt_compat_under_test", occt_compat.__file__)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _imports(path):
    """Every name 'path' imports from OCP, as '(module, name, line)'; the name is None for 'import OCP.x'."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "OCP":
            for alias in node.names:
                yield node.module, alias.name, node.lineno
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "OCP":
                    yield alias.name, None, node.lineno


def _differs(name):
    return (
        name in ("TopoDS", "Bnd_Box", "Bnd_Box2d")
        or name in occt_compat._IN_OCP_8
        or name.startswith(("TopTools_", "TColgp_", "TColStd_"))
    )


def test_what_differs_between_the_bindings_is_imported_from_here():
    around = [
        "%s:%d %s" % (path.relative_to(SOURCES), line, name)
        for folder in ("wrappers", "builtin")
        for path in sorted((SOURCES / folder).rglob("*.py"))
        for _, name, line in _imports(path)
        if name is not None and _differs(name)
    ]
    assert not around


@pytest.mark.parametrize("name", BESIDE_A_SCRIPT)
def test_what_runs_beside_a_script_imports_nothing_of_ocp_by_name(name):
    assert not list(_imports(WRAPPERS / (name + ".py")))


def test_every_collection_is_known_in_both_of_the_other_bindings():
    assert set(occt_compat._IN_OCP_8) == set(occt_compat._IN_NANOCCT)


@pytest.mark.parametrize("name", sorted(occt_compat._IN_OCP_8))
def test_a_collection_is_ocp_7s_own_where_that_is_what_there_is(compat, name):
    compat.use("OCP")
    module = importlib.import_module("OCP." + name.split("_")[0])
    assert getattr(compat, name) is getattr(module, name)


def test_a_name_of_occt_is_found_in_the_package_its_prefix_names(compat):
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_FACE

    compat.use("OCP")
    assert compat.gp_Pnt is gp_Pnt
    assert compat.TopAbs_FACE is TopAbs_FACE


@pytest.mark.parametrize("name", ["gp_Nothing", "Nothing_Of_The_Kind", "__path__"])
def test_a_name_there_is_not_is_an_attribute_error(compat, name):
    compat.use("OCP")
    with pytest.raises(AttributeError):
        getattr(compat, name)


def _module(monkeypatch, name, **attributes):
    module = types.ModuleType(name)
    vars(module).update(attributes)
    monkeypatch.setitem(sys.modules, name, module)
    return module


class _Limits:
    Xmin, Ymin, Zmin, Xmax, Ymax, Zmax = 1, 2, 3, 4, 5, 6


class _BoxOfOcct8:
    """A box as OCCT 8 has it."""

    Limits = _Limits

    def __init__(self, void=False):
        self.void = void

    def IsVoid(self):
        return self.void

    def Get(self):
        return _Limits()


def test_the_bounds_of_a_box_are_numbers_in_occt_8_too(compat, monkeypatch):
    _module(monkeypatch, "OCP.Bnd", Bnd_Box=_BoxOfOcct8, Bnd_Box2d=_BoxOfOcct8)
    compat.use("OCP")
    assert compat.Bnd_Box().Get() == (1, 2, 3, 4, 5, 6)
    assert compat.Bnd_Box2d().Get() == (1, 2, 4, 5)
    # What a binding is handed is still a box of its own.
    assert isinstance(compat.Bnd_Box(), _BoxOfOcct8)


def test_a_void_box_has_no_bounds_in_any_of_them(compat, monkeypatch):
    compat.use("OCP")
    with pytest.raises(Exception, match="void"):
        compat.Bnd_Box().Get()

    _module(monkeypatch, "nanocct.Bnd", Bnd_Box=_BoxOfOcct8)
    compat.use("nanocct")
    with pytest.raises(Exception, match="void"):
        compat.Bnd_Box(void=True).Get()


def test_a_collection_of_ocp_8_is_found_under_its_name_there(compat, monkeypatch):
    listing = type("List_TopoDS_Shape", (), {})
    _module(monkeypatch, "OCP.TopTools")
    _module(monkeypatch, "OCP.collections", List_TopoDS_Shape=listing)
    compat.use("OCP")
    assert compat.TopTools_ListOfShape is listing


def test_a_collection_of_nanocct_is_an_instance_of_its_template(compat, monkeypatch):
    class Template:
        def __init__(self, name):
            self.name = name

        def __getitem__(self, of):
            return (self.name, of)

    _module(
        monkeypatch,
        "nanocct.NCollection",
        NCollection_List=Template("list"),
        NCollection_Array1=Template("array"),
        NCollection_IndexedDataMap=Template("map"),
    )
    _module(monkeypatch, "nanocct.TopoDS", TopoDS_Shape="shape")
    _module(monkeypatch, "nanocct.TopTools", TopTools_ShapeMapHasher="hasher")
    compat.use("nanocct")
    assert compat.TopTools_ListOfShape == ("list", "shape")
    assert compat.TColStd_Array1OfReal == ("array", float)
    assert compat.TopTools_IndexedDataMapOfShapeListOfShape == ("map", ("shape", ("list", "shape"), "hasher"))


def test_the_casts_have_ocp_7s_names_in_both_others(compat, monkeypatch):
    casts = {name: (lambda shape, name=name: (name, shape)) for name in compat._CASTS}

    _module(monkeypatch, "OCP.TopoDS", TopoDS=type("TopoDS", (), {k: staticmethod(v) for k, v in casts.items()}))
    compat.use("OCP")
    assert compat.TopoDS.Edge_s("a shape") == ("Edge", "a shape")

    _module(monkeypatch, "nanocct.TopoDS", **casts)
    compat.use("nanocct")
    assert compat.TopoDS.Face_s("a shape") == ("Face", "a shape")


def test_only_a_binding_there_is_can_be_taken(compat):
    with pytest.raises(ValueError, match="pythonocc"):
        compat.use("pythonocc")


@pytest.mark.parametrize(
    "installed, build123d_needs, taken",
    [
        (("OCP",), None, "OCP"),
        (("nanocct",), ["nanocct>=8.0.2.1"], "nanocct"),
        # CadQuery beside a build123d on nanocct, and beside one that is not.
        (("OCP", "nanocct"), ["numpy", "nanocct>=8.0.2.1"], "nanocct"),
        (("OCP", "nanocct"), ["cadquery-ocp-novtk>=8.0,<8.1"], "OCP"),
        (("OCP", "nanocct"), None, "OCP"),
    ],
)
def test_the_binding_is_the_one_build123d_is_on(compat, monkeypatch, installed, build123d_needs, taken):
    for name in compat.BINDINGS:
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setattr(compat.importlib.util, "find_spec", lambda name: object() if name in installed else None)

    def requires(name):
        if build123d_needs is None:
            raise importlib.metadata.PackageNotFoundError(name)
        return build123d_needs

    monkeypatch.setattr(importlib.metadata, "requires", requires)
    assert compat.binding() == taken


def test_an_environment_with_no_kernel_says_so(compat, monkeypatch):
    for name in compat.BINDINGS:
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setattr(compat.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(ImportError, match="neither OCP nor nanocct"):
        compat.binding()


def test_statuses_that_cannot_be_read_are_the_verdict_alone(compat):
    from OCP.BRepCheck import BRepCheck_CheckFail

    def unreadable():
        raise TypeError("Unable to convert function return value to a Python type!")

    compat.use("OCP")
    assert compat.check_statuses(lambda: iter(["one", "two"]), lambda: False) == ["one", "two"]
    assert compat.check_statuses(unreadable, lambda: True) == []
    assert compat.check_statuses(unreadable, lambda: False) == [BRepCheck_CheckFail]


def test_how_many_points_are_asked_for_by_name():
    """OCP 8 reads a bare number there as the length between two points, and answers with other points and no error."""
    calls = [
        ("%s:%d" % (path.relative_to(SOURCES), node.lineno), len(node.args), [each.arg for each in node.keywords])
        for folder in ("wrappers", "builtin")
        for path in sorted((SOURCES / folder).rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "GCPnts_UniformAbscissa"
    ]
    assert calls
    assert not [where for where, positional, named in calls if positional != 1 or not named]


def test_a_name_is_the_bindings_own_whenever_it_is_asked_for(monkeypatch):
    """What is patched in the binding is seen by who asked before, and is not kept for who asks after."""
    if occt_compat.is_nanocct():
        pytest.skip("patched in OCP here")
    package = occt_compat.package("BRepMesh")
    own = occt_compat.BRepMesh_IncrementalMesh
    with monkeypatch.context() as patched:
        patched.setattr(package, "BRepMesh_IncrementalMesh", "another")
        assert occt_compat.BRepMesh_IncrementalMesh == "another"
    assert occt_compat.BRepMesh_IncrementalMesh is own
