#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the 'urdf' assembly type, the URDF exporter and 'pc convert assembly'.

The point of all three is that a URDF becomes the same in-memory representation
an ASSY file produces, so the tests compare trees and placements directly rather
than inspecting URDF-specific internals.
"""

import asyncio
import os
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

import partcad as pc
from partcad.actions.assembly import convert_assembly_action, import_assy_action
from partcad.adhoc.convert import convert_cad_file
from partcad.geom import Location

from ..conftest import builtin_import_labels

DROPPED_LABELS = builtin_import_labels("urdf")

EXAMPLES = "examples"
URDF_EXAMPLE = "//produce_assembly_urdf:robot"
URDF_PACKAGE = "//pub/examples/partcad/produce_assembly_urdf"

# The packages the example URDF reaches: it resolves a 'package://' mesh
# reference by walking up from its own directory.
URDF_EXAMPLE_PACKAGES = ("produce_assembly_urdf", "produce_part_stl")
ASSY_EXAMPLE_PACKAGES = ("produce_assembly_assy", "produce_part_cadquery_logo", "produce_part_step")


def sandbox(tmp_path, packages):
    """A throwaway copy of some example packages, as a package root of its own."""
    root = tmp_path / "workspace"
    root.mkdir()
    shutil.copy(os.path.join(EXAMPLES, "partcad.yaml"), root)
    for package in packages:
        shutil.copytree(os.path.join(EXAMPLES, package), root / package)
    return root


def assert_valid_package_config(config):
    """Check a 'partcad.yaml' against the schema editors validate it with."""
    from jsonschema import Draft7Validator

    from partcad.lint.all import get_partcad_schema

    schema = get_partcad_schema()
    errors = sorted(Draft7Validator(schema).iter_errors(config), key=lambda e: list(e.path))
    assert not errors, "\n".join("%s: %s" % (list(e.path), e.message) for e in errors)


def structure(assembly):
    """The shape of an assembly tree: kinds, placements and nesting, without names.

    Names do not survive a URDF round trip (URDF has its own naming rules, and a
    PartCAD name carries a package path that a ROS name cannot), so equality of
    the *structure* is what a round trip has to preserve.
    """

    def walk(item, location):
        packed = location.as_packed() if location is not None else None
        node = {
            "kind": "assembly" if hasattr(item, "children") else "part",
            "location": None if packed is None else placement(packed),
            "children": [],
        }
        for child in getattr(item, "children", []):
            node["children"].append(walk(child.item, child.location))
        return node

    return walk(assembly, None)


def placement(packed):
    """A packed location as a comparable value: one form per orientation.

    An axis/angle pair is not unique. Turning 90 degrees about -Z, -90 about
    +Z and 270 about +Z are one orientation written three ways, and a round
    trip through another format is free to come back with any of them. So each
    is reduced to the same representative here: the angle brought into
    [0, 360), then folded into (0, 180] by negating the axis, which is what
    makes 270 about +Z and 90 about -Z compare equal.

    Taking 'abs()' of the axis - which this did before - is not that. It threw
    the axis direction away, so it called 90 about +Z and 90 about -Z equal,
    which they are not, while still calling those two equal forms different.
    """
    translation = tuple(round(v, 4) for v in packed[0])
    angle = packed[2] % 360.0
    if abs(angle) < 1e-6 or abs(angle - 360.0) < 1e-6:
        # No rotation, so the axis says nothing.
        return translation, None, 0.0
    axis = tuple(float(v) for v in packed[1])
    if angle > 180.0:
        angle = 360.0 - angle
        axis = tuple(-v for v in axis)
    if abs(angle - 180.0) < 1e-6:
        # A half turn is its own inverse, so the two axis directions are one
        # orientation; take the one whose first non-zero component is positive.
        for v in axis:
            if abs(v) > 1e-9:
                if v < 0:
                    axis = tuple(-w for w in axis)
                break
    return translation, tuple(round(v, 4) for v in axis), round(angle, 4)


def link_frames(urdf_assembly):
    """Where each URDF link's own frame ends up, relative to the assembly.

    The frame of a link is not always where its geometry sits - a link that is
    one shape placed at an ``<origin>`` has its part offset from it - so this is
    what a conversion has to reproduce, and what the generated connections claim
    to. Composed from the table the import records rather than from the tree.
    """
    links = urdf_assembly.import_factory.import_info["links"]
    resolved = {}

    def absolute(name):
        # The table is recorded as the walk unwinds, so a parent may come after
        # its children in it; resolve by following the parent links instead.
        if name not in resolved:
            parent = links[name]["parent"]
            base = absolute(parent) if parent in links else Location()
            resolved[name] = base * Location(links[name]["origin"])
        return resolved[name]

    return {name: placement(absolute(name).as_packed()) for name in links}


def find_child(assembly, name):
    """The item an assembly holds under 'name', at any depth."""
    for child in getattr(assembly, "children", []):
        if child.name == name:
            return child.item
        found = find_child(child.item, name)
        if found is not None:
            return found
    return None


def absolute_placements(assembly):
    """Every leaf part's placement relative to the assembly, keyed by its name."""
    found = {}

    def walk(item, location):
        for child in getattr(item, "children", []):
            here = location * (child.location or Location())
            if hasattr(child.item, "children"):
                walk(child.item, here)
            else:
                found[child.name] = placement(here.as_packed())

    walk(assembly, Location())
    return found


#
# Reading a URDF
#


