#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the 'step' assembly type.

The point of the type is that a STEP file becomes the same in-memory
representation an ASSY file produces, so the tests compare trees and placements
directly rather than inspecting anything STEP-specific.

The reader itself runs in a python sandbox (see assembly_step_reader), which is
not something a unit test can rely on having, so most of these stub the one
method that runs it and hand back the tree the reader really returns for
'examples/feature_import/AeroAssembly.step' - the same tree
'examples/feature_import/AeroAssembly_assy_example/AeroAssembly.assy' records.
The tests that read a real STEP file end to end are marked 'slow' and skip
themselves when there is no sandbox to read it with -- asked before reading,
so that nothing the reader does wrong is taken for a missing sandbox.
"""

import asyncio
import contextlib
import functools
import http.server
import os
import shutil
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import partcad as pc
from partcad import sandbox_versions
from partcad.assembly_factory_step import AssemblyFactoryStep

ROOT_DIR = Path(__file__).resolve().parents[3]
AERO_STEP = ROOT_DIR / "examples/feature_import/AeroAssembly.step"

# The tree wrapper_import_assy returns for AeroAssembly.step: an assembly of two
# groups and two loose shapes. Only the placements of the parts are here - the
# reader folds each parent's transform into the shapes below it, so a group node
# carries no location of its own.
AERO_TREE = {
    "type": "assembly",
    "name": "AeroAssembly",
    "links": [
        {
            "type": "assembly",
            "name": "AeroFrameAssembly",
            "links": [
                ("AeroFrameAssembly_solid1", [[-69.13423, -87.08086, 82.88129], [1.0, 0.0, 0.0], 0.0]),
                ("AeroFrameAssembly_solid2", [[-69.13423, -87.08086, 82.88129], [1.0, 0.0, 0.0], 0.0]),
                (
                    "AeroFrameAssembly_solid3",
                    [[-128.61717, 53.05292, 75.22509], [0.12943, -0.12943, -0.98311], 90.9762],
                ),
            ],
        },
        ("AeroFrame_Plate", [[-76.86294, -86.19999, 80.29769], [1.0, 0.0, 0.0], 0.0]),
        ("AeroFrame_Cap", [[-76.86294, -86.19999, 80.29769], [1.0, 0.0, 0.0], 0.0]),
        {
            "type": "assembly",
            "name": "MirrorAeroFrameAssembly",
            "links": [
                ("MirrorAeroFrameAssembly_solid1", [[-84.59165, -85.31912, -77.71409], [1.0, 0.0, 0.0], 0.0]),
                ("MirrorAeroFrameAssembly_solid2", [[-84.59165, -85.31912, -77.71409], [1.0, 0.0, 0.0], 0.0]),
                (
                    "MirrorAeroFrameAssembly_solid3",
                    [[-144.0746, 54.81466, -70.05789], [-0.12943, 0.12943, -0.98311], 90.9762],
                ),
            ],
        },
    ],
}


def _materialize(node, folder):
    """Turn the shorthand above into the reader's own data, writing the files.

    The reader writes one STEP file per distinct shape before it returns, and
    the part factory refuses a path that is not there, so the files have to
    exist. Their contents are never read: no test here builds geometry.
    """
    if isinstance(node, dict):
        return {
            "type": "assembly",
            "name": node["name"],
            "links": [_materialize(link, folder) for link in node["links"]],
        }
    name, location = node
    part_file = os.path.join(folder, "%s.step" % name)
    Path(part_file).write_text("ISO-10303-21;\n")
    return {"type": "part", "name": name, "part_file": part_file, "location": location}


@pytest.fixture
def stub_reader(monkeypatch):
    """Replace the sandboxed read with the canned tree, into the real output dir."""

    async def _read_async(self):
        # Whatever the source is - a file in the package or one just downloaded
        # - it has to be on disk by the time the reader would be handed it.
        assert os.path.exists(self.path), "the reader was called before the source file was there"
        folder = self._generated_dir()
        os.makedirs(folder, exist_ok=True)
        return _materialize(AERO_TREE, folder), None

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)


def package(tmp_path, monkeypatch, extra=""):
    """A one-package workspace whose only assembly is a STEP file, plus a context.

    The generated geometry is pointed at a directory of this test's own, so that
    a test can tell what the assembly wrote from what was in the package already.
    """
    pkg = tmp_path / "pkg"
    pkg.mkdir(exist_ok=True)
    (pkg / "partcad.yaml").write_text("assemblies:\n  AeroAssembly:\n    type: step\n%s" % extra)
    (pkg / "AeroAssembly.step").write_text("ISO-10303-21;\n")

    ctx = pc.Context(str(pkg))
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    return pkg, ctx


def names(item):
    return [child.name for child in getattr(item, "children", [])]


def placement(location):
    packed = location.as_packed()
    return (
        tuple(round(v, 4) for v in packed[0]),
        tuple(round(v, 4) for v in packed[1]),
        round(packed[2], 4),
    )


def find_child(item, name):
    """The item an assembly holds under 'name', at any depth."""
    for child in getattr(item, "children", []):
        if child.name == name:
            return child.item
        found = find_child(child.item, name)
        if found is not None:
            return found
    return None


def test_step_assembly_builds_the_tree_the_file_describes(tmp_path, monkeypatch, stub_reader):
    """The assembly *is* the STEP root: its children are the root's components.

    A group in the file becomes a nested assembly, and a loose shape becomes a
    placed part, exactly as 'pc import assembly' writes them into an .assy file.
    """
    _, ctx = package(tmp_path, monkeypatch)
    aero = ctx._get_assembly(":AeroAssembly")
    assert aero is not None
    asyncio.run(aero.do_instantiate())

    assert names(aero) == [
        "AeroFrameAssembly",
        "AeroFrame_Plate",
        "AeroFrame_Cap",
        "MirrorAeroFrameAssembly",
    ]

    group = find_child(aero, "AeroFrameAssembly")
    assert names(group) == [
        "AeroFrameAssembly_solid1",
        "AeroFrameAssembly_solid2",
        "AeroFrameAssembly_solid3",
    ]

    # A group sits at the origin; the placements it contains are already absolute.
    by_name = {child.name: child for child in aero.children}
    assert placement(by_name["AeroFrameAssembly"].location) == ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0)
    assert placement(by_name["AeroFrame_Plate"].location)[0] == (-76.8629, -86.2, 80.2977)
    assert placement(group.children[2].location)[2] == pytest.approx(90.9762)


def test_step_components_are_ordinary_parts(tmp_path, monkeypatch, stub_reader):
    """Each component is a part of the package, named '<assembly>/<component>'.

    They are not declared in 'partcad.yaml' - the STEP file is what declares them
    - so a package that is handed one of these names builds the assembly that
    owns it first. That has to work on a project that has never touched the
    assembly.
    """
    pkg, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")

    assert "AeroAssembly/AeroFrame_Plate" not in project.parts
    part = project.get_part("AeroAssembly/AeroFrame_Plate")
    assert part is not None
    assert part.name == "AeroAssembly/AeroFrame_Plate"
    # It reads a file of its own, kept outside the package.
    assert part.config["type"] == "step"
    assert Path(part.path).name == "AeroFrame_Plate.step"

    # A component of a nested group is reachable by name too.
    assert project.get_part("AeroAssembly/AeroFrameAssembly_solid3") is not None

    # Still not something the package declares.
    assert "AeroAssembly/AeroFrame_Plate" in project.parts
    assert "AeroAssembly/AeroFrame_Plate" not in (project.config_obj.get("parts") or {})


def test_a_slash_in_a_part_name_is_not_enough(tmp_path, monkeypatch):
    """Only a name whose prefix really is such an assembly triggers the build."""
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    assert project._derived_part_owner("AeroAssembly/AeroFrame_Plate") == ("assembly", "AeroAssembly")
    assert project._derived_part_owner("brackets/left") is None
    assert project._derived_part_owner("AeroFrame_Plate") is None


def test_nothing_is_written_into_the_package(tmp_path, monkeypatch, stub_reader):
    """Using the assembly leaves the user's source tree exactly as it was.

    The per-component geometry is derived data, so it goes under PartCAD's own
    state directory. 'pc import assembly' is the command that deliberately
    materializes it into the package instead.
    """
    pkg, ctx = package(tmp_path, monkeypatch)
    before = sorted(p.relative_to(pkg).as_posix() for p in pkg.rglob("*"))

    aero = ctx._get_assembly(":AeroAssembly")
    asyncio.run(aero.do_instantiate())
    assert ctx.get_project("").get_part("AeroAssembly/AeroFrame_Cap") is not None

    assert sorted(p.relative_to(pkg).as_posix() for p in pkg.rglob("*")) == before

    # And what it did write is under the internal state directory.
    state = Path(ctx.user_config.internal_state_dir)
    written = sorted(p.name for p in state.rglob("*.step"))
    assert "AeroFrame_Cap.step" in written
    assert Path(ctx.get_part(":AeroAssembly/AeroFrame_Cap").path).is_relative_to(state)


def test_the_step_assembly_type_is_registered():
    """'type: step' in the assemblies section reaches this factory."""
    assert pc.factory.all["assembly"]["step"] is AssemblyFactoryStep


@contextlib.contextmanager
def _serve(directory):
    """Serve 'directory' over HTTP on a private loopback port.

    Downloads go through 'aiohttp', so a file:// URL is not an option: the test
    needs something that actually speaks HTTP. Binding to port 0 keeps the
    server private to this test, so tests can still run in parallel.
    """
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%d" % server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_step_assembly_from_url(tmp_path, monkeypatch, stub_reader):
    """A 'type: step' assembly can pull its STEP file from a URL.

    The package loads without the file, the file is downloaded the first time
    the assembly is used, and only then is it read - which is what the stubbed
    reader asserts.
    """
    served = tmp_path / "served"
    served.mkdir()
    (served / "AeroAssembly.step").write_text("ISO-10303-21;\n")

    pkg = tmp_path / "pkg"
    pkg.mkdir()

    with _serve(served) as url:
        (pkg / "partcad.yaml").write_text(
            "assemblies:\n"
            "  AeroAssembly:\n"
            "    type: step\n"
            "    fileFrom: url\n"
            "    fileUrl: %s/AeroAssembly.step\n" % url
        )

        # The package loads even though the STEP file is not in it yet
        ctx = pc.Context(str(pkg))
        monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
        aero = ctx._get_assembly(":AeroAssembly")
        assert aero is not None
        assert os.path.exists(aero.path) is False

        # Instantiating the assembly downloads the STEP file and reads it
        asyncio.run(aero.do_instantiate())
        assert os.path.exists(aero.path) is True
        assert names(aero)[0] == "AeroFrameAssembly"

    # The components of a downloaded file are parts like any other.
    assert ctx.get_project("").get_part("AeroAssembly/AeroFrame_Plate") is not None


def _sandbox_or_skip(ctx):
    """Skip unless the sandbox the STEP reader runs in can be had and reads STEP: that is the machine's to lack.

    Asked before the file is read, rather than by catching whatever reading it
    raises, so that a failure of the reader, of the layout or of anything built
    from them fails the test instead of skipping it.
    """
    try:
        runtime = ctx.get_python_runtime(version=sandbox_versions.DEFAULT_PYTHON_VERSION)
        asyncio.run(runtime.ensure_async(sandbox_versions.OCP))
        exitcode, _, errors = asyncio.run(runtime.run_async(["-c", "import OCP"]))
    except Exception as e:
        pytest.skip("Sandbox unavailable for the STEP assembly reader: %s" % e)
    if exitcode != 0:
        pytest.skip("The sandbox for the STEP assembly reader has no OCCT: %s" % (errors or exitcode))


@pytest.mark.slow
def test_step_assembly_end_to_end(tmp_path):
    """A real STEP file, read by the real reader (needs the sandbox).

    The same file 'pc import assembly' is tested against, so the tree it comes
    out with has to be the same one - it is the same reader.
    """
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "partcad.yaml").write_text("assemblies:\n  AeroAssembly:\n    type: step\n")
    shutil.copy(AERO_STEP, pkg / "AeroAssembly.step")

    ctx = pc.Context(str(pkg))
    aero = ctx._get_assembly(":AeroAssembly")
    assert aero is not None
    _sandbox_or_skip(ctx)
    asyncio.run(aero.do_instantiate())

    assert names(aero) == [
        "AeroFrameAssembly",
        "AeroFrame_Plate",
        "AeroFrame_Cap",
        "MirrorAeroFrameAssembly",
    ]
    assert len(find_child(aero, "AeroFrameAssembly").children) == 3

    part = ctx.get_project("").get_part("AeroAssembly/AeroFrame_Plate")
    assert part is not None
    assert asyncio.run(part.get_wrapped(ctx)) is not None

    # Nothing of it landed in the package.
    assert sorted(p.name for p in pkg.iterdir()) == ["AeroAssembly.step", "partcad.yaml"]


# -- a file that states how it moves ------------------------------------------


def _materialize_mechanism(root, folder):
    """The reader's tree for a mechanism, with a file written for each shape (see '_materialize')."""
    if root["type"] == "part":
        part_file = os.path.join(folder, "%s.step" % root["name"])
        Path(part_file).write_text("ISO-10303-21;\n")
        return dict(root, part_file=part_file)
    return dict(root, links=[_materialize_mechanism(link, folder) for link in root["links"]])


