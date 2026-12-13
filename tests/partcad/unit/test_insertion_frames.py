#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which frame the direction an item goes in along is written in, wherever it is declared.

The 'insertion' check sends each step's direction in the frame of the 'links:'
list the item is in, and the sandbox turns it with everything above that list.
So a connection's push direction and the target port's own Z (the connection's
'direction') have to agree in every place a link can be: at the top of a file,
inside a container turned by its own 'location:', and in a file whose root
'location:' moves everything it holds. A joint's composition has to agree with
the placement the tree is built from too, since travel is worked out from it.
Nothing is built: the parts are basic cuboids, and only instantiated.
"""

import asyncio
import textwrap

import pytest

import partcad as pc
from partcad.geom import Location
from partcad.qual.topology import insertion_plan

PACKAGE = """
parts:
  post:
    type: basic
    cuboid: [20, 20, 20]
    ports:
      # On top, facing down into the post: what goes on it comes in along -Z.
      top: [[0, 0, 10], [1, 0, 0], 180]
  peg:
    type: basic
    cuboid: [10, 10, 10]
    ports:
      tip: [[0, 0, -5], [0, 0, 1], 0]
assemblies:
  top: {type: assy}
  nested: {type: assy}
  rooted: {type: assy}
  sliding: {type: assy}
"""

FILES = {
    "top.assy": """
        links:
          - part: post
          - part: peg
            connectPorts: {with: tip, name: post, to: top}
    """,
    "nested.assy": """
        links:
          - part: post
            name: anchor
          - name: group
            location: [[100, 0, 0], [1, 0, 0], 90]
            links:
              - part: post
              - part: peg
                connectPorts: {with: tip, name: post, to: top}
    """,
    "rooted.assy": """
        location: [[0, 0, 50], [1, 0, 0], 90]
        links:
          - part: post
          - part: peg
            connectPorts: {with: tip, name: post, to: top}
    """,
    "sliding.assy": """
        location: [[0, 0, 50], [1, 0, 0], 90]
        links:
          - part: post
          - part: peg
            connectPorts:
              with: tip
              name: post
              to: top
              joint: slide
              motion:
                type: prismatic
                axis: [1, 0, 0]
                limits: { lower: -4, upper: 3 }
    """,
}


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    for name, text in FILES.items():
        (tmp_path / name).write_text(textwrap.dedent(text))
    return pc.Context(str(tmp_path))


def _connected(ctx, name, path):
    """The child at 'path' (link names joined by '/') of the assembly 'name', instantiated."""
    node = ctx.get_assembly("//:" + name)
    asyncio.run(node.do_instantiate())
    *containers, last = path.split("/")
    for label in containers:
        node = next(child.item for child in node.children if child.name == label)
    return next(child for child in node.children if child.name == last)


def _direction(child):
    return list(child.how.push_direction)


@pytest.mark.parametrize(
    "name, path, expected",
    [
        ("top", "peg", [0.0, 0.0, -1.0]),
        # In the frame of the container's own list: the container's turn is
        # applied by whoever walks down to it, which is the sandbox.
        ("nested", "group/peg", [0.0, 0.0, -1.0]),
        # Moved with everything the file holds: -Z turned a quarter about X.
        ("rooted", "peg", [0.0, 1.0, 0.0]),
    ],
)
def test_the_push_direction_is_the_target_ports_z_in_the_frame_of_its_own_list(ctx, name, path, expected):
    child = _connected(ctx, name, path)
    assert _direction(child) == pytest.approx(expected, abs=1e-9)
    assert list(child.connection["direction"]) == pytest.approx(expected, abs=1e-9)
    assert insertion_plan.travel_direction(child) == pytest.approx(expected, abs=1e-9)


def test_the_step_of_an_item_in_a_container_is_in_the_containers_frame(ctx):
    shape = ctx.get_assembly("//:nested")
    steps, notes, _, _ = asyncio.run(insertion_plan.plan_steps(ctx, shape, {}))
    (step,) = steps
    assert (step["item"], step["frame"], step["target"]) == ("group/peg", "group", "group/post")
    assert step["direction"] == pytest.approx([0.0, 0.0, -1.0], abs=1e-9)
    # The container is placed by coordinates and is not the first of its list.
    assert notes == [insertion_plan.not_checked_by_coordinates("group")]


def test_a_joints_composition_is_the_placement_the_tree_is_built_from(ctx):
    child = _connected(ctx, "sliding", "peg")
    composed = child.composition.location()
    placed = child.location if isinstance(child.location, Location) else Location(child.location)
    assert composed.translation == pytest.approx(placed.translation, abs=1e-9)
    for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        assert composed.rotate_vector(axis) == pytest.approx(placed.rotate_vector(axis), abs=1e-9)


def test_a_slide_in_a_moved_file_is_swept_where_the_file_puts_it(ctx):
    shape = ctx.get_assembly("//:sliding")
    steps, notes, _, _ = asyncio.run(insertion_plan.plan_steps(ctx, shape, {}))
    up, down = [step for step in steps if step["kind"] == "travel"]
    assert (up["values"], down["values"]) == ([0.0, 3.0], [0.0, -4.0])
    # The contact frame's X is the target port's Y (facing is a half turn
    # about X + Y), which is the post's -Y (its port is turned half about X),
    # which the file's quarter turn about X carries to -Z.
    assert up["vector"] == pytest.approx([0.0, 0.0, -3.0], abs=1e-9)
    assert down["vector"] == pytest.approx([0.0, 0.0, 4.0], abs=1e-9)
    assert notes == []
