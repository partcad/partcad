#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an object says it is as a tool: its 'tool:' section ('partcad.tool')."""

import pytest

from partcad import tool

NAME = "//shop:mini"


def _refused(section, name=NAME):
    with pytest.raises(tool.ToolError) as refused:
        tool.of_config(name, {"tool": section})
    return str(refused.value)


def test_what_says_nothing_of_it_is_no_tool():
    assert tool.of_config(NAME, {"type": "step"}) is None


def test_a_tool_says_which_kind_it_is():
    assert "does not say what 'type:' of tool it is" in _refused({})
    said = _refused({"type": "printer"})
    assert "'printer'" in said and "'3d-printer'" in said
    assert "is not a section" in _refused(["driver"])


def test_a_kind_takes_what_that_kind_has():
    said = _refused({"type": "driver", "interfaces": {"tip": "ph2"}, "size": 2})
    assert "'size:'" in said and "'driver'" in said
    said = _refused({"type": "driver", "interfaces": {"tip": "ph2", "head": "x"}})
    assert "'head:'" in said and "'grip:'" in said


@pytest.mark.parametrize("kind, needed", [("driver", "tip"), ("holder", "hold")])
def test_a_tool_for_putting_things_together_says_what_it_does_it_with(kind, needed):
    assert "'%s:'" % needed in _refused({"type": kind})
    assert tool.of_config(NAME, {"tool": {"type": kind, "interfaces": {needed: "x"}}}).kind.name == kind


def test_an_interface_is_named_by_itself_by_an_instance_or_by_both():
    section = {
        "type": "driver",
        "interfaces": {"tip": "//pub/std/bits:ph2", "grip": ["thumb", {"interface": "finger", "instance": "index"}]},
    }
    assert tool.of_config(NAME, {"tool": section}).roles == [
        tool.Role("tip", "//pub/std/bits:ph2", None),
        tool.Role("grip", None, "thumb"),
        tool.Role("grip", "finger", "index"),
    ]
    assert "neither an interface" in _refused({"type": "driver", "interfaces": {"tip": {"instance": "x"}}})


class _WithPorts:
    """What an object that implements interfaces is asked for."""

    def __init__(self, implemented):
        self._implemented = implemented

    def get_interfaces(self):
        return self._implemented

    def implemented_name(self, name):
        return name if name in self._implemented else None


class _Object:
    def __init__(self, implemented):
        self.with_ports = _WithPorts(implemented)


HELD = {
    "//shop:ph2": {"": {"tip": 1}},
    "//shop:finger": {"thumb": {"pad": 2}, "index": {"pad": 3}},
    "//shop:hook": {"index": {"end": 4}},
}


def _interfaces(interfaces):
    read = tool.of_config(NAME, {"tool": {"type": "driver", "interfaces": interfaces}})
    found = tool.interfaces_of(read, _Object(HELD))
    return {role: [(one["interface"], one["instance"]) for one in held] for role, held in found.items()}


def test_an_interface_named_alone_is_every_instance_of_it():
    """The two points a hand holds a screwdriver by are one name."""
    assert _interfaces({"tip": "ph2", "grip": "finger"}) == {
        "tip": [("//shop:ph2", "")],
        "grip": [("//shop:finger", "thumb"), ("//shop:finger", "index")],
    }


def test_an_instance_is_found_by_its_name_where_one_interface_has_it():
    assert _interfaces({"tip": "ph2", "grip": "thumb"})["grip"] == [("//shop:finger", "thumb")]
    with pytest.raises(tool.ToolError, match="'//shop:finger' and of '//shop:hook'"):
        _interfaces({"tip": "ph2", "grip": "index"})
    grip = {"interface": "finger", "instance": "index"}
    assert _interfaces({"tip": "ph2", "grip": grip})["grip"] == [("//shop:finger", "index")]


def test_what_the_object_does_not_have_is_refused_with_what_it_does():
    with pytest.raises(tool.ToolError, match="neither an interface.*It implements '//shop:ph2'"):
        _interfaces({"tip": "ph3"})
    with pytest.raises(tool.ToolError, match="which //shop:mini does not implement"):
        _interfaces({"tip": "//elsewhere:ph2"})
    with pytest.raises(tool.ToolError, match="it has 'thumb', 'index'"):
        _interfaces({"tip": "ph2", "grip": {"interface": "finger", "instance": "pinky"}})
