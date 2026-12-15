#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The two print checks, 'printability' and 'print-time', end to end on 'data/print_checks'.

Each part of the package is one question with a known answer: a fin thinner than
a line and one two lines wide, a T printed stem down and plate down, a block over
a tunnel 25 mm wide and one 8 mm wide, a block allowed a minute and one allowed
ten hours, an assembly that places a printed part twice beside a part and a
sub-assembly bought whole, and parts that state too little to be judged, say
they are not made, or are bought. Every limit is the package's own: its printer
and its material state them, and PartCAD assumes none ('partcad.print_limits').
They are asked as the IDE's Qualification tabs ask them ('partcad.qual.report'),
with the route really written in a sandbox and really sectioned --
`test_cam_printability.py` and `test_print_time.py` hold the arithmetic to its
numbers, and this holds the checks to what they say about it.
"""

import asyncio
import os
import shutil

import pytest
from cache_config import CacheUserConfig

import partcad as pc
from partcad import cam as pc_cam
from partcad import shape as pc_shape
from partcad.cache import Cache
from partcad.qual import highlight, report

# What the package's printer and its material state, as the checks ask them.
LIMITS = {"maxOverhangAngle": 45.0, "minWall": 0.45, "maxBridge": 10.0}

DATA = os.path.join(os.path.dirname(__file__), "data", "print_checks")


@pytest.fixture(scope="module")
def ctx():
    # Asked afresh: a verdict another run left in the cache says what it found
    # in that run's words, and a pass it left says nothing at all.
    config = pc.UserConfig()
    config.cache_bypass = True
    return pc.Context(os.path.join(DATA, "partcad.yaml"), user_config=config)


def _checks(ctx, name, kind="part"):
    shape = ctx.get_part("//:%s" % name) if kind == "part" else ctx._get_assembly(":%s" % name)
    assert shape is not None, name
    tests = [test for test in ctx.get_all_tests() if test.name in ("printability", "print-time")]
    results = asyncio.run(report.run_async(ctx, shape, tests=tests))
    return {result.name: result for result in results}


def _said(result, level=None):
    return [finding["text"] for finding in result.findings if level is None or finding["level"] == level]


#
# printability
#


def test_a_wall_thinner_than_its_printer_s_line_fails_and_is_drawn(ctx):
    printability = _checks(ctx, "fin-030")["printability"]
    assert printability.status == report.FAILED
    assert _said(printability, "error") == [
        "a wall 0.30 mm thick, thinner than the 0.45 mm line its printer lays ('fff: lineWidth'), "
        "from z 2.1 to 11.9 mm: nothing is printed there"
    ]
    (artifact,) = printability.artifacts
    assert artifact["name"] == "fin-030/printability/thin-walls"
    assert artifact[highlight.FOCUS_KEY] == highlight.FOCUS
    (callout,) = artifact[highlight.FEATURES_KEY]
    assert callout["label"] == "z 2.1 mm: a 0.30 mm wall"
    assert callout["at"][2] == pytest.approx(2.1, abs=0.2)


def test_a_part_may_allow_thinner_walls_than_its_printer_s_line(ctx):
    printability = _checks(ctx, "fin-030-allowed")["printability"]
    assert printability.status == report.PASSED
    (sentence,) = _said(printability, "info")
    assert sentence.endswith(
        "no wall is thinner than the 0.25 mm this part allows ('qual: topology: printability: minWall')"
    )


def test_a_wall_two_lines_wide_passes(ctx):
    printability = _checks(ctx, "fin-080")["printability"]
    assert printability.status == report.PASSED
    assert printability.artifacts == []


def test_a_tee_printed_stem_down_warns_of_its_plate(ctx):
    printability = _checks(ctx, "tee")["printability"]
    assert printability.status == report.WARNED
    (sentence,) = _said(printability, "warning")
    assert sentence == (
        "200 mm² hangs past vertical by more than the 45° TPLA holds up ('fff: maxOverhangAngle'), with a free "
        "edge (2 places, the largest 100 mm² at z 20.1 mm): it needs support, which its router "
        "('//builtin/cam:gcode') does not lay - print it along another axis ('fff: along:'), or have a router that "
        "lays support write its route"
    )
    (artifact,) = printability.artifacts
    assert artifact["name"] == "tee/printability/overhangs"
    assert len(artifact[highlight.FEATURES_KEY]) == 2


def test_the_same_tee_printed_plate_down_passes(ctx):
    printability = _checks(ctx, "tee-upright")["printability"]
    assert printability.status == report.PASSED
    assert printability.artifacts == []


def test_a_bridge_longer_than_its_material_holds_up_warns(ctx):
    printability = _checks(ctx, "tunnel-25")["printability"]
    assert printability.status == report.WARNED
    assert _said(printability, "warning") == [
        "a bridge spans 25.0 mm at z 10.1 mm, longer than the 10 mm TPLA holds up ('fff: maxBridge'): it sags"
    ]
    (artifact,) = printability.artifacts
    assert artifact["name"] == "tunnel-25/printability/long-bridges"


def test_a_bridge_its_material_holds_up_passes_and_says_where_each_limit_came_from(ctx):
    printability = _checks(ctx, "tunnel-8")["printability"]
    assert printability.status == report.PASSED
    assert _said(printability, "info") == [
        "nothing hangs past the 45° TPLA holds up ('fff: maxOverhangAngle'); its longest bridge spans 8.0 mm, "
        "within the 10 mm TPLA holds up ('fff: maxBridge'); and no wall is thinner than the 0.45 mm line its "
        "printer lays ('fff: lineWidth')"
    ]


def test_a_part_s_own_limits_stand_in_for_a_material(ctx):
    printability = _checks(ctx, "tunnel-25-own")["printability"]
    assert printability.status == report.PASSED
    (sentence,) = _said(printability, "info")
    assert "within the 30 mm this part allows ('qual: topology: printability: maxBridge')" in sentence
    assert sentence.startswith("nothing hangs past the 50° this part allows")


def test_neither_asks_a_part_that_is_not_printed(ctx):
    results = _checks(ctx, "tee-design")
    assert results["printability"].status == report.NOT_APPLICABLE
    assert results["print-time"].status == report.NOT_APPLICABLE


@pytest.mark.parametrize(
    "name, reason",
    [
        ("block-not-made", "it says it is not manufacturable ('manufacturable: false'), so nobody prints it"),
        ("block-bought", "it is bought ('vendor:' and 'sku:'), not printed"),
    ],
)
def test_neither_applies_to_what_is_not_made_or_is_bought(ctx, name, reason):
    """Even with nothing stated: the data a check needs is owed only by what is to be made."""
    for result in _checks(ctx, name).values():
        assert result.status == report.NOT_APPLICABLE
        assert _said(result) == [reason]


def test_a_part_that_states_nothing_is_not_judged_against_a_guess(ctx):
    results = _checks(ctx, "block-unstated")
    printability, timed = results["printability"], results["print-time"]
    assert printability.status == report.FAILED
    assert _said(printability, "error") == [
        "not checked: it names no printer ('manufacturing: fff:') to say how wide a line it lays or how thick a "
        "layer it lays: state 'lineWidth:' and 'layerHeight:' there",
        "not checked: it names no material ('properties: material:') to say how steep an overhang it holds up or "
        "how long a bridge it holds up: name one whose 'fff:' states 'maxOverhangAngle:' and 'maxBridge:', or "
        "state 'maxOverhangAngle:' and 'maxBridge:' on the part ('qual: topology: printability:')",
    ]
    assert timed.status == report.FAILED
    (sentence,) = _said(timed, "error")
    assert sentence.startswith("not timed: it names no printer ('manufacturing: fff:') to say how wide a line")
    assert sentence.endswith(
        "state 'lineWidth:', 'layerHeight:', 'feed:', 'travel:', 'acceleration:' and 'jerk:' there"
    )


def test_each_figure_a_printer_or_a_material_leaves_out_is_named(ctx):
    results = _checks(ctx, "block-plain")
    assert _said(results["printability"], "error") == [
        "not checked: its printer does not say how thick a layer it lays ('fff: layerHeight:')",
        "not checked: its material '//:pla-plain' does not say how steep an overhang it holds up: state "
        "'fff: maxOverhangAngle:' there, or 'qual: topology: printability: maxOverhangAngle:' on the part",
        "not checked: its material '//:pla-plain' does not say how long a bridge it holds up: state "
        "'fff: maxBridge:' there, or 'qual: topology: printability: maxBridge:' on the part",
    ]
    assert [sentence.split("(")[-1] for sentence in _said(results["print-time"], "error")] == [
        "'fff: layerHeight:')",
        "'fff: feed:')",
        "'fff: travel:')",
        "'fff: acceleration:')",
        "'fff: jerk:')",
    ]


#
# print-time
#


def test_the_time_is_said_and_is_a_failure_only_above_the_limit(ctx):
    slow = _checks(ctx, "block-slow")["print-time"]
    assert slow.status == report.FAILED
    assert _said(slow, "error") == ["prints in about 2 min, longer than the 1 min it allows"]
    quick = _checks(ctx, "block-quick")["print-time"]
    assert quick.status == report.PASSED
    assert _said(quick, "info") == [
        "prints in about 2 min on PartCAD's own route, as its printer states it (printing at 30 mm/s, travelling "
        "at 150 mm/s, 1000 mm/s², jerk 8 mm/s, no supports, no heating)"
    ]


def test_an_assembly_sums_its_printed_parts_as_placed_and_not_what_it_buys(ctx):
    def seconds(name):
        part = ctx.get_part("//:%s" % name)
        return asyncio.run(part.printability_async(ctx, LIMITS))["stats"]["print_time"]

    from partcad import print_time

    expected = 2 * seconds("block") + seconds("fin-080")
    kit = _checks(ctx, "kit", "assembly")["print-time"]
    assert kit.status == report.PASSED
    assert _said(kit, "info") == [
        "its 3 printed parts take about %s to print; the longest is 'fin-080', %s"
        % (print_time.describe(expected), print_time.describe(seconds("fin-080")))
    ]


def test_an_assembly_with_one_printed_part_names_it(ctx):
    one = _checks(ctx, "one", "assembly")["print-time"]
    (sentence,) = _said(one, "info")
    assert sentence.startswith("its one printed part, 'tunnel-8', takes about ")


def test_an_assembly_that_is_bought_is_not_timed(ctx):
    bought = _checks(ctx, "bought", "assembly")["print-time"]
    assert bought.status == report.NOT_APPLICABLE
    assert _said(bought) == ["it is bought ('vendor:' and 'sku:'), not printed"]


def test_an_assembly_names_every_part_it_cannot_time(ctx):
    timed = _checks(ctx, "kit-unstated", "assembly")["print-time"]
    assert timed.status == report.FAILED
    (sentence,) = _said(timed, "error")
    assert sentence.startswith("'block-unstated' cannot be timed: it names no printer ('manufacturing: fff:')")


def test_an_assembly_that_is_not_made_is_not_timed(ctx):
    timed = _checks(ctx, "kit-not-made", "assembly")["print-time"]
    assert timed.status == report.NOT_APPLICABLE


#
# What both ask
#


def test_the_print_is_routed_once_and_asked_again_from_the_cache(tmp_path, monkeypatch):
    config = pc.UserConfig()
    context = pc.Context(os.path.join(DATA, "partcad.yaml"), user_config=config)
    # A cache of this test's own, so that "once" is not an earlier run's.
    context.cache_artifacts = Cache("artifacts", user_config=CacheUserConfig(tmp_path / "state"))
    runs = []
    run = pc_shape.Shape._run_implementation_locked

    async def counted(self, *args, **kwargs):
        runs.append(self.name)
        return await run(self, *args, **kwargs)

    monkeypatch.setattr(pc_shape.Shape, "_run_implementation_locked", counted)
    tee = context.get_part("//:tee")

    async def twice_at_once():
        return await asyncio.gather(tee.printability_async(context, LIMITS), tee.printability_async(context, LIMITS))

    first, second = asyncio.run(twice_at_once())
    assert runs == ["tee"]
    again = asyncio.run(tee.printability_async(context, LIMITS))
    assert runs == ["tee"]
    for answer in (first, second, again):
        assert answer["printability"]["overhang_area"] == pytest.approx(200.0, abs=5.0)
        assert answer["stats"]["print_time"] > 0
        # Timed at what its printer states, and nothing else.
        model = answer["stats"]["print_time_model"]
        assert model["rapid"] == pytest.approx(150.0) and model["accelExtruding"] == 1000.0
        assert answer["declared"] is True
    # What was analysed is the design: the print itself, the route's deposit,
    # has lines with gaps between them that would read as walls too thin.
    assert again["printability"]["thin_walls"] == []
    # The highlights come back from the cache as geometry, as they went in.
    assert set(again["printability"]["highlights"]) == {"overhangs"}


def test_a_printer_that_does_not_say_how_it_moves_is_not_timed(ctx):
    """'pc cam' writes its route all the same, and says why there is no time."""
    answer = asyncio.run(ctx.get_part("//:block-plain").printability_async(ctx))
    assert answer["printability"] is None
    stats = answer["stats"]
    assert "print_time" not in stats
    assert stats["print_time_missing"] == ["travel", "acceleration", "jerk"]
    said = pc_cam.route_report("//:block-plain", {"filepath": "block.nc", "stats": stats})
    assert "not timed: its printer does not say 'fff: travel', 'fff: acceleration', 'fff: jerk'" in said


def test_only_a_print_is_asked(ctx):
    with pytest.raises(pc_cam.CamConfigError, match="not printed"):
        asyncio.run(ctx.get_part("//:tee-design").printability_async(ctx))
    with pytest.raises(pc_cam.CamConfigError, match="printed on an 'fff'"):
        asyncio.run(ctx.get_part("//:tee").printability_async(ctx, machine="cnc"))


def test_a_parameter_that_is_not_a_number_fails_naming_it(tmp_path):
    package = tmp_path / "package"
    shutil.copytree(DATA, package)
    text = (package / "partcad.yaml").read_text()
    text = text.replace(
        "  tee-upright:\n",
        "  tee-upright:\n    qual:\n      topology:\n        printability:\n          maxBridge: far\n",
    )
    (package / "partcad.yaml").write_text(text)
    config = pc.UserConfig()
    config.cache_bypass = True
    context = pc.Context(str(package / "partcad.yaml"), user_config=config)
    printability = _checks(context, "tee-upright")["printability"]
    assert printability.status == report.FAILED
    assert "'qual: topology: printability: maxBridge:' is a number" in _said(printability, "error")[0]


#
# What a package may write, and what a remembered pass says
#


def _schema_errors(config):
    import jsonschema

    from partcad.lint.all import get_partcad_schema

    schema = get_partcad_schema()
    validator = jsonschema.validators.validator_for(schema)(schema)
    return list(validator.iter_errors(config))


def _part(**qual):
    return {"parts": {"bracket": {"type": "step", "manufacturing": {"method": "additive"}, "qual": qual}}}


@pytest.mark.parametrize(
    "qual",
    [
        {"topology": {"printability": {}}},
        {
            "topology": {
                "printability": {"maxOverhangAngle": 50, "maxOverhangArea": 20, "maxBridge": 15, "minWall": 0.4}
            }
        },
        {"topology": {"printability": {"maxOverhangAngle": 0, "maxOverhangArea": 0, "maxBridge": 0, "minWall": 0}}},
        {"basic": {"print-time": {"maxMinutes": 90}}},
        {"basic": {"print-time": {"maxMinutes": 0.5}}},
    ],
)
def test_the_schema_takes_both_sections(qual):
    assert _schema_errors(_part(**qual)) == []


@pytest.mark.parametrize(
    "qual",
    [
        {"topology": {"printability": {"maxOverhangAngle": 90}}},
        {"topology": {"printability": {"maxOverhangAngle": -5}}},
        {"topology": {"printability": {"maxOverhangArea": -1}}},
        {"topology": {"printability": {"maxBridge": "10 mm"}}},
        {"topology": {"printability": {"minWall": -0.1}}},
        {"topology": {"printability": {"maxOverhang": 45}}},
        {"basic": {"print-time": {"maxMinutes": 0}}},
        {"basic": {"print-time": {"maxMinutes": 60, "minutes": 60}}},
    ],
    ids=[
        "angle 90",
        "angle below 0",
        "negative area",
        "a length with a unit",
        "negative wall",
        "an unknown key",
        "no time at all",
        "an unknown key of print-time",
    ],
)
def test_the_schema_refuses_what_the_checks_would(qual):
    assert _schema_errors(_part(**qual))


def test_the_time_is_kept_with_a_remembered_pass_and_said_again(monkeypatch):
    """A pass is one byte unless it left something to read; the time is what 'print-time' is for."""
    from types import SimpleNamespace

    from partcad.qual import qualification
    from partcad.qual.basic.print_time import PrintTimeTest
    from partcad.qual.topology.printability import PrintabilityTest

    shape = SimpleNamespace(project_name="//p", name="bracket")
    for check, kept in ((PrintTimeTest(), True), (PrintabilityTest(), False)):
        token = qualification._reasons.set((check, shape, []))
        try:
            check.info(shape, "prints in about %s", "4 min")
            reasons = qualification._reasons.get()[2]
        finally:
            qualification._reasons.reset(token)
        record = check._record(check.TEST_PASSED, reasons)
        assert (len(record) > 1) is kept
        if not kept:
            continue
        said = []
        monkeypatch.setattr(check, "info", lambda shape, *args: said.append(args[0] % args[1:]))
        assert asyncio.run(check._replay_async(None, shape, record)) is check.TEST_PASSED
        assert said == ["prints in about 4 min"]


#
# What a run that cannot ask everything still says
#


def _print_time_with(ctx, monkeypatch, answers, max_minutes):
    """The kit's print-time, each part's time replaced: seconds, or None for a sandbox that is not there."""
    from partcad.qual.basic.print_time import PrintTimeTest

    async def timed(self, ctx_, shape, part, test_ctx):
        seconds = answers[part.name]
        if seconds is None:
            test_ctx[self.NOT_CACHEABLE] = True
            self.info(shape, "not timed: no sandbox")
            return self.TEST_PASSED
        return seconds, {"router": "//builtin/cam:gcode"}

    monkeypatch.setattr(PrintTimeTest, "_time", timed)
    monkeypatch.setattr(PrintTimeTest, "params", lambda self, shape: {"maxMinutes": max_minutes})
    check = PrintTimeTest()
    test_ctx = {}
    verdict = asyncio.run(check.test([], ctx, ctx._get_assembly(":kit"), test_ctx))
    return check, verdict, test_ctx


def test_a_part_that_cannot_be_timed_does_not_hide_one_that_is_too_slow(ctx, monkeypatch):
    """The fin alone takes two hours of the hour the kit allows; the block's sandbox is not there."""
    check, verdict, test_ctx = _print_time_with(ctx, monkeypatch, {"block": None, "fin-080": 7200.0}, 60)
    assert verdict is check.TEST_FAILED
    # A run that could not ask everything is not remembered.
    assert test_ctx.get(check.NOT_CACHEABLE) is True


def test_a_part_that_cannot_be_timed_leaves_the_kit_untimed_but_not_failed(ctx, monkeypatch):
    check, verdict, test_ctx = _print_time_with(ctx, monkeypatch, {"block": None, "fin-080": 600.0}, 60)
    assert verdict is check.TEST_PASSED
    assert test_ctx.get(check.NOT_CACHEABLE) is True


def test_a_design_that_cannot_be_asked_about_is_not_remembered(ctx, monkeypatch):
    """A sandbox that failed to build the design is not the design failing to build: the next run asks again."""
    from partcad.qual.qualification import Qualification
    from partcad.qual.topology import printability as pc_printability

    async def broken(self, ctx_):
        raise RuntimeError("the sandbox went away")

    monkeypatch.setattr(pc.shape.Shape, "get_solidity_async", broken)
    test_ctx = {}
    problem = asyncio.run(pc_printability.subject_problem(ctx, ctx.get_part("//:block"), test_ctx))
    assert problem.endswith("does not build: 'manufacturability-additive' reports it")
    assert test_ctx.get(Qualification.NOT_CACHEABLE) is True