@pytest.fixture
def stub_mechanism(monkeypatch):
    """The sandboxed read replaced by an arm on a base carrying a bracket whose bolt slides, as the reader states it.

    The tree and the mechanism are what 'step_kinematics' and the reader return
    for such a file (see 'test_step_mechanism.bracket_on_an_arm'): the arm turns
    on the base by a revolute pair, and the bracket, a sub-assembly with a
    mechanism of its own, is in the arm's link.
    """
    from .test_step_mechanism import bracket_on_an_arm

    async def _read_async(self):
        folder = self._generated_dir()
        os.makedirs(folder, exist_ok=True)
        root, stated = bracket_on_an_arm()
        return _materialize_mechanism(root, folder), stated

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)


def test_a_mechanism_is_links_joined_by_its_pairs(tmp_path, monkeypatch, stub_mechanism):
    """Each link is a sub-assembly at the origin, joined to the one nearer the ground as the file's pairs say.

    This is the layout 'pc import assembly' writes as links and connections (see
    'test_step_mechanism'), built in memory: the same joints, so the same URDF.
    """
    _, ctx = package(tmp_path, monkeypatch)
    robot = ctx._get_assembly(":AeroAssembly")
    asyncio.run(robot.do_instantiate())

    assert names(robot) == ["base", "arm", "holder", "bolt"]
    by_name = {child.name: child for child in robot.children}
    for child in robot.children:
        # A link holds its parts where the file draws them.
        assert placement(child.location) == ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0)
        assert child.item.desc == "The link '%s' of the mechanism 'robot'" % child.name
    assert names(by_name["arm"].item) == ["arm"]
    assert names(by_name["holder"].item) == ["bracket"]
    # What of the bracket a link holds is named after the link: two links can
    # hold one group of the file, and two objects of one name in one place
    # are one object placed twice ('pc qual test' says so).
    assert by_name["holder"].item.children[0].item.name == "AeroAssembly:holder:bracket"
    assert by_name["bolt"].item.children[0].item.name == "AeroAssembly:bolt:bracket"

    # The ground is held by the assembly; the bracket is welded to the arm it
    # is in; the arm and the bolt move.
    assert by_name["base"].joint is None and by_name["base"].attached is None
    assert by_name["holder"].joint is None and by_name["holder"].attached == "arm"
    joints = {joint.name: joint.info(prefix) for prefix, joint in robot.joints()}
    assert set(joints) == {"hinge", "slide"}
    assert (joints["hinge"]["parent"], joints["hinge"]["child"], joints["hinge"]["type"]) == (
        "base",
        "arm",
        "revolute",
    )
    assert (joints["slide"]["parent"], joints["slide"]["child"], joints["slide"]["type"]) == (
        "holder",
        "bolt",
        "prismatic",
    )

    # Every joint starts where the file draws it, and keeps the file's range.
    hinge = next(joint for _, joint in robot.joints() if joint.name == "hinge")
    (turn,) = hinge.free_steps()
    assert turn.value == pytest.approx(0.0)
    assert (turn.lower, turn.upper) == pytest.approx((-90.0, 90.0))
    slide = next(joint for _, joint in robot.joints() if joint.name == "slide")
    (shift,) = slide.free_steps()
    assert (shift.lower, shift.upper) == pytest.approx((0.0, 5.0))


