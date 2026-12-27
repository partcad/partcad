#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a Build vs Buy choice comes to on the lines of an object."""

from partcad_utils import bvb


def _node(name, buy=False, build=False, children=(), kind="part", **more):
    return {"name": name, "kind": kind, "buy": buy, "build": build, "children": list(children), **more}


def _tree():
    plate = _node("//p:plate", buy=True, build=True, stock=_node("//p:sheet", buy=True))
    unit = _node("//p:unit", buy=True, build=True, kind="assembly", children=[plate, _node("//p:screw", buy=True)])
    return _node("//p:top", build=True, kind="assembly", children=[unit, unit, _node("//p:screw", buy=True)])


def _needed(choices):
    return {name: line.count for name, line in bvb.lines(_tree(), choices).items() if line.count}


def test_what_is_under_a_bought_line_is_not_needed():
    assert _needed({}) == {"//p:top": 1, "//p:unit": 2, "//p:screw": 1}
    assert _needed({"//p:unit": "build"}) == {"//p:top": 1, "//p:unit": 2, "//p:plate": 2, "//p:screw": 3}
    assert _needed({"//p:unit": "build", "//p:plate": "build"})["//p:sheet"] == 2


def test_the_assembly_asked_about_is_looked_into_whatever_it_is_itself():
    """As 'pc bom' does: one that is sold whole, or whose own steps say nothing, still has its lines."""
    for changes in ({"build": False}, {"buy": True}, {"manufacturable": False}):
        tree = {**_tree(), **changes}
        assert bvb.lines(tree)["//p:unit"].count == 2
        assert bvb.no_longer_needed(tree, {}, {"//p:unit": "build"}) == []


def test_what_nobody_sells_is_looked_into_though_it_cannot_be_built_as_it_is_declared():
    """As 'pc bom' does: a sub-assembly placed by 'location:', with no SKU, is listed as its parts."""
    plate = _node("//p:plate", buy=True, build=True, stock=_node("//p:sheet", buy=True))
    for changes in ({"problems": ["a step"]}, {"build": True, "manufacturable": False}):
        unit = _node("//p:unit", kind="assembly", children=[plate], **changes)
        tree = _node("//p:top", build=True, kind="assembly", children=[unit])
        assert bvb.is_missing(unit) and not bvb.is_bought(unit)
        assert bvb.lines(tree)["//p:plate"].count == 1
        assert bvb.lines(tree)["//p:sheet"].count == 0
        assert bvb.lines(tree, {"//p:plate": "build"})["//p:sheet"].count == 1

    # One that is sold is bought whole, whatever is wrong with its steps.
    sold = _node("//p:unit", buy=True, kind="assembly", children=[plate], problems=["a step"])
    assert bvb.is_bought(sold, {"//p:unit": "build"})
    assert bvb.lines(_node("//p:top", build=True, kind="assembly", children=[sold]))["//p:plate"].count == 0


def test_a_line_is_what_it_is_where_it_is_needed():
    """Not where it is met first, inside something bought: that one may be overridden into being made."""

    def plate(manufacturable):
        return _node("//p:plate", buy=True, build=True, manufacturable=manufacturable)

    unit = _node("//p:unit", buy=True, build=True, kind="assembly", children=[plate(True)])
    tree = _node("//p:top", kind="assembly", manufacturable=False, children=[unit, plate(False)])

    line = bvb.lines(tree)["//p:plate"]
    assert line.count == 1 and line.node["manufacturable"] is False
    # Needed in both: it is the one that has to be made that counts, in either order.
    for children in ([unit, plate(False)], [plate(False), unit]):
        line = bvb.lines({**tree, "children": children}, {"//p:unit": "build"})["//p:plate"]
        assert line.count == 2 and line.node["manufacturable"] is True


def test_an_embedded_assembly_is_no_line_and_its_contents_are():
    inner = _node("//p:top/group", kind="assembly", embedded=True, children=[_node("//p:screw", buy=True)])
    tree = _node("//p:top", build=True, kind="assembly", children=[inner])

    assert list(bvb.lines(tree)) == ["//p:top", "//p:screw"]


def test_only_what_a_change_made_pointless_is_forgotten():
    choices = {"//p:unit": "build", "//p:plate": "build", "//p:screw": "build", "//p:gone": "build"}

    # The screw can only be bought and nothing here is called 'gone', which may
    # be so for a moment: neither is what the change was about.
    assert bvb.no_longer_needed(_tree(), choices, choices) == []
    # Bought whole, the unit needs no plate.
    assert bvb.no_longer_needed(_tree(), choices, {**choices, "//p:unit": "buy"}) == ["//p:plate"]
    # Not when it was the declaration that stopped the unit from being built.
    broken = _tree()
    for unit in broken["children"][:2]:
        unit["build"] = False
    assert bvb.no_longer_needed(broken, choices, {**choices, "//p:other": "build"}) == []


def test_a_line_that_cannot_be_chosen_for_says_why():
    assert bvb.lock_reason(_node("//p:a", buy=True, build=True)) is None
    assert "no manufacturing instructions" in bvb.lock_reason(_node("//p:a", buy=True))
    assert "only be built" in bvb.lock_reason(_node("//p:a", build=True))
    assert "neither" in bvb.lock_reason(_node("//p:a"))
    assert "manufacturable: false" in bvb.lock_reason(_node("//p:a", buy=True, build=True, manufacturable=False))

    many = _node("//p:a", buy=True, kind="assembly", problems=["step %d" % step for step in range(5)])
    assert bvb.lock_reason(many).endswith("step 0; step 1; step 2; and 2 more")
