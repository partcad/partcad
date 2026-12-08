#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A mechanism read from a STEP file, as PartCAD's joints: 'actions/assembly/import_mechanism.py'.

The mapping is held to one thing above all: put through PartCAD's own
connection solver, every link comes out **where the file draws it**, whichever
way round a pair is stated, about whichever axis, at whatever value it is drawn
at. So most of these tests write what 'plan()' returns into a package, build the
assembly's connections - which reads the ASSY files and not any geometry, so
the links hold nothing - and compare. They plan at nine decimals: at the five an
import writes, a pair frame 10 mm off the axis it turns about comes back a few
hundred-thousandths of a millimetre off, which is the import's own rounding.

'test_the_example_imports_as_its_mechanism' then imports the example's STEP
file through the whole of 'pc import assembly'.
"""

import asyncio
import math
import os
from pathlib import Path

import pytest
import yaml

from partcad.actions.assembly import import_assy_action
from partcad.actions.assembly.import_assy import IMPLEMENTS_MARK, LINK_MARK
from partcad.actions.assembly.import_mechanism import plan
from partcad.context import Context
from partcad.geom import Location

EXAMPLES_DIR = Path(__file__).resolve().parents[3] / "examples" / "feature_import"

# Enough decimals that what the solver gets back is what was drawn (see above).
PRECISION = 9

IDENTITY = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]
# A pair frame that is not the assembly's: off the origin, its Z along -Y.
TILTED = [[10.0, 0.0, 0.0], [1.0, 0.0, 0.0], 90.0]


def part(name, occurrence):
    return {"type": "part", "name": name, "part_file": "%s.step" % name, "location": IDENTITY, "occurrence": occurrence}


def tree(*children):
    return {"type": "assembly", "name": "robot", "links": list(children)}


def link(name, occurrence, frame=IDENTITY):
    return {"name": name, "occurrences": [occurrence], "root": False, "frame": frame}


def pair(name, link1, link2, kind, frame1, frame2, axis=(0.0, 0.0, 1.0), limits=None, pitch=None, value=None):
    return {
        "name": name,
        "entity": "TEST",
        "link1": link1,
        "link2": link2,
        "frame1": frame1,
        "frame2": frame2,
        "kind": kind,
        "axis": None if axis is None else list(axis),
        "limits": limits,
        "pitch": pitch,
        "value": value,
        "notes": [],
    }


def mechanism(links, pairs, base="base"):
    return {"name": "robot", "base": base, "warnings": [], "links": links, "pairs": pairs}


def moved(frame, *motions):
    """'frame', then each motion in turn: a packed location."""
    location = Location(frame)
    for motion in motions:
        location = location * Location(motion)
    return [list(v) if isinstance(v, (list, tuple)) else v for v in location.as_packed()]


def turn(degrees, axis=(0.0, 0.0, 1.0)):
    return [[0.0, 0.0, 0.0], list(axis), degrees]


def move(x, y, z):
    return [[x, y, z], [0.0, 0.0, 1.0], 0.0]


def placed(tmp_path, result):
    """Where PartCAD's connection solver puts each link of the planned assembly, and its joints."""
    config = {"interfaces": result.interfaces, "assemblies": {}}
    for obj, _ in result.links:
        path = tmp_path / ("%s.assy" % obj)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump({"links": []}))
        declaration = {"type": "assy"}
        if obj in result.implements:
            declaration["implements"] = result.implements[obj]
        config["assemblies"][obj] = declaration
    (tmp_path / "robot").mkdir(exist_ok=True)
    (tmp_path / "robot" / "robot.assy").write_text(yaml.safe_dump({"links": result.nodes}))
    config["assemblies"]["robot/robot"] = {"type": "assy"}
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(config))

    assembly = Context(str(tmp_path)).get_assembly("robot/robot")
    asyncio.run(assembly.do_instantiate())
    locations = {child.name: child.location for child in assembly.children}
    joints = {joint.name: joint.info(prefix) for prefix, joint in assembly.joints()}
    return locations, joints


def assert_same(one, other, tolerance=1e-6):
    """Two locations, within 'tolerance' millimetres and degrees of each other."""
    translation, _, angle = (Location(other).inverse() * Location(one)).as_packed()
    assert math.dist(translation, (0.0, 0.0, 0.0)) < tolerance, (one, other)
    assert min(abs(angle) % 360.0, 360.0 - abs(angle) % 360.0) < tolerance, (one, other)


def assert_as_drawn(location, tolerance=1e-6):
    assert_same(location, IDENTITY, tolerance)


def two_links(kind, frame1, frame2, reverse=False, **attributes):
    """'base' and 'arm' joined by one pair, the base the ground; stated arm-first when 'reverse'."""
    ends = ("arm", "base") if reverse else ("base", "arm")
    return tree(part("base", 10), part("arm", 11)), mechanism(
        [link("base", 10), link("arm", 11)], [pair("hinge", *ends, kind, frame1, frame2, **attributes)]
    )


def connection(result, name="arm"):
    return next(node for node in result.nodes if node["name"] == name)["connect"]


def test_a_link_is_an_assembly_and_a_pair_a_connection_between_two(tmp_path):
    root, stated = two_links("revolute", TILTED, TILTED, limits=[-45.0, 60.0])
    result = plan(root, stated, "robot", precision=PRECISION)
    assert [obj for obj, _ in result.links] == ["robot/links/base", "robot/links/arm"]
    assert [child["name"] for child in result.links[1][1]["links"]] == ["arm"]
    assert result.unclaimed is None
    assert result.nodes[0] == {"assembly": "robot/links/base", "name": "base", "location": IDENTITY}
    assert connection(result) == {
        "name": "base",
        "to": "robot/pair-socket",
        "toInstance": "hinge",
        "with": "robot/pair-plug",
        "withInstance": "hinge",
        "joint": "hinge",
        "motion": {"type": "revolute", "limits": {"lower": -45.0, "upper": 60.0}},
    }
    assert result.implements == {
        "robot/links/base": {"robot/pair-socket": {"hinge": TILTED}},
        "robot/links/arm": {"robot/pair-plug": {"hinge": TILTED}},
    }
    assert result.warnings == []

    locations, joints = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])
    assert joints["hinge"]["type"] == "revolute"
    assert (joints["hinge"]["parent"], joints["hinge"]["child"]) == ("base", "arm")


