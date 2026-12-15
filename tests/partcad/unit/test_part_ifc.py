#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""IFC: the built-in 'ifc' part type and 'ifc' assembly type, and what 'pc import' and 'pc info' do with them.

What is declared, the placement arithmetic both readers share, how a file is
told to hold several elements, how an assembly whose file connects its parts
by ports is written, and what 'pc info' says of the ports a file defines, are
checked without a sandbox. What is read is checked by building the objects of
'data/import_ifc' in one, where the type installs IfcOpenShell (marked slow),
and by importing its files into a throwaway package.
"""

import asyncio
import importlib.util
import math
import os
import random

import pytest
import yaml

import partcad as pc
from partcad import assembly_file, code_version
from partcad import joint as pc_joint
from partcad import output, sandbox_versions, shape_envelope
from partcad.actions.assembly.import_ports import ACROSS, plan
from partcad.assembly_factory_imported import node_ports
from partcad.geom import Location

BUILTIN_IMPORT = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.IMPORT]]
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "import_ifc")
PACKAGE = os.path.join(DATA, "partcad.yaml")
IFCOPENSHELL = sandbox_versions.IFCOPENSHELL


def _module(script):
    spec = importlib.util.spec_from_file_location("%s_under_test" % script[:-3], os.path.join(BUILTIN_IMPORT, script))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ifc_model = _module("ifc_model.py")


@pytest.fixture(scope="module")
def declared():
    with open(os.path.join(BUILTIN_IMPORT, "partcad.yaml")) as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------------
# What is declared
# ---------------------------------------------------------------------------


def test_the_part_type_reads_an_ifc_file_with_the_ifcopenshell_it_pins(declared):
    part_type = declared["partTypes"]["ifc"]
    assert part_type["path"] == "part_ifc.py"
    assert part_type["extension"] == "ifc"
    assert part_type["pythonRequirements"] == [IFCOPENSHELL]
    # A building holds surfaces on purpose: a part of one is built and reported.
    assert not part_type.get("requireSolid")


def test_the_assembly_type_reads_it_as_bytes_and_states_a_part_s_ports(declared):
    reader = declared["import"]["ifc"]
    assert reader["path"] == "import_ifc.py"
    assert reader["extension"] == "ifc"
    assert reader["kinds"] == ["assembly"]
    # Never rendered as a template: an IFC string may hold anything.
    assert reader["binary"] is True
    assert reader[output.PART_PORTS_KEY] is True
    # One IfcOpenShell for both, or an element would be read two ways.
    assert reader["pythonRequirements"] == declared["partTypes"]["ifc"]["pythonRequirements"]


def test_part_ports_is_a_key_of_the_declaration_and_not_a_parameter_of_the_reader():
    assert output.PART_PORTS_KEY in output.IMPORT_KEYS


def test_the_scripts_are_keyed():
    for script in ("part_ifc.py", "import_ifc.py"):
        assert code_version.declared(os.path.join(BUILTIN_IMPORT, script)) == 1, script


def test_the_ifc_convention_looks_names_up_under_their_ifc_ids_folded_to_one_case():
    from partcad import cmf_conventions

    convention = cmf_conventions.BUILTIN["ifc"]
    assert convention.ids == "ifc"
    assert convention.key(" STEEL ") == convention.key("steel")


def test_the_client_knows_an_ifc_file_is_a_part_of_type_ifc_and_an_assembly():
    import importlib

    from partcad_client import object_types

    assert object_types.BUILTIN_PART_TYPE_EXTENSION["ifc"] == "ifc"
    assert "ifc" in object_types.types_of_extension("ifc")
    # 'import' is a keyword, so the commands are reached by name.
    part = importlib.import_module("partcad_cli.click.commands.import.part")
    assembly = importlib.import_module("partcad_cli.click.commands.import.assembly")
    assert part.SUPPORTED_IMPORT_FORMATS_WITH_EXT["ifc"] == ["ifc"]
    assert assembly.SUPPORTED_ASSEMBLY_FORMATS_WITH_EXT["ifc"] == ["ifc"]


# ---------------------------------------------------------------------------
# Placements, as both readers work them out
# ---------------------------------------------------------------------------


def _rotation(axis, angle):
    return ifc_model.from_packed([[0, 0, 0], axis, angle])


def test_a_location_written_from_a_matrix_is_the_matrix_read_back():
    rng = random.Random(4)
    for _ in range(200):
        axis = [rng.uniform(-1, 1) for _ in range(3)]
        angle = rng.uniform(0, 360)
        matrix = _rotation(axis, angle)
        for row, value in enumerate((rng.uniform(-1e3, 1e3) for _ in range(3))):
            matrix[row][3] = value
        again = ifc_model.from_packed(ifc_model.packed(matrix, precision=12))
        assert all(math.isclose(a, b, abs_tol=1e-9) for x, y in zip(matrix, again) for a, b in zip(x, y))
        # And it is the location PartCAD composes.
        location = Location(ifc_model.packed(matrix, precision=12))
        assert location.transform_point((1, 2, 3)) == pytest.approx(
            [sum(matrix[row][k] * v for k, v in enumerate((1, 2, 3))) + matrix[row][3] for row in range(3)]
        )


def test_a_half_turn_and_no_turn_are_written_as_people_write_them():
    assert ifc_model.packed(ifc_model.identity()) == [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]
    assert ifc_model.packed(_rotation([1, 0, 0], 180)) == [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0]
    # No angle past a half turn: the other way round about the other axis.
    assert ifc_model.packed(_rotation([0, 0, 1], 270)) == [[0.0, 0.0, 0.0], [0.0, 0.0, -1.0], 90.0]


def test_the_inverse_of_a_placement_undoes_it():
    matrix = _rotation([1, 2, 3], 37)
    matrix[0][3], matrix[1][3], matrix[2][3] = 10.0, -20.0, 5.0
    product = ifc_model.multiply(ifc_model.inverse(matrix), matrix)
    assert all(math.isclose(product[r][c], 1.0 if r == c else 0.0, abs_tol=1e-12) for r in range(4) for c in range(4))


def test_a_rotation_the_file_writes_inexactly_is_made_exact():
    matrix = _rotation([0, 0, 1], 30)
    matrix[0][0] *= 1.0001  # what a file's six digits leave of a direction
    exact = ifc_model.orthonormal(matrix)
    for column in range(3):
        assert math.isclose(sum(exact[row][column] ** 2 for row in range(3)), 1.0)


def test_names_are_ones_an_object_and_a_port_can_have_and_are_told_apart():
    assert ifc_model.name_of("Gate valve", "x") == "Gate_valve"
    assert ifc_model.name_of("Rohr Ø50 / Stahl", "x") == "Rohr_50_Stahl"
    assert ifc_model.name_of("  ", "IfcWall_12") == "IfcWall_12"
    assert ifc_model.unique(["Pipe", "Pipe", "Pipe_2", "Pipe"]) == ["Pipe", "Pipe_2", "Pipe_2_2", "Pipe_3"]


# ---------------------------------------------------------------------------
# Whether a file holds an assembly
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, holds",
    [
        ("piping.ifc", "its model holds several elements"),
        ("piping-ifc2x3.ifc", "its model holds several elements"),
        ("building.ifc", "its model holds several elements"),
        # One element: what a manufacturer publishes is a part.
        ("valve.ifc", None),
    ],
)
def test_a_file_of_several_elements_holds_an_assembly(name, holds):
    assert assembly_file.assembly_in(os.path.join(DATA, name), "ifc") == holds


def test_an_opening_a_port_and_the_spatial_structure_are_not_elements(tmp_path):
    text = open(os.path.join(DATA, "valve.ifc"), encoding="utf-8").read()
    # The valve, its ports, a site, a storey and an opening, each with a shape
    # of its own as far as the file says: one element still.
    shape = next(line.split("=")[0] for line in text.splitlines() if "=IFCPRODUCTDEFINITIONSHAPE(" in line)
    extra = "\n".join(
        "#%d=%s('%s',$,'x',$,$,$,%s,$);" % (900000 + index, entity, "0" * 21 + str(index), shape)
        for index, entity in enumerate(("IFCOPENINGELEMENT", "IFCSITE", "IFCBUILDINGSTOREY", "IFCDISTRIBUTIONPORT"))
    )
    path = tmp_path / "valve.ifc"
    path.write_text(text.replace("ENDSEC;\nEND-ISO", extra + "\nENDSEC;\nEND-ISO"), encoding="utf-8")
    assert assembly_file.assembly_in(path, "ifc") is None


def test_a_globalid_after_spaces_is_still_one(tmp_path):
    """Part 21 allows spaces and line breaks between tokens: 'IFCWALL( 'guid',...)' is a record like any other."""
    text = open(os.path.join(DATA, "piping.ifc"), encoding="utf-8").read()
    spaced = text.replace("=IFCPIPESEGMENT('", "=IFCPIPESEGMENT(\n  '").replace("=IFCVALVE('", "=IFCVALVE( '")
    assert spaced != text
    path = tmp_path / "spaced.ifc"
    path.write_text(spaced, encoding="utf-8")
    assert assembly_file.assembly_in(path, "ifc") == "its model holds several elements"


# ---------------------------------------------------------------------------
# An assembly whose file connects its parts through ports
# ---------------------------------------------------------------------------


def _flip():
    return Location((0, 0, 0), (1, 0, 0), 180)


def _link(name, world, joints):
    """A reader's part node: 'world' where the part is, and each port where it is in the world, in the part's frame."""
    return {
        "name": name,
        "location": world.as_packed(),
        "ports": {port: (world.inverse() * frame).as_packed() for port, frame in joints.items()},
    }


def _connection(a, a_port, b, b_port):
    return {"from": {"link": a, "port": a_port}, "to": {"link": b, "port": b_port}}


def _placed(result):
    """Where each part ends up once the '.assy' places it as 'result' says, composed as the ASSY factory composes it."""
    placed = {}
    for name in result.order:
        placement = result.placements[name]
        if "location" in placement:
            placed[name] = Location(placement["location"])
            continue
        connect = placement["connectPorts"]
        composition = pc_joint.compose(
            placed[connect["name"]],
            Location(result.ports[connect["name"]][connect["to"]]),
            Location(result.ports[name][connect["with"]]),
            pc_joint.Side(pc_joint.TO, None, connect.get("toParams"), True, by_ports=True),
            pc_joint.Side(pc_joint.WITH, None, connect.get("withParams"), True, by_ports=True),
        )
        placed[name] = composition.location()
    return placed


def _same_packed(one, other, tol=1e-6):
    """Whether two packed locations are one location, to within 'tol'."""
    return _same(Location(one), Location(other), tol)


def _same(one: Location, other: Location, tol=1e-6):
    points = [(0, 0, 0), (100, 0, 0), (0, 100, 0), (0, 0, 100)]
    return all(
        math.dist(one.transform_point(point), other.transform_point(point)) < tol * (1 + max(map(abs, point)))
        for point in points
    )


def test_a_turn_the_file_has_between_two_ports_is_the_connection_s_turn_z():
    """The two ports face each other; nothing in the file makes them agree about their turn about the pipe."""
    joint = Location((50, 0, 0), (0, 1, 0), 90)
    pipe = Location((0, 0, 0), (0, 0, 1), 0)
    turned = Location((0, 0, 0), (0, 0, 1), 37)
    bend = Location((50, 0, 0), (1, 1, 1), 120)
    links = [
        _link("pipe", pipe, {"out": joint}),
        # Facing the pipe's port as PartCAD meets two ports, and turned 37 degrees about it.
        _link("bend", bend, {"in": joint * pc_joint.FACING * turned}),
    ]
    result = plan(links, [_connection("pipe", "out", "bend", "in")])
    assert result.order == ["pipe", "bend"]
    assert result.placements["pipe"] == {"location": pipe.as_packed()}
    connect = result.placements["bend"]["connectPorts"]
    assert (connect["with"], connect["name"], connect["to"]) == ("in", "pipe", "out")
    assert set(connect["toParams"]) == {"turnZ"}
    assert abs(connect["toParams"]["turnZ"]) == pytest.approx(37.0)
    assert result.warnings == [] and result.notes == []
    # Every port is declared as the file states it.
    for link in links:
        for port, location in link["ports"].items():
            assert _same_packed(result.ports[link["name"]][port], location)
    assert _same(_placed(result)["bend"], bend)


def test_a_gap_the_file_has_between_two_ports_is_the_connection_s_move_z():
    joint = Location((10, 0, 0), (0, 1, 0), 90)
    valve = Location((13, 0, 0), (0, 0, 1), 0)
    # The valve's port 3 mm on along the pipe's axis - a gasket - facing the
    # pipe's, and turned about it as well.
    gasket = Location((3, 0, 0), (0, 0, 1), 0)
    links = [_link("pipe", Location(), {"out": joint}), _link("valve", valve, {"in": gasket * joint * _flip()})]
    result = plan(links, [_connection("pipe", "out", "valve", "in")])
    params = result.placements["valve"]["connectPorts"]["toParams"]
    # Away from the pipe: along the valve port's own axis, the other way.
    assert params["moveZ"] == pytest.approx(-3.0)
    assert abs(params["turnZ"]) == pytest.approx(90.0)
    assert result.warnings == []
    assert "3.000 mm away from" in result.notes[0] and "moveZ" in result.notes[0]
    assert _same(_placed(result)["valve"], valve)


def test_a_connected_part_comes_after_the_part_it_is_connected_to():
    joint = Location((10, 0, 0), (0, 0, 1), 0)
    links = [
        _link("valve", Location((10, 0, 0), (0, 0, 1), 0), {"a": joint * pc_joint.FACING}),
        _link("pipe", Location(), {"out": joint}),
    ]
    result = plan(links, [_connection("valve", "a", "pipe", "out")])
    assert result.order == ["valve", "pipe"]
    assert "location" in result.placements["valve"]
    assert result.placements["pipe"]["connectPorts"] == {"with": "out", "name": "valve", "to": "a"}
    assert _same(_placed(result)["pipe"], Location())


def test_ports_apart_across_their_axis_leave_the_part_where_the_file_places_it_and_say_so():
    links = [
        _link("pipe", Location(), {"out": Location((10, 0, 0), (0, 1, 0), 90)}),
        _link(
            "valve",
            Location((20, 0, 0), (0, 0, 1), 0),
            {"in": Location((10, 2 * ACROSS + 0.5, 0), (0, 1, 0), -90)},
        ),
    ]
    result = plan(links, [_connection("pipe", "out", "valve", "in")])
    assert result.placements["valve"] == {"location": links[1]["location"]}
    # Said once, and not again as a further joint that does not meet.
    assert len(result.warnings) == 1 and "0.520 mm apart across their axis" in result.warnings[0]
    assert result.also == {}
    assert _same_packed(result.ports["valve"]["in"], links[1]["ports"]["in"])


def test_ports_that_do_not_face_each_other_leave_the_part_where_the_file_places_it_and_say_so():
    joint = Location((10, 0, 0), (0, 1, 0), 90)
    links = [_link("a", Location(), {"p": joint}), _link("b", Location((5, 5, 5), (0, 0, 1), 0), {"q": joint})]
    result = plan(links, [_connection("a", "p", "b", "q")])
    assert result.placements["b"] == {"location": links[1]["location"]}
    assert "do not face each other: one is 180.000 degrees off" in result.warnings[0]


def test_a_connection_that_closes_a_loop_is_a_further_joint_of_the_later_part():
    a, b, c = Location(), Location((100, 0, 0), (0, 0, 1), 90), Location((0, 100, 0), (0, 0, 1), 180)
    joints = [
        Location((50, 0, 0), (0, 1, 0), 90),
        Location((50, 50, 0), (1, 0, 0), 45),
        Location((0, 50, 0), (1, 0, 0), 90),
    ]
    links = [
        _link("a", a, {"ab": joints[0], "ca": joints[2] * _flip()}),
        _link("b", b, {"ab": joints[0] * _flip(), "bc": joints[1]}),
        _link("c", c, {"bc": joints[1] * _flip(), "ca": joints[2]}),
    ]
    connections = [
        _connection("a", "ab", "b", "ab"),
        _connection("b", "bc", "c", "bc"),
        _connection("c", "ca", "a", "ca"),
    ]
    result = plan(links, connections)
    # Breadth first from the first part: both of its neighbours are connected
    # to it, and what closes the loop is the joint between the two of them.
    assert result.order == ["a", "b", "c"]
    assert result.connected() == 2
    assert result.placements["c"]["connectPorts"]["name"] == "a"
    assert result.also == {"c": [{"with": "bc", "name": "b", "to": "bc"}]}
    placed = _placed(result)
    assert _same(placed["b"], b) and _same(placed["c"], c)


def test_a_connection_naming_no_port_of_its_part_is_left_out():
    links = [_link("a", Location(), {"p": Location()}), _link("b", Location(), {"q": _flip()})]
    result = plan(links, [_connection("a", "p", "b", "nope")])
    assert result.placements["b"] == {"location": links[1]["location"]}
    assert "not a port of its part" in result.warnings[0]


# A connection by ports, turned and moved apart, as the ASSY factory builds it.
TURNED_AND_APART = {
    "partcad.yaml": """