def test_a_link_that_cannot_be_read_takes_no_joint_with_it(tmp_path, monkeypatch, stub_mechanism):
    """The arm's one part fails: the arm is left out, and the bracket it held is held where drawn, not welded to it."""
    original = AssemblyFactoryStep.part_for
    monkeypatch.setattr(
        AssemblyFactoryStep, "part_for", lambda self, node: None if node["name"] == "arm" else original(self, node)
    )
    _, ctx = package(tmp_path, monkeypatch)
    robot = ctx._get_assembly(":AeroAssembly")
    asyncio.run(robot.do_instantiate())

    assert names(robot) == ["base", "holder", "bolt"]
    by_name = {child.name: child for child in robot.children}
    assert by_name["holder"].joint is None and by_name["holder"].attached is None
    # What is still there is still joined.
    assert [(joint.name, joint.parent) for _, joint in robot.joints()] == [("slide", "holder")]


def test_a_mechanism_says_its_joints_in_info(tmp_path, monkeypatch, stub_mechanism):
    """'pc info' of a 'type: step' assembly names its joints, as it does an ASSY assembly's."""
    _, ctx = package(tmp_path, monkeypatch)
    robot = ctx._get_assembly(":AeroAssembly")
    # The geometric half of 'info' builds the shapes, which the stub's files are not.
    monkeypatch.setattr(robot, "shape_info", lambda ctx: {})
    info = robot.info()
    assert set(info["Joints"]) == {"hinge", "slide"}
    assert info["Joints"]["slide"]["parent"] == "holder"