def test_urdf_example_builds_a_flat_list_of_links():
    """The example URDF becomes one list of placed links, not a chain of nesting.

    The joint tree is the robot's kinematics, and an assembly is one static
    configuration of it, so a link hanging off another says nothing its own
    placement does not - nesting per joint would make an arm as deep as it has
    joints, for no information.

    It exercises every geometry source a URDF can name: primitives
    (box/cylinder/sphere), a mesh reached through 'package://', a link that
    states its collision and visual shapes separately, and a movable joint
    (which is placed at its zero position).
    """
    ctx = pc.init(EXAMPLES)
    robot = ctx._get_assembly(URDF_EXAMPLE)
    assert robot is not None
    asyncio.run(robot.do_instantiate())

    tree = structure(robot)
    assert [child["kind"] for child in tree["children"]] == ["part"] * 4
    assert all(not child["children"] for child in tree["children"])

    placements = absolute_placements(robot)
    # A URDF joint origin is metres; PartCAD is millimetres. The shoulder sits
    # 0.02 m above the base, and its own shape 0.03 m above that.
    assert placements["shoulder"][0] == (0.0, 0.0, 50.0)
    # The 'elbow' joint's rpy of (0, pi/4, 0) is a 45 degree rotation, and it
    # reaches the wrist through the chain even though nothing nests.
    assert placements["forearm"][2] == pytest.approx(45.0, abs=1e-3)
    assert placements["wrist"][2] == pytest.approx(45.0, abs=1e-3)

    bom = asyncio.run(robot.get_bom())
    assert sorted(name.rsplit(":", 1)[1] for name in bom) == [
        "robot/base_link",
        "robot/forearm",
        "robot/shoulder",
        "robot/wrist",
    ]


def test_urdf_example_produces_geometry():
    ctx = pc.init(EXAMPLES)
    robot = ctx._get_assembly(URDF_EXAMPLE)
    assert asyncio.run(robot.get_wrapped(ctx)) is not None


def test_urdf_links_are_ordinary_parts():
    """Each link is a part of the package, named '<assembly>/<link>'.

    They are not declared in 'partcad.yaml' - the URDF is what declares them -
    so a package that is handed one of these names builds the assembly that owns
    it first. That has to work on a context that has never touched the assembly.
    """
    # A context of its own, which has never touched the assembly.
    ctx = pc.Context(EXAMPLES)
    part = ctx.get_part("//produce_assembly_urdf:robot/wrist")
    assert part is not None
    assert part.name == "robot/wrist"
    # A part like any other: it builds, and it can be exported on its own.
    assert asyncio.run(part.get_wrapped(ctx)) is not None
    assert asyncio.run(part.convert("step", ctx))

    project = ctx.get_project(URDF_PACKAGE)
    assert "robot/base_link" in project.parts
    # Still not something the package declares.
    assert "robot/base_link" not in (project.config_obj.get("parts") or {})


def test_a_slash_in_a_part_name_is_not_enough():
    """Only a name whose prefix really is such an assembly triggers the build."""
    project = pc.Context(EXAMPLES).get_project(URDF_PACKAGE)
    assert project._derived_part_owner("robot/wrist") == ("assembly", "robot")
    assert project._derived_part_owner("brackets/left") is None
    assert project._derived_part_owner("wrist") is None


def test_urdf_physics_becomes_named_partcad_properties():
    """A link's physics is copied into named properties, not a URDF container.

    Every value has a PartCAD name and a PartCAD unit: millimetres for lengths,
    degrees for angles, SI for the rest. Nothing is nested under the format it
    came from, and nothing about the URDF's own structure - the link's name, its
    parent - is stored, because the part's name is the link and the joint tree
    is the URDF file itself.
    """
    ctx = pc.Context(EXAMPLES)
    shoulder = ctx.get_part("//produce_assembly_urdf:robot/shoulder").config["properties"]

    assert shoulder["physics"]["mass"] == pytest.approx(0.32)
    # 0.03 m up in the URDF, in millimetres here.
    assert shoulder["physics"]["centerOfMass"] == pytest.approx([0.0, 0.0, 30.0])
    assert shoulder["physics"]["inertia"]["izz"] == pytest.approx(1.00e-4)
    assert set(shoulder["physics"]) <= {"mass", "centerOfMass", "inertia"}
    # Appearance is a property of its own, not physics.
    assert shoulder["material"] == "orange"
    assert shoulder["color"] == "#E6801A"

    # The assembly is a container: every link's properties are on the part that
    # link became, the robot's root link included, and are there exactly once.
    robot = ctx._get_assembly(URDF_EXAMPLE)
    asyncio.run(robot.do_instantiate())
    assert "properties" not in robot.config

    base = ctx.get_part("//produce_assembly_urdf:robot/base_link").config["properties"]["physics"]
    assert base["mass"] == pytest.approx(0.78)
    assert base["inertia"]["izz"] == pytest.approx(1.87e-3)
    # The Gazebo block was read into properties too, one value at a time.
    assert base["friction"] == pytest.approx(0.9)
    assert base["friction2"] == pytest.approx(0.9)


def test_unused_geometry_becomes_a_part_of_its_own():
    """The kind of geometry the link was not built from is kept, as a part.

    The base link states a visual box and a slightly larger collision box; the
    link is built from the collision one, and the visual one is still there to
    inspect and export - it is simply not placed in the assembly.
    """
    ctx = pc.Context(EXAMPLES)
    visual = ctx.get_part("//produce_assembly_urdf:robot/base_link/visual")
    assert visual is not None
    assert asyncio.run(visual.get_wrapped(ctx)) is not None

    robot = ctx._get_assembly(URDF_EXAMPLE)
    asyncio.run(robot.do_instantiate())
    assert find_child(robot, "base_link/visual") is None


