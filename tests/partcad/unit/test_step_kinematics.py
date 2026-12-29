#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a STEP file states of how its parts move: 'wrappers/step_kinematics.py'.

AP242 carries an assembly's mechanism in ISO 10303-105's terms - links, the
pairs that join them, the frames each pair is stated in, and its range - and
the reader is what 'pc import assembly' learns it from. It reads the records as
text, in the sandbox, so these tests hand it text: a small assembly of two
products, 'base' and 'arm', joined by one pair whose record each test chooses,
in units each test chooses.
"""

import math
import os
import sys
from pathlib import Path

import pytest

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import step_kinematics  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "feature_import" / "Arm.step"

MILLIMETRE = "#101=( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );\n"
RADIAN = "#102=( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.) );\n"
INCH = (
    "#101=( CONVERSION_BASED_UNIT('INCH',#106) LENGTH_UNIT() NAMED_UNIT(#104) );\n"
    "#106=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#107);\n"
    "#107=( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );\n"
)
DEGREE = (
    "#102=( CONVERSION_BASED_UNIT('DEGREE',#103) NAMED_UNIT(#104) PLANE_ANGLE_UNIT() );\n"
    "#103=PLANE_ANGLE_MEASURE_WITH_UNIT(PLANE_ANGLE_MEASURE(0.0174532925199433),#105);\n"
    "#105=( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.) );\n"
)

# The pair's two frames, '#33' on the base and '#35' on the arm, both at
# (0, 0, 10) in the context's length unit.
FRAMES = (
    "#30=CARTESIAN_POINT('',(0.,0.,10.));\n"
    "#31=DIRECTION('',(0.,0.,1.));\n"
    "#32=DIRECTION('',(1.,0.,0.));\n"
    "#33=AXIS2_PLACEMENT_3D('',#30,#31,#32);\n"
    "#34=CARTESIAN_POINT('',(0.,0.,10.));\n"
    "#35=AXIS2_PLACEMENT_3D('',#34,#31,#32);\n"
)


def step_file(pair, units=MILLIMETRE + RADIAN, extra=""):
    """A Part 21 file: 'top' placing 'base' (#10) and 'arm' (#11), a link of each, and the pair record '#60=...'.

    The base's link is tied to its very occurrence, as a writer that knows it
    does; the arm's only to the arm's shape, which is what a writer that does
    not leaves - the product, wherever it is used.
    """
    body = (
        "#1=PRODUCT('top','top','',(#90));\n"
        "#2=PRODUCT_DEFINITION_FORMATION('','',#1);\n"
        "#3=PRODUCT_DEFINITION('design','',#2,#91);\n"
        "#4=PRODUCT('arm','arm','',(#90));\n"
        "#5=PRODUCT_DEFINITION_FORMATION('','',#4);\n"
        "#6=PRODUCT_DEFINITION('design','',#5,#91);\n"
        "#7=PRODUCT('base','base','',(#90));\n"
        "#8=PRODUCT_DEFINITION_FORMATION('','',#7);\n"
        "#9=PRODUCT_DEFINITION('design','',#8,#91);\n"
        "#10=NEXT_ASSEMBLY_USAGE_OCCURRENCE('NAUO1','base','',#3,#9,$);\n"
        "#11=NEXT_ASSEMBLY_USAGE_OCCURRENCE('NAUO2','arm','the arm',#3,#6,$);\n"
        "#12=PRODUCT_DEFINITION_SHAPE('','',#9);\n"
        "#13=SHAPE_REPRESENTATION('base',(#41),#100);\n"
        "#14=SHAPE_DEFINITION_REPRESENTATION(#12,#13);\n"
        "#15=PRODUCT_DEFINITION_SHAPE('','',#6);\n"
        "#16=SHAPE_REPRESENTATION('arm',(#41),#100);\n"
        "#17=SHAPE_DEFINITION_REPRESENTATION(#15,#16);\n"
        "#20=KINEMATIC_LINK('base');\n"
        "#21=KINEMATIC_LINK('arm');\n"
        "#22=KINEMATIC_JOINT('hinge',#20,#21);\n" + FRAMES + "#36=RIGID_LINK_REPRESENTATION('base',(#33),#100,#20);\n"
        "#37=RIGID_LINK_REPRESENTATION('arm',(#35),#100,#21);\n"
        "#40=CARTESIAN_POINT('',(0.,0.,0.));\n"
        "#41=AXIS2_PLACEMENT_3D('',#40,#31,#32);\n"
        "#50=KINEMATIC_LINK_REPRESENTATION_ASSOCIATION('','',#36,#13);\n"
        "#51=KINEMATIC_LINK_REPRESENTATION_ASSOCIATION('','',#37,#16);\n"
        "#52=PRODUCT_DEFINITION_RELATIONSHIP_KINEMATICS('','',#10);\n"
        "#53=CONTEXT_DEPENDENT_KINEMATIC_LINK_REPRESENTATION(#50,#52);\n" + pair + "\n"
        "#61=PAIR_REPRESENTATION_RELATIONSHIP('hinge','hinge','',#36,#37,#60);\n"
        "#62=MECHANISM_REPRESENTATION('robot',(#61),#100,#63);\n"
        "#63=KINEMATIC_TOPOLOGY_STRUCTURE('robot',(#22),#100);\n"
        "#64=PRODUCT_DEFINITION_KINEMATICS('','',#3);\n"
        "#65=KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION(#64,#62,#36);\n"
        "#100=( GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#101,#102)) "
        "REPRESENTATION_CONTEXT('','') );\n"
        "#104=DIMENSIONAL_EXPONENTS(0.,0.,0.,0.,0.,0.,0.);\n" + units + extra
    )
    return (
        "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\n"
        "FILE_NAME('robot.step','2026-01-01T00:00:00',(''),(''),'','','');\n"
        "FILE_SCHEMA(('AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF { 1 0 10303 442 1 1 4 }'));\n"
        "ENDSEC;\nDATA;\n" + body + "ENDSEC;\nEND-ISO-10303-21;\n"
    )


def low_order(entity, flags, *rest, name="hinge"):
    """A pair record of a low order kind: its name, its frames, its joint, its six flags, and what follows."""
    arguments = ["'%s'" % name, "'%s'" % name, "''", "#33", "#35", "#22"] + list(flags) + [str(r) for r in rest]
    return "#60=%s(%s);" % (entity, ",".join(arguments))


def flags(*free):
    return [".T." if f in free else ".F." for f in step_kinematics.FLAGS]


def only_pair(text):
    mechanism = step_kinematics.read(text)
    assert mechanism is not None
    assert len(mechanism["pairs"]) == 1, mechanism
    return mechanism, mechanism["pairs"][0]


def test_a_file_with_no_links_states_no_mechanism():
    assert step_kinematics.read("ISO-10303-21;\nDATA;\n#1=PRODUCT('a','a','',());\nENDSEC;\n") is None


def test_the_links_what_they_are_made_of_and_the_ground():
    mechanism, pair = only_pair(step_file(low_order("REVOLUTE_PAIR", flags("turnZ"))))
    assert mechanism["name"] == "robot"
    assert mechanism["base"] == "base"
    links = {link["name"]: link for link in mechanism["links"].values()}
    # Tied to its occurrence, the base is that occurrence; the arm, tied to its
    # shape only, is the product definition the shape is of.
    assert links["base"]["members"] == [("occurrence", 10)]
    assert links["arm"]["members"] == [("definition", 6)]
    assert links["base"]["frame"] == ("occurrence", 10)
    assert mechanism["occurrences"] == {10: {"relating": 3, "related": 9}, 11: {"relating": 3, "related": 6}}
    assert (pair["link1"], pair["link2"]) == ("base", "arm")
    assert pair["frame1"] == [[0.0, 0.0, 10.0], [0.0, 0.0, 1.0], 0.0]
    assert pair["frame2"] == [[0.0, 0.0, 10.0], [0.0, 0.0, 1.0], 0.0]
    assert mechanism["warnings"] == []


@pytest.mark.parametrize(
    "entity, free, kind, axis",
    [
        ("REVOLUTE_PAIR", ("turnZ",), "revolute", [0.0, 0.0, 1.0]),
        ("REVOLUTE_PAIR", ("turnX",), "revolute", [1.0, 0.0, 0.0]),
        ("PRISMATIC_PAIR", ("moveZ",), "prismatic", [0.0, 0.0, 1.0]),
        # Part 105's EXPRESS has a prismatic pair slide along X, its text along
        # Z: the flags a file states say which it meant.
        ("PRISMATIC_PAIR", ("moveX",), "prismatic", [1.0, 0.0, 0.0]),
        ("CYLINDRICAL_PAIR", ("moveZ", "turnZ"), "cylindrical", [0.0, 0.0, 1.0]),
        ("SPHERICAL_PAIR", ("turnX", "turnY", "turnZ"), "ball", None),
        ("PLANAR_PAIR", ("moveX", "moveY", "turnZ"), "planar", [0.0, 0.0, 1.0]),
        ("UNCONSTRAINED_PAIR", step_kinematics.FLAGS, "floating", None),
        ("FULLY_CONSTRAINED_PAIR", (), "fixed", None),
        ("LOW_ORDER_KINEMATIC_PAIR", ("turnY",), "revolute", [0.0, 1.0, 0.0]),
    ],
)
def test_a_pairs_kind_is_what_its_flags_leave_free(entity, free, kind, axis):
    _, pair = only_pair(step_file(low_order(entity, flags(*free))))
    assert (pair["kind"], pair["axis"]) == (kind, axis)
    assert pair["notes"] == []


@pytest.mark.parametrize(
    "entity, kind, axis",
    [
        ("REVOLUTE_PAIR", "revolute", [0.0, 0.0, 1.0]),
        # Left to the schema, a prismatic pair is the text's, along Z.
        ("PRISMATIC_PAIR", "prismatic", [0.0, 0.0, 1.0]),
        ("CYLINDRICAL_PAIR", "cylindrical", [0.0, 0.0, 1.0]),
        ("SPHERICAL_PAIR", "ball", None),
    ],
)
def test_flags_left_to_the_schema_are_the_kinds_own(entity, kind, axis):
    _, pair = only_pair(step_file(low_order(entity, ["*"] * 6)))
    assert (pair["kind"], pair["axis"]) == (kind, axis)


def test_a_universal_pair_turns_about_z_and_says_when_its_axes_are_skewed():
    _, square = only_pair(step_file(low_order("UNIVERSAL_PAIR", flags("turnX", "turnZ"), "$")))
    assert (square["kind"], square["axis"], square["notes"]) == ("universal", [0.0, 0.0, 1.0], [])
    _, skewed = only_pair(step_file(low_order("UNIVERSAL_PAIR", flags("turnX", "turnZ"), 0.1)))
    assert skewed["kind"] == "universal"
    assert skewed["notes"] == [
        "has its axes %g degrees off square, and PartCAD's universal joint keeps them square" % math.degrees(0.1)
    ]


def test_freedoms_no_joint_has_are_held_as_drawn():
    _, pair = only_pair(step_file(low_order("LOW_ORDER_KINEMATIC_PAIR", flags("moveX", "turnY"))))
    assert pair["kind"] == "fixed"
    assert "no kind of joint PartCAD has" in pair["notes"][0]


def test_a_range_is_read_in_the_contexts_units():
    _, revolute = only_pair(step_file(low_order("REVOLUTE_PAIR_WITH_RANGE", flags("turnZ"), -math.pi / 2, math.pi / 4)))
    assert revolute["limits"] == pytest.approx([-90.0, 45.0])

    _, in_degrees = only_pair(
        step_file(low_order("REVOLUTE_PAIR_WITH_RANGE", flags("turnZ"), -30.0, 30.0), units=MILLIMETRE + DEGREE)
    )
    assert in_degrees["limits"] == pytest.approx([-30.0, 30.0])

    _, in_inches = only_pair(
        step_file(low_order("PRISMATIC_PAIR_WITH_RANGE", flags("moveZ"), 0.0, 2.0), units=INCH + DEGREE)
    )
    assert in_inches["limits"] == pytest.approx([0.0, 50.8])
    # The frames are in the same units.
    assert in_inches["frame1"][0] == pytest.approx([0.0, 0.0, 254.0])


def test_an_open_end_of_a_range_is_none():
    _, pair = only_pair(step_file(low_order("PRISMATIC_PAIR_WITH_RANGE", flags("moveZ"), "$", 5.0)))
    assert pair["limits"] == [None, 5.0]


def test_the_range_of_every_freedom_is_carried_by_freedom():
    # A cylindrical pair's range: translation first, then rotation.
    _, pair = only_pair(
        step_file(low_order("CYLINDRICAL_PAIR_WITH_RANGE", flags("moveZ", "turnZ"), 0.0, 10.0, -1.0, 1.0))
    )
    assert pair["kind"] == "cylindrical"
    # 'limits' is the one range of a joint of one freedom, and this has two.
    assert pair["limits"] is None
    assert pair["ranges"] == {
        "moveZ": pytest.approx([0.0, 10.0]),
        "turnZ": pytest.approx([-math.degrees(1.0), math.degrees(1.0)]),
    }
    assert pair["freedoms"] == ["moveZ", "turnZ"]
    assert pair["notes"] == []


def test_a_spherical_pairs_range_is_its_yaw_pitch_and_roll():
    _, pair = only_pair(
        step_file(
            low_order(
                "SPHERICAL_PAIR_WITH_RANGE",
                flags("turnX", "turnY", "turnZ"),
                -1.0,
                1.0,
                "$",
                0.5,
                -0.25,
                0.25,
            )
        )
    )
    assert pair["kind"] == "ball"
    assert pair["ranges"] == {
        "turnZ": pytest.approx([-math.degrees(1.0), math.degrees(1.0)]),
        "turnY": [None, pytest.approx(math.degrees(0.5))],
        "turnX": pytest.approx([-math.degrees(0.25), math.degrees(0.25)]),
    }


def test_every_mechanism_of_the_file_is_read():
    """An assembly states its own mechanism, and a sub-assembly it uses may state one too: their pairs are one set."""
    extra = (
        "#71=PRISMATIC_PAIR('slide','slide','',#33,#35,#22,.F.,.F.,.T.,.F.,.F.,.F.);\n"
        "#72=PAIR_REPRESENTATION_RELATIONSHIP('slide','slide','',#36,#37,#71);\n"
        "#73=MECHANISM_REPRESENTATION('bracket',(#72),#100,#63);\n"
        # Not the one the product's kinematic property names: listed first all the same.
    )
    text = step_file(low_order("REVOLUTE_PAIR", flags("turnZ")), extra=extra)
    text = text.replace("#62=MECHANISM_REPRESENTATION", "#74=MECHANISM_REPRESENTATION").replace(
        "MECHANISM_REPRESENTATION(#64,#62,#36)", "MECHANISM_REPRESENTATION(#64,#74,#36)"
    )
    mechanism = step_kinematics.read(text)
    assert sorted(pair["name"] for pair in mechanism["pairs"]) == ["hinge", "slide"]
    # Named after the product's, which is not the first in the file.
    assert mechanism["name"] == "robot"
    assert mechanism["warnings"] == []


def test_a_complex_instance_is_read_as_its_most_specific_kind():
    pair = (
        "#60=( GEOMETRIC_REPRESENTATION_ITEM() ITEM_DEFINED_TRANSFORMATION('hinge','',#33,#35) "
        "KINEMATIC_PAIR(#22) LOW_ORDER_KINEMATIC_PAIR(.F.,.F.,.F.,.F.,.F.,.T.) REPRESENTATION_ITEM('hinge') "
        "REVOLUTE_PAIR() REVOLUTE_PAIR_WITH_RANGE(-1.,1.) );"
    )
    _, read = only_pair(step_file(pair))
    assert (read["entity"], read["kind"]) == ("REVOLUTE_PAIR_WITH_RANGE", "revolute")
    assert read["limits"] == pytest.approx([-math.degrees(1.0), math.degrees(1.0)])


def test_a_screw_carries_its_pitch_and_a_left_handed_one_is_a_cylinder():
    screw = "#60=SCREW_PAIR_WITH_RANGE('hinge','hinge','',#33,#35,#22,%s,-6.2831853,6.2831853);"
    _, right = only_pair(step_file(screw % "1.5"))
    assert (right["kind"], right["axis"], right["pitch"]) == ("screw", [0.0, 0.0, 1.0], 1.5)
    assert right["limits"] == pytest.approx([-360.0, 360.0])

    _, left = only_pair(step_file(screw % "-1.5"))
    assert (left["kind"], left["pitch"]) == ("cylindrical", None)
    assert "left-handed" in left["notes"][0]


def test_a_higher_pair_is_reported_and_left_out():
    extra = (
        "#70=GEAR_PAIR('mesh','mesh','',#33,#35,#22,10.,20.,0.,1.,0.);\n"
        "#74=PAIR_REPRESENTATION_RELATIONSHIP('mesh','mesh','',#36,#37,#70);\n"
    )
    text = step_file(low_order("REVOLUTE_PAIR", flags("turnZ")), extra=extra)
    text = text.replace("MECHANISM_REPRESENTATION('robot',(#61)", "MECHANISM_REPRESENTATION('robot',(#61,#74)")
    mechanism = step_kinematics.read(text)
    assert [pair["name"] for pair in mechanism["pairs"]] == ["hinge"]
    assert any("gear_pair" in warning for warning in mechanism["warnings"])


def test_a_mechanism_reads_only_its_own_pairs():
    # A second pair that no relationship of the mechanism names.
    extra = "#71=REVOLUTE_PAIR('stray','stray','',#33,#35,#22,.F.,.F.,.F.,.F.,.F.,.T.);\n"
    mechanism = step_kinematics.read(step_file(low_order("PRISMATIC_PAIR", flags("moveZ")), extra=extra))
    assert [pair["name"] for pair in mechanism["pairs"]] == ["hinge"]


def test_the_state_poses_a_pair_in_the_contexts_units():
    value = "#72=REVOLUTE_PAIR_VALUE('hinge',#60,0.5);\n"
    state = "#73=MECHANISM_STATE_REPRESENTATION('pose',(#72),#100,#62);\n"
    extra = value + state
    _, pair = only_pair(step_file(low_order("REVOLUTE_PAIR", flags("turnZ")), extra=extra))
    assert pair["value"] == pytest.approx({"turnZ": math.degrees(0.5)})


def test_several_poses_are_named_and_none_is_the_one_drawn():
    extra = (
        "#72=REVOLUTE_PAIR_VALUE('hinge',#60,0.5);\n"
        "#73=MECHANISM_STATE_REPRESENTATION('reach',(#72),#100,#62);\n"
        "#74=REVOLUTE_PAIR_VALUE('hinge',#60,0.);\n"
        "#75=MECHANISM_STATE_REPRESENTATION('rest',(#74),#100,#62);\n"
    )
    mechanism, pair = only_pair(step_file(low_order("REVOLUTE_PAIR", flags("turnZ")), extra=extra))
    assert pair["value"] is None
    assert [state["name"] for state in mechanism["states"]] == ["reach", "rest"]
    assert mechanism["states"][0]["values"] == {"hinge": {"turnZ": pytest.approx(math.degrees(0.5))}}
    assert mechanism["states"][1]["values"] == {"hinge": {"turnZ": 0.0}}


def test_names_are_decoded_and_made_unique():
    pair = low_order("REVOLUTE_PAIR", flags("turnZ"), name="Gelenk \\X2\\00FC\\X0\\ber")
    text = step_file(pair).replace("KINEMATIC_LINK('arm')", "KINEMATIC_LINK('base')")
    mechanism, read = only_pair(text)
    assert read["name"] == "Gelenk über"
    assert sorted(link["name"] for link in mechanism["links"].values()) == ["base", "base_2"]


def test_a_context_with_no_units_is_read_as_millimetres_and_radians_and_says_so():
    _, pair = only_pair(
        step_file(low_order("REVOLUTE_PAIR_WITH_RANGE", flags("turnZ"), 0.0, 1.0), units="").replace(
            "GLOBAL_UNIT_ASSIGNED_CONTEXT((#101,#102))", "GLOBAL_UNIT_ASSIGNED_CONTEXT(())"
        )
    )
    assert pair["limits"] == pytest.approx([0.0, math.degrees(1.0)])


def test_the_example_states_an_arm_and_the_bracket_it_carries():
    """examples/feature_import/Arm.step, the cadaclysm SDK's sample: two mechanisms, one inside the other."""
    mechanism = step_kinematics.read(EXAMPLE.read_text(encoding="latin-1"))
    # Named after the one the product's kinematic property names, with its base.
    assert mechanism["name"] == "arm"
    assert mechanism["base"] == "ground"
    assert sorted(link["name"] for link in mechanism["links"].values()) == ["bolts", "fixed", "ground", "upper arm"]
    pairs = {pair["name"]: pair for pair in mechanism["pairs"]}
    # Both mechanisms' pairs: the arm's own, and the bracket's.
    assert set(pairs) == {"shoulder", "screw"}

    shoulder = pairs["shoulder"]
    assert (shoulder["link1"], shoulder["link2"]) == ("ground", "upper arm")
    # Stated in radians: 1.5 of them.
    assert (shoulder["kind"], shoulder["axis"]) == ("revolute", [0.0, 0.0, 1.0])
    assert shoulder["limits"] == pytest.approx([-math.degrees(1.5), math.degrees(1.5)])
    assert shoulder["ranges"] == {"turnZ": pytest.approx([-math.degrees(1.5), math.degrees(1.5)])}
    # Two named poses, so neither is the one the file draws.
    assert shoulder["value"] is None
    assert [state["name"] for state in mechanism["states"]] == ["reach", "rest"]
    assert mechanism["states"][0]["values"]["shoulder"]["turnZ"] == pytest.approx(math.degrees(0.5))

    # The bracket's pair: a prismatic one, whatever its name says.
    screw = pairs["screw"]
    assert (screw["link1"], screw["link2"]) == ("fixed", "bolts")
    assert (screw["kind"], screw["axis"], screw["limits"]) == ("prismatic", [0.0, 0.0, 1.0], None)
    assert mechanism["warnings"] == []


def _with_records(text, *records):
    """'text' with 'records' added at the end of its data section."""
    head, tail = text.rsplit("ENDSEC;", 1)
    return head + "".join(record + "\n" for record in records) + "ENDSEC;" + tail


def test_the_mechanism_is_the_assemblys_whichever_property_comes_first():
    """The bracket says its mechanism is its product's too, in a record before the arm's: the arm is still the file's."""
    text = EXAMPLE.read_text(encoding="latin-1").replace(
        "#302=KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION(", "#9302=KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION("
    )
    text = _with_records(
        text,
        "#9300=PRODUCT_DEFINITION_KINEMATICS('bracket','',#205);",
        "#9301=KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION(#9300,#248,#227);",
    )
    mechanism = step_kinematics.read(text)
    assert (mechanism["name"], mechanism["base"]) == ("arm", "ground")
    assert {pair["name"] for pair in mechanism["pairs"]} == {"shoulder", "screw"}


def test_the_ground_is_only_the_assemblys_own_propertys():
    """The arm's property names a ground that is no link, and the bracket's one that is: the arm has no ground."""
    text = EXAMPLE.read_text(encoding="latin-1").replace(
        "#302=KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION(#301,#300,#280);",
        "#302=KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION(#301,#300,#301);",
    )
    text = _with_records(
        text,
        "#9300=PRODUCT_DEFINITION_KINEMATICS('bracket','',#205);",
        "#9301=KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION(#9300,#248,#227);",
    )
    mechanism = step_kinematics.read(text)
    assert (mechanism["name"], mechanism["base"]) == ("arm", None)


def test_one_association_said_of_two_occurrences_holds_both():
    """The bolts' one association, said in the context of each bolt: the link is made of both."""
    text = EXAMPLE.read_text(encoding="latin-1")
    for record in ("#239=", "#240=", "#241="):
        text = "\n".join(line for line in text.split("\n") if not line.startswith(record))
    text = text.replace(
        "#243=CONTEXT_DEPENDENT_KINEMATIC_LINK_REPRESENTATION(#241,#242);",
        "#243=CONTEXT_DEPENDENT_KINEMATIC_LINK_REPRESENTATION(#236,#242);",
    )
    mechanism = step_kinematics.read(text)
    (bolts,) = [link for link in mechanism["links"].values() if link["name"] == "bolts"]
    assert bolts["members"] == [("occurrence", 213), ("occurrence", 218)]


def test_a_frame_two_links_share_is_in_the_units_of_the_link_it_is_on():
    """The base's frame '#33', in millimetres, is the arm's too, in an arm stated in inches: 10 in is 254 mm."""
    inches = (
        "#110=( GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#111,#102)) "
        "REPRESENTATION_CONTEXT('','') );\n"
        "#111=( CONVERSION_BASED_UNIT('INCH',#112) LENGTH_UNIT() NAMED_UNIT(#104) );\n"
        "#112=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#113);\n"
        "#113=( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );\n"
    )
    text = step_file(low_order("REVOLUTE_PAIR", flags("turnZ")).replace("#35", "#33"), extra=inches).replace(
        "#37=RIGID_LINK_REPRESENTATION('arm',(#35),#100,#21);", "#37=RIGID_LINK_REPRESENTATION('arm',(#33),#110,#21);"
    )
    _, pair = only_pair(text)
    assert pair["frame1"][0] == pytest.approx([0.0, 0.0, 10.0])
    assert pair["frame2"][0] == pytest.approx([0.0, 0.0, 254.0])


# -- the frame ----------------------------------------------------------------


def test_a_frame_is_packed_as_the_rotation_that_takes_z_and_x_to_its_own():
    # Z along X and X along Y: a third of a turn about the diagonal.
    origin, axis, angle = step_kinematics.packed((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert origin == [1.0, 2.0, 3.0]
    assert axis == pytest.approx([1 / math.sqrt(3)] * 3)
    assert angle == pytest.approx(120.0)
    # The part of X along Z does not count.
    assert step_kinematics.packed((0, 0, 0), (0, 0, 1), (1, 0, 5)) == [[0, 0, 0], [0.0, 0.0, 1.0], 0.0]
    with pytest.raises(ValueError):
        step_kinematics.packed((0, 0, 0), (0, 0, 1), (0, 0, 2))


# -- finding the occurrences again --------------------------------------------


def test_every_occurrence_is_tagged_with_its_record_and_the_name_its_label_would_have():
    text = step_file(low_order("REVOLUTE_PAIR", flags("turnZ")))
    tagged, count = step_kinematics.tag_text(text)
    assert count == 2
    # No description: the label is named after the name. A description wins.
    assert "#10=NEXT_ASSEMBLY_USAGE_OCCURRENCE('NAUO1','base','PCOCC10:base',#3,#9,$);" in tagged
    assert "#11=NEXT_ASSEMBLY_USAGE_OCCURRENCE('NAUO2','arm','PCOCC11:the arm',#3,#6,$);" in tagged
    assert step_kinematics.untag("PCOCC11:the arm") == (11, "the arm")
    assert step_kinematics.untag("the arm") == (None, "the arm")
    # Everything else is as it was.
    assert tagged.replace("PCOCC10:base", "").replace("PCOCC11:the arm", "the arm") == text


def test_only_a_record_is_tagged_not_a_string_that_looks_like_one():
    text = "DATA;\n#1=PRODUCT('#2=NEXT_ASSEMBLY_USAGE_OCCURRENCE(','x','',());\nENDSEC;\n"
    assert step_kinematics.tag_text(text) == (text, 0)


def test_the_tagged_copy_is_of_the_text_already_read(tmp_path):
    """Handed the text it was read as, the copy is of that text, whatever the file holds by then."""
    source = tmp_path / "replaced.step"
    source.write_text("ISO-10303-21;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n")
    with step_kinematics.tagged(str(source), EXAMPLE.read_text(encoding="latin-1")) as copy:
        assert "PCOCC" in Path(copy).read_text(encoding="latin-1")


def test_the_tagged_copy_is_a_temporary_file(tmp_path):
    source = tmp_path / "robot.step"
    source.write_text(step_file(low_order("REVOLUTE_PAIR", flags("turnZ"))))
    with step_kinematics.tagged(str(source)) as copy:
        assert "PCOCC10:base" in Path(copy).read_text()
    assert not os.path.exists(copy)
    assert "PCOCC" not in source.read_text()


# -- tying a mechanism to what an import found ---------------------------------


def test_a_definition_is_the_occurrence_that_uses_it():
    mechanism = step_kinematics.read(step_file(low_order("REVOLUTE_PAIR", flags("turnZ"))))
    claims, warnings = step_kinematics.resolve(mechanism, {10: 1, 11: 1})
    assert claims == {
        "base": {"occurrences": [10], "root": False, "frame": 10},
        "arm": {"occurrences": [11], "root": False, "frame": 11},
    }
    assert warnings == []


def test_a_mechanism_that_cannot_be_put_on_the_tree_is_left_out():
    mechanism = step_kinematics.read(step_file(low_order("REVOLUTE_PAIR", flags("turnZ"))))
    # An occurrence the import did not find once.
    claims, warnings = step_kinematics.resolve(mechanism, {10: 2, 11: 1})
    assert claims is None and "found 2 times" in warnings[0]

    # A product the arm's link is made of, used twice.
    mechanism["occurrences"][12] = {"relating": 3, "related": 6}
    claims, warnings = step_kinematics.resolve(mechanism, {10: 1, 11: 1, 12: 1})
    assert claims is None and "used 2 times" in warnings[0]


def test_a_link_that_names_its_occurrence_twice_is_made_of_it_once():
    """The occurrence itself, and the definition only it uses: one link, one member, and its frame either way."""
    mechanism = {
        "occurrences": {10: {"relating": 3, "related": 9}},
        "links": {1: {"name": "arm", "members": [("occurrence", 10), ("definition", 9)], "frame": ("definition", 9)}},
    }
    claims, warnings = step_kinematics.resolve(mechanism, {10: 1})
    assert claims == {"arm": {"occurrences": [10], "root": False, "frame": 10}}
    assert warnings == []


def test_a_link_made_of_the_whole_assembly_is_the_root():
    mechanism = {
        "occurrences": {10: {"relating": 3, "related": 9}},
        "links": {
            1: {"name": "frame", "members": [("definition", 3)], "frame": ("definition", 3)},
            2: {"name": "wheel", "members": [("occurrence", 10)], "frame": ("occurrence", 10)},
        },
    }
    claims, _ = step_kinematics.resolve(mechanism, {10: 1})
    assert claims["frame"] == {"occurrences": [], "root": True, "frame": "root"}
    assert claims["wheel"]["occurrences"] == [10]

    # Two links of one occurrence.
    mechanism["links"][1]["members"] = [("occurrence", 10)]
    claims, warnings = step_kinematics.resolve(mechanism, {10: 1})
    assert claims is None and "in both" in warnings[0]