parts:
  pipe:
    type: basic
    cylinder: {radius: 10, height: 100}
    ports:
      out: [[0, 0, 100], [0, 0, 1], 0]
  valve:
    type: basic
    box: {length: 30, width: 30, height: 40}
    ports:
      in: [[0, 0, 0], [1, 0, 0], 180]
assemblies:
  run:
    type: assy
""",
    "run.assy": """
links:
  - part: pipe
  - part: valve
    connectPorts:
      with: in
      name: pipe
      to: out
      toParams: {turnZ: 30, moveZ: -3, turnQ: 1}
""",
}


def test_a_connection_by_ports_is_turned_and_moved_apart_by_its_to_params(tmp_path):
    for name, text in TURNED_AND_APART.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    assembly = ctx.get_assembly(":run")
    asyncio.run(assembly.do_instantiate())
    valve = {child.name: child for child in assembly.children}["valve"].location
    # Its port faces the pipe's, 3 mm short of it, turned 30 degrees about the pipe.
    port = valve * Location([[0, 0, 0], [1, 0, 0], 180])
    assert port.translation == pytest.approx((0, 0, 103))
    assert port.rotate_vector((0, 0, 1)) == pytest.approx((0, 0, -1))
    expected = (
        Location([[0, 0, 100], [0, 0, 1], 0])
        * pc_joint.FACING
        * Location((0, 0, 0), (0, 0, 1), 30)
        * Location((0, 0, -3), (0, 0, 1), 0)
        * Location([[0, 0, 0], [1, 0, 0], 180]).inverse()
    )
    assert _same(valve, expected)


# The same, between parts whose ports are all an interface's: the connection
# is taken to be by that interface, which declares no parameter of its own.
BY_AN_INTERFACE = {
    "partcad.yaml": """
