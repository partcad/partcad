#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for 'map:' - the ports and interfaces an assembly externalizes.

Where a port ends up is 'geom.Location' algebra over the declaration and over
where the assembly put its children, so none of this builds geometry and none of
it needs a CAD kernel: the assemblies are walked, not made.
"""

import asyncio
from unittest import mock

import pytest

import partcad as pc
from partcad import shape_ports
from partcad.geom import Location

PACKAGE = "tests/partcad/unit/data/assembly_ports/partcad.yaml"


def _assembly(name):
    """One assembly of the test package, with its 'map:' resolved."""
    ctx = pc.init(PACKAGE)
    assembly = ctx._get_assembly(":" + name)
    asyncio.run(shape_ports.prepare_async(assembly, ctx))
    return ctx, assembly


def _ports(assembly):
    return {name: port for name, port in assembly.with_ports.get_ports().items()}


def _at(assembly, port_name):
    """Where one of an assembly's ports is, as a translation."""
    from partcad.interface import port_location

    return tuple(port_location(_ports(assembly)[port_name]).translation)


def test_a_mapped_port_is_a_port_of_the_assembly():
    """[node, port]: the child's port, under a name the assembly chose."""
    _, mount = _assembly("mount")
    assert "hold" in _ports(mount)
    # The lower plate is at the origin, and its 'handle' is 5mm above it.
    assert _at(mount, "hold") == pytest.approx((0.0, 0.0, 5.0))