def test_a_joint_drawn_off_its_zero_starts_where_it_is_drawn(tmp_path):
    root, stated = two_links("revolute", TILTED, moved(TILTED, turn(30.0)), limits=[-45.0, 60.0])
    result = plan(root, stated, "robot", precision=PRECISION)
    assert connection(result)["toParams"] == {"turnZ": 30.0}
    assert result.warnings == []
    locations, joints = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])
    assert joints["hinge"]["free"][0]["value"] == pytest.approx(30.0)


def test_a_pair_stated_from_the_moving_link_is_turned_round(tmp_path):
    # The arm's frame first: as stated, the base is at +30 from the arm, so the
    # arm is at -30 from the base, and the range turns round with it.
    root, stated = two_links("revolute", TILTED, moved(TILTED, turn(30.0)), reverse=True, limits=[-45.0, 60.0])
    result = plan(root, stated, "robot", precision=PRECISION)
    assert connection(result)["toParams"] == {"turnZ": -30.0}
    assert connection(result)["motion"]["limits"] == {"lower": -60.0, "upper": 45.0}
    # As written, at nine decimals.
    assert_same(result.implements["robot/links/base"]["robot/pair-socket"]["hinge"], moved(TILTED, turn(30.0)), 1e-5)
    locations, _ = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])


def test_a_joint_about_another_axis_says_which(tmp_path):
    root, stated = two_links(
        "prismatic", TILTED, moved(TILTED, move(5.0, 0.0, 0.0)), axis=(1.0, 0.0, 0.0), limits=[0.0, 20.0]
    )
    result = plan(root, stated, "robot", precision=PRECISION)
    assert connection(result)["motion"] == {
        "type": "prismatic",
        "axis": [1.0, 0.0, 0.0],
        "limits": {"lower": 0.0, "upper": 20.0},
    }
    assert connection(result)["toParams"] == {"moveX": 5.0}
    locations, joints = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])
    assert joints["hinge"]["free"][0]["axis"] == pytest.approx([1.0, 0.0, 0.0])


def test_a_screw_advances_by_its_pitch(tmp_path):
    # A quarter turn of a 2 mm thread is half a millimetre along it.
    root, stated = two_links("screw", TILTED, moved(TILTED, turn(90.0), move(0.0, 0.0, 0.5)), pitch=2.0)
    result = plan(root, stated, "robot", precision=PRECISION)
    assert connection(result)["how"] == {"threadStep": 2.0}
    # Both, although the move follows the turn: PartCAD places a coupled step
    # at the value it is given and keeps the coupling from there.
    assert connection(result)["toParams"] == {"turnZ": 90.0, "moveZ": 0.5}
    assert result.warnings == []
    locations, _ = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])


def test_a_universal_joint_stated_the_other_way_round_turns_about_x_first(tmp_path):
    root, stated = two_links("universal", TILTED, TILTED, reverse=True)
    result = plan(root, stated, "robot", precision=PRECISION)
    assert connection(result)["motion"] == {"type": "universal"}
    locations, joints = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])
    assert joints["hinge"]["type"] == "universal"


@pytest.mark.parametrize("kind", ["ball", "planar", "cylindrical", "floating"])
def test_every_kind_comes_in_where_it_is_drawn(tmp_path, kind):
    root, stated = two_links(kind, TILTED, TILTED, axis=None if kind in ("ball", "floating") else (0.0, 0.0, 1.0))
    result = plan(root, stated, "robot", precision=PRECISION)
    assert connection(result)["motion"]["type"] == kind
    locations, _ = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])


def test_frames_in_the_coordinates_of_a_placed_occurrence(tmp_path):
    # The arm's pair frame is stated in the coordinates of the occurrence the
    # arm is: 50 mm up and a quarter turn round from the assembly's.
    placement = [[0.0, 0.0, 50.0], [0.0, 0.0, 1.0], 90.0]
    local = moved(Location(placement).inverse().as_packed(), TILTED)
    root, stated = two_links("revolute", TILTED, local)
    stated["links"][1]["frame"] = placement
    result = plan(root, stated, "robot", precision=PRECISION)
    assert result.warnings == []
    assert "toParams" not in connection(result)
    locations, _ = placed(tmp_path, result)
    assert_as_drawn(locations["arm"])


def test_a_rigid_pair_welds_and_says_when_its_frames_disagree():
    root, stated = two_links("fixed", TILTED, moved(TILTED, move(0.0, 1.0, 0.0)), axis=None)
    result = plan(root, stated, "robot", precision=PRECISION)
    assert "joint" not in connection(result) and "motion" not in connection(result)
    assert result.warnings == [
        "The file draws the two frames of the pair 'hinge' 1 mm and 0 degrees from where a fixed pair can put "
        "them: the link is placed as drawn, and moves from there"
    ]


def test_a_pose_outside_the_range_or_off_the_state_is_reported():
    root, stated = two_links("revolute", TILTED, moved(TILTED, turn(30.0)), limits=[0.0, 10.0], value={"turnZ": 5.0})
    result = plan(root, stated, "robot", precision=PRECISION)
    assert result.warnings == [
        "The file draws the pair 'hinge' at turnZ = 30, outside its own range [0, 10]",
        "The file's state puts the pair 'hinge' at turnZ = 5, and draws it at 30; it is placed as drawn",
    ]


