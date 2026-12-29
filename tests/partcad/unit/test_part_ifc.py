#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""IFC: the built-in 'ifc' part type and 'ifc' assembly type, and what 'pc import' and 'pc info' do with them.

What is declared, the placement arithmetic both readers share, how a file is
told to hold several elements, how an assembly whose file connects its parts
by ports is written, and what 'pc info' says of the ports a file defines, are
checked without a sandbox. What is read is checked twice: by running the
scripts the sandbox runs in this process, with the IfcOpenShell the dev
environment installs at the release the types pin - which is where coverage
sees them, and where what they do with what they cannot read is reached - and
by building the objects of 'data/import_ifc' in a sandbox, where the type
installs it (marked slow), and importing its files into a throwaway package.
"""

import asyncio
import importlib.util
import math
import os
import random
import shutil
import sys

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


def _facing_in(packed):
    """A port where the file states it, turned to face into its part, as the reader declares it ('FACING_IN')."""
    where = Location(packed)
    x, y, z = (where.rotate_vector(axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
    t = where.translation
    matrix = [[x[i], y[i], z[i], t[i]] for i in range(3)] + [[0.0, 0.0, 0.0, 1.0]]
    return ifc_model.packed(ifc_model.multiply(matrix, ifc_model.FACING_IN))


def _faces_in(declared, stated):
    """Whether every port 'declared' is the one the file 'stated', turned to face into its part."""
    return set(declared) == set(stated) and all(
        _same_packed(declared[name], _facing_in(stated[name])) for name in stated
    )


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
    # The part type's script is at 2 since it sews the faces that bound a solid into it, and both are
    # one further since every port is turned to face into its part ('ifc_model.FACING_IN'), and one
    # more since both read with IfcOpenShell 0.8.5; and the reader one more since an element of several
    # bodies is a part per body, and one part as well.
    for script, version in (("part_ifc.py", 4), ("import_ifc.py", 4)):
        assert code_version.declared(os.path.join(BUILTIN_IMPORT, script)) == version, script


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
        ("piping-ifc4x3.ifc", "its model holds several elements"),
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


def test_elements_across_the_pieces_a_file_is_read_in_are_counted(tmp_path, monkeypatch):
    """Review K7: the whole IFC was read into memory where STEP reads a megabyte at a time; read in pieces now, each
    cut where a record ends a line - so a record, and an element and its shape, may fall in different pieces."""
    text = open(os.path.join(DATA, "piping.ifc"), "rb").read()
    path = tmp_path / "piping.ifc"
    path.write_bytes(text)
    for size in (64, 97, 1000):
        monkeypatch.setattr(assembly_file, "_CHUNK", size)
        assert assembly_file.assembly_in(path, "ifc") == "its model holds several elements", size
    one = tmp_path / "valve.ifc"
    one.write_bytes(open(os.path.join(DATA, "valve.ifc"), "rb").read())
    monkeypatch.setattr(assembly_file, "_CHUNK", 64)
    assert assembly_file.assembly_in(one, "ifc") is None


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes here")
@pytest.mark.timeout(60)
@pytest.mark.parametrize("what", ["link", "pipe"])
def test_an_ifc_in_a_directory_partcad_made_is_read_through_no_link_and_no_pipe(tmp_path, what):
    """Review K7: a link named a.ifc was followed and answered, and a pipe named f.ifc waited on for good, where the
    '.step' beside them answered at once."""
    from partcad import records

    outside = tmp_path / "elsewhere.ifc"
    outside.write_bytes(open(os.path.join(DATA, "piping.ifc"), "rb").read())
    with records.staging("test-ifc-", directory=str(tmp_path)) as held:
        name = os.path.join(held, "a.ifc")
        if what == "link":
            os.symlink(outside, name)
        else:
            os.mkfifo(name)
        # Not read - what it points at holds several elements, and would be said
        # to - nor waited on: left to the part's reader, as a file that cannot
        # be read here is ('test_assembly_file.py').
        assert assembly_file.assembly_in(name, "ifc") is None
        with pytest.raises(FileNotFoundError, match="not a regular file reached through no link"):
            assembly_file._ifc_elements(name, 2)


def test_a_globalid_after_spaces_is_still_one(tmp_path):
    """Part 21 allows spaces and line breaks between tokens: 'IFCWALL( 'guid',...)' is a record like any other."""
    text = open(os.path.join(DATA, "piping.ifc"), encoding="utf-8").read()
    spaced = text.replace("=IFCPIPESEGMENT('", "=IFCPIPESEGMENT(\n  '").replace("=IFCVALVE('", "=IFCVALVE( '")
    assert spaced != text
    path = tmp_path / "spaced.ifc"
    path.write_text(spaced, encoding="utf-8")
    assert assembly_file.assembly_in(path, "ifc") == "its model holds several elements"


def test_a_record_s_arguments_are_read_past_a_quote_in_a_string_and_up_to_where_it_ends():
    record = b"IFCWALL('it''s, quoted',(1,2),$);"
    assert assembly_file._ifc_arguments(record, len(b"IFCWALL("), 5) == [b"'it''s, quoted'", b"(1,2)", b"$"]
    # A record the file cuts short gives what it has.
    assert assembly_file._ifc_arguments(b"IFCWALL('a',", len(b"IFCWALL("), 5) == [b"'a'"]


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
    # pipe's, and turned about it as well. Each faces into its part, as the
    # reader declares them: the pipe's back into the pipe, the valve's into the
    # valve.
    gasket = Location((3, 0, 0), (0, 0, 1), 0)
    links = [_link("pipe", Location(), {"out": joint * _flip()}), _link("valve", valve, {"in": gasket * joint})]
    result = plan(links, [_connection("pipe", "out", "valve", "in")])
    params = result.placements["valve"]["connectPorts"]["toParams"]
    # Away from the pipe: a gap, which is a positive 'moveZ'.
    assert params["moveZ"] == pytest.approx(3.0)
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


def test_a_connection_that_closes_a_loop_where_its_ports_do_not_meet_is_said_and_not_stated():
    a, b, c = Location(), Location((100, 0, 0), (0, 0, 1), 90), Location((0, 100, 0), (0, 0, 1), 180)
    joints = [
        Location((50, 0, 0), (0, 1, 0), 90),
        Location((50, 50, 0), (1, 0, 0), 45),
        Location((0, 50, 0), (1, 0, 0), 90),
    ]
    # The third part's port to the second is 5 mm off along its own axis.
    off = Location((0, 0, 5), (0, 0, 1), 0)
    links = [
        _link("a", a, {"ab": joints[0], "ca": joints[2] * _flip()}),
        _link("b", b, {"ab": joints[0] * _flip(), "bc": joints[1]}),
        _link("c", c, {"bc": off * joints[1] * _flip(), "ca": joints[2]}),
    ]
    connections = [
        _connection("a", "ab", "b", "ab"),
        _connection("b", "bc", "c", "bc"),
        _connection("c", "ca", "a", "ca"),
    ]
    result = plan(links, connections)
    assert result.connected() == 2
    assert result.also == {}
    (warning,) = result.warnings
    assert "as well, and they do not meet face to face where the parts are (5.000 mm apart)" in warning


def test_a_connection_naming_no_port_of_its_part_is_left_out():
    links = [_link("a", Location(), {"p": Location()}), _link("b", Location(), {"q": _flip()})]
    result = plan(links, [_connection("a", "p", "b", "nope")])
    assert result.placements["b"] == {"location": links[1]["location"]}
    assert "not a port of its part" in result.warnings[0]


def test_a_connection_the_reader_does_not_state_whole_or_between_two_parts_is_left_out():
    links = [_link("a", Location(), {"p": Location()}), _link("b", Location(), {"q": _flip()})]
    connections = [
        None,
        {"from": {"link": "a"}, "to": {"link": "b", "port": "q"}},
        _connection("a", "p", "a", "p"),
        _connection("a", "p", "nowhere", "q"),
    ]
    result = plan(links, connections)
    assert result.connected() == 0
    assert result.placements["b"] == {"location": links[1]["location"]}
    assert result.warnings == []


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
# Each flange faces into its part, as every port does: the pipe's down into the
# pipe from its top, the valve's up into the valve from its underside.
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
      flange: [[0, 0, 100], [1, 0, 0], 180]
  valve:
    type: basic
    box: {length: 30, width: 30, height: 40}
    implements:
      flange: [[0, 0, 0], [0, 0, 1], 0]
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
      toParams: {moveZ: 3}
""",
}


def test_a_connection_by_ports_of_an_interface_is_moved_apart_by_its_to_params_too(tmp_path):
    for name, text in BY_AN_INTERFACE.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    assembly = ctx.get_assembly(":run")
    asyncio.run(assembly.do_instantiate())
    valve = {child.name: child for child in assembly.children}["valve"].location
    # 3 mm on from the pipe's end, which a positive 'moveZ' is: a gap. Its
    # flange faces up into the valve, away from the pipe.
    port = valve * Location([[0, 0, 0], [0, 0, 1], 0])
    assert port.translation == pytest.approx((0, 0, 103))
    assert port.rotate_vector((0, 0, 1)) == pytest.approx((0, 0, 1))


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


def test_a_connection_by_ports_says_what_it_cannot_read(tmp_path, caplog):
    files = dict(TURNED_AND_APART)
    files["run.assy"] = files["run.assy"].replace(
        "toParams: {turnZ: 30, moveZ: -3, turnQ: 1}", "toParams: 30\n      withParams: {moveZ: far}"
    )
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    asyncio.run(ctx.get_assembly(":run").do_instantiate())
    assert "'connectPorts: toParams' is a mapping of parameters, ignoring: 30" in caplog.text
    assert "'connectPorts: withParams: moveZ' is a number, ignoring: 'far'" in caplog.text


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
    # A location that is not one is left as it was rather than lost.
    unread = {shape_envelope.METADATA_PORTS: {"C": {"location": [1, 2]}}}
    assert shape_envelope.moved_ports(unread, factor=2) == unread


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


# The same, of several shapes, which are one part: compounded, and what was said rides on the compound.
SAYS_PORTS_OF_SEVERAL = SAYS_PORTS.replace(
    '"shape": bd.Box(10, 10, 10).wrapped,',
    '"shapes": [bd.Box(10, 10, 10).wrapped, (bd.Pos(20, 0, 0) * bd.Box(10, 10, 10)).wrapped],',
)


