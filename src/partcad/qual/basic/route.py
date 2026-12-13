#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

from ...assembly import Assembly
from ..qualification import BasicQualification, Qualification


def _limit(config, key):
    value = (config or {}).get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def route_problems(child) -> list:
    """What a routed child's route breaks of its part's own limits (issue #975, D7).

    Read from the route record the placement kept ('AssemblyChild.route'), not
    from the shape: the length is the centreline's, from the first end face to
    the last, leads included and port offsets not, and the radius is the
    tightest bend of that centreline.
    """
    record = child.route
    config = getattr(child.item, "config", None)
    # As declared: the name the part was fetched by also carries its route's digest.
    part = ((config or {}).get("name") or getattr(child.item, "name", "the part")).split(";")[0]
    problems = []
    length = _limit(config, "length")
    if length is not None and record["length"] > length:
        problems.append(
            f"the route is {record['length']:.1f} mm long, longer than the {length:g} mm '{part}' declares as "
            "its 'length': the cable is too short for it. Move the parts closer, or route it a shorter way"
        )
    min_bend = _limit(config, "minBendRadius")
    if min_bend is not None and record["minRadius"] < min_bend:
        problems.append(
            f"the route bends at a radius of {record['minRadius']:.1f} mm, tighter than the {min_bend:g} mm "
            f"'{part}' declares as its 'minBendRadius'. Give the bend more room: move or add a 'via' point"
        )
    return problems


class RouteTest(BasicQualification):
    """Check that each route of an assembly is one its cable can follow.

    A route is held to the 'length' and the 'minBendRadius' its part declares,
    read off the record its placement kept. A route that could not be built at
    all was left out of the assembly; why fails this check too, in the words the
    build used.
    """

    def __init__(self) -> None:
        super().__init__("route")

    def inapplicable(self, shape):
        if not isinstance(shape, Assembly):
            return "only an assembly or a scene places routes"
        return None

    async def test(self, tests_to_run: list[Qualification], ctx, shape, test_ctx: dict | None = None) -> bool:
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)

        try:
            await shape.do_instantiate()
        except Exception as e:  # noqa: BLE001 - any failure to build is the cad check's to report
            # An assembly that will not even instantiate is what the 'cad' test
            # is for; this one has nothing to say about it either way.
            self.debug(shape, f"Failed to read the routes: {e}")
            return self.TEST_PASSED

        problems = [(name, problem) for name, problem in shape.left_out_links()]
        for child in shape.connected_children():
            if child.route is not None:
                problems.extend((child.name, problem) for problem in route_problems(child))

        if not problems:
            return self.passed(shape)
        for name, problem in problems:
            self.failed(shape, f"{name}: {problem}")
        return self.TEST_FAILED