def test_a_link_of_several_shapes_is_a_sub_assembly(tmp_path):
    """Nothing is combined: one part per shape, each reading its own file.

    The example's wrist has two visuals - a sphere and a mesh - at different
    offsets. Built from those, it is a sub-assembly of two parts, the mesh one
    reading the very file the URDF named, and each placed at the offset the URDF
    gave it rather than having it baked into new geometry.
    """
    root = sandbox(tmp_path, URDF_EXAMPLE_PACKAGES)
    package = root / "produce_assembly_urdf"
    config = (package / "partcad.yaml").read_text().replace("ignoreCollision: false", "ignoreCollision: true")
    (package / "partcad.yaml").write_text(config)

    ctx = pc.Context(str(root))
    sphere = ctx.get_part("//produce_assembly_urdf:robot/wrist/1")
    mesh = ctx.get_part("//produce_assembly_urdf:robot/wrist/2")
    assert sphere is not None and mesh is not None

    # The mesh part reads the URDF's own file; only the primitive is generated.
    assert mesh.config["type"] == "stl"
    assert Path(mesh.config["path"]).name == "cube.stl"
    assert sphere.config["type"] == "step"

    # And the offsets are still offsets: each shape sits inside the link's
    # sub-assembly exactly where the URDF's '<origin>' put it (0.015 m and
    # 0.03 m up), rather than having been moved there before the file was read.
    robot = ctx._get_assembly("//produce_assembly_urdf:robot")
    asyncio.run(robot.do_instantiate())
    wrist = find_child(robot, "wrist")
    assert [child.name for child in wrist.children] == ["wrist/1", "wrist/2"]
    assert [placement(child.location.as_packed())[0] for child in wrist.children] == [
        (0.0, 0.0, 15.0),
        (0.0, 0.0, 30.0),
    ]


def test_collision_geometry_wins_unless_ignored(tmp_path):
    """A link that states both is built from its collision geometry.

    In the example the wrist's collision geometry is one simple mesh while its
    visual geometry is two elements, so which was used decides whether the link
    is one part or a sub-assembly of two.
    """
    root = sandbox(tmp_path, URDF_EXAMPLE_PACKAGES)
    package = root / "produce_assembly_urdf"

    default = pc.Context(str(root)).get_project(URDF_PACKAGE)
    assert default.get_part("robot/wrist").config["type"] == "stl"
    assert default.get_part("robot/wrist/1", quiet=True) is None

    config = (package / "partcad.yaml").read_text().replace("ignoreCollision: false", "ignoreCollision: true")
    (package / "partcad.yaml").write_text(config)
    ignored = pc.Context(str(root)).get_project(URDF_PACKAGE)
    assert ignored.get_part("robot/wrist", quiet=True) is None
    assert ignored.get_part("robot/wrist/1") is not None


def test_urdf_reports_what_it_could_not_keep():
    """The metadata a PartCAD assembly cannot hold is reported, not passed over."""
    ctx = pc.init(EXAMPLES)
    robot = ctx._get_assembly(URDF_EXAMPLE)
    asyncio.run(robot.do_instantiate())

    info = robot.info()
    assert info["Robot"] == "partcad_urdf_example"
    assert info["RootLink"] == "base_link"

    dropped = info["Dropped"]
    # What is genuinely not represented: the geometry the links were not built
    # from. The movable joint is not lost: it is the shoulder's joint.
    assert dropped[DROPPED_LABELS["visual"]] > 0
    # What became named properties, or joints, is *not* reported as lost.
    assert not {"inertial", "material", "joint_limits", "joint_dynamics", "joint_kinematics"} & set(DROPPED_LABELS)

    assert info["UrdfMovableJoints"] == ["shoulder_pan (revolute)", "wrist (continuous)"]


def _urdf_package(tmp_path, body, options=""):
    """A one-package workspace whose only assembly is the given URDF."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "robot.urdf").write_text("<robot name='r'>%s</robot>" % body)
    (tmp_path / "partcad.yaml").write_text("assemblies:\n  robot:\n    type: urdf\n%s" % options)
    return pc.Context(str(tmp_path))


BOX_LINK = "<link name='a'><visual><geometry><box size='1 1 1'/></geometry></visual></link>"


def test_urdf_partcad_has_no_property_for_is_refused(tmp_path):
    """Core URDF PartCAD does not know about stops the import, loudly.

    Every URDF value PartCAD keeps becomes a named property; an element with no
    property behind it would be lost in silence, and silence is the one thing
    this must not do. Core URDF is a closed vocabulary, so this is always fatal
    - the remedy is to extend the tables, not to carry the value opaquely.
    """
    ctx = _urdf_package(tmp_path, BOX_LINK.replace("</link>", "<sausage/></link>"))
    with pytest.raises(Exception, match="sausage"):
        asyncio.run(ctx._get_assembly(":robot").do_instantiate())


def test_an_unknown_gazebo_setting_is_reported_and_can_be_fatal(tmp_path):
    """Gazebo's vocabulary is open, so an unknown setting there is not fatal by default."""
    body = BOX_LINK + "<gazebo reference='a'><mu1>0.4</mu1><stormFactor>3</stormFactor></gazebo>"

    ctx = _urdf_package(tmp_path, body)
    robot = ctx._get_assembly(":robot")
    asyncio.run(robot.do_instantiate())
    # What it did understand became a property; what it did not was reported.
    assert ctx.get_part(":robot/a").config["properties"]["physics"]["friction"] == pytest.approx(0.4)
    assert any("stormFactor" in warning for warning in robot.import_factory.import_info["warnings"])

    strict = _urdf_package(tmp_path / "strict", body, options="    strict: true\n")
    with pytest.raises(Exception, match="stormFactor"):
        asyncio.run(strict._get_assembly(":robot").do_instantiate())


#
# Writing a URDF
#


def _export_urdf(ctx, assembly, directory, name="logo", **kwargs):
    path = os.path.join(directory, "%s.urdf" % name)
    # A coarse mesh: this is about the structure of the export, and the default
    # tolerance turns the logo's bolt into tens of megabytes of triangles.
    asyncio.run(assembly.render_async(ctx, "urdf", filepath=path, tolerance=1.0, angularTolerance=0.5, **kwargs))
    return path


def mesh_scale(robot, filename):
    for mesh in robot.findall("link/visual/geometry/mesh"):
        if mesh.get("filename") == filename:
            return [float(v) for v in mesh.get("scale").split()]
    raise AssertionError("no mesh named %s" % filename)