interfaces:
  flange:
    ports:
      face: [[0, 0, 0], [0, 0, 1], 0]
parts:
  pipe:
    type: basic
    cylinder: {radius: 10, height: 100}
    implements:
      flange: [[0, 0, 100], [0, 0, 1], 0]
  valve:
    type: basic
    box: {length: 30, width: 30, height: 40}
    implements:
      flange: [[0, 0, 0], [1, 0, 0], 180]
assemblies:
  run:
    type: assy
""",
    "run.assy": """
links:
  - part: pipe
  - part: valve
    connectPorts:
      with: face
      name: pipe
      to: face
      toParams: {moveZ: -3}
""",
}


def test_a_connection_by_ports_of_an_interface_is_moved_apart_by_its_to_params_too(tmp_path):
    for name, text in BY_AN_INTERFACE.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    assembly = ctx.get_assembly(":run")
    asyncio.run(assembly.do_instantiate())
    valve = {child.name: child for child in assembly.children}["valve"].location
    # 3 mm short of the pipe's end, facing it.
    port = valve * Location([[0, 0, 0], [1, 0, 0], 180])
    assert port.translation == pytest.approx((0, 0, 103))
    assert port.rotate_vector((0, 0, 1)) == pytest.approx((0, 0, -1))


def test_a_side_s_own_parameters_keep_their_names_and_win_over_the_predefined_ones():
    from partcad.interface import InterfaceParameter

    class Declaring:
        params = {"turnZ": InterfaceParameter({"name": "turnZ", "type": "turn", "dir": [0, 0, 1], "min": -5, "max": 5})}

    side = pc_joint.Side(pc_joint.TO, Declaring(), {"turnZ": 1, "moveZ": 2}, True, by_ports=True)
    assert side.parameter("turnZ") is Declaring.params["turnZ"]
    assert side.parameter("moveZ").dir == [0.0, 0.0, 1.0] and side.parameter("moveZ").unbounded
    # What a connection brings along is named as it always was: a predefined
    # name nothing declared is free to be taken.
    assert side.known("moveZ") is None and side.unique_name("moveZ") == "moveZ"
    # A connection by interfaces sets nothing its interfaces do not declare.
    assert pc_joint.Side(pc_joint.TO, Declaring(), {"moveZ": 2}, True).parameter("moveZ") is None


def test_a_connection_by_ports_says_what_it_cannot_set(tmp_path, caplog):
    for name, text in TURNED_AND_APART.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    asyncio.run(ctx.get_assembly(":run").do_instantiate())
    assert "sets 'turnQ', which a connection by ports does not have" in caplog.text


def test_a_part_of_one_element_is_asked_for_that_element_s_ports():
    from partcad.actions.part.import_part import element_of

    assert element_of({"parameters": {"element": {"type": "string", "default": "Elbow"}}}) == "Elbow"
    assert element_of({"parameters": {"element": "2TXMHo5wP3Iwo55PK8L$Xi"}}) == "2TXMHo5wP3Iwo55PK8L$Xi"
    assert element_of({"parameters": {"element": {"type": "string", "default": " "}}}) is None
    assert element_of({"desc": "x"}) is None


def test_a_part_converted_from_one_element_no_longer_names_it():
    from partcad.actions.part.import_part import without_element

    config = {"desc": "x", "parameters": {"element": {"type": "string", "default": "Elbow"}}}
    assert without_element(config) == {"desc": "x"}
    config["parameters"]["size"] = {"type": "float", "default": 2}
    assert without_element(config) == {"desc": "x", "parameters": {"size": {"type": "float", "default": 2}}}


def test_a_reader_s_node_says_the_ports_of_the_part_it_becomes():
    assert node_ports({"ports": {"in": [[0, 0, 0], [0, 0, 1], 0], "bad": [1, 2]}}) == {"in": [[0, 0, 0], [0, 0, 1], 0]}
    assert node_ports({}) == {}


# ---------------------------------------------------------------------------
# The ports a file defines, and 'pc info'
# ---------------------------------------------------------------------------


FILE_PORTS = {
    shape_envelope.METADATA_PORTS: {
        "A": {"location": [[0, 0, 0], [1, 0, 0], 180], "file": {"FlowDirection": "SINK"}},
        "B": {"location": [[0, 0, 150], [0, 0, 1], 90], "file": {"FlowDirection": "SOURCE"}},
    }
}


def test_the_ports_a_file_defines_move_with_the_part():
    offset = Location((10, 20, 30), (0, 0, 1), 90)
    moved = shape_envelope.moved_ports(FILE_PORTS, offset=offset)
    b = Location(moved[shape_envelope.METADATA_PORTS]["B"]["location"])
    assert b.translation == pytest.approx((10, 20, 180))
    assert moved[shape_envelope.METADATA_PORTS]["B"]["file"] == {"FlowDirection": "SOURCE"}
    scaled = shape_envelope.moved_ports(FILE_PORTS, factor=2)
    assert Location(scaled[shape_envelope.METADATA_PORTS]["B"]["location"]).translation == pytest.approx((0, 0, 300))
    assert shape_envelope.moved_ports({"sections": {}}, factor=2) == {"sections": {}}


# A part type's script that says, beside its shape, what its file says and the ports it defines.
SAYS_PORTS = """
import build123d as bd