def test_a_loop_is_closed_by_no_connection():
    root = tree(part("base", 10), part("arm", 11), part("hand", 12))
    stated = mechanism(
        [link("base", 10), link("arm", 11), link("hand", 12)],
        [
            pair("shoulder", "base", "arm", "revolute", TILTED, TILTED),
            pair("wrist", "arm", "hand", "revolute", TILTED, TILTED),
            pair("brace", "hand", "base", "revolute", TILTED, TILTED),
        ],
    )
    result = plan(root, stated, "robot", precision=PRECISION)
    assert [node.get("connect", {}).get("joint") for node in result.nodes] == [None, "shoulder", "brace"]
    assert result.warnings == [
        "The pair 'wrist' closes a loop: PartCAD places each link once, against one already placed, so it is left out"
    ]


def test_what_no_link_holds_stays_where_it_is_and_names_do_not_collide():
    root = tree(part("base", 10), part("arm", 11), part("arm", 13), part("bolt", 14))
    stated = mechanism(
        [link("base", 10), link("arm", 11), link("ghost", 99)],
        [pair("hinge", "base", "arm", "revolute", TILTED, TILTED)],
    )
    result = plan(root, stated, "robot", precision=PRECISION)
    assert [child["occurrence"] for child in result.unclaimed["links"]] == [13, 14]
    assert [node["name"] for node in result.nodes] == ["base", "arm_2"]
    assert connection(result, "arm_2")["name"] == "base"
    assert result.warnings == ["The link 'ghost' holds no part of the assembly, and is left out"]


def test_names_left_the_same_by_a_files_characters_are_made_unique(tmp_path):
    """'Left arm' and 'Left_arm', and pairs 'a b' and 'a_b', are four objects, not two declared twice."""
    root = tree(part("base", 10), part("Left arm", 11), part("Left_arm", 12))
    ranges = {"turnZ": [-10.0, 10.0], "turnY": [-10.0, 10.0], "turnX": [-10.0, 10.0]}
    pairs = [
        pair("a b", "base", "Left arm", "ball", IDENTITY, IDENTITY),
        pair("a_b", "base", "Left_arm", "ball", TILTED, TILTED),
    ]
    for stated in pairs:
        stated["ranges"] = ranges
    result = plan(
        root, mechanism([link("base", 10), link("Left arm", 11), link("Left_arm", 12)], pairs), "robot", PRECISION
    )
    assert [obj for obj, _ in result.links] == ["robot/links/base", "robot/links/Left_arm", "robot/links/Left_arm_2"]
    assert {"robot/pairs/a_b", "robot/pairs/a_b_2"} <= set(result.interfaces)
    locations, joints = placed(tmp_path, result)
    assert set(joints) == {"a b", "a_b"}
    for name in ("Left arm", "Left_arm"):
        assert_as_drawn(locations[name])


def test_a_mechanism_of_no_pair_is_nothing_to_make():
    result = plan(tree(part("base", 10)), mechanism([link("base", 10)], []), "robot")
    assert result.links == [] and result.nodes == []


def test_a_pair_left_out_declares_no_interface():
    """The moving link holds no part, so the pair is left out: nothing implements a socket or a plug, and none is made."""
    result = plan(
        tree(part("base", 10)),
        mechanism([link("base", 10), link("arm", 11)], [pair("hinge", "base", "arm", "revolute", IDENTITY, IDENTITY)]),
        "robot",
    )
    assert [obj for obj, _ in result.links] == ["robot/links/base"]
    assert result.interfaces == {}


# -- the whole of 'pc import assembly' -----------------------------------------


@pytest.fixture
def project(tmp_path):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump({"parts": {}}))
    return Context(str(tmp_path)).get_project(""), tmp_path


def test_the_example_imports_as_its_mechanism(project):
    """examples/feature_import/Arm.step: what the import writes is what the example holds."""
    project, root = project
    name = import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    assert name == "Arm/arm"

    for written in ("arm.assy", "links/ground.assy", "links/upper_arm.assy", "links/fixed.assy", "links/bolts.assy"):
        assert yaml.safe_load((root / "Arm" / written).read_text()) == yaml.safe_load(
            (EXAMPLES_DIR / "Arm" / written).read_text()
        ), written
        if written.startswith("links/"):
            # What says the import may write over it again.
            for path in (root / "Arm" / written, EXAMPLES_DIR / "Arm" / written):
                assert path.read_text().splitlines()[0] == LINK_MARK, path
                # And which interfaces it declared the link implementing.
                assert path.read_text().splitlines()[1].startswith(IMPLEMENTS_MARK), path

    config = yaml.safe_load((root / "partcad.yaml").read_text())
    example = yaml.safe_load((EXAMPLES_DIR / "partcad.yaml").read_text())
    for kind in ("interfaces", "assemblies"):
        for key, value in config[kind].items():
            if key != "Arm/arm":
                assert value == example[kind][key], key

    assembly = Context(str(root)).get_assembly("Arm/arm")
    asyncio.run(assembly.do_instantiate())
    for child in assembly.children:
        assert_as_drawn(child.location)
    joints = {joint.name: joint for _, joint in assembly.joints()}
    assert set(joints) == {"shoulder", "screw"}
    assert (joints["shoulder"].parent, joints["shoulder"].child) == ("ground", "upper arm")
    (turn,) = joints["shoulder"].free_steps()
    assert (turn.kind, list(turn.axis), turn.value) == ("turn", [0.0, 0.0, 1.0], 0.0)
    # The file's 1.5 rad, to the tenth decimal of a degree.
    assert (turn.lower, turn.upper) == pytest.approx((-math.degrees(1.5), math.degrees(1.5)), abs=1e-9)
    # The bracket's mechanism rides on the arm: its ground is welded to the
    # arm's link, and its pair is a joint from there.
    fixed = next(child for child in assembly.children if child.name == "fixed")
    assert fixed.joint is None and fixed.attached == "upper arm"
    assert (joints["screw"].parent, joints["screw"].child) == ("fixed", "bolts")
    (slide,) = joints["screw"].free_steps()
    assert (slide.kind, list(slide.axis), slide.lower, slide.upper) == ("move", [0.0, 0.0, 1.0], None, None)