def test_export_logo_to_urdf(tmp_path):
    """The PartCAD logo exports as a valid URDF plus its mesh files."""
    ctx = pc.init(EXAMPLES)
    logo = ctx._get_assembly("//produce_assembly_assy:logo")
    path = _export_urdf(ctx, logo, str(tmp_path))

    robot = ET.parse(path).getroot()
    assert robot.tag == "robot"

    # Everything in an assembly is attached, and nothing in the logo moves: it
    # is one rigid body, so one link, with a shape for each of its parts and no
    # joint at all - PartCAD has no fixed joints, and neither has the export.
    (link,) = robot.findall("link")
    assert link.get("name") == "logo"
    assert robot.findall("joint") == []

    # The five placed parts of the logo are five shapes of that link, each
    # named after its part.
    meshes = robot.findall("link/visual/geometry/mesh")
    assert len(meshes) == 5
    assert len({visual.get("name") for visual in link.findall("visual")}) == 5
    # Five distinct meshes, because the five placed parts are five different
    # parts. The two bones are bored differently from each other and so are the
    # two head halves - of each pair one is tapped and takes hold of the bolt's
    # thread, and the other is not - so nothing is placed twice.
    referenced = {mesh.get("filename") for mesh in meshes}
    assert len(referenced) == 5
    for reference in referenced:
        assert (tmp_path / reference).is_file()
        # Millimetre meshes, as URDF states it.
        assert mesh_scale(robot, reference) == pytest.approx([0.001, 0.001, 0.001])

    # Collision geometry mirrors the visual geometry.
    assert len(robot.findall("link/collision/geometry/mesh")) == 5

    # Solids have computable inertial properties, so the body's - its parts'
    # added up - is written out.
    (inertial,) = robot.findall("link/inertial")
    assert float(inertial.find("mass").get("value")) > 0.0
    inertia = inertial.find("inertia")
    for axis in ("ixx", "iyy", "izz"):
        assert float(inertia.get(axis)) > 0.0


def test_export_states_the_properties_a_part_carries(tmp_path):
    """Exporting a URDF assembly writes each PartCAD property back where it belongs.

    Not "restores what was carried": nothing was carried. Mass, inertia and
    friction were read into named properties on the way in, and each is written
    into the URDF element that states it on the way out.
    """
    ctx = pc.init(EXAMPLES)
    robot = ctx._get_assembly(URDF_EXAMPLE)
    path = _export_urdf(ctx, robot, str(tmp_path), name="robot")
    exported = ET.parse(path).getroot()

    # One link per rigid body: the base, the shoulder that turns on it with the
    # forearm the URDF fixes to it as a second shape, and the wrist. The root
    # body is named after the one part it is made of.
    links = {link.get("name"): link for link in exported.findall("link")}
    assert set(links) == {"base_link", "shoulder", "wrist"}
    assert len(links["base_link"].findall("visual")) == 1
    assert [visual.get("name") for visual in links["shoulder"].findall("visual")] == ["shoulder", "forearm"]
    joints = {joint.get("name"): joint.get("type") for joint in exported.findall("joint")}
    assert joints == {"shoulder_pan": "revolute", "wrist": "continuous"}

    # The stated mass and inertia, not ones recomputed from the geometry and a
    # density.
    base = links["base_link"]
    assert float(base.find("inertial/mass").get("value")) == pytest.approx(0.78)
    assert float(base.find("inertial/inertia").get("izz")) == pytest.approx(1.87e-3)
    # The colour survived, to the eight bits per channel a colour is stated in.
    rgba = [float(v) for v in links["shoulder"].find("visual/material/color").get("rgba").split()]
    assert rgba == pytest.approx([0.9, 0.5, 0.1, 1.0], abs=0.005)

    # Friction is a property of the part; '<gazebo>' is where a URDF states it.
    gazebo = exported.findall("gazebo")
    assert [element.get("reference") for element in gazebo] == ["base_link"]
    assert float(gazebo[0].find("mu1").text) == pytest.approx(0.9)


def test_export_reports_properties_urdf_cannot_state(tmp_path, caplog):
    """The mirror image of refusing unknown URDF: what URDF cannot say is said out loud.

    'damping' is a PartCAD property of a connection, and URDF has no place for
    one on a link. The export writes what it can and reports the rest at info
    level - the file is correct, it just says less than the package does.

    Deliberately not checked against the schema, unlike every other package
    written here: 'shape-physics' refuses a connection property on a shape, so a
    part declaring 'damping' is exactly what the schema exists to catch, and
    'test_the_schema_refuses_a_connection_property_on_a_shape' is where that is
    asserted. This is the other half - what the exporter does when one reaches it
    anyway, from a package written before the schema narrowed, a hand-edited
    file, or a part built from an imported URDF. 'pc lint' is what validates a
    package; loading one does not, so the property arrives here either way.

    A property both legal on a shape and unstatable in URDF would say this more
    directly, but there is none: 'shape-physics' and export_urdf.URDF_STATED are
    the same seventeen names today. They are two lists that may drift apart, which
    is why the exporter reports rather than drops - and why this stays tested
    with a property the schema turns away rather than not at all.

    This used to be xfail'd: the properties were looked up in a side index built
    from the configuration tree, and the shape they belonged to came back from a
    geometry-keyed cache entry under whichever name was stamped on it first, so
    the declared 'mass' was only found when this test happened to be the one
    that filled the entry. The properties now ride on the envelope beside the
    name they are looked up by, and both are stamped from this part's own
    configuration every time the entry is read, so the two cannot disagree.
    """
    root = sandbox(tmp_path, ("produce_part_stl",))
    package = root / "produce_part_stl"
    config = (
        (package / "partcad.yaml")
        .read_text()
        .replace(
            "    desc: A cube defined in STL\n",
            "    desc: A cube defined in STL\n"
            "    properties:\n"
            "      physics:\n"
            "        mass: 2.0\n"
            "        damping: 0.5\n",
        )
    )
    (package / "partcad.yaml").write_text(config)

    ctx = pc.Context(str(root))
    cube = ctx.get_part("//produce_part_stl:cube")
    with caplog.at_level("INFO"):
        _export_urdf(ctx, cube, str(tmp_path), name="cube")

    exported = ET.parse(tmp_path / "cube.urdf").getroot()
    assert float(exported.find("link/inertial/mass").get("value")) == pytest.approx(2.0)
    assert any("damping" in record.message for record in caplog.records)