ARM_PACKAGE = "//feature_import"


def _urdf(ctx, name, directory):
    """The URDF an assembly of the example exports as, parsed: what a simulator is handed."""
    assembly = ctx._get_assembly("%s:%s" % (ARM_PACKAGE, name))
    assert assembly is not None
    path = os.path.join(directory, "robot.urdf")
    os.makedirs(directory, exist_ok=True)
    # A coarse mesh: this is about the joints, not the triangles.
    asyncio.run(assembly.render_async(ctx, "urdf", filepath=path, tolerance=1.0, angularTolerance=0.5))
    return ET.parse(path).getroot()


def _numbers(text):
    return [float(v) for v in text.split()]


def _joints(robot):
    joints = {}
    for joint in robot.findall("joint"):
        origin, axis, limit = joint.find("origin"), joint.find("axis"), joint.find("limit")
        joints[joint.get("name")] = {
            "type": joint.get("type"),
            "parent": joint.find("parent").get("link"),
            "child": joint.find("child").get("link"),
            "xyz": _numbers(origin.get("xyz")),
            "rpy": _numbers(origin.get("rpy")),
            "axis": _numbers(axis.get("xyz")) if axis is not None else None,
            "limits": (float(limit.get("lower")), float(limit.get("upper"))) if limit is not None else None,
        }
    return joints