# -- the wrapper's descent into a placed sub-assembly ---------------------------


def test_importing_the_file_again_writes_over_what_it_wrote(project):
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    project = Context(str(root)).get_project("")
    assert import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True) == "Arm/arm"


def test_importing_a_changed_file_again_updates_what_it_declares(project):
    """The file names its mechanism otherwise, and bounds the shoulder closer: the descriptions and the range follow."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    text = (EXAMPLES_DIR / "Arm.step").read_text(encoding="latin-1")
    assert text.count(",-1.5,1.5);") == 1
    source = root / "elsewhere" / "Arm.step"
    source.parent.mkdir()
    source.write_text(
        text.replace("MECHANISM_REPRESENTATION('arm'", "MECHANISM_REPRESENTATION('another arm'").replace(
            ",-1.5,1.5);", ",-1.0,1.0);"
        ),
        encoding="latin-1",
    )

    project = Context(str(root)).get_project("")
    assert import_assy_action(project, "step", str(source), {}, replace=True) == "Arm/arm"
    config = yaml.safe_load((root / "partcad.yaml").read_text())
    assert "'another arm'" in config["assemblies"]["Arm/links/ground"]["desc"]
    assert "'another arm'" in config["interfaces"]["Arm/pair-socket"]["desc"]
    links = yaml.safe_load((root / "Arm" / "arm.assy").read_text())["links"]
    shoulder = next(link for link in links if link["name"] == "upper arm")
    assert shoulder["connect"]["motion"]["limits"] == pytest.approx({"lower": -57.2957795131, "upper": 57.2957795131})


def test_importing_a_changed_file_again_updates_the_ranges_of_a_pair_bounded_freedom_by_freedom(project):
    """The shoulder made a cylindrical pair, bounded along and about its axis: its plug declares the two ranges as
    parameters, and a file bounding them closer changes them."""
    project, root = project
    text = (EXAMPLES_DIR / "Arm.step").read_text(encoding="latin-1")
    revolute = "REVOLUTE_PAIR_WITH_RANGE('shoulder',*,'',#279,#286,#296,*,*,*,*,*,*,-1.5,1.5);"
    assert text.count(revolute) == 1

    def cylindrical(move, turn):
        result = text.replace(
            revolute,
            "CYLINDRICAL_PAIR_WITH_RANGE('shoulder',*,'',#279,#286,#296,*,*,*,*,*,*,-%s,%s,-%s,%s);"
            % (move, move, turn, turn),
        )
        for value in ("0.5", "0."):
            pair_value = "REVOLUTE_PAIR_VALUE('shoulder',#298,%s);" % value
            assert result.count(pair_value) == 1
            result = result.replace(pair_value, "CYLINDRICAL_PAIR_VALUE('shoulder',#298,0.,%s);" % value)
        return result

    source = root / "elsewhere" / "Arm.step"
    source.parent.mkdir()
    ranges = {}
    for move, turn in (("2.", "1.5"), ("1.", "1.")):
        source.write_text(cylindrical(move, turn), encoding="latin-1")
        project = Context(str(root)).get_project("")
        assert import_assy_action(project, "step", str(source), {}, replace=move != "2.") == "Arm/arm"
        written = yaml.safe_load((root / "partcad.yaml").read_text())["interfaces"]["Arm/pairs/shoulder"]
        assert written["parameters"] == project.config_obj["interfaces"]["Arm/pairs/shoulder"]["parameters"]
        ranges[move, turn] = {
            name: [value["min"], value["max"]] for name, value in sorted(written["parameters"].items())
        }
    assert ranges == {
        ("2.", "1.5"): {"moveZ": [-2.0, 2.0], "turnZ": pytest.approx([-math.degrees(1.5), math.degrees(1.5)])},
        ("1.", "1."): {"moveZ": [-1.0, 1.0], "turnZ": pytest.approx([-math.degrees(1.0), math.degrees(1.0)])},
    }


def test_an_interface_added_to_a_link_the_import_wrote_is_not_its(project):
    """A link's file records the interfaces the import declared it implementing: one added in 'partcad.yaml' since,
    with the ports and the socket the import gives it, is somebody else's."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    # As if an import of a file without the pairs had written the links, and
    # the interfaces had been declared, and implemented by them, by hand.
    for path in (root / "Arm" / "links").glob("*.assy"):
        lines = path.read_text().splitlines(keepends=True)
        assert lines[1].startswith(IMPLEMENTS_MARK), path
        lines[1] = IMPLEMENTS_MARK + " []\n"
        path.write_text("".join(lines))
    config = (root / "partcad.yaml").read_bytes()

    project = Context(str(root)).get_project("")
    with pytest.raises(ValueError, match="an interface named 'Arm/pair-socket' that is not one this file's"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert (root / "partcad.yaml").read_bytes() == config


@pytest.mark.parametrize(
    "declared",
    [
        {"assemblies": {"fixture": {"type": "assy", "path": "Arm/links/ground.assy"}}},
        {"assemblies": {"Arm/links/ground": {"type": "assy", "path": "fixture.assy"}}},
        {"parts": {"Arm/links/ground": {"type": "step", "path": "ground.step"}}},
        {"interfaces": {"Arm/pair-socket": {"ports": {"mine": None}}}},
        {"interfaces": {"Arm/pair-socket": {"ports": {"frame": None}}}},
        # As the import declares it, but no link an import wrote implements it.
        {"interfaces": {"Arm/pair-socket": {"ports": {"frame": [[0, 0, 0], [0.71, 0.71, 0], 180]}}}},
    ],
    ids=[
        "a file another assembly reads",
        "an assembly of the name",
        "a part of the name",
        "an interface of the name",
        "an interface of the name and port",
        "an interface as the import declares it",
    ],
)
def test_a_link_writes_over_nothing_of_the_packages(tmp_path, declared):
    """A link is written only where nothing the package has is: refused, with nothing of it written."""
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(dict({"parts": {}}, **declared)))
    occupied = tmp_path / "Arm" / "links" / "ground.assy"
    if "fixture" in declared.get("assemblies", {}):
        occupied.parent.mkdir(parents=True)
        occupied.write_text("links: []\n")
    project = Context(str(tmp_path)).get_project("")
    with pytest.raises(ValueError, match="The mechanism cannot be imported"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    if occupied.exists():
        assert occupied.read_text() == "links: []\n"
    assert not (tmp_path / "Arm" / "links" / "upper_arm.assy").exists()
    config = yaml.safe_load((tmp_path / "partcad.yaml").read_text())
    assert "Arm/links/upper_arm" not in (config.get("assemblies") or {})
    assert config.get("interfaces") == declared.get("interfaces")


def test_a_link_file_no_import_wrote_is_not_written_over(project):
    """'Arm/links/ground' is declared at the file an import writes it to, but its author wrote that file: refused."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    ground = root / "Arm" / "links" / "ground.assy"
    ground.write_text("links: []\n")
    before = (root / "partcad.yaml").read_text()

    project = Context(str(root)).get_project("")
    with pytest.raises(
        ValueError, match="the assembly 'Arm/links/ground' is declared at '.*ground.assy', which is not"
    ):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert ground.read_text() == "links: []\n"
    assert (root / "partcad.yaml").read_text() == before


def test_a_link_file_another_declaration_names_is_not_written_over(project):
    """An earlier import's link file is the file of another assembly as well: refused, and neither is touched."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    config = yaml.safe_load((root / "partcad.yaml").read_text())
    config["assemblies"]["mine"] = {"type": "assy", "path": "Arm/links/ground.assy"}
    (root / "partcad.yaml").write_text(yaml.safe_dump(config))
    ground = root / "Arm" / "links" / "ground.assy"
    written = ground.read_text()

    project = Context(str(root)).get_project("")
    with pytest.raises(ValueError, match="the file of the link 'Arm/links/ground', is the file of the assembly 'mine'"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert ground.read_text() == written
    assert yaml.safe_load((root / "partcad.yaml").read_text()) == config


def test_an_interface_another_imports_link_implements_is_not_this_imports(tmp_path):
    """'Arm/pair-socket' is declared as the import declares it, and a link another import wrote implements it: refused."""
    interfaces = {"Arm/pair-socket": {"ports": {"frame": [[0.0, 0.0, 0.0], [0.71, 0.71, 0.0], 180.0]}}}
    other = tmp_path / "Other" / "links" / "ground.assy"
    other.parent.mkdir(parents=True)
    other.write_text(LINK_MARK + "\nname: ground\nlinks: []\n")
    (tmp_path / "partcad.yaml").write_text(
        yaml.safe_dump(
            {
                "parts": {},
                "interfaces": interfaces,
                "assemblies": {
                    "Other/links/ground": {
                        "type": "assy",
                        "path": "Other/links/ground.assy",
                        "implements": {"Arm/pair-socket": {"mine": [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]}},
                    }
                },
            }
        )
    )
    project = Context(str(tmp_path)).get_project("")
    with pytest.raises(ValueError, match="an interface named 'Arm/pair-socket' that is not one this file's"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    assert yaml.safe_load((tmp_path / "partcad.yaml").read_text())["interfaces"] == interfaces
    assert not (tmp_path / "Arm" / "links").exists()


def test_a_refused_import_writes_nothing_into_the_package(project):
    """Refused once the file has been read: no part, link, '.assy' or declaration of the package is any different."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    (root / "Arm" / "links" / "ground.assy").write_text("links: []\n")
    # A part changed since: what reading the file again would write over.
    changed = sorted((root / "Arm").glob("*.step"))[0]
    changed.write_bytes(b"changed")
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

    project = Context(str(root)).get_project("")
    with pytest.raises(ValueError, match="The mechanism cannot be imported"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_a_revision_of_a_package_is_not_imported_into(project, monkeypatch):
    """Refused before the file is read, so that nothing reading it leads to is written."""
    project, root = project
    config = (root / "partcad.yaml").read_bytes()
    monkeypatch.setattr(project, "not_written_to", lambda: "it is a revision of its package, which is never written to")
    with pytest.raises(ValueError, match="cannot be imported into .*: it is a revision of its package"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    assert not (root / "Arm").exists()
    assert (root / "partcad.yaml").read_bytes() == config


def test_a_link_file_a_software_object_names_in_short_is_not_written_over(project):
    """'software: {fixture: Arm/links/ground.assy}' names the file as surely as 'path:' does: refused."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    config = yaml.safe_load((root / "partcad.yaml").read_text())
    config["software"] = {"fixture": "Arm/links/ground.assy"}
    (root / "partcad.yaml").write_text(yaml.safe_dump(config))
    ground = root / "Arm" / "links" / "ground.assy"
    written = ground.read_text()

    project = Context(str(root)).get_project("")
    with pytest.raises(ValueError, match="is the file of the software 'fixture' too"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert ground.read_text() == written


def test_a_link_file_a_template_spells_is_not_written_over(project):
    """A 'path:' that renders to a link's file names that file, as the package loads it: refused."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    with open(root / "partcad.yaml", "a", encoding="utf-8") as f:
        f.write("software:\n  fixture:\n    path: \"{{ 'Arm/links' }}/ground.assy\"\n")
    ground = root / "Arm" / "links" / "ground.assy"
    written = ground.read_text()

    project = Context(str(root)).get_project("")
    assert project.config_obj["software"]["fixture"]["path"] == "Arm/links/ground.assy"
    with pytest.raises(ValueError, match="is the file of the software 'fixture' too"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert ground.read_text() == written


def test_a_root_package_is_read_as_loading_renders_it(tmp_path):
    """The root says 'name: //demo', and a template asks which name it is loaded under: the file it names is the one
    loading it names, rendered under the name it is loaded under rather than the one it then takes."""
    (tmp_path / "partcad.yaml").write_text(
        "name: //demo\n"
        "parts: {}\n"
        "software:\n"
        "  fixture:\n"
        "    path: \"{{ 'fixture.bin' if package_name == '//' else 'Arm/links/ground.assy' }}\"\n"
    )
    project = Context(str(tmp_path)).get_project("")
    assert project.config_obj["software"]["fixture"]["path"] == "fixture.bin"
    assert import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}) == "Arm/arm"


@pytest.mark.parametrize(
    "recorded, named_elsewhere, removed",
    [(True, False, True), (False, False, False), (True, True, False)],
    ids=["the last import declared it", "declared by hand", "another declaration names it"],
)
def test_an_interface_the_last_import_declared_and_this_one_does_not_is_removed(
    project, recorded, named_elsewhere, removed
):
    """A plug of a pair's own, as an import of the file leaves it when the file bounds the pair freedom by freedom;
    imported again once it does not: removed if the last import declared it and nothing else names it."""
    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    config = yaml.safe_load((root / "partcad.yaml").read_text())
    config["interfaces"]["Arm/pairs/old"] = {"ports": {"frame": None}}
    config["assemblies"]["Arm/links/upper_arm"]["implements"]["Arm/pairs/old"] = {"old": [[0.0] * 3, [0, 0, 1], 0]}
    if named_elsewhere:
        config["interfaces"]["fixture"] = {"inherits": {"Arm/pairs/old": None}, "ports": {}}
    (root / "partcad.yaml").write_text(yaml.safe_dump(config))
    if recorded:
        path = root / "Arm" / "links" / "upper_arm.assy"
        lines = path.read_text().splitlines(keepends=True)
        lines[1] = '%s ["Arm/pair-plug", "Arm/pair-socket", "Arm/pairs/old"]\n' % IMPLEMENTS_MARK
        path.write_text("".join(lines))

    project = Context(str(root)).get_project("")
    assert import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True) == "Arm/arm"
    written = yaml.safe_load((root / "partcad.yaml").read_text())
    assert ("Arm/pairs/old" not in written["interfaces"]) == removed
    assert ("Arm/pairs/old" not in project.config_obj["interfaces"]) == removed
    assert "Arm/pairs/old" not in written["assemblies"]["Arm/links/upper_arm"]["implements"]


def test_what_is_written_literally_is_kept_in_memory_as_it_reads(project):
    """A mechanism named 'arm {{ title }}': the package that imported it describes its links as a fresh load does."""
    project, root = project
    source = root / "source" / "Arm.step"
    source.parent.mkdir()
    source.write_text(
        (EXAMPLES_DIR / "Arm.step")
        .read_text(encoding="latin-1")
        .replace("MECHANISM_REPRESENTATION('arm'", "MECHANISM_REPRESENTATION('arm {{ title }}'"),
        encoding="latin-1",
    )
    import_assy_action(project, "step", str(source), {})
    described = "The link 'ground' of the mechanism 'arm {{ title }}'"
    assert project.get_assembly("Arm/links/ground").desc == described
    assert Context(str(root)).get_assembly("Arm/links/ground").desc == described


def test_a_link_that_cannot_be_put_back_is_named(project, monkeypatch):
    """'partcad.yaml' cannot be written, and nor can a link be put back: the failure raised is the first, and each
    link left as this import wrote it is named."""
    from partcad import logging as pc_logging
    from partcad.actions.assembly import convert

    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    source = root / "source" / "Arm.step"
    source.parent.mkdir()
    source.write_text(
        (EXAMPLES_DIR / "Arm.step")
        .read_text(encoding="latin-1")
        .replace("MECHANISM_REPRESENTATION('arm'", "MECHANISM_REPRESENTATION('another arm'"),
        encoding="latin-1",
    )

    def fail(project, sections):
        raise OSError("the disk is full")

    def cannot(self, data):
        raise OSError("read-only")

    warnings = []
    monkeypatch.setattr(convert, "_write_config", fail)
    monkeypatch.setattr(Path, "write_bytes", cannot)
    monkeypatch.setattr(pc_logging, "warning", lambda message, *args: warnings.append(message))
    project = Context(str(root)).get_project("")
    with pytest.raises(OSError, match="the disk is full"):
        import_assy_action(project, "step", str(source), {}, replace=True)
    for name in ("ground", "upper_arm", "fixed", "bolts"):
        assert any(
            "%s.assy' could not be put back as it was (read-only)" % name in warning for warning in warnings
        ), name


def test_two_links_are_never_written_to_one_file(tmp_path):
    """The upper arm's '.assy' is a link to where the ground's goes: refused, rather than one written over the other."""
    (tmp_path / "partcad.yaml").write_text(
        yaml.safe_dump(
            {
                "parts": {},
                "assemblies": {"Arm/links/upper_arm": {"type": "assy", "path": "Arm/links/upper_arm.assy"}},
            }
        )
    )
    links = tmp_path / "Arm" / "links"
    links.mkdir(parents=True)
    try:
        os.symlink("ground.assy", links / "upper_arm.assy")
    except (OSError, NotImplementedError):
        pytest.skip("this machine makes no symbolic links")
    project = Context(str(tmp_path)).get_project("")
    with pytest.raises(ValueError, match="'Arm/links/ground' and 'Arm/links/upper_arm' would both be written to"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    assert not (links / "ground.assy").exists()


def test_a_failed_import_leaves_nothing_in_the_way_of_the_next(project, monkeypatch):
    """'partcad.yaml' cannot be written: the links written for it are taken away, and the import can be run again."""
    from partcad.actions.assembly import convert

    project, root = project
    write_config = convert._write_config

    def fail(project, sections):
        raise OSError("the disk is full")

    monkeypatch.setattr(convert, "_write_config", fail)
    with pytest.raises(OSError, match="the disk is full"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    assert list((root / "Arm" / "links").glob("*.assy")) == []

    monkeypatch.setattr(convert, "_write_config", write_config)
    project = Context(str(root)).get_project("")
    assert import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True) == "Arm/arm"


@pytest.mark.parametrize("again", [False, True], ids=["imported first", "imported again"])
def test_an_import_that_fails_before_partcad_yaml_declares_it_puts_everything_back(project, monkeypatch, again):
    """'partcad.yaml' cannot be written: every part, link and '.assy' the import wrote is as it was, and so are the
    declarations of the parts it copied in -- a part changed since the last import included."""
    from partcad.actions.assembly import convert

    project, root = project
    if again:
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
        sorted((root / "Arm").glob("*.step"))[0].write_bytes(b"changed")
        project = Context(str(root)).get_project("")
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

    def fail(project, sections):
        raise OSError("the disk is full")

    monkeypatch.setattr(convert, "_write_config", fail)
    with pytest.raises(OSError, match="the disk is full"):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_a_failed_import_again_puts_back_what_the_last_one_wrote(project, monkeypatch):
    """Imported again, from a file that says otherwise, and 'partcad.yaml' cannot be written: the links are as they were.

    The declarations the failure leaves in place -- the frames each link
    implements its pairs at -- are the ones written for those files.
    """
    from partcad.actions.assembly import convert

    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    links = sorted((root / "Arm" / "links").glob("*.assy"))
    before = {path: path.read_bytes() for path in links}
    config = (root / "partcad.yaml").read_bytes()

    source = root / "elsewhere" / "Arm.step"
    source.parent.mkdir()
    source.write_text(
        (EXAMPLES_DIR / "Arm.step")
        .read_text(encoding="latin-1")
        .replace("MECHANISM_REPRESENTATION('arm'", "MECHANISM_REPRESENTATION('another arm'"),
        encoding="latin-1",
    )

    def fail(project, sections):
        raise OSError("the disk is full")

    monkeypatch.setattr(convert, "_write_config", fail)
    project = Context(str(root)).get_project("")
    with pytest.raises(OSError, match="the disk is full"):
        import_assy_action(project, "step", str(source), {}, replace=True)
    assert sorted((root / "Arm" / "links").glob("*.assy")) == links
    assert {path: path.read_bytes() for path in links} == before
    assert (root / "partcad.yaml").read_bytes() == config


def test_the_top_level_assembly_is_written_with_the_declarations_or_not_at_all(project, monkeypatch):
    """Imported again, and the top-level '.assy' cannot be written: 'partcad.yaml' and the links are as they were.

    That '.assy' names the instances of the interfaces 'partcad.yaml'
    declares, so neither is replaced without the other.
    """
    from partcad.actions.assembly import import_assy

    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    kept = [root / "partcad.yaml", root / "Arm" / "arm.assy", *sorted((root / "Arm" / "links").glob("*.assy"))]
    before = {path: path.read_bytes() for path in kept}

    source = root / "elsewhere" / "Arm.step"
    source.parent.mkdir()
    source.write_text(
        (EXAMPLES_DIR / "Arm.step")
        .read_text(encoding="latin-1")
        .replace("MECHANISM_REPRESENTATION('arm'", "MECHANISM_REPRESENTATION('another arm'"),
        encoding="latin-1",
    )

    def locked(path, mode="r", *args, **kwargs):
        if Path(path).name == "arm.assy" and "w" in mode:
            raise OSError("the file is locked")
        return open(path, mode, *args, **kwargs)

    monkeypatch.setattr(import_assy, "open", locked, raising=False)
    project = Context(str(root)).get_project("")
    with pytest.raises(OSError, match="the file is locked"):
        import_assy_action(project, "step", str(source), {}, replace=True)
    assert {path: path.read_bytes() for path in kept} == before


def test_an_import_interrupted_as_partcad_yaml_is_replaced_keeps_what_it_declares(project, monkeypatch):
    """Stopped once 'partcad.yaml' is replaced, before the write of it returns: the links it declares stay."""
    from partcad.actions.assembly import convert

    project, root = project
    write_config = convert._write_config

    def interrupted(project, sections):
        write_config(project, sections)
        raise KeyboardInterrupt()

    monkeypatch.setattr(convert, "_write_config", interrupted)
    with pytest.raises(KeyboardInterrupt):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    declared = yaml.safe_load((root / "partcad.yaml").read_text())["assemblies"]
    for name in ("ground", "upper_arm", "fixed", "bolts"):
        assert "Arm/links/%s" % name in declared
        assert (root / "Arm" / "links" / ("%s.assy" % name)).exists(), name
    assert (root / "Arm" / "arm.assy").exists()


@pytest.mark.parametrize(
    "identity", ["known", "lost", "never known"], ids=["files told apart", "not after", "neither before nor after"]
)
def test_an_import_interrupted_as_partcad_yaml_is_replaced_by_the_same_bytes_keeps_what_it_wrote(
    project, monkeypatch, identity
):
    """Imported again from the same file, a link edited since: 'partcad.yaml' is replaced, as '_write_config' replaces
    it, by the very bytes it held, and the import is stopped before the write returns. It was replaced all the same,
    so the links are the ones the import wrote, not the edit. Where the file at the path cannot be told from the one
    that was there, the bytes cannot say it was not replaced either: what the import wrote is left, and that is
    said."""
    from partcad import logging as pc_logging
    from partcad.actions.assembly import convert
    from partcad.actions.assembly import import_assy as module

    project, root = project
    import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    ground = root / "Arm" / "links" / "ground.assy"
    written = ground.read_text()
    ground.write_text(written + "# edited\n")
    replaced = []

    def interrupted(project, sections):
        # One replacement, by a file written beside the one it replaces,
        # holding what that one does.
        same = Path("%s.same" % project.config_path)
        same.write_bytes(Path(project.config_path).read_bytes())
        os.replace(same, project.config_path)
        replaced.append(True)
        raise KeyboardInterrupt()

    file_identity = module._identity

    def told_apart(path):
        if identity == "never known" or (identity == "lost" and replaced):
            return None
        return file_identity(path)

    warnings = []
    monkeypatch.setattr(convert, "_write_config", interrupted)
    monkeypatch.setattr(module, "_identity", told_apart)
    monkeypatch.setattr(pc_logging, "warning", lambda message, *args: warnings.append(message))
    project = Context(str(root)).get_project("")
    with pytest.raises(KeyboardInterrupt):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {}, replace=True)
    assert replaced == [True]
    assert ground.read_text() == written
    told = [warning for warning in warnings if "cannot be told" in warning]
    assert len(told) == (0 if identity == "known" else 1)


def test_an_import_interrupted_once_partcad_yaml_is_written_keeps_what_it_declares(project, monkeypatch):
    """Stopped after 'partcad.yaml' declares the links, while the package is brought in step: the links stay."""
    from partcad.actions.assembly import convert

    project, root = project

    def interrupt(project, config, sections):
        raise KeyboardInterrupt()

    monkeypatch.setattr(convert, "_refresh_config", interrupt)
    with pytest.raises(KeyboardInterrupt):
        import_assy_action(project, "step", str(EXAMPLES_DIR / "Arm.step"), {})
    declared = yaml.safe_load((root / "partcad.yaml").read_text())["assemblies"]
    for name in ("ground", "upper_arm", "fixed", "bolts"):
        assert "Arm/links/%s" % name in declared
        assert (root / "Arm" / "links" / ("%s.assy" % name)).exists(), name


def test_a_component_named_as_an_interface_keeps_its_name(project):
    """A component of the file is called 'pair-socket': it is the part 'Arm/pair-socket', and the socket is another."""
    project, root = project
    source = root / "Arm.step"
    source.write_text(
        (EXAMPLES_DIR / "Arm.step")
        .read_text(encoding="latin-1")
        .replace("NEXT_ASSEMBLY_USAGE_OCCURRENCE('4','base'", "NEXT_ASSEMBLY_USAGE_OCCURRENCE('4','pair-socket'")
        .replace("NEXT_ASSEMBLY_USAGE_OCCURRENCE('1','plate'", "NEXT_ASSEMBLY_USAGE_OCCURRENCE('1','pair-socket'"),
        encoding="latin-1",
    )
    import_assy_action(project, "step", str(source), {})
    config = yaml.safe_load((root / "partcad.yaml").read_text())
    assert "Arm/pair-socket" in config["parts"]
    assert "Arm/pair-socket" not in config["interfaces"]
    assert config["interfaces"]["Arm/pair-plug"]["mates"] == "Arm/pair-socket_2"

    assembly = Context(str(root)).get_assembly("Arm/arm")
    asyncio.run(assembly.do_instantiate())
    assert {joint.name for _, joint in assembly.joints()} == {"shoulder", "screw"}


def test_a_sub_assembly_is_read_where_its_occurrence_places_it(tmp_path):
    """A mechanism's link may be an occurrence at any depth, so its sub-assembly is read rather than split.

    Each of its components comes out in the file's coordinates: placed by its
    own occurrence, and that by the sub-assembly's, here a quarter turn about Z
    and 100 mm along X.
    """
    import sys

    import build123d as bd

    import partcad as pc

    sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
    import step_kinematics
    import wrapper_import_assy

    pin = bd.Box(2, 2, 2)
    pin.label = "pin"
    pin.location = bd.Location((10, 0, 0))
    arm = bd.Compound(children=[pin], label="arm")
    arm.location = bd.Location((100, 0, 0), (0, 0, 1), 90)
    base = bd.Box(4, 4, 4)
    base.label = "base"
    path = tmp_path / "nested.step"
    bd.export_step(bd.Compound(children=[base, arm], label="robot"), str(path))

    with step_kinematics.tagged(str(path)) as tagged:
        (root,) = [
            node for node in wrapper_import_assy.parse_step_tree(tagged, descend=True, tagged=True) if node is not None
        ]

    def find(node, name):
        if node["name"] == name:
            return node
        for child in node.get("children", []):
            found = find(child, name)
            if found is not None:
                return found
        return None

    arm_node, pin_node = find(root, "arm"), find(root, "pin")
    assert arm_node["type"] == "assembly" and arm_node["occurrence"] is not None
    assert pin_node["type"] == "part" and pin_node["occurrence"] is not None
    center = bd.Shape(pin_node["shape"]).bounding_box().center()
    assert (center.X, center.Y, center.Z) == pytest.approx((100.0, 10.0, 0.0), abs=1e-6)
    # The node's placement is the shape's: its own origin, where the file puts it.
    origin = pin_node["trsf"].TranslationPart()
    assert (origin.X(), origin.Y(), origin.Z()) == pytest.approx((100.0, 10.0, 0.0), abs=1e-6)
