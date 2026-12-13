#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The two print checks, 'printability' and 'print-time', end to end on 'data/print_checks'.

Each part of the package is one question with a known answer: a fin thinner than
a line and one two lines wide, a T printed stem down and plate down, a block over
a tunnel 25 mm wide and one 8 mm wide, a block allowed a minute and one allowed
ten hours, and an assembly that places a printed part twice beside a sub-assembly
bought whole. They are asked as the IDE's Qualification tabs ask them
('partcad.qual.report'), with the route really written in a sandbox and really
sectioned -- `test_cam_printability.py` and `test_print_time.py` hold the
arithmetic to its numbers, and this holds the checks to what they say about it.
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
from partcad.qual.topology import printability as pc_printability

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


@pytest.mark.parametrize("enforced", [False, True])
def test_a_wall_thinner_than_a_line_is_a_finding_and_is_drawn(ctx, monkeypatch, enforced):
    """A warning that says it is one for now; a failure once 'ENFORCED' (see the catalog)."""
    monkeypatch.setattr(pc_printability, "ENFORCED", enforced)
    printability = _checks(ctx, "fin-030")["printability"]
    assert printability.status == (report.FAILED if enforced else report.WARNED)
    (sentence,) = _said(printability, "error" if enforced else "warning")
    assert sentence.startswith("a wall 0.30 mm thick, thinner than the 0.45 mm line a printer lays")
    assert "with the default printer settings" in sentence
    tail = "from z 2.1 to 11.9 mm: nothing is printed there"
    assert sentence.endswith(tail if enforced else tail + " (a warning for now; a later release fails the part for it)")
    (artifact,) = printability.artifacts
    assert artifact["name"] == "fin-030/printability/thin-walls"
    assert artifact[highlight.FOCUS_KEY] == highlight.FOCUS
    (callout,) = artifact[highlight.FEATURES_KEY]
    assert callout["label"] == "z 2.1 mm: a 0.30 mm wall"
    assert callout["at"][2] == pytest.approx(2.1, abs=0.2)


def test_a_wall_two_lines_wide_passes(ctx):
    printability = _checks(ctx, "fin-080")["printability"]
    assert printability.status == report.PASSED
    assert printability.artifacts == []


def test_a_tee_printed_stem_down_warns_of_its_plate(ctx):
    printability = _checks(ctx, "tee")["printability"]
    assert printability.status == report.WARNED
    (sentence,) = _said(printability, "warning")
    assert sentence == (
        "200 mm² hangs more than 45° past vertical with a free edge (2 places, the largest 100 mm² at z 20.1 mm): "
        "it needs support, which PartCAD's route does not lay - print it along another axis ('fff: along:') or let "
        "a slicer support it"
    )
    (artifact,) = printability.artifacts
    assert artifact["name"] == "tee/printability/overhangs"
    assert len(artifact[highlight.FEATURES_KEY]) == 2


def test_the_same_tee_printed_plate_down_passes(ctx):
    printability = _checks(ctx, "tee-upright")["printability"]
    assert printability.status == report.PASSED
    assert printability.artifacts == []


def test_a_bridge_longer_than_the_limit_warns(ctx):
    printability = _checks(ctx, "tunnel-25")["printability"]
    assert printability.status == report.WARNED
    assert _said(printability, "warning") == [
        "a bridge spans 25.0 mm at z 10.1 mm, longer than the 10 mm this part allows"
    ]
    (artifact,) = printability.artifacts
    assert artifact["name"] == "tunnel-25/printability/long-bridges"


def test_a_bridge_under_the_limit_passes(ctx):
    assert _checks(ctx, "tunnel-8")["printability"].status == report.PASSED


def test_neither_asks_a_part_that_is_not_printed(ctx):
    results = _checks(ctx, "tee-design")
    assert results["printability"].status == report.NOT_APPLICABLE
    assert results["print-time"].status == report.NOT_APPLICABLE


#
# print-time
#


def test_the_time_is_said_and_is_a_failure_only_above_the_limit(ctx):
    slow = _checks(ctx, "block-slow")["print-time"]
    assert slow.status == report.FAILED
    assert _said(slow, "error") == ["prints in about 4 min, longer than the 1 min it allows"]
    quick = _checks(ctx, "block-quick")["print-time"]
    assert quick.status == report.PASSED
    (sentence,) = _said(quick, "info")
    assert sentence.startswith("prints in about 4 min on PartCAD's own route with the default printer settings (")
    assert sentence.endswith("travel 150 mm/s, 1000 mm/s², no supports, no heating)")


def test_an_assembly_sums_its_printed_parts_as_placed_and_not_what_it_buys_whole(ctx):
    def seconds(name):
        part = ctx.get_part("//:%s" % name)
        return asyncio.run(part.printability_async(ctx))["stats"]["print_time"]

    from partcad import print_time

    expected = 2 * seconds("block") + seconds("fin-080")
    kit = _checks(ctx, "kit", "assembly")["print-time"]
    assert kit.status == report.PASSED
    assert _said(kit, "info") == [
        "its 3 printed parts take about %s to print; the longest is 'fin-080', %s"
        % (print_time.describe(expected), print_time.describe(seconds("fin-080")))
    ]


def test_an_assembly_with_one_printed_part_names_it(ctx):
    bought = _checks(ctx, "bought", "assembly")["print-time"]
    (sentence,) = _said(bought, "info")
    assert sentence.startswith("its one printed part, 'tunnel-8', takes about ")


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
        return await asyncio.gather(tee.printability_async(context), tee.printability_async(context))

    first, second = asyncio.run(twice_at_once())
    assert runs == ["tee"]
    again = asyncio.run(tee.printability_async(context))
    assert runs == ["tee"]
    for answer in (first, second, again):
        assert answer["printability"]["overhang_area"] == pytest.approx(200.0, abs=5.0)
        assert answer["stats"]["print_time"] > 0
        assert answer["stats"]["print_time_model"]["version"] >= 1
        assert answer["declared"] is False
    # What was analysed is the design: the print itself, the route's deposit,
    # has lines with gaps between them that would read as walls too thin.
    assert again["printability"]["thin_walls"] == []
    # The highlights come back from the cache as geometry, as they went in.
    assert set(again["printability"]["highlights"]) == {"overhangs"}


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