def _masses(robot):
    return {link.get("name"): float(link.find("inertial/mass").get("value")) for link in robot.findall("link")}


@pytest.mark.slow
def test_the_example_mechanism_is_the_same_urdf_used_or_imported(tmp_path):
    """'examples/feature_import/Arm.step' as a 'type: step' assembly and as 'pc import assembly' wrote it.

    The two are one mechanism - the one the file states - so they export as one
    URDF: the same links, each as heavy, and the same joints, at the same
    frames, about the same axes, within the same limits. That is the whole of
    what URDF keeps of a joint, and what MJCF and SDFormat keep as well (their
    exporters read a joint the same way, through 'wrappers/kinematics.py').
    """
    ctx = pc.init(str(ROOT_DIR / "examples"))
    _sandbox_or_skip(ctx)
    asyncio.run(ctx._get_assembly("%s:ArmMechanism" % ARM_PACKAGE).do_instantiate())
    used = _urdf(ctx, "ArmMechanism", str(tmp_path / "used"))
    imported = _urdf(ctx, "Arm/arm", str(tmp_path / "imported"))

    # What the file states: the arm turns on the ground by 'shoulder', -1.5 to
    # 1.5 rad, 10 mm up; the bolts slide along the arm by 'screw'; the bracket
    # is welded to the arm, so it is part of the arm's link.
    joints = _joints(used)
    assert set(joints) == {"shoulder", "screw"}
    shoulder = joints["shoulder"]
    assert (shoulder["type"], shoulder["parent"], shoulder["child"]) == ("revolute", "ground", "upper_arm")
    assert shoulder["limits"] == pytest.approx((-1.5, 1.5), abs=1e-9)
    assert shoulder["xyz"] == pytest.approx([0.0, 0.0, 0.01], abs=1e-9)
    assert shoulder["axis"] == pytest.approx([0.0, 0.0, 1.0], abs=1e-9)
    screw = joints["screw"]
    assert (screw["type"], screw["parent"], screw["child"]) == ("prismatic", "upper_arm", "bolts")

    assert sorted(_masses(used)) == sorted(_masses(imported)) == ["bolts", "ground", "upper_arm"]
    for name, mass in _masses(used).items():
        assert _masses(imported)[name] == pytest.approx(mass, rel=1e-6)
    other = _joints(imported)
    assert set(other) == set(joints)
    for name, joint in joints.items():
        for key in ("type", "parent", "child"):
            assert other[name][key] == joint[key], (name, key)
        for key in ("xyz", "rpy", "axis", "limits"):
            assert other[name][key] == pytest.approx(joint[key], abs=1e-9), (name, key)