def test_logo_round_trip_through_urdf(tmp_path):
    """logo.assy -> URDF + STL -> 'urdf' assembly puts the same shapes in the same places.

    What survives is every shape, at the placement it had, under the name it had
    - within the one link the logo is, since nothing in it moves. What does not
    is the *nesting*: an ASSY file may group its parts, and a URDF's only
    grouping is its links, which are the rigid bodies.
    """
    ctx = pc.init(EXAMPLES)
    logo = ctx._get_assembly("//produce_assembly_assy:logo")
    asyncio.run(logo.do_instantiate())

    _export_urdf(ctx, logo, str(tmp_path))
    Path(tmp_path / "partcad.yaml").write_text("assemblies:\n  logo:\n    type: urdf\n")

    imported_ctx = pc.Context(str(tmp_path))
    imported = imported_ctx._get_assembly(":logo")
    assert imported is not None
    asyncio.run(imported.do_instantiate())

    # Each part is a shape of the link 'logo', named after the part it was.
    placements = {name.rpartition("/")[2]: where for name, where in absolute_placements(imported).items()}
    assert placements == absolute_placements(logo)

    # And it is still buildable geometry, not just matching placements.
    assert asyncio.run(imported.get_wrapped(imported_ctx)) is not None


#
# Converting between the two
#


def test_convert_urdf_to_assy(tmp_path):
    """A URDF assembly becomes an ASSY one: stl parts, interfaces, connections.

    The placements have to come out identical, because they are now produced by
    the port/interface algebra rather than copied - which is the whole claim the
    joint-to-interface mapping makes.
    """
    root = sandbox(tmp_path, URDF_EXAMPLE_PACKAGES)
    package = root / "produce_assembly_urdf"

    before = pc.Context(str(root))._get_assembly("//produce_assembly_urdf:robot")
    asyncio.run(before.do_instantiate())
    expected = link_frames(before)

    ctx = pc.Context(str(root))
    convert_assembly_action(ctx.get_project("//produce_assembly_urdf"), "robot", "assy")

    config = yaml.safe_load((package / "partcad.yaml").read_text())
    assert config["assemblies"]["robot"]["type"] == "assy"
    assert (package / "robot.assy").is_file()
    # What was generated has to be a package configuration a human could have
    # written, not merely one PartCAD happens to accept.
    assert_valid_package_config(config)

    # An stl part per link, next to the assembly it belongs to.
    for link in ("base_link", "shoulder", "forearm", "wrist"):
        entry = config["parts"]["robot/%s" % link]
        assert entry["type"] == "stl"
        assert (package / entry["path"]).is_file()
    # What the URDF said about a link travelled with it, as named properties.
    assert config["parts"]["robot/base_link"]["properties"]["physics"]["mass"] == pytest.approx(0.78)
    assert config["parts"]["robot/base_link"]["properties"]["physics"]["friction"] == pytest.approx(0.9)
    assert config["parts"]["robot/shoulder"]["properties"]["color"] == "#E6801A"

    # One interface pair per distinct joint, reused where the joints agree.
    interfaces = config["interfaces"]
    assert set(interfaces) == {
        "robot/fixed-socket",
        "robot/fixed-plug",
        "robot/shoulder_pan-socket",
        "robot/shoulder_pan-plug",
        "robot/wrist-socket",
        "robot/wrist-plug",
    }
    revolute = interfaces["robot/shoulder_pan-socket"]
    # The explicit form: the parameter that stays free, which says its kind, its
    # axis - the URDF's, as the URDF states it - and its range itself.
    assert revolute["motion"] == {"dof": ["angle"]}
    angle = revolute["parameters"]["angle"]
    assert (angle["type"], angle["dir"]) == ("turn", pytest.approx([0.0, 0.0, 1.0]))
    # 3.14 radians in the URDF, degrees here, like every other angle in PartCAD.
    assert angle["max"] == pytest.approx(179.909, abs=1e-3)
    assert angle["min"] == pytest.approx(-179.909, abs=1e-3)
    # The half turn is on the socket's port, so the contact frame is the joint
    # frame, and the plug sits at the child link's own origin.
    assert revolute["ports"]["joint"] == [[0.0, 0.0, 0.0], [0.71, 0.71, 0.0], 180.0]
    assert interfaces["robot/shoulder_pan-plug"]["ports"]["joint"] is None
    assert interfaces["robot/fixed-socket"]["motion"] == {"dof": []}
    # A continuous joint's parameter states no range: unlimited, as a freedom.
    assert interfaces["robot/wrist-socket"]["parameters"] == {"angle": {"type": "turn", "dir": [0.0, 0.0, 1.0]}}
    assert interfaces["robot/wrist-socket"]["physics"] == {"damping": pytest.approx(0.02)}
    assert revolute["physics"]["maxEffort"] == pytest.approx(12.0)
    assert revolute["physics"]["maxVelocity"] == pytest.approx(114.592, abs=1e-3)
    assert revolute["physics"]["damping"] == pytest.approx(0.1)
    assert revolute["physics"]["friction"] == pytest.approx(0.05)
    assert interfaces["robot/shoulder_pan-plug"]["mates"] == "robot/shoulder_pan-socket"

    after = pc.Context(str(package))._get_assembly(":robot")
    asyncio.run(after.do_instantiate())
    assert absolute_placements(after) == expected


def test_a_converted_joint_can_be_posed(tmp_path):
    """The interface a movable joint becomes actually moves the parts.

    'motion:' records what the joint is; the parameter generated next to it is
    the executable half, and naming it in a connection places the child where
    the joint at that value puts it.
    """
    root = sandbox(tmp_path, URDF_EXAMPLE_PACKAGES)
    package = root / "produce_assembly_urdf"
    convert_assembly_action(pc.Context(str(root)).get_project("//produce_assembly_urdf"), "robot", "assy")

    assy = package / "robot.assy"
    assy.write_text(
        assy.read_text().replace(
            "      toInstance: shoulder_pan\n",
            "      toInstance: shoulder_pan\n      toParams: {angle: 90}\n",
        )
    )

    posed = pc.Context(str(package))._get_assembly(":robot")
    asyncio.run(posed.do_instantiate())
    placements = absolute_placements(posed)

    # A quarter turn about the joint's own axis (+Z), and the base is untouched.
    assert placements["shoulder"] == ((0.0, 0.0, 20.0), (0.0, 0.0, 1.0), 90.0)
    assert placements["base_link"][2] == 0.0