def test_a_mapped_port_moves_with_the_node_that_carries_it():
    """The whole point: the port is where the assembly put the thing it is on."""
    _, mount = _assembly("mount")
    # The upper plate is 20mm up, and its TL hole is at (-10, 10) on it.
    assert _at(mount, "top-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))
    assert _at(mount, "bottom-thru-m3") == pytest.approx((10.0, 10.0, 0.0))


def test_a_mapped_instance_keeps_the_interface_and_takes_a_new_name():
    """[node, interface, instance]: an interface is a contract, an instance is a place."""
    _, mount = _assembly("mount")
    interfaces = mount.with_ports.get_interfaces()
    assert "//:m3-thru" in interfaces
    # Two instances of one interface are two instances of it, not two of it.
    assert sorted(interfaces["//:m3-thru"].keys()) == ["bottom", "top"]
    # The ports are named the way an 'implements:' would have named them.
    assert interfaces["//:m3-thru"]["top"] == {"thru-m3": "top-thru-m3"}


def test_an_implements_may_place_an_interface_at_a_mapped_port():
    """Which is why the map is resolved before 'ports:' and 'implements:'."""
    _, mount = _assembly("mount")
    assert _at(mount, "held-grip") == _at(mount, "hold")
    assert list(mount.with_ports.get_interfaces()["//:grip"].keys()) == ["held"]


def test_an_assembly_that_externalizes_nothing_has_no_ports():
    """The same ASSY file, declared without a 'map:': what is inside it is its own business."""
    _, opaque = _assembly("mount_opaque")
    assert _ports(opaque) == {}
    assert opaque.with_ports.get_interfaces() == {}


def test_a_boundary_is_crossed_one_object_at_a_time():
    """An assembly maps what a sub-assembly externalized, not what is inside it."""
    _, column = _assembly("column")
    assert _at(column, "grab") == pytest.approx((0.0, 0.0, 5.0))
    assert _at(column, "anchor-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))
    assert list(column.with_ports.get_interfaces()["//:m3-thru"].keys()) == ["anchor"]


def test_a_map_may_be_written_in_terms_of_the_assembly_s_parameters():
    """An assembly parametrized by what it holds names its nodes after them."""
    ctx = pc.init(PACKAGE)
    for which, height in (("lower", 5.0), ("upper", 25.0)):
        assembly = ctx._get_assembly(":parametric", {"which": which})
        asyncio.run(shape_ports.prepare_async(assembly, ctx))
        assert _at(assembly, "chosen") == pytest.approx((0.0, 0.0, height))


def test_a_node_inside_a_container_is_reached_through_it():
    """A named 'links:' group is a path element; an anonymous one is not."""
    _, grouped = _assembly("grouped")
    assert _at(grouped, "inner") == pytest.approx((1.0, 2.0, 8.0))
    assert _at(grouped, "unnamed") == pytest.approx((0.0, 0.0, 12.0))


def test_the_nodes_a_map_may_name_are_the_assembly_file_s_own():
    """By node name, not by part name: an assembly places one part many times."""
    from partcad import assembly_ports

    ctx, mount = _assembly("mount")
    nodes = assembly_ports.node_index(mount)
    assert sorted(nodes.keys()) == ["lower", "upper"]
    # Both nodes are the same part, in two places.
    assert nodes["lower"][0] is nodes["upper"][0]
    assert tuple(nodes["upper"][1].translation) == pytest.approx((0.0, 0.0, 20.0))


def test_every_way_of_getting_it_wrong_is_reported_rather_than_raised(monkeypatch):
    """One unusable entry costs the user that port, not the assembly."""
    from partcad import logging as pc_logging

    errors = []
    monkeypatch.setattr(
        pc_logging, "error", lambda *args: errors.append(args[0] % args[1:] if len(args) > 1 else args[0])
    )

    _, broken = _assembly("broken")
    assert _ports(broken) == {}

    reported = "\n".join(errors)
    assert "there is no node 'nowhere'" in reported
    assert "has no port called 'nowhere'" in reported
    # Naming an interface where a port belongs says which of the two forms to use.
    assert "rather than a port of it" in reported
    assert "does not implement 'nowhere'" in reported
    assert "has no instance 'nowhere'" in reported
    assert "must be a list" in reported


def test_a_port_with_no_location_is_at_the_origin_of_what_declares_it():
    """None is not a place. A connection made through such a port used to raise."""
    from partcad.interface import port_location

    ctx = pc.init(PACKAGE)
    plate = ctx.get_part(":plate")
    declared = plate.with_ports.get_ports()["origin"]
    assert declared.location is None
    assert port_location(declared).as_packed() == Location().as_packed()

    connected = ctx._get_assembly(":connect_origin")
    asyncio.run(connected.do_instantiate())
    placed = {child.name: child for child in connected.connected_children() if child.name}
    assert sorted(placed.keys()) == ["base", "pin"]
    assert tuple(placed["pin"].location.translation) == pytest.approx((0.0, 0.0, 0.0), abs=1e-9)


def test_something_can_be_connected_to_what_an_assembly_externalizes():
    """The point of all of it: an assembly connects the way a part does.

    The instance the mount externalized is an instance of 'm3-thru' like any
    other, so the screw mates with it - by mating alone, with neither end of the
    connection naming a port.
    """
    ctx = pc.init(PACKAGE)
    bolted = ctx._get_assembly(":bolted")
    asyncio.run(bolted.do_instantiate())

    placed = {child.name: child for child in bolted.connected_children() if child.name}
    assert tuple(placed["pin"].location.translation) == pytest.approx((-10.0, 10.0, 20.0))

    connection = placed["pin"].connection
    assert connection["to_interface"] == "//:m3-thru"
    assert connection["to_port"] == "top-thru-m3"


def test_a_mapped_port_counts_as_a_port_of_its_own():
    """An object that implements one interface *and* carries a loose port is not
    unambiguous, and a mapped port is a loose port."""
    ctx = pc.init(PACKAGE)
    plate = ctx.get_part(":plate")
    assert plate.with_ports.has_loose_ports()

    _, column = _assembly("column")
    # 'column' maps one port and one interface instance, and declares neither.
    assert "ports" not in column.with_ports.config
    assert column.with_ports.has_loose_ports()

    _, opaque = _assembly("mount_opaque")
    assert not opaque.with_ports.has_loose_ports()


def test_pc_info_reports_a_port_that_has_no_boundary_sketch():
    """A port may be a frame and nothing else, and saying so must not raise."""
    ctx = pc.init(PACKAGE)
    plate = ctx.get_part(":plate")
    reported = plate.with_ports.info()["ports"]
    assert reported["origin"] == {"location": Location().as_packed()}
    # Plain data, not a Location: this travels to a client over JSON-RPC.
    assert reported["TL-thru-m3"]["location"] == [[-10.0, 10.0, 0.0], [0.0, 0.0, 1.0], 0.0]
    assert reported["TL-thru-m3"]["sketch"] == "//:m3-boundary"


def test_an_assembly_is_taken_at_its_word_unless_asked_otherwise():
    """The enumeration stops at the boundary: that is what externalizing means."""
    ctx, mount = _assembly("mount")

    own = {record.name for record in asyncio.run(shape_ports.ports_async(mount, ctx))}
    assert own == {"hold", "top-thru-m3", "bottom-thru-m3", "held-grip"}

    deep = {record.name for record in asyncio.run(shape_ports.ports_async(mount, ctx, deep=True))}
    assert own < deep
    # Named by the node that holds them, and moved by where the assembly put it.
    assert "upper:TL-thru-m3" in deep
    inside = [record for record in asyncio.run(shape_ports.ports_async(mount, ctx, deep=True))]
    upper = [record for record in inside if record.name == "upper:TL-thru-m3"][0]
    assert tuple(upper.location.translation) == pytest.approx((-10.0, 10.0, 20.0))


def test_searching_by_interface_finds_what_declares_it_and_what_maps_it():
    """Read from the declarations: nothing is instantiated to answer this."""
    from partcad.actions.shape import search_assemblies, search_parts

    ctx = pc.init(PACKAGE)
    package = "//"

    # A part is found by what it implements, and by an interface its 'map:'
    # names (the long form states it, even in an entry that is otherwise wrong).
    parts = [part.name for part in search_parts(ctx, package, False, "", "m3-thru")]
    assert sorted(parts) == ["broken-plate", "named-plate", "plate"]

    # The abstract interface a family derives from is exactly what a search is
    # written against, so the closure is walked upwards.
    parts = [part.name for part in search_parts(ctx, package, False, "", "m3")]
    assert sorted(parts) == ["broken-plate", "named-plate", "plate", "screw"]

    # An assembly is found by what its 'map:' externalizes, without resolving it.
    assemblies = [assembly.name for assembly in search_assemblies(ctx, package, False, "", "m3-thru")]
    assert sorted(assemblies) == ["broken", "column", "mount", "mount-renamed"]

    # And the keyword still applies on top of it.
    assert [part.name for part in search_parts(ctx, package, False, "screw", "m3")] == ["screw"]
    assert search_parts(ctx, package, False, "", "//:nothing-like-this") == []


def test_the_search_index_is_built_once_and_not_before_it_is_asked_for():
    """'pc list' must not pay for an index it never reads."""
    from partcad.actions.shape import search_parts

    ctx = pc.init(PACKAGE)
    project = ctx.get_project("//")
    # A context is shared between the tests in this process, so start from what
    # a package that nobody has searched yet looks like.
    project.interface_indexes.clear()

    # What 'pc list parts' reads, and all it reads. Sorted: the dictionary is in
    # the order the parts were created, and a test before this one in the same
    # process may have looked one of them up by name -- which creates it first.
    assert sorted(part.name for part in project.parts.values()) == [
        "broken-plate",
        "named-plate",
        "plate",
        "raised-plate",
        "relabelled-plate",
        "scaled-plate",
        "screw",
    ]
    assert project.interface_indexes == {}

    search_parts(ctx, "//", False, "", "m3-thru")
    assert "part" in project.interface_indexes
    first = project.interface_indexes["part"]
    search_parts(ctx, "//", False, "", "m3")
    assert project.interface_indexes["part"] is first


def test_a_port_inside_an_assembly_is_named_by_every_level_above_it():
    """The node path, container levels included, then the port.

    It used to skip the containers an ASSY file embeds, on the grounds that
    nothing could name one - and that made two ports in two such containers the
    same address. Every link has a name now ('Assembly.link_name'), so the path
    is the path, and it is the same path the viewer shows as rows and the same
    string 'pc render --port' takes.
    """
    ctx = pc.init(PACKAGE)
    grouped = ctx._get_assembly(":grouped")
    records = asyncio.run(shape_ports.ports_async(grouped, ctx, deep=True))
    names = {record.name for record in records}

    assert "frame:plate:handle" in names
    # The second 'links:' names itself nothing, so it is 'link#2' - and the two
    # plates' ports are told apart rather than sharing one address.
    assert "link#2:loose:handle" in names


# --- a map of what the object has of its own --------------------------------


def _part(name):
    """One part of the test package, with its 'map:' resolved."""
    ctx = pc.init(PACKAGE)
    part = ctx.get_part(":" + name)
    asyncio.run(shape_ports.prepare_async(part, ctx))
    return ctx, part


def _frame(shape, port_name):
    from partcad.interface import port_location

    return port_location(_ports(shape)[port_name])


def test_an_enrich_maps_a_port_of_what_it_points_at():
    """[port]: no node, so the port is the object's own - its source's, for an enrich."""
    _, plate = _part("named-plate")
    assert _at(plate, "lift") == pytest.approx((0.0, 0.0, 5.0))


def test_an_enrich_with_a_map_keeps_the_ports_of_what_it_points_at():
    """The names it maps are added to the ones it has, not put in their place."""
    _, plate = _part("named-plate")
    ports = _ports(plate)
    for name in ("handle", "origin", "TL-thru-m3", "TR-thru-m3", "lift", "raised"):
        assert name in ports
    assert sorted(plate.with_ports.get_interfaces()["//:m3-thru"].keys()) == ["TL", "TR", "corner"]


def test_a_mapped_port_may_be_moved_and_turned_in_its_own_frame():
    """The moves, then the turns, in the frame of what is named."""
    _, plate = _part("named-plate")
    raised = _frame(plate, "raised")
    assert tuple(raised.translation) == pytest.approx((0.0, 0.0, 7.0))
    # Turned a quarter turn about its own Z: its X is where its Y was.
    assert tuple(raised.rotate_vector((1.0, 0.0, 0.0))) == pytest.approx((0.0, 1.0, 0.0), abs=1e-9)


def test_an_interface_instance_may_be_mapped_and_moved():
    """A new instance of the same interface, a millimetre beside the old one."""
    _, plate = _part("named-plate")
    assert _at(plate, "corner-thru-m3") == pytest.approx((-11.0, 10.0, 0.0))


def test_mapping_an_instance_does_not_add_it_to_the_source():
    """The interfaces an enrich adopts are its own copies: 'corner' is the
    enrich's instance, not the plate's or that of every other reference to it."""
    ctx, named = _part("named-plate")
    assert "corner" in named.with_ports.get_interfaces()["//:m3-thru"]
    plate = ctx.get_part(":plate")
    asyncio.run(shape_ports.prepare_async(plate, ctx))
    assert sorted(plate.with_ports.get_interfaces()["//:m3-thru"].keys()) == ["TL", "TR"]
    assert "corner-thru-m3" not in plate.with_ports.get_ports()


def test_a_reference_s_offset_moves_what_it_maps_of_its_source():
    _, plate = _part("raised-plate")
    assert _at(plate, "lift") == pytest.approx((0.0, 0.0, 15.0))


def test_a_reference_that_scales_cannot_map_its_source_s_ports(monkeypatch):
    from partcad import logging as pc_logging

    errors = []
    monkeypatch.setattr(
        pc_logging, "error", lambda *args: errors.append(args[0] % args[1:] if len(args) > 1 else args[0])
    )
    _, plate = _part("scaled-plate")
    assert "lift" not in _ports(plate)
    assert any("which it scales" in error for error in errors)


def test_an_object_that_is_no_reference_maps_what_it_declares():
    _, plate = _part("relabelled-plate")
    assert _at(plate, "a") == pytest.approx((1.0, 2.0, 3.0))
    assert _at(plate, "b") == pytest.approx((2.0, 2.0, 3.0))


def test_an_enriched_assembly_maps_what_its_source_externalizes():
    _, mount = _assembly("mount-renamed")
    assert _at(mount, "handle") == pytest.approx((0.0, 0.0, 5.0))
    # The source's 'top' is its upper plate's TL hole, 20mm up.
    assert _at(mount, "shifted-thru-m3") == pytest.approx((-10.0, 10.0, 25.0))


def test_an_enriched_assembly_with_no_map_of_its_own_has_its_source_s_ports():
    """An assembly in a colour of its own - a LEGO wheel - is joined by exactly the ports its source is."""
    _, mount = _assembly("mount-again")
    assert _at(mount, "hold") == pytest.approx((0.0, 0.0, 5.0))
    assert _at(mount, "top-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))


def test_an_enrich_of_an_enrich_has_the_ports_its_first_source_maps():
    """Whichever of the two is prepared first: the ports are worked out on the assembly with the 'map:'."""
    _, again = _assembly("mount-again-again")
    assert _at(again, "hold") == pytest.approx((0.0, 0.0, 5.0))
    assert _at(again, "top-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))


def test_an_assembly_alias_has_the_ports_its_source_maps():
    """An alias is the assembly it points at under another name, joined by the same ports - as a part alias is."""
    _, mount = _assembly("mount-alias")
    assert _at(mount, "hold") == pytest.approx((0.0, 0.0, 5.0))
    assert _at(mount, "top-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))
    assert mount.ports_source.name == "mount"


def test_an_alias_of_an_assembly_alias_has_the_ports_at_the_end_of_the_chain():
    _, mount = _assembly("mount-alias-alias")
    assert _at(mount, "hold") == pytest.approx((0.0, 0.0, 5.0))
    assert _at(mount, "top-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))


def test_an_enrich_of_an_assembly_alias_has_the_ports_behind_the_alias():
    """The alias in the middle used to report no ports at all, and the enrich took that."""
    _, mount = _assembly("mount-alias-again")
    assert _at(mount, "hold") == pytest.approx((0.0, 0.0, 5.0))
    assert _at(mount, "top-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))


def test_an_assembly_alias_s_ports_whichever_is_asked_first():
    """Its preparation or its ports: the answer is the same, and the alias's preparation does not walk the mount."""
    import os

    ctx = pc.Context(os.path.dirname(PACKAGE), user_config=pc.UserConfig())
    alias = ctx._get_assembly(":mount-alias")
    asyncio.run(alias.prepare_async())
    assert alias.ports_source.name == "mount"
    assert not alias.ports_source.with_ports.map_resolved()

    asyncio.run(shape_ports.prepare_async(alias, ctx))
    assert _at(alias, "hold") == pytest.approx((0.0, 0.0, 5.0))


def test_an_assembly_alias_with_ports_of_its_own_is_joined_by_those():
    _, mount = _assembly("mount-alias-own-port")
    assert _at(mount, "own") == pytest.approx((0.0, 0.0, 9.0))
    assert "hold" not in _ports(mount)
    assert getattr(mount, "ports_source", None) is None


def test_two_variants_asking_for_one_source_s_ports_at_once_resolve_its_map_once():
    """Built side by side, two colours of one assembly ask for its 'map:' together: one resolves it, the other waits.

    Two 'Map' actions open under one key is what 'tests/conftest.py' fails a
    test for (see 'docs/notes/core/concurrency.md'); the count says so here as well.
    """
    import os

    # A context of its own: 'pc.init' hands back the one another test in this
    # worker may have resolved the map in already.
    ctx = pc.Context(os.path.dirname(PACKAGE), user_config=pc.UserConfig())
    variants = [ctx._get_assembly(":mount-again"), ctx._get_assembly(":mount-again-again")]
    opened = []
    enter = pc.logging.Action.__enter__

    def counting(self):
        if self.op == "Map":
            opened.append(self.item)
        return enter(self)

    async def both():
        await asyncio.gather(*(shape_ports.prepare_async(variant, ctx) for variant in variants))

    with mock.patch.object(pc.logging.Action, "__enter__", counting):
        asyncio.run(both())

    assert opened == ["mount"]
    for variant in variants:
        assert _at(variant, "hold") == pytest.approx((0.0, 0.0, 5.0))


def test_an_enriched_assembly_with_ports_of_its_own_is_joined_by_those():
    _, mount = _assembly("mount-own-port")
    assert _at(mount, "own") == pytest.approx((0.0, 0.0, 9.0))
    assert "hold" not in _ports(mount)
    assert getattr(mount, "ports_source", None) is None


def test_an_enriched_assembly_that_moves_its_source_is_not_joined_by_the_source_s_ports():
    """Its source's ports are where the source is; it is moved 30mm up, and would be connected 30mm off."""
    _, mount = _assembly("mount-moved")
    assert "hold" not in _ports(mount)
    assert getattr(mount, "ports_source", None) is None


def test_an_enriched_assembly_s_ports_follow_an_override_that_arrived_after_loading():
    """The user's override says which instance it is, whether its ports or its preparation is asked for first."""
    import os

    caller = pc.UserConfig()
    ctx = pc.Context(os.path.dirname(PACKAGE), user_config=caller)
    assembly = ctx._get_assembly(":parametric-again")
    caller.parameter_config["//:parametric-again"] = {"which": "upper"}

    asyncio.run(shape_ports.prepare_async(assembly, ctx))
    assert assembly.ports_source.name.endswith("which=upper")
    # The upper plate's 'handle': 5mm above a plate 20mm up.
    assert _at(assembly, "chosen") == pytest.approx((0.0, 0.0, 25.0))


def test_preparing_an_enriched_assembly_does_not_walk_its_source(monkeypatch):
    """Its ports are its source's, worked out when asked for and not while it is prepared.

    A preparation is what every reader of the object's cache key waits for, and
    walking the source builds it: a LEGO shortcut in a colour of its own kept
    every other reader waiting past the minute they may, and they failed.
    """
    from partcad import assembly_ports

    walked = []
    resolve = assembly_ports.resolve_async

    async def recording(shape, ctx):
        walked.append(shape.name)
        await resolve(shape, ctx)

    monkeypatch.setattr(assembly_ports, "resolve_async", recording)

    ctx = pc.init(PACKAGE)
    mount = ctx._get_assembly(":mount-again")
    asyncio.run(mount.prepare_async(wait=True))
    assert walked == []
    assert mount.ports_source is not None
    assert mount.with_ports is mount.ports_source.with_ports

    asyncio.run(shape_ports.prepare_async(mount, ctx))
    assert mount.with_ports.map_resolved()
    assert _at(mount, "hold") == pytest.approx((0.0, 0.0, 5.0))


def test_an_enriched_assembly_s_ports_do_not_wait_for_its_preparation(monkeypatch):
    """Its source is asked for directly: a preparation under way on another thread is not waited for.

    Such a preparation can be stopped behind a lock another thread holds while
    it waits for something this one has, and waiting on it failed the F1
    example's front wheels after a minute.
    """
    from partcad.shape import PreparationInFlight

    ctx = pc.init(PACKAGE)
    mount = ctx._get_assembly(":mount-again")

    async def in_flight(*args, **kwargs):
        raise PreparationInFlight("being prepared elsewhere")

    monkeypatch.setattr(mount, "prepare_async", in_flight)
    asyncio.run(shape_ports.prepare_async(mount, ctx))
    assert _at(mount, "hold") == pytest.approx((0.0, 0.0, 5.0))
    assert _at(mount, "top-thru-m3") == pytest.approx((-10.0, 10.0, 20.0))


def test_a_node_s_port_may_be_externalized_beside_where_it_is():
    _, mount = _assembly("mount-offset")
    assert _at(mount, "beside") == pytest.approx((3.0, 0.0, 5.0))


def test_every_way_of_getting_the_long_form_wrong_is_reported(monkeypatch):
    from partcad import logging as pc_logging

    errors = []
    monkeypatch.setattr(
        pc_logging, "error", lambda *args: errors.append(args[0] % args[1:] if len(args) > 1 else args[0])
    )

    _, plate = _part("broken-plate")
    ports = _ports(plate)
    # What it points at is still there; what it maps is not.
    assert "handle" in ports
    for name in ("neither", "both", "unknown_key", "instance_alone", "not_a_number", "node_on_a_part"):
        assert name not in ports

    reported = "\n".join(errors)
    assert "'neither' must name either a 'port' or an 'interface'" in reported
    assert "'both' must name either a 'port' or an 'interface'" in reported
    assert "'unknown_key' says spin" in reported
    assert "'instance_alone' names an 'instance' of no 'interface'" in reported
    assert "'moveX' must be a number" in reported
    assert "only an assembly has nodes" in reported


def test_something_can_be_connected_through_a_port_an_enrich_mapped():
    """'lift' is the plate's 'handle', 5mm up; mating it to the base's 'handle'
    turns the lid over onto it, which puts the lid's origin 10mm up."""
    ctx = pc.init(PACKAGE)
    joined = ctx._get_assembly(":named_joined")
    asyncio.run(joined.do_instantiate())
    placed = {child.name: child for child in joined.connected_children() if child.name}
    assert tuple(placed["lid"].location.translation) == pytest.approx((0.0, 0.0, 10.0))
    assert placed["lid"].connection["to_port"] == "handle"


def test_a_key_that_is_not_text_is_reported_rather_than_raised(monkeypatch):
    from partcad import assembly_ports
    from partcad import logging as pc_logging

    errors = []
    monkeypatch.setattr(
        pc_logging, "error", lambda *args: errors.append(args[0] % args[1:] if len(args) > 1 else args[0])
    )
    assert assembly_ports.parse_entry("odd", {"port": "handle", 1: 2, "spin": 3}, "here") is None
    assert any("'odd' says 1, spin" in error for error in errors)


def test_a_location_on_an_assembly_declaration_moves_neither_its_ports_nor_a_connection():
    """'location:' is not a key of an assembly's declaration (the schema says so).

    It used to be read anyway: it moved the ports the deep walk draws, and not
    the connections made to them, so a part landed away from the port it was
    connected to.
    """
    from partcad.interface import port_location

    ctx = pc.init("tests/partcad/unit/data/assembly_declared_location/partcad.yaml")
    rig = ctx._get_assembly(":rig")
    asyncio.run(rig.do_instantiate())
    probe = next(child for child in rig.children if child.name == "probe")
    landed = probe.location * port_location(probe.item.with_ports.get_ports()["q"])

    drawn = {
        port.name: port.location.translation
        for port in asyncio.run(shape_ports.ports_async(rig, ctx, deep=True))
        if port.name in ("reactor:well", "reactor:core:p")
    }
    assert set(drawn) == {"reactor:well", "reactor:core:p"}
    for translation in drawn.values():
        assert tuple(translation) == pytest.approx(tuple(landed.translation), abs=1e-6)
    assert ctx._get_assembly(":reactor")._root_location() is None


def test_a_location_on_an_assembly_declaration_is_warned_about(monkeypatch):
    from partcad import logging as pc_logging
    from partcad.assembly import Assembly

    warnings = []
    monkeypatch.setattr(pc_logging, "warning", lambda message, *args: warnings.append(message % args))
    assert Assembly("pkg", {"name": "reactor", "location": [[0, 0, 15], [0, 1, 0], 20]}).location is None
    assert any("reactor: 'location:' is not a key of an assembly's declaration" in w for w in warnings)

    warnings.clear()
    Assembly("pkg", {"name": "reactor"})
    assert warnings == []


def test_the_cache_version_was_moved_for_an_ignored_assembly_location():
    """A tree cached under 17 holds a nested assembly where its 'location:' put it.

    That key is ignored now, and nothing about the declaration that holds it
    changed, so only a new cache version keeps such a tree from being served.
    """
    from partcad import cache_hash

    assert cache_hash.VERSION >= 18