@pytest.mark.cad
@pytest.mark.parametrize("says", [SAYS_PORTS, SAYS_PORTS_OF_SEVERAL], ids=["one shape", "several shapes"])
def test_what_a_part_type_s_script_says_beside_its_shape_rides_on_the_shape(tmp_path, monkeypatch, capsys, says):
    """'sections' and 'ports' land on the metadata the part is cached with; a port that is nowhere is said, and dropped."""
    pytest.importorskip("build123d")
    assert says.count('"shape') == 1
    sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
    import ocp_serialize
    import wrapper_common

    script = tmp_path / "says_ports.py"
    script.write_text(says)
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


def test_pc_info_says_what_a_file_says_of_a_port_and_leaves_out_one_that_is_nowhere(ctx, monkeypatch):
    part = ctx.get_part(":valve_declared")
    stated = {
        shape_envelope.METADATA_PORTS: {
            "C": {"file": {}},
            "D": {"location": [[0, 0, 0], [0, 0, 1], 0], "Note": "spare"},
        }
    }
    assert part.undeclared_file_ports(stated) == {"D": {"location": [[0, 0, 0], [0, 0, 1], 0], "Note": "spare"}}

    # When what the part declares cannot be read, it is taken to declare none.
    def unreadable():
        raise RuntimeError("unreadable")

    monkeypatch.setattr(part.with_ports, "get_ports", unreadable)
    assert set(part.undeclared_file_ports(FILE_PORTS)) == {"A", "B"}


# ---------------------------------------------------------------------------
# What is read, in this process
# ---------------------------------------------------------------------------
#
# The scripts the sandbox runs, run here, with the IfcOpenShell the dev
# environment installs at the release the types pin: what each one reads out of
# the files of 'data/import_ifc', and what it does with what it cannot read.

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")


@pytest.fixture(scope="module")
def openshell():
    """IfcOpenShell, at the release the sandbox installs; without it (on 3.15, where it is not installed) these skip."""
    found = pytest.importorskip("ifcopenshell")
    assert "ifcopenshell==" + found.version == IFCOPENSHELL
    return found


@pytest.fixture(scope="module")
def import_ifc(openshell):
    """The assembly type's reader, loaded as the sandbox loads it: its 'ifc_model' imported by its bare name."""
    return _module("import_ifc.py")


@pytest.fixture(scope="module")
def sibling(import_ifc):
    """The 'ifc_model' the readers import by its bare name: the one to change what they read."""
    return importlib.import_module("ifc_model")


@pytest.fixture(scope="module")
def part_ifc(openshell):
    """The part type's script, which builds its shape with OCP."""
    pytest.importorskip("OCP")
    if WRAPPERS not in sys.path:
        sys.path.append(WRAPPERS)
    return _module("part_ifc.py")


def _open(name):
    return ifc_model.open_model(os.path.join(DATA, name))


def _new_model(project="Test"):
    """An IFC4 model in millimetres, holding nothing yet."""
    import ifcopenshell.api.project
    import ifcopenshell.api.root
    import ifcopenshell.api.unit

    model = ifcopenshell.api.project.create_file(version="IFC4")
    ifcopenshell.api.root.create_entity(model, ifc_class="IfcProject", name=project)
    ifcopenshell.api.unit.assign_unit(model)
    return model


def _shaped(model, ifc_class, name):
    """An element of 'model' with a shape as far as which elements are concerned: an empty one."""
    import ifcopenshell.api.root

    element = ifcopenshell.api.root.create_entity(model, ifc_class=ifc_class, name=name)
    element.Representation = model.createIfcProductDefinitionShape(None, None, [])
    return element


def _empty_file(tmp_path):
    path = tmp_path / "empty.ifc"
    _new_model("Nothing").write(str(path))
    return str(path)


def _locations(ports):
    return {name: port["location"] for name, port in ports.items()}


def test_a_model_is_measured_in_millimetres_and_says_what_it_is(openshell):
    piping, building = _open("piping.ifc"), _open("building.ifc")
    assert ifc_model.length_scale(piping) == 1.0
    assert ifc_model.length_scale(building) == 1000.0
    facts = ifc_model.file_facts(building)
    assert (facts["Schema"], facts["Name"], facts["Project"], facts["LengthUnit"]) == (
        "IFC4",
        "building.ifc",
        "Wall demo",
        "METRE",
    )
    assert facts["OriginatingSystem"].startswith("IfcOpenShell")
    assert ifc_model.file_facts(_open("piping-ifc2x3.ifc"))["Schema"] == "IFC2X3"


def test_a_file_that_cannot_say_more_of_itself_says_its_schema(openshell, monkeypatch):
    import ifcopenshell.util.unit

    class Unsaid:
        schema = "IFC4"
        header = None

        def by_type(self, _kind):
            return []

    def unreadable(*_args, **_kwargs):
        raise RuntimeError("unreadable")

    monkeypatch.setattr(ifcopenshell.util.unit, "get_project_unit", unreadable)
    assert ifc_model.file_facts(Unsaid()) == {"Schema": "IFC4"}


def test_a_file_that_says_plain_ifc4x3_is_read_in_the_schema_ifc_4_3_was_published_as(openshell, import_ifc, tmp_path):
    source = os.path.join(DATA, "piping-ifc4x3.ifc")
    with open(source, encoding="utf-8") as f:
        text = f.read()
    assert "FILE_SCHEMA(('IFC4X3'));" in text
    model = ifc_model.open_model(source)
    assert (model.schema, model.schema_identifier) == ("IFC4X3", "IFC4X3_ADD2")
    assert [element.Name for element in ifc_model.physical_elements(model)] == [
        "Pipe A",
        "Elbow",
        "Pipe B",
        "Gate valve",
    ]
    read = import_ifc.read(source, str(tmp_path / "parts"))
    assert read["info"]["IFC"]["Schema"] == "IFC4X3" and len(read["connections"]) == 3
    # Each element's own file is in the schema it was read in, under the name IfcOpenShell knows.
    assert ifc_model.open_model(read["root"]["links"][0]["part_file"]).schema_identifier == "IFC4X3_ADD2"
    # A file may be called anything, and a header may say anything in a comment:
    # what is in a string or a comment is neither the end of the header nor the schema.
    named = text.replace("FILE_NAME('piping-ifc4x3.ifc'", "FILE_NAME('DATA; FILE_SCHEMA((''IFC2X3'')).ifc'")
    commented = named.replace(
        "FILE_SCHEMA(('IFC4X3'));", "/* FILE_SCHEMA(('IFC2X3')); DATA; */\nFILE_SCHEMA(('IFC4X3'));"
    )
    for name, header in (("named.ifc", named), ("commented.ifc", commented)):
        assert header != text
        path = tmp_path / name
        path.write_text(header, encoding="utf-8")
        model = ifc_model.open_model(str(path))
        assert model.schema_identifier == "IFC4X3_ADD2" and len(ifc_model.physical_elements(model)) == 4
        assert model.header.file_name.name == "DATA; FILE_SCHEMA(('IFC2X3')).ifc"
    # A schema it knows by no other name is refused, as IfcOpenShell refuses it.
    unknown = tmp_path / "ifc5.ifc"
    unknown.write_text(text.replace("FILE_SCHEMA(('IFC4X3'));", "FILE_SCHEMA(('IFC5'));"), encoding="utf-8")
    with pytest.raises(openshell.SchemaError):
        ifc_model.open_model(str(unknown))


def test_the_elements_of_a_model_are_the_things_of_their_own_with_a_shape(openshell):
    piping = _open("piping.ifc")
    names = [element.Name for element in ifc_model.physical_elements(piping)]
    assert names == ["Pipe A", "Elbow", "Pipe B", "Gate valve"]
    # Not the window, which is cut into the wall it is built with.
    building = _open("building.ifc")
    assert building.by_type("IfcOpeningElement")
    assert [element.Name for element in ifc_model.physical_elements(building)] == ["Wall 1", "Column 1", "Column 2"]


def test_an_element_is_found_by_its_globalid_or_by_a_name_only_it_has(openshell):
    piping = _open("piping.ifc")
    elbow = ifc_model.find_element(piping, " Elbow ")
    assert elbow.is_a("IfcPipeFitting")
    assert ifc_model.find_element(piping, elbow.GlobalId) == elbow
    with pytest.raises(ValueError, match="no element has the GlobalId or the name 'Tee'"):
        ifc_model.find_element(piping, "Tee")
    import ifcopenshell.api.root

    twins = _new_model()
    one, other = _shaped(twins, "IfcBeam", "Beam"), _shaped(twins, "IfcBeam", "Beam")
    # A third one, with no shape, is not one of them.
    ifcopenshell.api.root.create_entity(twins, ifc_class="IfcBeam", name="Beam")
    assert ifc_model.physical_elements(twins) == [one, other]
    with pytest.raises(ValueError, match="2 elements are called 'Beam': name one by its GlobalId") as said:
        ifc_model.find_element(twins, "Beam")
    assert one.GlobalId in str(said.value) and other.GlobalId in str(said.value)


def test_an_element_placed_nowhere_or_where_it_cannot_be_read_is_at_the_origin(openshell):
    import types

    assert ifc_model.world_matrix(types.SimpleNamespace(ObjectPlacement=None), 1.0) == ifc_model.identity()
    assert ifc_model.world_matrix(types.SimpleNamespace(ObjectPlacement="nowhere"), 1.0) == ifc_model.identity()