def test_a_converted_urdf_is_a_mechanism(tmp_path):
    """Every 'motion:' the converter writes declares the joint it was, explicitly.

    A socket interface naming its 'angle' parameter in 'motion: {dof: [angle]}'
    - the parameter states its kind, the URDF axis and the range - and a plug
    that mates with it. The socket's port is the half turn the connection
    undoes, so 'angle' is about the URDF axis as the URDF states it; and the
    connection names the joint after the URDF's. So the converted assembly is
    the robot's mechanism, with the joint's name, range and physics, and the
    fixed URDF joints are rigid attachments, not joints.
    """
    root = sandbox(tmp_path, URDF_EXAMPLE_PACKAGES)
    package = root / "produce_assembly_urdf"
    convert_assembly_action(pc.Context(str(root)).get_project("//produce_assembly_urdf"), "robot", "assy")

    robot = pc.Context(str(package))._get_assembly(":robot")
    asyncio.run(robot.do_instantiate())
    joints = {joint.name: joint for _, joint in robot.joints()}
    assert set(joints) == {"shoulder_pan", "wrist"}
    (wrist,) = joints["wrist"].free_steps()
    assert (wrist.kind, wrist.axis, wrist.lower, wrist.upper) == ("turn", [0.0, 0.0, 1.0], None, None)
    joint = joints["shoulder_pan"]
    assert (joint.name, joint.parent, joint.child) == ("shoulder_pan", "base_link", "shoulder")
    (free,) = joint.free_steps()
    assert (free.kind, free.axis, free.value) == ("turn", [0.0, 0.0, 1.0], 0.0)
    assert (free.lower, free.upper) == pytest.approx((-179.908747671, 179.908747671))
    (source,) = free.source
    assert (source["parameter"], source["synthesized"], source["by"]) == ("angle", False, "'dof'")
    assert joint.physics == pytest.approx(
        {"maxEffort": 12.0, "maxVelocity": 114.591559026, "damping": 0.1, "friction": 0.05}
    )
    assert asyncio.run(robot.get_connect_problems()) == []

    # The steps are the placement, bit for bit, for every link.
    for child in robot.children:
        if child.composition is not None:
            product = child.composition.location()
            assert (product._q, product._t) == (child.location._q, child.location._t), child.name

    # And moving the joint is posing it: the steps at 90 degrees are exactly
    # where 'toParams: {angle: 90}' puts the shoulder.
    assy = package / "robot.assy"
    assy.write_text(
        assy.read_text().replace(
            "      toInstance: shoulder_pan\n",
            "      toInstance: shoulder_pan\n      toParams: {angle: 90}\n",
        )
    )
    posed = pc.Context(str(package))._get_assembly(":robot")
    asyncio.run(posed.do_instantiate())
    shoulder = next(child for child in robot.children if child.name == "shoulder")
    posed_shoulder = next(child for child in posed.children if child.name == "shoulder")
    moved = shoulder.composition.location({shoulder.composition.steps.index(free): 90.0})
    assert (moved._q, moved._t) == (posed_shoulder.location._q, posed_shoulder.location._t)
    assert posed_shoulder.joint.free_steps()[0].value == 90.0

    # 'pc info -a robot' shows it.
    info = posed.info()
    assert info["Joints"]["shoulder_pan"]["free"][0]["range"] == "-179.909 to 179.909 deg"
    assert info["Joints"]["shoulder_pan"]["free"][0]["value"] == 90.0


def test_convert_assy_to_urdf(tmp_path):
    """An ASSY assembly becomes a URDF one, with an STL per shape in it."""
    root = sandbox(tmp_path, ASSY_EXAMPLE_PACKAGES)
    package = root / "produce_assembly_assy"

    ctx = pc.Context(str(root))
    convert_assembly_action(ctx.get_project("//produce_assembly_assy"), "logo", "urdf")

    config = yaml.safe_load((package / "partcad.yaml").read_text())
    # What the declaration said of whether it is a product, it still says.
    assert config["assemblies"]["logo"] == {
        "type": "urdf",
        "desc": "PartCAD logo",
        "manufacturable": True,
        "path": "logo.urdf",
    }
    assert (package / "logo.urdf").is_file()

    exported = ET.parse(package / "logo.urdf").getroot()
    for mesh in exported.findall("link/visual/geometry/mesh"):
        assert (package / mesh.get("filename")).is_file()

    # And the package still works, now reading the URDF it just wrote.
    converted = pc.Context(str(root))._get_assembly("//produce_assembly_assy:logo")
    asyncio.run(converted.do_instantiate())
    assert converted.children


def test_a_conversion_keeps_what_was_required_of_the_object(tmp_path):
    """The declaration is written anew, but it is the same object: its 'requirements:' stay with it."""
    from partcad.actions.assembly.convert import apply_config

    (tmp_path / "partcad.yaml").write_text(
        "assemblies:\n"
        "  logo:\n"
        "    type: assy\n"
        "    path: logo.assy\n"
        "    requirements:\n"
        "      has_material: true\n"
        "      physics:\n"
        "        mass: '>0'\n"
        "  other:\n"
        "    type: assy\n"
        "    path: other.assy\n"
    )
    project = pc.Context(str(tmp_path)).get_project("//")
    apply_config(
        project,
        {
            "assemblies": {
                "logo": {"type": "urdf", "path": "logo.urdf"},
                # One that states requirements of its own keeps those.
                "other": {"type": "urdf", "path": "other.urdf", "requirements": {"has_color": True}},
            }
        },
    )
    assemblies = yaml.safe_load((tmp_path / "partcad.yaml").read_text())["assemblies"]
    assert assemblies["logo"] == {
        "type": "urdf",
        "path": "logo.urdf",
        "requirements": {"has_material": True, "physics": {"mass": ">0"}},
    }
    assert assemblies["other"]["requirements"] == {"has_color": True}