output = {
    "shape": bd.Box(10, 10, 10).wrapped,
    "sections": {"Source": {"Schema": "TEST"}},
    "ports": {
        "in": {"location": [[0, 0, -5], [1, 0, 0], 180], "file": {"FlowDirection": "SINK"}},
        "nowhere": {"file": {}},
    },
}
"""


@pytest.mark.cad
def test_what_a_part_type_s_script_says_beside_its_shape_rides_on_the_shape(tmp_path, monkeypatch, capsys):
    """'sections' and 'ports' land on the metadata the part is cached with; a port that is nowhere is said, and dropped."""
    pytest.importorskip("build123d")
    import sys

    sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
    import ocp_serialize
    import wrapper_common

    script = tmp_path / "says_ports.py"
    script.write_text(SAYS_PORTS)
    written = []
    monkeypatch.setattr(wrapper_common, "handle_input", lambda *_args, **_kwargs: (str(script), {}))
    monkeypatch.setattr(wrapper_common, "handle_output", written.append)
    sys.modules.pop("wrapper_part_type", None)
    try:
        importlib.import_module("wrapper_part_type")
    finally:
        sys.modules.pop("wrapper_part_type", None)
    (said,) = written
    assert said["success"], said["exception"]
    (shape,) = said["shapes"]
    metadata = shape[ocp_serialize.KEY_METADATA]
    assert metadata[ocp_serialize.METADATA_SECTIONS] == {"Source": {"Schema": "TEST"}}
    assert metadata[ocp_serialize.METADATA_PORTS] == {
        "in": {"location": [[0, 0, -5], [1, 0, 0], 180], "file": {"FlowDirection": "SINK"}}
    }
    assert ocp_serialize.METADATA_PORTS == shape_envelope.METADATA_PORTS
    assert "'nowhere' has no location" in capsys.readouterr().err


@pytest.fixture(scope="module")
def ctx():
    return pc.Context(PACKAGE)


def test_pc_info_lists_the_ports_the_file_defines_that_the_part_does_not_declare(ctx):
    part = ctx.get_part(":valve_declared")
    undeclared = part.undeclared_file_ports(FILE_PORTS)
    assert list(undeclared) == ["B"]
    # Where it is, and what the file says of it beside that.
    assert undeclared["B"] == {"location": [[0, 0, 150], [0, 0, 1], 90], "FlowDirection": "SOURCE"}
    assert set(ctx.get_part(":valve").undeclared_file_ports(FILE_PORTS)) == {"A", "B"}
    assert part.undeclared_file_ports({}) == {}


# ---------------------------------------------------------------------------
# What is read, in the sandbox
# ---------------------------------------------------------------------------


def _metadata(ctx, name):
    part = ctx.get_part(name)
    envelope = asyncio.run(part.get_wrapped(ctx))
    assert envelope is not None, part.errors
    return asyncio.run(part.get_metadata_async(ctx))


def _box(metadata):
    return [round(value, 3) for value in metadata[shape_envelope.METADATA_MEASUREMENTS][shape_envelope.METADATA_BBOX]]


@pytest.mark.slow
def test_a_part_is_its_element_in_millimetres_with_what_the_file_says_of_it(ctx):
    metadata = _metadata(ctx, ":valve")
    # The body, 150 along its axis and 80 across, with the bonnet on top.
    assert _box(metadata) == [-40.0, -40.0, 0.0, 40.0, 90.0, 150.0]
    sections = metadata[shape_envelope.METADATA_SECTIONS]
    assert sections["IFC"]["Schema"] == "IFC4" and sections["IFC"]["LengthUnit"] == "MILLIMETRE"
    element = sections["IfcElement"]
    assert (element["Class"], element["Name"], element["PredefinedType"]) == ("IfcValve", "Gate valve", "ISOLATING")
    assert element["Material"] == "Brass"
    assert element["PropertySets"]["Pset_ManufacturerTypeInformation"] == {
        "Manufacturer": "Acme Valves",
        "ModelReference": "GV-50",
    }
    ports = metadata[shape_envelope.METADATA_PORTS]
    assert {name: port["location"] for name, port in ports.items()} == {
        "A": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0],
        "B": [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0],
    }
    assert ports["A"]["file"]["FlowDirection"] == "SINK"
    # Each face in the brass the file draws it in, made of the brass it names.
    summary = metadata[shape_envelope.METADATA_CMF]
    assert summary["sets"] and summary["sets"][0].get("display", "").upper().startswith("#CC9933")


@pytest.mark.slow
def test_pc_info_shows_the_declared_ports_and_apart_from_them_the_file_s_others(ctx):
    info = ctx.get_part(":valve_declared").info()
    assert set(info["Ports"]["ports"]) == {"A"}
    assert set(info["UndeclaredPorts"]) == {"B"}
    assert info["UndeclaredPorts"]["B"]["location"] == [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0]
    assert info["IfcElement"]["Material"] == "Brass"


@pytest.mark.slow
def test_the_ports_a_file_defines_are_where_the_part_is_moved_to(ctx):
    ports = _metadata(ctx, ":valve_moved")[shape_envelope.METADATA_PORTS]
    assert Location(ports["B"]["location"]).translation == pytest.approx((10, 20, 180))


@pytest.mark.slow
def test_one_element_of_a_file_is_a_part_at_its_own_origin(ctx):
    metadata = _metadata(ctx, ":elbow")
    ports = metadata[shape_envelope.METADATA_PORTS]
    assert set(ports) == {"Inlet", "Outlet"}
    assert ports["Inlet"]["location"][0] == [0.0, 0.0, 0.0]
    assert ports["Outlet"]["location"][0] == [100.0, 0.0, 100.0]
    assert metadata[shape_envelope.METADATA_SECTIONS]["IfcElement"]["PredefinedType"] == "BEND"


@pytest.mark.slow
def test_a_whole_file_is_where_the_file_places_it_in_ifc4_and_in_ifc2x3(ctx):
    ifc4, ifc2x3 = _metadata(ctx, ":piping"), _metadata(ctx, ":piping_ifc2x3")
    assert _box(ifc4) == pytest.approx(_box(ifc2x3), abs=1e-3)
    # Up to the far end of the valve, 3 mm on from the second pipe.
    assert _box(ifc4)[3:5] == pytest.approx([1140.711, 753.0], abs=1e-3)
    ports = ifc4[shape_envelope.METADATA_PORTS]
    assert (
        set(ports)
        == set(ifc2x3[shape_envelope.METADATA_PORTS])
        == {
            "%s/%s" % (element, port)
            for element, names in (("Pipe_A", "Inlet Outlet"), ("Elbow", "Inlet Outlet"), ("Pipe_B", "Inlet Outlet"))
            for port in names.split()
        }
        | {"Gate_valve/A", "Gate_valve/B"}
    )
    connected = ports["Pipe_A/Outlet"]["file"]["ConnectedTo"]
    assert (connected["Element"], connected["Port"]) == ("Elbow", "Inlet")
    assert ifc4[shape_envelope.METADATA_SECTIONS]["IfcElements"]["Materials"] == ["Steel", "Brass"]


@pytest.mark.slow
def test_a_building_s_openings_are_cut_out_and_its_metres_are_millimetres(ctx):
    metadata = _metadata(ctx, ":building")
    measured = metadata[shape_envelope.METADATA_MEASUREMENTS]
    # A wall of 4 x 3 x 0.3 m less a 1 x 1.2 m window, and two 0.3 x 0.3 x 3 m columns.
    assert measured[shape_envelope.METADATA_VOLUME] == pytest.approx((3.6 - 0.36 + 2 * 0.27) * 1e9, rel=1e-6)


@pytest.mark.slow
def test_an_element_away_from_the_origin_keeps_what_is_cut_into_it(ctx):
    """The wall is read on its own, at its own origin, with its window still cut where it is in the wall."""
    asyncio.run(ctx.get_assembly(":buildings").do_instantiate())
    measured = _metadata(ctx, ":buildings/Wall_1")[shape_envelope.METADATA_MEASUREMENTS]
    assert measured[shape_envelope.METADATA_VOLUME] == pytest.approx((3.6 - 0.36) * 1e9, rel=1e-6)
    assert [round(value, 3) for value in measured[shape_envelope.METADATA_BBOX]] == [
        0.0,
        0.0,
        0.0,
        4000.0,
        300.0,
        3000.0,
    ]


@pytest.mark.slow
def test_the_ports_of_one_element_of_a_file_are_in_that_element_s_frame(package):
    from partcad.actions.part.import_part import file_ports

    project = pc.Context(str(package)).get_project("//")
    ports = file_ports(project, "ifc", os.path.join(DATA, "piping.ifc"), "Elbow")
    assert ports == {
        "Inlet": [[0.0, 0.0, 0.0], [0.707107, 0.707107, 0.0], 180.0],
        "Outlet": [[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0],
    }


@pytest.mark.slow
def test_an_ifc_assembly_is_a_part_per_element_placed_where_the_file_places_it(ctx):
    assembly = ctx.get_assembly(":plant")
    asyncio.run(assembly.do_instantiate())
    children = {child.name: child for child in assembly.children}
    assert set(children) == {"Pipe_A", "Elbow", "Pipe_B", "Gate_valve"}
    assert children["Gate_valve"].location.translation == pytest.approx((1100, 603, 0), abs=1e-6)
    # Each part declares the ports its element has, as the file states them.
    valve = children["Gate_valve"].item
    assert valve.config["ports"]["B"] == [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0]
    assert valve.config["type"] == "ifc"


# ---------------------------------------------------------------------------
# 'pc import'
# ---------------------------------------------------------------------------


@pytest.fixture
def package(tmp_path):
    (tmp_path / "partcad.yaml").write_text("name: //imported\n", encoding="utf-8")
    return tmp_path


def _declared_in(package):
    with open(package / "partcad.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


@pytest.mark.slow
def test_pc_import_part_declares_the_ports_the_file_defines(package):
    from partcad.actions.part import import_part_action

    project = pc.Context(str(package)).get_project("//")
    import_part_action(project, "ifc", "valve", os.path.join(DATA, "valve.ifc"))
    valve = _declared_in(package)["parts"]["valve"]
    assert valve["type"] == "ifc"
    assert valve["ports"] == {
        "A": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0],
        "B": [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0],
    }
    assert valve["desc"] == "IfcValve: DN50 gate valve - Gate valve"
    assert (package / "valve.ifc").is_file()


@pytest.mark.slow
def test_one_element_converted_is_that_element_in_the_frame_its_ports_are_in(package):
    """'-t step' converts the element the declaration names, at its own origin, where its ports were read."""
    from partcad.actions.part import import_part_action

    project = pc.Context(str(package)).get_project("//")
    config = {"parameters": {"element": {"type": "string", "default": "Elbow"}}}
    import_part_action(
        project, "ifc", "elbow", os.path.join(DATA, "piping.ifc"), config, target_format="step", compound=True
    )
    elbow = _declared_in(package)["parts"]["elbow"]
    assert elbow["type"] == "step" and "parameters" not in elbow
    assert elbow["ports"]["Outlet"] == [[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0]
    # The bend alone, from its inlet at the origin to its outlet - not the
    # whole run, nor the bend where the run puts it, 1000 mm along.
    # (A box measured around a revolved surface is not a tight one.)
    xmin, ymin, zmin, xmax, ymax, zmax = _box(_metadata(pc.Context(str(package)), "//:elbow"))
    assert -45.0 < xmin <= -30.0 and 100.0 <= xmax < 145.0
    assert -1.0 < zmin < 1.0 and 130.0 <= zmax < 145.0


@pytest.mark.slow
def test_pc_import_part_refuses_a_file_of_several_elements_without_compound(package):
    from partcad.actions.part import import_part_action
    from partcad.assembly_file import AssemblyNotPart

    project = pc.Context(str(package)).get_project("//")
    with pytest.raises(AssemblyNotPart, match="several elements"):
        import_part_action(project, "ifc", "piping", os.path.join(DATA, "piping.ifc"))


@pytest.mark.slow
@pytest.mark.parametrize("name", ["piping.ifc", "piping-ifc2x3.ifc"])
def test_pc_import_assembly_connects_the_parts_by_the_ports_the_file_connects(package, name):
    from partcad.actions.assembly import import_assy_action

    project = pc.Context(str(package)).get_project("//")
    stem = os.path.splitext(name)[0]
    assert import_assy_action(project, "ifc", os.path.join(DATA, name), {}) == "%s/%s" % (stem, stem)
    with open(package / stem / ("%s.assy" % stem), encoding="utf-8") as f:
        assy = yaml.safe_load(f)
    links = {link["name"]: link for link in assy["links"]}
    assert [link["name"] for link in assy["links"]] == ["Pipe_A", "Elbow", "Pipe_B", "Gate_valve"]
    assert "location" in links["Pipe_A"] and "connectPorts" not in links["Pipe_A"]
    # The bend's ports agree with the pipe's; the second pipe's are turned a
    # quarter turn about the bend's; the valve is 3 mm on, past a gasket.
    assert links["Elbow"]["connectPorts"] == {"with": "Inlet", "name": "Pipe_A", "to": "Outlet"}
    assert links["Pipe_B"]["connectPorts"] == {
        "with": "Inlet",
        "name": "Elbow",
        "to": "Outlet",
        "toParams": {"turnZ": 90.0},
    }
    assert links["Gate_valve"]["connectPorts"] == {
        "with": "A",
        "name": "Pipe_B",
        "to": "Outlet",
        "toParams": {"moveZ": -3.0},
    }
    parts = _declared_in(package)["parts"]
    assert set(parts["%s/Gate_valve" % stem]["ports"]) == {"A", "B"}
    assert all(parts["%s/%s" % (stem, link)]["type"] == "ifc" for link in links)

    # Built, the assembly places every part where the file does.
    ctx = pc.Context(str(package))
    assembly = ctx.get_assembly("//:%s/%s" % (stem, stem))
    asyncio.run(assembly.do_instantiate())
    placed = {child.name: child.location for child in assembly.children}
    expected = {
        "Pipe_A": Location((0, 0, 0), (1, 1, 1), 120),
        "Elbow": Location((1000, 0, 0), (1, 1, 1), 120),
        "Pipe_B": Location((1100, 100, 0), (-1, -1, -1), 120),
        "Gate_valve": Location((1100, 603, 0), (-1, 0, 0), 90),
    }
    for link, location in expected.items():
        assert _same(placed[link], location, tol=1e-5), link