def test_a_placement_with_no_direction_to_make_exact_is_left_as_it_is():
    no_z = [[1.0, 0.0, 0.0, 5.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
    assert ifc_model.orthonormal(no_z) is no_z
    # An X along Z is no X at all.
    x_along_z = [[0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0], [1.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
    assert ifc_model.orthonormal(x_along_z) is x_along_z


def test_the_ports_of_an_element_are_where_the_file_places_them_in_its_own_frame(openshell):
    piping = _open("piping.ifc")
    elements, frame, names = ifc_model.part_of(piping, "Elbow")
    ports = ifc_model.part_ports(piping, elements, frame, names)
    assert _faces_in(
        _locations(ports),
        {
            "Inlet": [[0.0, 0.0, 0.0], [0.707107, 0.707107, 0.0], 180.0],
            "Outlet": [[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0],
        },
    )
    outlet = ports["Outlet"]["file"]
    assert (outlet["Class"], outlet["FlowDirection"], outlet["PredefinedType"], outlet["SystemType"]) == (
        "IfcDistributionPort",
        "SOURCE",
        "PIPE",
        "DOMESTICCOLDWATER",
    )
    # The element it meets is not a part of this one: it is said as the file calls it.
    assert (outlet["ConnectedTo"]["Element"], outlet["ConnectedTo"]["Port"]) == ("Pipe B", "Inlet")


def test_the_ports_of_a_whole_file_are_named_by_their_element_and_are_where_the_file_places_them(openshell):
    piping = _open("piping.ifc")
    elements, frame, names = ifc_model.part_of(piping)
    assert frame == ifc_model.identity()
    ports = ifc_model.part_ports(piping, elements, frame, names)
    assert set(ports) == {
        "Pipe_A/Inlet",
        "Pipe_A/Outlet",
        "Elbow/Inlet",
        "Elbow/Outlet",
        "Pipe_B/Inlet",
        "Pipe_B/Outlet",
        "Gate_valve/A",
        "Gate_valve/B",
    }
    # The valve's far end, 150 mm on from where the second pipe ends and 3 mm past the gasket.
    assert ports["Gate_valve/B"]["location"][0] == [1100.0, 753.0, 0.0]
    # Here, the element a port meets is the part it is in this file.
    assert ports["Elbow/Outlet"]["file"]["ConnectedTo"]["Element"] == "Pipe_B"
    assert "ConnectedTo" not in ports["Gate_valve/B"]["file"]


def test_a_port_the_file_neither_names_nor_places_is_at_its_element_and_is_numbered(openshell):
    import ifcopenshell.api.geometry
    import ifcopenshell.api.system
    import numpy

    model = _new_model()
    pipe = _shaped(model, "IfcPipeSegment", "Pipe")
    placement = numpy.eye(4)
    placement[0][3] = 250.0
    ifcopenshell.api.geometry.edit_object_placement(model, product=pipe, matrix=placement, is_si=False)
    port = ifcopenshell.api.system.add_port(model, element=pipe)
    port.Description = "A spare connection"
    assert port.ObjectPlacement is None and port.Name is None
    ports = ifc_model.element_ports(pipe, ifc_model.identity(), 1.0)
    assert _faces_in(_locations(ports), {"port1": [[250.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]})
    assert ports["port1"]["file"] == {
        "GlobalId": port.GlobalId,
        "Class": "IfcDistributionPort",
        "Description": "A spare connection",
    }


def _materials_model():
    """'(model, beams)': beams made of materials as each of IFC's sets states them, and one of none, with quantities."""
    import ifcopenshell.api.material
    import ifcopenshell.api.pset

    model = _new_model("Materials")
    steel = ifcopenshell.api.material.add_material(model, name="Steel")
    paint = ifcopenshell.api.material.add_material(model, name="Paint")
    beams = {}

    profiled = beams["profiled"] = _shaped(model, "IfcBeam", "Profiled")
    profiles = ifcopenshell.api.material.add_material_set(model, name="HEA 200", set_type="IfcMaterialProfileSet")
    profile = ifcopenshell.api.material.add_profile(
        model,
        profile_set=profiles,
        material=steel,
        profile=model.createIfcRectangleProfileDef("AREA", "200x100", None, 100.0, 200.0),
    )
    profile.Name = "Web"
    ifcopenshell.api.material.assign_material(
        model, products=[profiled], type="IfcMaterialProfileSet", material=profiles
    )

    coated = beams["coated"] = _shaped(model, "IfcBeam", "Coated")
    constituents = ifcopenshell.api.material.add_material_set(
        model, name="Coated steel", set_type="IfcMaterialConstituentSet"
    )
    core = ifcopenshell.api.material.add_constituent(model, constituent_set=constituents, material=steel)
    core.Name, core.Fraction = "Core", 0.9
    ifcopenshell.api.material.add_constituent(model, constituent_set=constituents, material=paint)
    ifcopenshell.api.material.assign_material(
        model, products=[coated], type="IfcMaterialConstituentSet", material=constituents
    )

    listed = beams["listed"] = _shaped(model, "IfcBeam", "Listed")
    materials = ifcopenshell.api.material.add_material_set(model, name=None, set_type="IfcMaterialList")
    for material in (steel, paint, steel):
        ifcopenshell.api.material.add_list_item(model, material_list=materials, material=material)
    ifcopenshell.api.material.assign_material(model, products=[listed], type="IfcMaterialList", material=materials)

    bare = beams["bare"] = _shaped(model, "IfcBeam", "Bare")
    quantities = ifcopenshell.api.pset.add_qto(model, product=bare, name="Qto_BeamBaseQuantities")
    ifcopenshell.api.pset.edit_qto(model, qto=quantities, properties={"Length": 3000.0})
    return model, beams


def test_what_an_element_is_made_of_is_said_as_the_file_states_it(openshell):
    # Each model is held while its elements are read: an element does not keep its file alive.
    building, valves = _open("building.ifc"), _open("valve.ifc")
    wall, column, _ = ifc_model.physical_elements(building)
    assert ifc_model.materials_of(ifc_model.physical_elements(valves)[0], 1.0) == (["Brass"], "Brass")
    # A layer's thickness in millimetres, whatever the file measures it in.
    assert ifc_model.materials_of(wall, 1000.0) == (
        ["Concrete", "Mineral wool"],
        {
            "Layers": [{"Material": "Concrete", "Thickness": 200.0}, {"Material": "Mineral wool", "Thickness": 100.0}],
            "Name": "Insulated wall",
        },
    )
    # What its type is made of, when it is not made of anything itself.
    assert ifc_model.materials_of(column, 1000.0) == (["Concrete"], "Concrete")

    _, beams = _materials_model()
    assert ifc_model.materials_of(beams["profiled"], 1.0) == (
        ["Steel"],
        {"Profiles": [{"Material": "Steel", "Name": "Web", "Profile": "200x100"}], "Name": "HEA 200"},
    )
    assert ifc_model.materials_of(beams["coated"], 1.0) == (
        ["Steel", "Paint"],
        {
            "Constituents": [{"Material": "Steel", "Name": "Core", "Fraction": 0.9}, {"Material": "Paint"}],
            "Name": "Coated steel",
        },
    )
    # Each material once, in the order the list first names it.
    assert ifc_model.materials_of(beams["listed"], 1.0) == (
        ["Steel", "Paint"],
        {"Materials": [{"Material": "Steel"}, {"Material": "Paint"}, {"Material": "Steel"}]},
    )
    assert ifc_model.materials_of(beams["bare"], 1.0) == ([], None)
    # And of what is not an element at all, nothing.
    assert ifc_model.materials_of(object(), 1.0) == ([], None)


def test_what_the_file_says_of_an_element_is_said_in_its_words(openshell):
    valves, building = _open("valve.ifc"), _open("building.ifc")
    valve = ifc_model.physical_elements(valves)[0]
    facts = ifc_model.element_facts(valve, 1.0)
    assert facts == {
        "Class": "IfcValve",
        "GlobalId": valve.GlobalId,
        "Name": "Gate valve",
        "Description": "DN50 gate valve",
        "PredefinedType": "ISOLATING",
        "Container": "IfcBuildingStorey 'Level 0'",
        "Material": "Brass",
        "PropertySets": {
            "Pset_ManufacturerTypeInformation": {"Manufacturer": "Acme Valves", "ModelReference": "GV-50"}
        },
    }
    column = ifc_model.physical_elements(building)[1]
    assert ifc_model.element_facts(column, 1000.0)["Type"] == {"Class": "IfcColumnType", "Name": "C30x30"}
    _, beams = _materials_model()
    assert ifc_model.element_facts(beams["bare"], 1.0)["Quantities"] == {"Qto_BeamBaseQuantities": {"Length": 3000.0}}


def test_what_cannot_be_read_of_an_element_is_left_out(openshell, monkeypatch):
    import ifcopenshell.util.element

    def unreadable(*_args, **_kwargs):
        raise RuntimeError("unreadable")

    for function in ("get_predefined_type", "get_type", "get_container", "get_psets"):
        monkeypatch.setattr(ifcopenshell.util.element, function, unreadable)
    valves = _open("valve.ifc")
    valve = ifc_model.physical_elements(valves)[0]
    assert set(ifc_model.element_facts(valve, 1.0)) == {"Class", "GlobalId", "Name", "Description", "Material"}


def test_a_property_set_is_said_as_plain_data():
    class Measure:
        def __str__(self):
            return "3 m"

    assert ifc_model._plain({"id": 7, "Length": 0.1 + 0.2, "Tags": ("a", 1, True, None), "Measure": Measure()}) == {
        "Length": 0.3,
        "Tags": ["a", 1, True, None],
        "Measure": "3 m",
    }


@pytest.mark.parametrize("name", ["piping.ifc", "piping-ifc2x3.ifc"])
def test_an_element_written_on_its_own_is_at_its_own_origin_with_its_ports_where_they_were(openshell, tmp_path, name):
    model = _open(name)
    valve = ifc_model.find_element(model, "Gate valve")
    elements, frame, names = ifc_model.part_of(model, valve.GlobalId)
    expected = _locations(ifc_model.part_ports(model, elements, frame, names))

    written = ifc_model.open_model(ifc_model.write_element(model, valve, str(tmp_path / "valve.ifc")))
    (alone,) = ifc_model.physical_elements(written)
    assert (alone.GlobalId, alone.Name, written.schema) == (valve.GlobalId, "Gate valve", model.schema)
    assert ifc_model.packed(ifc_model.world_matrix(alone, 1.0)) == ifc_model.packed(ifc_model.identity())
    # IFC2X3 connects a port to its element rather than nesting it: it is brought along all the same.
    assert _locations(ifc_model.element_ports(alone, ifc_model.identity(), 1.0)) == expected
    assert ifc_model.materials_of(alone, 1.0)[0] == ["Brass"]
    assert ifc_model.file_facts(written)["LengthUnit"] == "MILLIMETRE"


def _openings(element, scale):
    """{name: (GlobalId, where it is relative to 'element')} of the openings cut into 'element'."""
    to_element = ifc_model.inverse(ifc_model.world_matrix(element, scale))
    return {
        relation.RelatedOpeningElement.Name: (
            relation.RelatedOpeningElement.GlobalId,
            ifc_model.packed(
                ifc_model.multiply(to_element, ifc_model.world_matrix(relation.RelatedOpeningElement, scale))
            ),
        )
        for relation in element.HasOpenings or []
    }


@pytest.mark.parametrize("copied", [True, False], ids=["copied", "left behind"])
def test_an_element_written_on_its_own_keeps_what_is_cut_into_it_where_it_was(openshell, tmp_path, monkeypatch, copied):
    """Brought along by IfcOpenShell's copy of the element, or, where the copy leaves it behind, written with it."""
    import ifcopenshell.api.project
    import ifcopenshell.api.root

    if not copied:
        append_asset = ifcopenshell.api.project.append_asset

        def without_openings(target, **kwargs):
            element = append_asset(target, **kwargs)
            for opening in target.by_type("IfcOpeningElement"):
                ifcopenshell.api.root.remove_product(target, product=opening)
            return element

        monkeypatch.setattr(ifcopenshell.api.project, "append_asset", without_openings)

    building = _open("building.ifc")
    wall = ifc_model.find_element(building, "Wall 1")
    expected = _openings(wall, 1000.0)
    assert expected["Window opening"][1] == [[1500.0, -100.0, 900.0], [0.0, 0.0, 1.0], 0.0]

    written = ifc_model.open_model(ifc_model.write_element(building, wall, str(tmp_path / "wall.ifc")))
    (alone,) = ifc_model.physical_elements(written)
    assert _openings(alone, 1000.0) == expected
    assert len(written.by_type("IfcOpeningElement")) == 1


def test_an_ifc_model_is_read_as_a_part_per_element_and_the_ports_they_meet_at(import_ifc, tmp_path):
    read = import_ifc.read(os.path.join(DATA, "piping.ifc"), str(tmp_path / "parts"))
    assert read["warnings"] == [] and read["model_name"] == "piping"
    root = read["root"]
    assert (root["type"], root["name"], root["description"]) == ("assembly", "piping", "The IFC project 'Piping demo'")
    links = {link["name"]: link for link in root["links"]}
    assert list(links) == ["Pipe_A", "Elbow", "Pipe_B", "Gate_valve"]
    valve = links["Gate_valve"]
    assert os.path.isfile(valve["part_file"]) and os.path.dirname(valve["part_file"]) == str(tmp_path / "parts")
    assert (valve["type"], valve["part_type"], valve["element_noun"]) == ("part", "ifc", "IfcValve")
    assert valve["location"] == [[1100.0, 603.0, 0.0], [-1.0, 0.0, 0.0], 90.0]
    assert valve["part_desc"] == "IfcValve: DN50 gate valve - Gate valve"
    assert links["Pipe_B"]["part_desc"] == "IfcPipeSegment: Pipe B"
    assert _faces_in(
        valve["ports"],
        {
            "A": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0],
            "B": [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0],
        },
    )
    assert valve["port_facts"]["A"]["ConnectedTo"]["Element"] == "Pipe_B"
    # Each connection once, from the port the medium flows out of.
    assert read["connections"] == [
        {"from": {"link": a, "port": a_port}, "to": {"link": b, "port": b_port}, "flow": "SOURCE"}
        for a, a_port, b, b_port in (
            ("Pipe_A", "Outlet", "Elbow", "Inlet"),
            ("Elbow", "Outlet", "Pipe_B", "Inlet"),
            ("Pipe_B", "Outlet", "Gate_valve", "A"),
        )
    ]
    assert read["info"]["IfcElements"] == {
        "Count": 4,
        "Classes": {"IfcPipeFitting": 1, "IfcPipeSegment": 2, "IfcValve": 1},
        "PortConnections": 3,
    }
    assert read["info"]["IFC"]["Project"] == "Piping demo"


def test_a_building_is_read_as_a_part_per_element_with_no_ports_to_meet_at(import_ifc, tmp_path):
    read = import_ifc.read(os.path.join(DATA, "building.ifc"), str(tmp_path), precision=3)
    links = read["root"]["links"]
    assert [link["name"] for link in links] == ["Wall_1", "Column_1", "Column_2"]
    assert not any("ports" in link for link in links)
    assert read["connections"] == []
    assert read["info"]["IfcElements"] == {"Count": 3, "Classes": {"IfcColumn": 2, "IfcWall": 1}}
    # Where the file places the wall, in millimetres.
    assert links[0]["location"][0] == [2000.0, 3000.0, 0.0]


def test_an_element_that_cannot_be_written_out_is_left_out_and_said(import_ifc, sibling, tmp_path, monkeypatch):
    write_element = sibling.write_element

    def but_pipe_b(model, element, path):
        if element.Name == "Pipe B":
            raise RuntimeError("no room")
        return write_element(model, element, path)

    monkeypatch.setattr(sibling, "write_element", but_pipe_b)
    read = import_ifc.read(os.path.join(DATA, "piping.ifc"), str(tmp_path))
    (warning,) = read["warnings"]
    assert warning.startswith("the element 'Pipe_B' (") and warning.endswith(
        "could not be written out, and is left out: no room"
    )
    assert [link["name"] for link in read["root"]["links"]] == ["Pipe_A", "Elbow", "Gate_valve"]
    # And what it connected, nothing connects.
    assert [(c["from"]["link"], c["to"]["link"]) for c in read["connections"]] == [("Pipe_A", "Elbow")]

    def nothing(*_args):
        raise RuntimeError("no room")

    monkeypatch.setattr(sibling, "write_element", nothing)
    with pytest.raises(RuntimeError, match="piping.ifc: no element could be written out"):
        import_ifc.read(os.path.join(DATA, "piping.ifc"), str(tmp_path))


def test_a_model_of_no_element_is_neither_an_assembly_nor_a_part(import_ifc, part_ifc, tmp_path):
    empty = _empty_file(tmp_path)
    with pytest.raises(RuntimeError, match="empty.ifc holds no element with a shape"):
        import_ifc.read(empty, str(tmp_path / "parts"))
    with pytest.raises(RuntimeError, match="empty.ifc holds no element with a shape"):
        import_ifc.read_as_part(empty)
    assert part_ifc.run({"path": empty}) == {"exception": "empty.ifc: the file holds no element with a shape"}


def test_the_reader_says_of_a_part_the_ports_the_part_type_reads(import_ifc, tmp_path):
    valve = import_ifc.process(None, {"as_part": True, "source_file": os.path.join(DATA, "valve.ifc")})["root"]
    assert (valve["type"], valve["name"], valve["part_desc"]) == (
        "part",
        "valve",
        "IfcValve: DN50 gate valve - Gate valve",
    )
    assert _same_packed(valve["ports"]["B"], _facing_in([[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0]))
    assert valve["port_facts"]["B"]["FlowDirection"] == "SOURCE"
    piping = os.path.join(DATA, "piping.ifc")
    # All of it: every element's ports, by element, and no one element to describe it as.
    whole = import_ifc.process(None, {"as_part": True, "source_file": piping})["root"]
    assert "part_desc" not in whole and whole["ports"]["Gate_valve/B"][0] == [1100.0, 753.0, 0.0]
    elbow = import_ifc.process(None, {"as_part": True, "source_file": piping, "element": "Elbow"})["root"]
    assert _same_packed(elbow["ports"]["Outlet"], _facing_in([[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0]))
    assert elbow["part_desc"] == "IfcPipeFitting: 90 degree long-radius bend - Elbow"
    # And without 'as_part', the assembly.
    read = import_ifc.process(None, {"source_file": piping, "output_folder": str(tmp_path), "precision": 3})
    assert len(read["root"]["links"]) == 4


def _volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, properties)
    return properties.Mass()


def _looks(cmf):
    distinct = []
    for look in cmf["faces"]:
        if look not in distinct:
            distinct.append(look)
    return distinct


BRASS = {"material": "Brass", "rgba": [204.0, 153.0, 51.0, 1.0], "color": "Polished brass"}
STEEL = {"material": "Steel", "rgba": [153.0, 153.0, 158.1, 1.0], "color": "Galvanised"}


@pytest.mark.cad
def test_a_part_is_read_here_as_the_sandbox_reads_it(part_ifc):
    from OCP.BRepCheck import BRepCheck_Analyzer

    shape, cmf, sections, ports = part_ifc.read(os.path.join(DATA, "valve.ifc"))
    assert BRepCheck_Analyzer(shape).IsValid()
    assert cmf["convention"] == "ifc" and _looks(cmf) == [BRASS]
    assert sections["IFC"]["Project"] == "Piping demo" and sections["IfcElement"]["Material"] == "Brass"
    assert _faces_in(
        _locations(ports),
        {
            "A": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0],
            "B": [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0],
        },
    )


@pytest.mark.cad
def test_a_whole_file_is_read_here_as_one_part_of_every_element(part_ifc):
    shape, cmf, sections, ports = part_ifc.read(os.path.join(DATA, "piping.ifc"))
    assert _looks(cmf) == [STEEL, BRASS]
    assert sections["IfcElements"] == {
        "Count": 4,
        "Classes": {"IfcPipeFitting": 1, "IfcPipeSegment": 2, "IfcValve": 1},
        "Materials": ["Steel", "Brass"],
    }
    assert "IfcElement" not in sections and len(ports) == 8
    elbow, cmf, sections, ports = part_ifc.read(os.path.join(DATA, "piping.ifc"), element="Elbow")
    assert sections["IfcElement"]["PredefinedType"] == "BEND" and _looks(cmf) == [STEEL]
    assert _same_packed(
        ports["Outlet"]["location"], _facing_in([[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0])
    )
    assert _volume(elbow) < _volume(shape)


@pytest.mark.cad
def test_a_building_is_read_here_with_its_window_cut_out_and_its_layers_named_on_no_face(part_ifc):
    shape, cmf, sections, ports = part_ifc.read(os.path.join(DATA, "building.ifc"))
    assert _volume(shape) == pytest.approx((3.6 - 0.36 + 2 * 0.27) * 1e9, rel=1e-6)
    # The columns are concrete; the wall is two materials, and so names none on its faces.
    assert _looks(cmf) == [None, {"material": "Concrete"}]
    assert sections["IfcElements"]["Materials"] == ["Concrete", "Mineral wool"]
    assert ports == {}
    wall, cmf, sections, _ = part_ifc.read(os.path.join(DATA, "building.ifc"), element="Wall 1")
    assert cmf is None and "Layers" in sections["IfcElement"]["Material"]


# A box, 10 mm a side, as the six faces that bound it, each facing out.
BOX = [
    [(0, 0, 0), (0, 10, 0), (10, 10, 0), (10, 0, 0)],
    [(0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)],
    [(0, 0, 0), (10, 0, 0), (10, 0, 10), (0, 0, 10)],
    [(0, 10, 0), (0, 10, 10), (10, 10, 10), (10, 10, 0)],
    [(0, 0, 0), (0, 0, 10), (0, 10, 10), (0, 10, 0)],
    [(10, 0, 0), (10, 10, 0), (10, 10, 10), (10, 0, 10)],
]


def _cube(side, at=(0, 0, 0), inward=False):
    """BOX scaled to 'side' and moved to 'at': facing in, a cavity's shell."""
    faces = [[tuple(at[k] + c * side / 10.0 for k, c in enumerate(corner)) for corner in face] for face in BOX]
    return [list(reversed(face)) for face in faces] if inward else faces


def _faces_file(tmp_path, name, shells, faceted=True, jitter=0.0, material=None):
    """An IFC4 file in millimetres of one proxy whose shape is the faces of 'shells', as exporters write a mesh.

    'faceted' writes the one shell as an 'IfcFacetedBrep', a closed shell;
    otherwise every shell is one of an 'IfcShellBasedSurfaceModel'. 'jitter'
    rounds each face's own copies of its corners apart by up to that much, as
    an exporter that writes them face by face does.
    """
    import ifcopenshell.api.context
    import ifcopenshell.api.material
    import ifcopenshell.api.root

    model = _new_model(name)
    context = ifcopenshell.api.context.add_context(model, context_type="Model")
    body = ifcopenshell.api.context.add_context(
        model, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=context
    )
    noise = random.Random(7)

    def face(corners):
        points = [
            model.createIfcCartesianPoint(tuple(float(c) + noise.uniform(-jitter, jitter) for c in corner))
            for corner in corners
        ]
        return model.createIfcFace([model.createIfcFaceOuterBound(model.createIfcPolyLoop(points), True)])

    if faceted:
        (shell,) = shells
        items, kind = [model.createIfcFacetedBrep(model.createIfcClosedShell([face(f) for f in shell]))], "Brep"
    else:
        items = [
            model.createIfcShellBasedSurfaceModel([model.createIfcOpenShell([face(f) for f in s]) for s in shells])
        ]
        kind = "SurfaceModel"
    proxy = ifcopenshell.api.root.create_entity(model, ifc_class="IfcBuildingElementProxy", name=name)
    proxy.ObjectPlacement = model.createIfcLocalPlacement(
        None, model.createIfcAxis2Placement3D(model.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
    )
    proxy.Representation = model.createIfcProductDefinitionShape(
        None, None, [model.createIfcShapeRepresentation(body, "Body", kind, items)]
    )
    if material:
        found = ifcopenshell.api.material.add_material(model, name=material)
        ifcopenshell.api.material.assign_material(model, products=[proxy], type="IfcMaterial", material=found)
    path = tmp_path / ("%s.ifc" % name)
    model.write(str(path))
    return str(path)


def _solids_and_loose_faces(shape):
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    def count(kind, within):
        explorer, found = TopExp_Explorer(within, kind), 0
        while explorer.More():
            found += 1
            explorer.Next()
        return found

    solids = []
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        solids.append(explorer.Current())
        explorer.Next()
    return solids, count(TopAbs_FACE, shape) - sum(count(TopAbs_FACE, solid) for solid in solids)


@pytest.mark.cad
def test_faces_that_bound_a_solid_are_sewn_into_it(part_ifc, tmp_path):
    from OCP.BRepCheck import BRepCheck_Analyzer

    # A closed shell of flat faces: what most exporters write a product as, and
    # what IfcOpenShell hands over as six faces with nothing joining them.
    shape, cmf, _, _ = part_ifc.read(_faces_file(tmp_path, "box", [_cube(10)], material="Steel"))
    solids, loose = _solids_and_loose_faces(shape)
    assert len(solids) == 1 and loose == 0
    assert BRepCheck_Analyzer(shape).IsValid()
    assert _volume(shape) == pytest.approx(1000.0, rel=1e-9)
    # Every face of the solid is still made of what the element is made of.
    assert _looks(cmf) == [{"material": "Steel"}] and len(cmf["faces"]) == 6


@pytest.mark.cad
def test_faces_whose_corners_are_rounded_apart_are_sewn_all_the_same(part_ifc, tmp_path):
    # Each face with its own copies of its corners, a few micrometres apart.
    shape, _, _, _ = part_ifc.read(_faces_file(tmp_path, "rounded", [_cube(10)], jitter=0.004))
    solids, loose = _solids_and_loose_faces(shape)
    assert len(solids) == 1 and loose == 0
    assert _volume(shape) == pytest.approx(1000.0, rel=1e-2)


@pytest.mark.cad
def test_a_shell_facing_in_is_a_cavity_cut_out_of_the_solid_around_it(part_ifc, tmp_path):
    shells = [_cube(10), _cube(2, at=(4, 4, 4), inward=True)]
    shape, cmf, _, _ = part_ifc.read(_faces_file(tmp_path, "hollow", shells, faceted=False, material="Steel"))
    solids, loose = _solids_and_loose_faces(shape)
    assert len(solids) == 1 and loose == 0
    assert _volume(shape) == pytest.approx(1000.0 - 8.0, rel=1e-9)
    # The cavity's faces are the solid's too, and made of the same.
    assert _looks(cmf) == [{"material": "Steel"}] and len(cmf["faces"]) == 12


@pytest.mark.cad
def test_faces_laid_over_each_other_are_split_into_the_solid_they_enclose(part_ifc, tmp_path):
    from OCP.BRepCheck import BRepCheck_Analyzer

    # Two boxes drawn touching, as exporters draw the plates of a hold-down:
    # the face between them is there twice, back to back. Each box sews into a
    # shell of its own, and the two solids are fused into the one they make.
    shells = [_cube(10), _cube(10, at=(10, 0, 0))]
    shape, cmf, _, _ = part_ifc.read(_faces_file(tmp_path, "touching", shells, faceted=False, material="Steel"))
    solids, loose = _solids_and_loose_faces(shape)
    assert len(solids) == 1 and loose == 0
    assert BRepCheck_Analyzer(shape).IsValid()
    assert _volume(shape) == pytest.approx(2000.0, rel=1e-9)
    assert _looks(cmf) == [{"material": "Steel"}]


# The box with a wall across its middle: its side faces drawn in halves, so
# that the wall's edges have three faces on them - a half on each side and the
# wall - and there is no shell to sew, as in the files of exporters that draw a
# part's plates through each other.
WALLED = (
    [BOX[0], BOX[1], BOX[4], BOX[5]]
    + [[(x0, y, z) for (x, y, z) in face for x0 in [x if x == 0 else 5]] for face in BOX[2:4]]
    + [[(x0, y, z) for (x, y, z) in face for x0 in [x if x == 10 else 5]] for face in BOX[2:4]]
    + [[(5, 0, 0), (5, 10, 0), (5, 10, 10), (5, 0, 10)]]
)


def _shape_of(faces):
    """The faces, as OCP faces in one compound with nothing joining them: what IfcOpenShell hands over."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Pnt
    from OCP.TopoDS import TopoDS_Compound

    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for corners in faces:
        polygon = BRepBuilderAPI_MakePolygon()
        for corner in corners:
            polygon.Add(gp_Pnt(*[float(c) for c in corner]))
        polygon.Close()
        builder.Add(compound, BRepBuilderAPI_MakeFace(polygon.Wire()).Face())
    return compound


def _with_looks(part_ifc, shape, look=None):
    from OCP.TopAbs import TopAbs_FACE

    return [(face, look) for face in part_ifc._all(shape, TopAbs_FACE)]


@pytest.mark.cad
def test_faces_three_to_an_edge_are_split_into_the_regions_they_bound_and_joined(part_ifc, tmp_path):
    """No shell sews where a wall meets the box: the regions the faces bound are the solid.

    Both halves face out the way their faces do, so both are kept, and joined
    by the faces only one of them uses - which leaves out the wall between them.
    """
    from OCP.BRepCheck import BRepCheck_Analyzer

    shape = _shape_of(WALLED)
    assert all(part_ifc._sewn_solid(shape, _with_looks(part_ifc, shape), t) is None for t in part_ifc.SEW_TOLERANCES_MM)
    path = _faces_file(tmp_path, "walled", [WALLED], faceted=False, material="Steel")
    shape, cmf, _, _ = part_ifc.read(path)
    solids, loose = _solids_and_loose_faces(shape)
    assert len(solids) == 1 and loose == 0
    assert BRepCheck_Analyzer(shape).IsValid()
    assert _volume(shape) == pytest.approx(1000.0, rel=1e-9)
    assert _looks(cmf) == [{"material": "Steel"}]


# A flat plate of one face, beside the box and touching nothing.
FLAP = [(20, 0, 0), (30, 0, 0), (30, 10, 0), (20, 10, 0)]


@pytest.mark.cad
def test_a_face_beside_the_regions_is_not_dropped_for_a_solid_of_the_rest(part_ifc, tmp_path):
    """A face on no region kept is part of the element too: the faces stay as they came, all of them.

    The volume the faces enclose cannot tell - a face alone encloses none - so
    it is every face of the file that has to be on the solid.
    """
    shape = _shape_of(WALLED + [FLAP])
    assert part_ifc._solid_from_regions(shape, _with_looks(part_ifc, shape)) is None
    assert part_ifc._solid_from_faces(shape, _with_looks(part_ifc, shape)) is None
    # Nor a face sticking out of the box: the wall, drawn up past the lid.
    tall = WALLED[:-1] + [[(5, 0, 0), (5, 10, 0), (5, 10, 20), (5, 0, 20)]]
    shape = _shape_of(tall)
    assert part_ifc._solid_from_regions(shape, _with_looks(part_ifc, shape)) is None

    path = _faces_file(tmp_path, "flapped", [WALLED + [FLAP]], faceted=False)
    shape, _, _, _ = part_ifc.read(path)
    solids, loose = _solids_and_loose_faces(shape)
    assert not solids and loose == len(WALLED) + 1


@pytest.mark.cad
def test_a_region_that_faces_the_wrong_way_is_left_out(part_ifc):
    """A cavity's region: its faces face into it, the way out of the box's half around it, and it is not kept."""
    shape = _shape_of(WALLED + _cube(2, at=(2, 2, 2), inward=True))
    made, _ = part_ifc._solid_from_regions(shape, _with_looks(part_ifc, shape))
    solids, loose = _solids_and_loose_faces(made)
    assert len(solids) == 1 and loose == 0
    assert _volume(made) == pytest.approx(1000.0 - 8.0, rel=1e-9)


@pytest.mark.cad
def test_regions_that_do_not_hold_the_volume_the_faces_enclose_are_no_solid(part_ifc, monkeypatch):
    shape = _shape_of(WALLED)
    assert part_ifc._solid_from_regions(shape, _with_looks(part_ifc, shape)) is not None
    # Measured as more than the regions hold: a solid that lost part of the element.
    monkeypatch.setattr(part_ifc, "_enclosed_volume", lambda triangles: (2000.0, 1.0))
    assert part_ifc._solid_from_regions(shape, _with_looks(part_ifc, shape)) is None


@pytest.mark.cad
def test_regions_are_not_guessed_at_past_their_limits(part_ifc, monkeypatch):
    shape = _shape_of(WALLED)
    monkeypatch.setattr(part_ifc, "MAX_REGION_FACES", 3)
    assert part_ifc._solid_from_regions(shape, _with_looks(part_ifc, shape)) is None
    monkeypatch.undo()
    # Nor without what the volume is measured with.
    monkeypatch.setitem(sys.modules, "numpy", None)
    assert part_ifc._solid_from_regions(shape, _with_looks(part_ifc, shape)) is None


@pytest.mark.cad
def test_what_the_triangles_of_faces_enclose(part_ifc):
    volume, error = part_ifc._enclosed_volume(part_ifc._triangles(_shape_of(BOX)))
    assert volume == pytest.approx(1000.0, abs=max(3 * error, 1.0))
    # Flat faces enclose nothing.
    assert part_ifc._enclosed_volume(part_ifc._triangles(_shape_of([BOX[0]]))) == (0.0, 0.0)


@pytest.mark.cad
def test_the_triangles_of_a_face_face_the_way_it_does(part_ifc):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS

    def facing(triangle):
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = triangle
        return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)  # the z of the normal: the face is flat in z

    (found,) = part_ifc._all(_shape_of([BOX[0]]), TopAbs_FACE)
    bottom = TopoDS.Face_s(found)
    assert all(facing(t) < 0.0 for t in part_ifc._triangles(bottom))
    assert all(facing(t) > 0.0 for t in part_ifc._triangles(TopoDS.Face_s(bottom.Reversed())))


@pytest.mark.cad
def test_which_way_a_face_faces_and_how_large_it_is(part_ifc):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS

    (found,) = part_ifc._all(_shape_of([BOX[0]]), TopAbs_FACE)
    bottom = TopoDS.Face_s(found)
    assert part_ifc._outward(bottom) == pytest.approx((0.0, 0.0, -1.0))
    assert part_ifc._outward(TopoDS.Face_s(bottom.Reversed())) == pytest.approx((0.0, 0.0, 1.0))
    assert part_ifc._area(bottom) == pytest.approx(100.0)


@pytest.mark.cad
def test_two_boxes_apart_are_two_solids(part_ifc):
    shape = _shape_of(_cube(10) + _cube(10, at=(20, 0, 0)))
    made, looks = part_ifc._sewn_solid(shape, _with_looks(part_ifc, shape, "steel"), 1e-3)
    solids, loose = _solids_and_loose_faces(made)
    assert len(solids) == 2 and loose == 0
    assert _volume(made) == pytest.approx(2000.0, rel=1e-9)
    assert len(looks) == 12 and {look for _, look in looks} == {"steel"}


@pytest.mark.cad
def test_a_cavity_with_nothing_around_it_is_no_solid(part_ifc):
    shape = _shape_of(_cube(10, inward=True))
    assert part_ifc._sewn_solid(shape, _with_looks(part_ifc, shape), 1e-3) is None


# ---------------------------------------------------------------------------
# An element drawn as several bodies: a part of each ('body'), and one part as
# well
# ---------------------------------------------------------------------------

# Two cubes apart, the faces of each a shell of one element: a product a
# manufacturer draws as two bodies and writes as one element.
PAIR = [_cube(10), _cube(5, at=(20, 0, 0))]


@pytest.mark.cad
def test_one_body_of_an_element_of_several_is_a_part_of_its_own(part_ifc, tmp_path):
    path = _faces_file(tmp_path, "pair", PAIR, faceted=False, material="Steel")
    whole, _, _, _ = part_ifc.read(path)
    assert part_ifc.bodies_of(whole) == 2
    first, cmf, _, _ = part_ifc.read(path, body=1)
    second, _, _, _ = part_ifc.read(path, body="2")
    for body in (first, second):
        solids, loose = _solids_and_loose_faces(body)
        assert len(solids) == 1 and loose == 0
    assert sorted([_volume(first), _volume(second)]) == pytest.approx([125.0, 1000.0], rel=1e-9)
    # Each face of the body is what the element is made of, as the whole's are.
    assert _looks(cmf) == [{"material": "Steel"}]
    with pytest.raises(ValueError, match="it is 2 bodies, and there is no body 3"):
        part_ifc.read(path, body=3)
    with pytest.raises(ValueError, match="'body' is a number from 1, not 'first'"):
        part_ifc.read(path, body="first")
    # A fraction names no body, rather than the one it rounds down to.
    with pytest.raises(ValueError, match="'body' is a number from 1, not 1.9"):
        part_ifc.read(path, body=1.9)
    assert _volume(part_ifc.read(path, body=2.0)[0]) == _volume(second)
    # And the part type says so as the part's failure.
    assert "there is no body 3" in part_ifc.run({"path": path, "parameters": {"body": 3}})["exception"]
    # Nor is there a body 0: it is not the whole element.
    assert "there is no body 0" in part_ifc.run({"path": path, "parameters": {"body": 0}})["exception"]


@pytest.mark.cad
def test_what_is_one_body_or_more_than_solids_is_not_taken_apart(part_ifc):
    assert part_ifc.bodies_of(_shape_of(BOX)) == 1  # faces, no solid
    shape = _shape_of(PAIR[0] + PAIR[1])
    made, _ = part_ifc._sewn_solid(shape, _with_looks(part_ifc, shape), 1e-3)
    assert part_ifc.bodies_of(made) == 2
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    beside = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(beside)
    builder.Add(beside, made)
    builder.Add(beside, _shape_of([FLAP]))
    assert part_ifc.bodies_of(beside) == 1  # a face beside the solids: left whole


@pytest.mark.cad
def test_an_element_of_several_bodies_is_a_part_per_body(import_ifc, part_ifc, tmp_path):
    path = _faces_file(tmp_path, "pair", PAIR, faceted=False)
    read = import_ifc.read(path, str(tmp_path / "parts"))
    (node,) = read["root"]["links"]
    assert node["type"] == "assembly"
    assert [link["name"] for link in node["links"]] == [node["name"] + "_solid1", node["name"] + "_solid2"]
    assert [link["part_parameters"] for link in node["links"]] == [
        {"body": {"type": "int", "default": 1}},
        {"body": {"type": "int", "default": 2}},
    ]
    # One file, read for each body, where the element is: at the sub-assembly's place.
    assert {link["part_file"] for link in node["links"]} == {node["links"][0]["part_file"]}
    assert all(link["part_type"] == "ifc" for link in node["links"])
    assert node["links"][1]["part_desc"].endswith("- body 2 of 2")
    # And the element is one part as well, its own file read whole, for the
    # few that are wanted whole: the sub-assembly says which.
    assert node["part_file"] == node["links"][0]["part_file"] and node["part_type"] == "ifc"
    assert "part_parameters" not in node and node["part_desc"] == "IfcBuildingElementProxy: pair"
    assert read["info"]["IfcElements"] == {"Count": 1, "Classes": {"IfcBuildingElementProxy": 1}}

    # An element that is one body is a part.
    one = _faces_file(tmp_path, "one", [BOX], faceted=False)
    (node,) = import_ifc.read(one, str(tmp_path / "one"))["root"]["links"]
    assert node["type"] == "part"


class _Element:
    """What '_body_parts' reads of an element."""

    Name = "Pump"
    Description = None

    def is_a(self):
        return "IfcPump"


def test_a_body_is_named_apart_from_an_element_of_the_same_name(import_ifc):
    # A part is registered by its name: a body called as another element is
    # would be built as that element.
    node = {
        "type": "part",
        "name": "Pump",
        "part_file": "Pump.ifc",
        "part_type": "ifc",
        "location": None,
        "element": {"GlobalId": "0", "Class": "IfcPump"},
    }
    taken = {"Pump", "Pump_solid1", "Pump_solid2_2"}
    first = import_ifc._body_parts(node, _Element(), 2, 6, taken)
    assert [link["name"] for link in first["links"]] == ["Pump_solid1_2", "Pump_solid2"]
    # And from every body named before it.
    second = import_ifc._body_parts(dict(node, name="Pump"), _Element(), 2, 6, taken)
    assert [link["name"] for link in second["links"]] == ["Pump_solid1_3", "Pump_solid2_3"]
    assert first["name"] == "Pump" and [link["part_parameters"]["body"]["default"] for link in first["links"]] == [1, 2]


@pytest.mark.cad
def test_an_element_that_cannot_be_built_to_count_its_bodies_is_left_whole(import_ifc, tmp_path, monkeypatch):
    path = _faces_file(tmp_path, "pair", PAIR, faceted=False)

    def cannot(part_file):
        raise RuntimeError("no element could be built")

    monkeypatch.setattr(import_ifc, "_bodies", cannot)
    read = import_ifc.read(path, str(tmp_path / "parts"))
    (node,) = read["root"]["links"]
    assert node["type"] == "part"
    (warning,) = read["warnings"]
    assert "could not be built to count its bodies, and is left whole: no element could be built" in warning


@pytest.mark.slow
@pytest.mark.cad
def test_an_ifc_assembly_makes_a_part_per_body_and_the_element_is_one_part_as_well(tmp_path):
    folder = tmp_path / "package"
    folder.mkdir()
    shutil.copy(_faces_file(tmp_path, "pair", PAIR, faceted=False), folder / "pair.ifc")
    (folder / "partcad.yaml").write_text("name: //bodies\nassemblies:\n  pair:\n    type: ifc\n", encoding="utf-8")
    ctx = pc.Context(str(folder))
    project = ctx.get_project("//bodies")
    # What the assembly places is what a listing of the package names: the bodies.
    (element_name,) = {name.rsplit("_solid", 1)[0] for name in project.implicit_parts()}
    assert sorted(project.implicit_parts()) == [element_name + "_solid1", element_name + "_solid2"]

    # The element, by its own name, is found all the same, and is the whole of it.
    whole = project.get_part(element_name)
    assert whole is not None and whole.config["type"] == "ifc" and "parameters" not in whole.config
    solidity = asyncio.run(whole.get_solidity_async(ctx))
    assert solidity["solids"] == 2 and solidity["volume"] == pytest.approx(1125.0, rel=1e-6)

    assembly = ctx.get_assembly("//bodies:pair")
    asyncio.run(assembly.do_instantiate())
    (element,) = assembly.children
    bodies = [child.item for child in element.item.children]
    assert [part.name for part in bodies] == [element_name + "_solid1", element_name + "_solid2"]
    volumes = []
    for part in bodies:
        solidity = asyncio.run(part.get_solidity_async(ctx))
        assert solidity["solids"] == 1 and not solidity["problems"]
        volumes.append(solidity["volume"])
    assert sorted(volumes) == pytest.approx([125.0, 1000.0], rel=1e-6)
    assert sorted(project.implicit_parts()) == [element_name + "_solid1", element_name + "_solid2"]


@pytest.mark.cad
def test_a_cavity_inside_no_body_leaves_the_faces_as_they_came(part_ifc):
    """A shell facing in beside the body, or larger than it, is inside none: a solid of the body would drop it."""
    beside = _shape_of(_cube(10) + _cube(4, at=(20, 0, 0), inward=True))
    assert part_ifc._sewn_solid(beside, _with_looks(part_ifc, beside), 1e-3) is None
    larger = _shape_of(_cube(4) + _cube(10, at=(20, 0, 0), inward=True))
    assert part_ifc._sewn_solid(larger, _with_looks(part_ifc, larger), 1e-3) is None
    # Nor one through the body's skin, half in and half out.
    through = _shape_of(_cube(10) + _cube(4, at=(8, 3, 3), inward=True))
    assert part_ifc._sewn_solid(through, _with_looks(part_ifc, through), 1e-3) is None
    # One inside it is a cavity of it.
    inside = _shape_of(_cube(10) + _cube(4, at=(3, 3, 3), inward=True))
    made, looks = part_ifc._sewn_solid(inside, _with_looks(part_ifc, inside), 1e-3)
    assert _volume(made) == pytest.approx(1000.0 - 64.0, rel=1e-9) and len(looks) == 12


@pytest.mark.cad
def test_more_shells_than_are_sewn_are_left_as_they_came(part_ifc, monkeypatch):
    shape = _shape_of(_cube(10) + _cube(10, at=(20, 0, 0)))
    monkeypatch.setattr(part_ifc, "MAX_SHELLS", 1)
    assert part_ifc._sewn_solid(shape, _with_looks(part_ifc, shape), 1e-3) is None


@pytest.mark.cad
def test_faces_that_do_not_close_are_left_as_they_came(part_ifc, tmp_path):
    # A box with no lid bounds nothing: its faces are what the part is, as before.
    shape, _, _, _ = part_ifc.read(_faces_file(tmp_path, "open", [_cube(10)[:5]], faceted=False))
    solids, loose = _solids_and_loose_faces(shape)
    assert solids == [] and loose == 5


@pytest.mark.cad
def test_the_part_type_answers_with_what_it_read_and_says_what_it_could_not(part_ifc):
    valve = part_ifc.run({"path": os.path.join(DATA, "valve.ifc")})
    assert set(valve) == {"shape", "sections", "cmf", "ports"}
    column = part_ifc.run({"path": os.path.join(DATA, "building.ifc"), "parameters": {"element": "Column 1"}})
    assert set(column) == {"shape", "sections", "cmf"}
    missing = part_ifc.run({"path": os.path.join(DATA, "piping.ifc"), "parameters": {"element": "Tee"}})
    assert missing == {"exception": "piping.ifc: no element has the GlobalId or the name 'Tee'"}


@pytest.mark.cad
def test_an_element_that_cannot_be_built_is_left_out_and_said(part_ifc, monkeypatch, capsys):
    import ifcopenshell.geom

    create_shape = ifcopenshell.geom.create_shape

    def but_pipe_b(settings, element):
        if element.Name == "Pipe B":
            raise RuntimeError("no geometry")
        return create_shape(settings, element)

    whole = _volume(part_ifc.read(os.path.join(DATA, "piping.ifc"))[0])
    pipe_b = _volume(part_ifc.read(os.path.join(DATA, "piping.ifc"), element="Pipe B")[0])
    monkeypatch.setattr(ifcopenshell.geom, "create_shape", but_pipe_b)
    shape, _, sections, ports = part_ifc.read(os.path.join(DATA, "piping.ifc"))
    assert "ifc: 1 element(s) could not be built: Pipe_B (no geometry)" in capsys.readouterr().err
    # Left out of the shape - it alone, and what is built after it is kept -
    # and still described: it is in the file.
    assert _volume(shape) == pytest.approx(whole - pipe_b, rel=1e-9)
    assert sections["IfcElements"]["Count"] == 4 and "Pipe_B/Inlet" in ports

    def nothing(*_args):
        raise RuntimeError("no geometry")

    monkeypatch.setattr(ifcopenshell.geom, "create_shape", nothing)
    assert part_ifc.run({"path": os.path.join(DATA, "piping.ifc")}) == {
        "exception": "piping.ifc: no element could be built"
    }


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
    # As the file states them, turned to face into the valve.
    assert _faces_in(
        {name: port["location"] for name, port in ports.items()},
        {"A": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0], "B": [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0]},
    )
    assert {name: port["location"] for name, port in ports.items()} == {
        "A": [[0.0, 0.0, 0.0], [0.0, 0.0, -1.0], 90.0],
        "B": [[0.0, 0.0, 150.0], [0.0, 1.0, 0.0], 180.0],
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
    assert info["UndeclaredPorts"]["B"]["location"] == [[0.0, 0.0, 150.0], [0.0, 1.0, 0.0], 180.0]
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
def test_a_whole_file_is_where_the_file_places_it_in_ifc4_ifc2x3_and_ifc4x3(ctx):
    ifc4, ifc2x3 = _metadata(ctx, ":piping"), _metadata(ctx, ":piping_ifc2x3")
    assert _box(ifc4) == pytest.approx(_box(ifc2x3), abs=1e-3)
    # A header that says plain 'IFC4X3' is read as IFC 4.3 was published.
    ifc4x3 = _metadata(ctx, ":piping_ifc4x3")
    assert _box(ifc4x3) == pytest.approx(_box(ifc4), abs=1e-3)
    assert ifc4x3[shape_envelope.METADATA_SECTIONS]["IFC"]["Schema"] == "IFC4X3"
    assert set(ifc4x3[shape_envelope.METADATA_PORTS]) == set(ifc4[shape_envelope.METADATA_PORTS])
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
    assert _faces_in(
        ports,
        {
            "Inlet": [[0.0, 0.0, 0.0], [0.707107, 0.707107, 0.0], 180.0],
            "Outlet": [[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0],
        },
    )


@pytest.mark.slow
def test_an_ifc_assembly_is_a_part_per_element_placed_where_the_file_places_it(ctx):
    assembly = ctx.get_assembly(":plant")
    asyncio.run(assembly.do_instantiate())
    children = {child.name: child for child in assembly.children}
    assert set(children) == {"Pipe_A", "Elbow", "Pipe_B", "Gate_valve"}
    assert children["Gate_valve"].location.translation == pytest.approx((1100, 603, 0), abs=1e-6)
    # Each part declares the ports its element has, as the file states them.
    valve = children["Gate_valve"].item
    assert _same_packed(valve.config["ports"]["B"], _facing_in([[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0]))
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


def _assy_in(package, name):
    with open(package / name / ("%s.assy" % name), encoding="utf-8") as f:
        return {link["name"]: link for link in yaml.safe_load(f)["links"]}


def _reader(monkeypatch, answer):
    """Every reader run in this process, answering what 'answer(request)' answers, as the sandbox hands it back."""
    from partcad import assembly_factory_imported

    async def run(_ctx, impl, request, noun=None):
        assert impl.format_name == "ifc"
        return dict(answer(dict(request)), success=True)

    monkeypatch.setattr(assembly_factory_imported, "run_reader_async", run)


@pytest.fixture
def reads_here(monkeypatch, import_ifc):
    """The 'ifc' reader, run in this process rather than in its sandbox."""
    _reader(monkeypatch, lambda request: import_ifc.process(None, request))


def test_pc_import_assembly_places_what_the_reader_read_and_says_what_it_left_out(
    package, reads_here, sibling, monkeypatch, caplog
):
    from partcad.actions.assembly import import_assy_action

    write_element = sibling.write_element

    def but_pipe_b(model, element, path):
        if element.Name == "Pipe B":
            raise RuntimeError("no room")
        return write_element(model, element, path)

    monkeypatch.setattr(sibling, "write_element", but_pipe_b)
    project = pc.Context(str(package)).get_project("//")
    assert import_assy_action(project, "ifc", os.path.join(DATA, "piping.ifc"), {}) == "piping/piping"
    assert "piping.ifc: the element 'Pipe_B' (" in caplog.text
    links = _assy_in(package, "piping")
    assert list(links) == ["Pipe_A", "Elbow", "Gate_valve"]
    assert links["Elbow"]["connectPorts"] == {"with": "Inlet", "name": "Pipe_A", "to": "Outlet"}
    # What the valve was connected to is not there: it is where the file places it.
    assert links["Gate_valve"]["location"] == [[1100.0, 603.0, 0.0], [-1.0, 0.0, 0.0], 90.0]
    assert "piping/Pipe_B" not in _declared_in(package)["parts"]


@pytest.mark.cad
def test_pc_import_assembly_declares_a_part_per_body_of_an_element_and_the_element_as_well(
    package, reads_here, tmp_path
):
    """What an 'ifc' assembly of the file makes, the import declares: nothing of the element is left out."""
    from partcad.actions.assembly import import_assy_action

    (tmp_path / "made").mkdir()
    source = package / "plant.ifc"
    shutil.copy(_faces_file(tmp_path / "made", "pair", PAIR, faceted=False), source)
    project = pc.Context(str(package)).get_project("//")
    assert import_assy_action(project, "ifc", str(source), {}) == "plant/plant"
    (element,) = _assy_in(package, "plant").values()
    assert element["type"] == "assembly"
    bodies = [link["part"] for link in element["links"]]
    assert bodies == ["plant/%s_solid1" % element["name"], "plant/%s_solid2" % element["name"]]
    parts = _declared_in(package)["parts"]
    for index, name in enumerate(bodies, start=1):
        assert parts[name]["type"] == "ifc" and parts[name]["parameters"] == {"body": {"type": "int", "default": index}}
    # The element, whole, is a part of the package too.
    whole = parts["plant/%s" % element["name"]]
    assert whole["type"] == "ifc" and "parameters" not in whole


def test_pc_import_assembly_keeps_where_the_file_places_an_element_of_several_bodies(package, monkeypatch):
    """The bodies are at the element's origin; the element is where the file places it, and stays there."""
    from partcad.actions.assembly import import_assy_action

    placed = [[100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 90.0]
    origin = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]

    def answer(request):
        part_file = os.path.join(request["output_folder"], "hanger.ifc")
        shutil.copy(os.path.join(DATA, "valve.ifc"), part_file)
        whole = {"part_file": part_file, "part_type": "ifc", "part_desc": "IfcBuildingElementProxy: hanger"}
        bodies = [
            dict(
                whole,
                type="part",
                name="hanger_solid%d" % index,
                location=origin,
                part_parameters={"body": {"type": "int", "default": index}},
            )
            for index in (1, 2)
        ]
        group = dict(whole, type="assembly", name="hanger", location=placed, links=bodies)
        return {"root": {"type": "assembly", "name": "plant", "links": [group]}, "connections": []}

    _reader(monkeypatch, answer)
    source = package / "plant.ifc"
    shutil.copy(os.path.join(DATA, "piping.ifc"), source)
    project = pc.Context(str(package)).get_project("//")
    assert import_assy_action(project, "ifc", str(source), {}) == "plant/plant"
    hanger = _assy_in(package, "plant")["hanger"]
    assert hanger["type"] == "assembly" and hanger["location"] == placed
    assert [link["location"] for link in hanger["links"]] == [origin, origin]


@pytest.mark.cad
def test_a_file_of_one_element_of_several_bodies_is_imported_as_that_element(package, reads_here, tmp_path):
    """The element has the assembly's name, which it keeps: the assembly is the element."""
    from partcad.actions.assembly import import_assy_action

    (tmp_path / "made").mkdir()
    source = package / "pair.ifc"
    shutil.copy(_faces_file(tmp_path / "made", "pair", PAIR, faceted=False), source)
    project = pc.Context(str(package)).get_project("//")
    assert import_assy_action(project, "ifc", str(source), {}) == "pair/pair"
    (element,) = _assy_in(package, "pair").values()
    assert [link["part"] for link in element["links"]] == ["pair/pair_solid1", "pair/pair_solid2"]
    parts = _declared_in(package)["parts"]
    assert sorted(parts) == ["pair/pair_solid1", "pair/pair_solid2"]


def test_pc_import_assembly_states_a_loop_s_further_joint_and_says_what_it_cannot_connect(package, monkeypatch, caplog):
    """Three parts in a loop, and a fourth whose port does not face the one the file connects it to."""
    from partcad.actions.assembly import import_assy_action

    a, b, c = Location(), Location((100, 0, 0), (0, 0, 1), 90), Location((0, 100, 0), (0, 0, 1), 180)
    joints = [
        Location((50, 0, 0), (0, 1, 0), 90),
        Location((50, 50, 0), (1, 0, 0), 45),
        Location((0, 50, 0), (1, 0, 0), 90),
    ]
    links = [
        _link("a", a, {"ab": joints[0], "ca": joints[2] * _flip(), "ad": Location((0, 0, -10), (0, 0, 1), 0)}),
        _link("b", b, {"ab": joints[0] * _flip(), "bc": joints[1]}),
        _link("c", c, {"bc": joints[1] * _flip(), "ca": joints[2]}),
        _link("d", Location((0, 0, -50), (0, 0, 1), 0), {"da": Location((0, 0, -10), (0, 0, 1), 0)}),
    ]

    def answer(request):
        for link in links:
            link.update(
                type="part", part_type="ifc", part_file=os.path.join(request["output_folder"], link["name"] + ".ifc")
            )
            shutil.copy(os.path.join(DATA, "valve.ifc"), link["part_file"])
        return {
            "root": {"type": "assembly", "name": "loop", "links": links},
            "connections": [
                _connection("a", "ab", "b", "ab"),
                _connection("b", "bc", "c", "bc"),
                _connection("c", "ca", "a", "ca"),
                _connection("a", "ad", "d", "da"),
            ],
        }

    _reader(monkeypatch, answer)
    source = package / "loop.ifc"
    shutil.copy(os.path.join(DATA, "piping.ifc"), source)
    project = pc.Context(str(package)).get_project("//")
    assert import_assy_action(project, "ifc", str(source), {}) == "loop/loop"
    assy = _assy_in(package, "loop")
    connect = assy["c"]["connectPorts"]
    assert (connect["with"], connect["name"], connect["to"]) == ("ca", "a", "ca")
    assert assy["c"]["alsoConnectPorts"] == [{"with": "bc", "name": "b", "to": "bc"}]
    assert "location" in assy["d"] and "connectPorts" not in assy["d"]
    assert "loop: 'da' of 'd' and 'ad' of 'a', which the file connects, do not face each other" in caplog.text


def test_an_assembly_is_read_by_ports_only_in_a_format_an_import_section_declares(package):
    from partcad.actions.assembly.import_assy import _read_port_connected

    project = pc.Context(str(package)).get_project("//")
    with pytest.raises(ValueError, match="No 'import:' section declares the 'nope' format"):
        _read_port_connected(project, "nope", os.path.join(DATA, "piping.ifc"), str(package))


def test_pc_import_part_reads_the_ports_of_one_element_in_its_frame(package, reads_here):
    from partcad.actions.part.import_part import file_ports

    project = pc.Context(str(package)).get_project("//")
    assert _faces_in(
        file_ports(project, "ifc", os.path.join(DATA, "piping.ifc"), "Elbow"),
        {
            "Inlet": [[0.0, 0.0, 0.0], [0.707107, 0.707107, 0.0], 180.0],
            "Outlet": [[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0],
        },
    )


def test_a_file_whose_ports_cannot_be_read_is_imported_without_them(package, monkeypatch, caplog):
    from partcad.actions.part.import_part import file_ports

    def fails(_request):
        raise RuntimeError("the sandbox is gone")

    _reader(monkeypatch, fails)
    project = pc.Context(str(package)).get_project("//")
    assert file_ports(project, "ifc", os.path.join(DATA, "valve.ifc")) == {}
    assert "The ports 'valve.ifc' defines could not be read, and are not declared: the sandbox is gone" in caplog.text


def test_a_reader_that_does_not_say_plainly_that_it_states_ports_is_not_asked_for_them(package, monkeypatch):
    import types

    from partcad import output
    from partcad.actions.part.import_part import file_ports

    # Recorded rather than refused: 'file_ports' says, and carries on past, what a reader raises.
    asked = []
    _reader(monkeypatch, lambda request: asked.append(request) or {"root": {"ports": {"A": [[0, 0, 0], [0, 0, 1], 0]}}})
    unsure = types.SimpleNamespace(config={output.PART_PORTS_KEY: "sometimes"})
    monkeypatch.setattr(output, "import_declaration", lambda *_args: unsure)
    project = pc.Context(str(package)).get_project("//")
    assert file_ports(project, "ifc", os.path.join(DATA, "valve.ifc")) == {}
    assert asked == []


def test_a_reader_that_dies_is_said_to_have_failed(package, monkeypatch, caplog):
    from partcad import output
    from partcad.assembly_factory_imported import run_reader_async

    class Dies:
        def get_session(self, _name):
            return None

        async def prepare_for_package(self, _project, session=None):
            pass

        async def ensure_async(self, _requirement, session=None):
            pass

        async def run_async(self, _command, _stdin, session=None, **_kwargs):
            return 3, "", ""

    ctx = pc.Context(str(package))
    impl = output.import_declaration(ctx, ctx.get_project("//"), "ifc")
    monkeypatch.setattr(ctx, "get_python_runtime", lambda **_kwargs: Dies())
    request = {"source_file": os.path.join(DATA, "valve.ifc"), "base_dir": DATA, "output_folder": str(package)}
    with pytest.raises(Exception, match="reading the model failed"):
        asyncio.run(run_reader_async(ctx, impl, request))
    assert "reading the model failed" in caplog.text


@pytest.mark.slow
def test_pc_import_part_declares_the_ports_the_file_defines(package):
    from partcad.actions.part import import_part_action

    project = pc.Context(str(package)).get_project("//")
    import_part_action(project, "ifc", "valve", os.path.join(DATA, "valve.ifc"))
    valve = _declared_in(package)["parts"]["valve"]
    assert valve["type"] == "ifc"
    assert _faces_in(
        valve["ports"],
        {
            "A": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0],
            "B": [[0.0, 0.0, 150.0], [0.0, 0.0, 1.0], 90.0],
        },
    )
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
    assert _same_packed(elbow["ports"]["Outlet"], _facing_in([[100.0, 0.0, 100.0], [0.707107, 0.0, 0.707107], 180.0]))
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
@pytest.mark.parametrize("name", ["piping.ifc", "piping-ifc2x3.ifc", "piping-ifc4x3.ifc"])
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
    # quarter turn about the bend's; the valve is 3 mm on, past a gasket: a
    # positive 'moveZ', a gap, as the ports face into their parts.
    assert links["Elbow"]["connectPorts"] == {"with": "Inlet", "name": "Pipe_A", "to": "Outlet"}
    assert links["Pipe_B"]["connectPorts"] == {
        "with": "Inlet",
        "name": "Elbow",
        "to": "Outlet",
        "toParams": {"turnZ": -90.0},
    }
    assert links["Gate_valve"]["connectPorts"] == {
        "with": "A",
        "name": "Pipe_B",
        "to": "Outlet",
        "toParams": {"moveZ": 3.0},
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