def test_convert_rejects_formats_that_are_not_assemblies(tmp_path):
    root = sandbox(tmp_path, URDF_EXAMPLE_PACKAGES)
    project = pc.Context(str(root)).get_project("//produce_assembly_urdf")
    with pytest.raises(ValueError, match="assy and urdf"):
        convert_assembly_action(project, "robot", "step")


def test_adhoc_convert_rejects_urdf(tmp_path):
    """An ad-hoc conversion has no package, and a URDF is nothing without one."""
    source = tmp_path / "robot.urdf"
    source.write_text("<robot name='r'><link name='a'/></robot>")

    with pytest.raises(ValueError, match="only means anything inside a package"):
        convert_cad_file(str(source), "urdf", str(tmp_path / "out.stl"), "stl")
    with pytest.raises(ValueError, match="only means anything inside a package"):
        convert_cad_file(str(source), "stl", str(tmp_path / "out.urdf"), "urdf")


#
# 'pc import assembly' and 'pc add assembly'
#


def test_import_assembly_from_a_urdf(tmp_path):
    """'pc import assembly robot.urdf' leaves the package holding PartCAD objects.

    The same shape as importing a STEP: the source file is read where it lies
    and what the package gains is parts and an assembly of its own, not a
    declaration pointing back at the foreign file. For a URDF that means an
    'stl' part per link and an interface pair per joint, so the '.assy'
    connects its parts rather than placing them by coordinates.
    """
    root = sandbox(tmp_path, ("produce_part_stl",))
    package = root / "produce_part_stl"
    # Outside the package it is imported into, the way a STEP file usually is.
    source = root / "robot.urdf"
    shutil.copy(os.path.join(EXAMPLES, "produce_assembly_urdf", "robot.urdf"), source)

    ctx = pc.Context(str(root))
    name = import_assy_action(ctx.get_project("//produce_part_stl"), "urdf", str(source), {})
    assert name == "robot"

    config = yaml.safe_load((package / "partcad.yaml").read_text())
    assert_valid_package_config(config)
    # The URDF is not what the package ends up declaring - the ASSY is.
    assert config["assemblies"]["robot"] == {"type": "assy", "path": "robot.assy"}
    assert (package / "robot.assy").is_file()

    for link in ("base_link", "shoulder", "forearm", "wrist"):
        entry = config["parts"]["robot/%s" % link]
        assert entry["type"] == "stl"
        assert (package / entry["path"]).is_file()
    assert config["parts"]["robot/base_link"]["properties"]["physics"]["mass"] == pytest.approx(0.78)
    assert set(config["interfaces"]) == {
        "robot/fixed-socket",
        "robot/fixed-plug",
        "robot/shoulder_pan-socket",
        "robot/shoulder_pan-plug",
        "robot/wrist-socket",
        "robot/wrist-plug",
    }

    # And it builds, putting every link frame where the URDF put it. The parts
    # sit at the link frames rather than at the shapes' own placements: each
    # link's mesh is written in its own frame, so what a connection places is
    # the link, not one of its pieces.
    direct = pc.Context(EXAMPLES)._get_assembly(URDF_EXAMPLE)
    asyncio.run(direct.do_instantiate())
    imported = pc.Context(str(package))._get_assembly(":robot")
    asyncio.run(imported.do_instantiate())
    assert absolute_placements(imported) == link_frames(direct)


def test_import_leaves_no_urdf_assembly_behind(tmp_path):
    """The transient declaration the import works through does not survive it.

    Neither when it succeeds - 'partcad.yaml' names the ASSY, not the URDF - nor
    when it fails, which would otherwise leave the package declaring an assembly
    the file on disk knows nothing about.
    """
    root = sandbox(tmp_path, ("produce_part_stl",))
    source = root / "broken.urdf"
    source.write_text("<robot name='broken'><link name='a'/></robot>")

    project = pc.Context(str(root)).get_project("//produce_part_stl")
    with pytest.raises(Exception):
        import_assy_action(project, "urdf", str(source), {})

    assert project.get_assembly_config("broken") is None
    assert "broken" not in (yaml.safe_load((root / "produce_part_stl" / "partcad.yaml").read_text()) or {}).get(
        "assemblies", {}
    )


def test_import_a_urdf_as_its_compound(tmp_path):
    """'pc import assembly --compound robot.urdf': one STEP part, every link of the robot in it.

    A URDF has no part type, so its compound is written into the package as a
    STEP file and declared as a part of it; nothing of the robot - its links,
    its joints, the transient assembly the import reads it through - is left
    behind as an object of the package.
    """
    root = sandbox(tmp_path, ("produce_part_stl",))
    package = root / "produce_part_stl"
    source = root / "robot.urdf"
    shutil.copy(os.path.join(EXAMPLES, "produce_assembly_urdf", "robot.urdf"), source)
    before = yaml.safe_load((package / "partcad.yaml").read_text()) or {}

    project = pc.Context(str(root)).get_project("//produce_part_stl")
    name = import_assy_action(project, "urdf", str(source), {}, compound=True)

    assert name == "robot"
    assert (package / "robot.step").exists()
    config = yaml.safe_load((package / "partcad.yaml").read_text())
    assert config["parts"]["robot"]["type"] == "step"
    assert set(config["parts"]) == set(before.get("parts") or {}) | {"robot"}
    assert config.get("assemblies") == before.get("assemblies")
    assert config.get("interfaces") == before.get("interfaces")

    # And it is one part, which builds: one shape, not a tree.
    ctx = pc.Context(str(package))
    envelope = asyncio.run(ctx.get_part(":robot").get_wrapped(ctx))
    assert envelope is not None and "brep" in envelope and "assembly" not in envelope


