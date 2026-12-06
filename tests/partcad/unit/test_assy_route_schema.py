#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The schema of a link's 'route:' section (issue #975, task 4.1).

A route has two 'ends', an optional 'through' list, 'via' and 'comment' (D14).
Each end and 'through' entry is a 'connectPorts' or a 'connect' built from those
sections, less the fields that make a joint, with 'lead' and 'via' beside it
(D8, D12). Only ends give 'with' or are free (D10). The wording of the findings
is pinned in 'tests/partcad_utils/test_assy_lint.py'.
"""

import jsonschema
import pytest

from partcad_utils.assy_lint import ASSY_SCHEMA, get_schema

PUMP = {"connectPorts": {"name": "pump", "to": "outlet"}}
TANK = {"connectPorts": {"name": "tank", "to": "inlet"}}
FREE = {"location": [[300, 0, 40], [0, 0, 1], 0]}
GROMMET = {"connectPorts": {"name": "panel", "to": "grommet"}}


def _assy(route, **link):
    return {"links": [{"part": "pump"}, {"part": "tank"}, dict({"part": "tube", "route": route}, **link)]}


def _validate(route, **link):
    jsonschema.validate(_assy(route, **link), get_schema(ASSY_SCHEMA))


@pytest.mark.parametrize(
    "route",
    [
        {"ends": [PUMP, TANK]},
        {"ends": [dict(PUMP, lead=10), dict(TANK, lead=0)], "via": [[75, 20, 90]], "comment": "behind the bracket"},
        # An end by interface, with 'with', and 'how' on both kinds of entry.
        {
            "ends": [
                {"connect": {"with": "push-fit", "name": "manifold", "to": "push-fit-6mm", "how": {"snapIn": True}}},
                {"connectPorts": {"with": "barb-end", "name": "tank", "to": "inlet", "comment": "pushed on"}},
            ],
            "through": [{"connect": {"name": "panel", "toPort": "grommet", "how": {"pushForceMax": 2}}}],
        },
        # No 'with' anywhere: a plain tube.
        {"ends": [PUMP, TANK], "through": [GROMMET]},
        # Tree paths are names like any other to the schema.
        {"ends": [{"connectPorts": {"name": "reactor/core", "to": "thermistor-well"}}, TANK]},
        # Waypoints on each entry they lead to.
        {
            "ends": [PUMP, dict(TANK, via=[[160, 0, 60], [170, 0, 40]])],
            "through": [dict(GROMMET, via=[[30, 0, -40]], lead=5), {"connectPorts": {"name": "frame", "to": "clip"}}],
        },
        # A free end, either one.
        {"ends": [dict(FREE, lead=20), TANK]},
        {"ends": [PUMP, FREE], "via": [[200, 0, 120]]},
        {"ends": [PUMP, dict(FREE, via=[[200, 0, 120]])], "through": [GROMMET]},
    ],
    ids=[
        "plain",
        "lead-via-comment",
        "connect-with-how",
        "no-with",
        "tree-path",
        "via-per-entry",
        "free-first",
        "free-second",
        "free-through-via",
    ],
)
def test_a_valid_route(route):
    _validate(route)


@pytest.mark.parametrize(
    "route, link",
    [
        # Mutually exclusive with every other way of placing a link.
        ({"ends": [PUMP, TANK]}, {"connectPorts": {"name": "pump"}}),
        ({"ends": [PUMP, TANK]}, {"connect": {"name": "pump"}}),
        ({"ends": [PUMP, TANK]}, {"location": [[0, 0, 0], [0, 0, 1], 0]}),
        # Exactly two ends.
        ({}, {}),
        ({"ends": [PUMP]}, {}),
        ({"ends": [PUMP, GROMMET, TANK]}, {}),
        # No joint at an end or a 'through' entry.
        ({"ends": [{"connect": {"name": "pump", "joint": "j"}}, TANK]}, {}),
        ({"ends": [{"connect": {"name": "pump", "motion": "fixed"}}, TANK]}, {}),
        ({"ends": [{"connect": {"name": "pump", "physics": {"damping": 0.1}}}, TANK]}, {}),
        ({"ends": [{"connectPorts": {"name": "pump", "exploded": 5}}, TANK]}, {}),
        ({"ends": [{"connectPorts": {"name": "pump", "interferes": "tank"}}, TANK]}, {}),
        ({"ends": [PUMP, TANK], "through": [{"connect": {"name": "panel", "motion": "fixed"}}]}, {}),
        ({"ends": [PUMP, TANK], "through": [{"connect": {"name": "panel", "joint": "j"}}]}, {}),
        # One connection per entry.
        ({"ends": [dict(PUMP, connect={"name": "pump"}), TANK]}, {}),
        ({"ends": [PUMP, TANK], "through": [dict(GROMMET, connect={"name": "panel"})]}, {}),
        ({"ends": [{"lead": 5}, TANK]}, {}),
        # The cable has no end at a 'through' entry.
        ({"ends": [PUMP, TANK], "through": [{"connectPorts": {"with": "x", "name": "panel", "to": "grommet"}}]}, {}),
        ({"ends": [PUMP, TANK], "through": [{"connect": {"withPort": "x", "name": "panel"}}]}, {}),
        ({"ends": [PUMP, TANK], "through": [{"connect": {"withInstance": "x", "name": "panel"}}]}, {}),
        ({"ends": [PUMP, TANK], "through": [{"connect": {"withParams": {}, "name": "panel"}}]}, {}),
        ({"ends": [PUMP, TANK], "through": [dict(GROMMET, **{"with": "x"})]}, {}),
        # Waypoints (D12).
        ({"ends": [dict(PUMP, via=[[0, 0, 10]]), TANK]}, {}),
        ({"ends": [PUMP, TANK], "through": [GROMMET], "via": [[0, 0, 10]]}, {}),
        ({"ends": [PUMP, dict(TANK, via=[[0, 0, 10]])], "via": [[0, 0, 20]]}, {}),
        ({"ends": [PUMP, TANK], "via": [[0, 0]]}, {}),
        # Free ends (D10).
        ({"ends": [PUMP, TANK], "through": [FREE]}, {}),
        ({"ends": [FREE, dict(FREE, lead=5)]}, {}),
        ({"ends": [dict(PUMP, **FREE), TANK]}, {}),
        ({"ends": [PUMP, dict(FREE, connect={"name": "tank"})]}, {}),
        ({"ends": [dict(FREE, **{"with": "start"}), TANK]}, {}),
        # Plain values.
        ({"ends": [dict(PUMP, lead=-1), TANK]}, {}),
        ({"ends": [PUMP, TANK], "lead": 5}, {}),
    ],
    ids=[
        "and-connectPorts",
        "and-connect",
        "and-location",
        "no-ends",
        "one-end",
        "three-ends",
        "end-joint",
        "end-motion",
        "end-physics",
        "end-exploded",
        "end-interferes",
        "through-motion",
        "through-joint",
        "end-connect-and-connectPorts",
        "through-connect-and-connectPorts",
        "end-without-connection",
        "through-with",
        "through-withPort",
        "through-withInstance",
        "through-withParams",
        "through-entry-with",
        "via-on-first-end",
        "route-via-and-through",
        "via-on-route-and-second-end",
        "via-not-a-point",
        "free-through",
        "every-end-free",
        "free-end-and-connectPorts",
        "free-end-and-connect",
        "with-on-free-end",
        "negative-lead",
        "lead-on-route",
    ],
)
def test_an_invalid_route_is_refused(route, link):
    with pytest.raises(jsonschema.ValidationError):
        _validate(route, **link)


def test_route_entries_are_built_from_the_connection_sections():
    """A field added to 'connect' or 'connectPorts' reaches route entries without being written twice (D8)."""
    definitions = get_schema(ASSY_SCHEMA)["definitions"]
    assert {"$ref": "#/definitions/connect"} in definitions["routeEndConnect"]["allOf"]
    assert {"$ref": "#/definitions/connectPorts"} in definitions["routeEndConnectPorts"]["allOf"]
    assert {"$ref": "#/definitions/routeEndConnect"} in definitions["routeThroughConnect"]["allOf"]
    assert {"$ref": "#/definitions/routeEndConnectPorts"} in definitions["routeThroughConnectPorts"]["allOf"]