def test_import_part_refuses_a_urdf(tmp_path):
    """A URDF is an assembly, which no part type reads: as a part, only as its compound."""
    from partcad.actions.part import import_part_action
    from partcad.assembly_file import AssemblyNotPart

    root = sandbox(tmp_path, ("produce_part_stl",))
    source = root / "robot.urdf"
    shutil.copy(os.path.join(EXAMPLES, "produce_assembly_urdf", "robot.urdf"), source)
    project = pc.Context(str(root)).get_project("//produce_part_stl")

    with pytest.raises(AssemblyNotPart, match="a URDF describes an assembly"):
        import_part_action(project, "urdf", "robot", str(source))

    assert not (root / "produce_part_stl" / "robot.step").exists()


@pytest.mark.parametrize("target_format, written", [(None, "robot.step"), ("stl", "robot.stl")])
def test_import_part_compound_of_a_urdf(tmp_path, target_format, written):
    """'pc import part --compound robot.urdf [-t stl]': the robot's compound, as STEP or as what was asked."""
    from partcad.actions.part import import_part_action

    root = sandbox(tmp_path, ("produce_part_stl",))
    package = root / "produce_part_stl"
    source = root / "robot.urdf"
    shutil.copy(os.path.join(EXAMPLES, "produce_assembly_urdf", "robot.urdf"), source)
    project = pc.Context(str(root)).get_project("//produce_part_stl")

    import_part_action(project, "urdf", "robot", str(source), target_format=target_format, compound=True)

    assert (package / written).stat().st_size > 0
    config = yaml.safe_load((package / "partcad.yaml").read_text())
    assert config["parts"]["robot"]["type"] == (target_format or "step")
    ctx = pc.Context(str(package))
    envelope = asyncio.run(ctx.get_part(":robot").get_wrapped(ctx))
    assert envelope is not None and "brep" in envelope


def test_a_compound_import_refuses_a_part_name_in_use(tmp_path):
    root = sandbox(tmp_path, ("produce_part_stl",))
    source = root / "cube.urdf"
    source.write_text("<robot name='cube'><link name='a'/></robot>")

    project = pc.Context(str(root)).get_project("//produce_part_stl")
    with pytest.raises(ValueError, match="already declares the part 'cube'"):
        import_assy_action(project, "urdf", str(source), {}, compound=True)


def test_import_refuses_to_overwrite_an_existing_assembly(tmp_path):
    """A name that is taken is a mistake worth reporting, not something to clobber."""
    root = sandbox(tmp_path, URDF_EXAMPLE_PACKAGES)
    project = pc.Context(str(root)).get_project("//produce_assembly_urdf")
    source = root / "produce_assembly_urdf" / "robot.urdf"

    with pytest.raises(ValueError, match="already declares the assembly 'robot'.*--replace"):
        import_assy_action(project, "urdf", str(source), {})


def test_add_assembly_declares_a_urdf_where_it_lies(tmp_path):
    """'pc add assembly urdf robot.urdf' declares the file, and does not convert it.

    The mirror image of the import: the package points at the URDF, the URDF
    stays a URDF, and its links become parts of the package as it is read.
    """
    root = sandbox(tmp_path, ("produce_part_stl",))
    package = root / "produce_part_stl"
    shutil.copy(os.path.join(EXAMPLES, "produce_assembly_urdf", "robot.urdf"), package / "robot.urdf")

    project = pc.Context(str(root)).get_project("//produce_part_stl")
    assert project.add_assembly("urdf", str(package / "robot.urdf"), {})

    config = yaml.safe_load((package / "partcad.yaml").read_text())
    assert_valid_package_config(config)
    assert config["assemblies"]["robot"]["type"] == "urdf"

    assembly = pc.Context(str(package))._get_assembly(":robot")
    asyncio.run(assembly.do_instantiate())
    assert [child.name for child in assembly.children] == ["base_link", "shoulder", "forearm", "wrist"]


def test_info_reports_the_urdf_without_building_it():
    """'pc info' says what the URDF said, whether or not the assembly was built.

    Asking for a shape's info does not necessarily build it - its geometry may
    come straight from the cache - so the reader is run here if it has not run
    yet. Otherwise a URDF assembly would report less about itself the more often
    it had been used.
    """
    # A context of its own, on which nothing has been instantiated.
    robot = pc.Context(EXAMPLES)._get_assembly(URDF_EXAMPLE)
    info = robot.info()

    assert info["Robot"] == "partcad_urdf_example"
    assert info["RootLink"] == "base_link"
    assert info["UrdfMovableJoints"] == ["shoulder_pan (revolute)", "wrist (continuous)"]
    # The joint is the assembly's, and shown the way an ASSY assembly's is.
    assert info["Joints"]["shoulder_pan"]["free"][0]["range"] == "-179.909 to 179.909 deg"
    assert "joint_kinematics" not in DROPPED_LABELS


def test_placement_gives_one_form_per_orientation():
    """The comparison the round-trip test rests on.

    An axis/angle pair is not unique, and a round trip through another format
    may come back with any spelling of the same orientation. It used to take
    'abs()' of the axis, which threw its direction away: 90 degrees about +Z
    and about -Z compared equal though they are different rotations, while
    270 about +Z and 90 about -Z compared different though they are one.
    """
    origin = (0.0, 0.0, 0.0)
    spellings = [((0, 0, 1), 270.0), ((0, 0, -1), 90.0), ((0, 0, 1), -90.0), ((0, 0, -1), -270.0)]
    forms = {placement((origin, axis, angle)) for axis, angle in spellings}
    assert len(forms) == 1

    assert placement((origin, (0, 0, 1), 90.0)) != placement((origin, (0, 0, -1), 90.0))
    assert placement((origin, (0, 0, 1), 0.0))[1] is None
    # A half turn is its own inverse, so both axis directions are one orientation.
    assert placement((origin, (0, 0, 1), 180.0)) == placement((origin, (0, 0, -1), 180.0))
