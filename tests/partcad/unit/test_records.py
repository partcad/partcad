#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a run keeps, written in its sandbox and read by PartCAD (docs/design/export-and-render.md, 3.2, 11.1)."""

import errno
import json
import os
import stat
import sys

import pytest

import partcad as pc
from partcad import output, records
from partcad_utils import simulation_state

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cae_support  # noqa: E402
import record  # noqa: E402

# --- The record writer, in the sandbox ------------------------------------------


def test_a_kept_file_and_a_kept_directory_are_copied_in_and_said_in_the_manifest(tmp_path):
    work, kept_in = tmp_path / "work", tmp_path / "record"
    (work / "case" / "system").mkdir(parents=True)
    (work / "job.inp").write_text("*NODE\n")
    (work / "case" / "system" / "controlDict").write_text("simpleFoam\n")
    kept_in.mkdir()

    kept = record.Record({record.KEY: str(kept_in)})
    assert kept.keep("inp", str(work / "job.inp")) == "job.inp"
    assert kept.keep("case", str(work / "case")) == "case"
    manifest = kept.write()

    assert manifest == {"version": record.VERSION, "kept": {"inp": ["job.inp"], "case": ["case"]}}
    assert json.loads((kept_in / record.MANIFEST).read_text()) == manifest
    assert (kept_in / "job.inp").read_text() == "*NODE\n"
    assert (kept_in / "case" / "system" / "controlDict").read_text() == "simpleFoam\n"


def test_a_file_already_in_the_record_stays_where_it_is(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "job.frd").write_text("results")
    kept = record.Record(directory=str(tmp_path))

    assert kept.keep("frd", str(tmp_path / "out" / "job.frd")) == "out/job.frd"
    assert kept.manifest()["kept"] == {"frd": ["out/job.frd"]}


def test_with_no_record_to_keep_in_nothing_is_kept_or_written(tmp_path):
    """An implementation run by a PartCAD from before records goes on as it did."""
    (tmp_path / "job.inp").write_text("x")
    kept = record.Record({})

    assert not kept
    assert kept.keep("inp", str(tmp_path / "job.inp")) is None
    assert kept.write() is None


@pytest.mark.parametrize("kind", ["", "a/b", None])
def test_a_type_is_a_plain_name(tmp_path, kind):
    (tmp_path / "f").write_text("x")
    with pytest.raises(ValueError):
        record.Record(directory=str(tmp_path / "r")).keep(kind, str(tmp_path / "f"))


def test_the_sandbox_and_the_core_name_the_record_alike():
    assert (record.KEY, record.MANIFEST) == (records.KEY, records.MANIFEST)
    assert cae_support.Record is record.Record


# --- What PartCAD reads of it ----------------------------------------------------


@pytest.mark.parametrize(
    "declared, kept",
    [
        ({"keeps": ["inp", "frd"]}, {"inp": {}, "frd": {}}),
        (
            {"keeps": {"case": {"directory": True, "desc": "the case"}}},
            {"case": {"directory": True, "desc": "the case"}},
        ),
        ({}, {}),
        (None, {}),
    ],
)
def test_what_an_implementation_keeps_is_its_declaration(declared, kept):
    assert records.kept_declared(declared) == kept


def test_keeps_is_said_to_no_script_and_keyed_in_no_run():
    impl = output.Implementation(output.CAE, "fea", {"path": "fea.py", "keeps": ["inp"], "mesh_size": 2.0})
    assert output.KEEPS_KEY in output.RESERVED_KEYS
    assert output.KEEPS_KEY not in impl.keyed_config


def _a_record(tmp_path):
    (tmp_path / "case" / "constant").mkdir(parents=True)
    (tmp_path / "case" / "constant" / "U").write_text("U")
    (tmp_path / "case" / "p").write_text("p")
    (tmp_path / "job.inp").write_text("deck")
    (tmp_path / records.MANIFEST).write_text(json.dumps({"version": 1, "kept": {"inp": ["job.inp"], "case": ["case"]}}))
    return records.read(str(tmp_path))


def test_a_directory_kept_whole_is_every_file_of_it_under_its_own_layout(tmp_path):
    manifest = _a_record(tmp_path)

    kept, problems = records.files_of(str(tmp_path), manifest, "case")

    assert kept == [records.Kept("case", True, ["constant/U", "p"])] and problems == []
    assert records.exported("duct.cfd.inlet", "case", kept) == {
        "stem": "duct.cfd.inlet",
        "whole": True,
        "files": [("constant/U", "case/constant/U"), ("p", "case/p")],
    }


def test_one_file_is_handed_out_under_its_run_and_its_own_name(tmp_path):
    manifest = _a_record(tmp_path)

    kept, _problems = records.files_of(str(tmp_path), manifest, "inp")

    assert records.exported("bracket.fea.loaded", "inp", kept, model="bracket.fea.loaded.vtu") == {
        "stem": "bracket.fea.loaded",
        "whole": False,
        "files": [("job.inp", "job.inp")],
        "model": "bracket.fea.loaded.vtu",
    }


def test_a_record_with_no_manifest_keeps_nothing(tmp_path):
    assert records.read(str(tmp_path)) == {"kept": {}}
    assert records.read(None) == {"kept": {}}


def test_what_is_said_of_a_type_not_kept_and_of_one_not_written():
    assert records.not_kept("msh", {"inp": {}, "frd": {}}, "'calculix:fea'") == (
        "'calculix:fea' keeps no 'msh': it keeps 'frd', 'inp'"
    )
    assert "it declares no 'keeps:'" in records.not_kept("inp", {}, "'old:fea'")
    assert records.not_written("frd", {"inp": []}, "'calculix:fea'") == (
        "'calculix:fea' keeps 'frd', and this run wrote none: it wrote 'inp'"
    )
    # Listed, and nothing of it usable: not "wrote none: it wrote 'x'" (P14).
    assert records.not_written("x", {"x": ["a"]}, "'p:f'", ["'a' is a link", "'b' is a link", "c", "d"]) == (
        "'p:f' kept 'x', and none of it can be handed out: 'a' is a link; 'b' is a link; c (and 1 more)"
    )


def test_an_analysis_record_is_one_directory_per_run_and_per_package(tmp_path):
    ctx = type("Ctx", (), {"user_config": type("Config", (), {"internal_state_dir": str(tmp_path)})()})()
    one = records.analysis_directory(ctx, "//:bracket", "fea", "loaded", "//:fea", where="/a")
    assert one == records.analysis_directory(ctx, "//:bracket", "fea", "loaded", "//:fea", where="/a")
    assert one != records.analysis_directory(ctx, "//:bracket", "fea", "light", "//:fea", where="/a")
    assert one != records.analysis_directory(ctx, "//:bracket", "fea", "loaded", "//:fea", where="/b")
    assert os.path.dirname(one) == os.path.join(str(tmp_path), "analyze")
    # Not made: the run empties it through no link and says if a link was there ('records.empty').
    assert not os.path.exists(one)
    assert records.empty(one) is False and os.path.isdir(one)


# --- The verdicts: the solver packages' own findings, one implementation of each ---
#
# Every message below is copied from the six packages (partcad-cae-calculix,
# -elmer, -openfoam, -code-aster, -code-saturne, -moose) as they write it today,
# so that moving them onto these changes no message (P8 of the review of stage 3
# part A).


def _json(finding):
    """The finding as a client reads it: JSON, and only JSON - a NaN is refused here."""
    return json.loads(json.dumps(finding, allow_nan=False))


def test_a_part_that_yields_is_the_packages_error_with_its_numbers():
    found = cae_support.yields(312e6, 250e6, at=(10, 0, 5))

    assert _json(found) == {
        "severity": "error",
        "message": "The part yields under this load: peak stress 312 MPa against a yield strength of 250 MPa.",
        "where": "peak von Mises stress",
        "limit": "yield_strength",
        "kind": "yield",
        "quantity": "von Mises stress",
        "peak": 312e6,
        "threshold": 250e6,
        "unit": "Pa",
        "at": [10.0, 0.0, 5.0],
    }
    assert list(found)[:4] == ["severity", "message", "where", "limit"]


def test_the_safety_factor_is_judged_only_where_the_part_does_not_yield():
    (missed,) = cae_support.stress(200e6, 250e6, 1.5)
    (yielded,) = cae_support.stress(300e6, 250e6, 1.5)

    assert missed["severity"] == "warning" and missed["limit"] == "safety_factor"
    assert missed["message"] == (
        # Written as the legend writes a number ('cae_support.figures', review K10): it said "1.50".
        "The part does not reach the safety factor of 1.5: peak stress 200 MPa against an allowable 167 MPa."
    )
    assert yielded["limit"] == "yield_strength"
    assert cae_support.stress(100e6, 250e6, 1.5) == []


@pytest.mark.parametrize(
    "found, message, where, limit",
    [
        (
            cae_support.displacement(1.5, 1.0),
            "The part moves 1.5 mm under this load, past the 1 mm it is allowed.",
            "peak displacement",
            "max_displacement",
        ),
        (
            cae_support.temperature(120.0, 100.0),
            "The part reaches 120 C, past the 100 C it may.",
            "hottest point",
            "max_temperature",
        ),
        (
            cae_support.frequency(40.0, 50.0),
            "The part's first natural frequency is 40 Hz, under the 50 Hz it has to stay above: it will resonate "
            "with anything driving it near that.",
            "first natural frequency",
            "min_frequency",
        ),
        (
            cae_support.velocity(3.0, 2.0),
            "The flow reaches 3 m/s, past the 2 m/s it is allowed.",
            "peak speed",
            "max_velocity",
        ),
        (
            cae_support.velocity(3.0, 2.0, meant_to_hold=True),
            "The flow reaches 3 m/s, past the 2 m/s this geometry is meant to hold.",
            "peak velocity",
            "max_velocity",
        ),
        (
            cae_support.pressure_drop(500.0, 400.0),
            "The pressure drop across the part is 500 Pa, past the 400 Pa allowed.",
            "pressure drop",
            "max_pressure_drop",
        ),
        (
            cae_support.flow_rate(1e-5, 2e-5),
            "The part passes 1e-05 m^3/s, short of the 2e-05 m^3/s it has to.",
            "flow rate",
            "min_flow_rate",
        ),
    ],
)
def test_every_limit_is_the_packages_warning_with_its_numbers(found, message, where, limit):
    assert found["severity"] == "warning"
    assert (found["message"], found["where"], found["limit"]) == (message, where, limit)
    assert {"kind", "quantity", "peak", "threshold", "unit"} <= set(found)
    _json(found)


@pytest.mark.parametrize(
    "judge, peak, limit",
    [
        (lambda peak, limit: cae_support.yields(peak, limit), 250e6, 250e6),
        (lambda peak, limit: cae_support.safety_factor(peak, limit * 1.5, 1.5), 250e6, 250e6),
        (cae_support.displacement, 1.0, 1.0),
        (cae_support.temperature, 100.0, 100.0),
        (cae_support.frequency, 50.0, 50.0),
        (cae_support.velocity, 2.0, 2.0),
        (cae_support.pressure_drop, 400.0, 400.0),
        (cae_support.flow_rate, 2e-5, 2e-5),
    ],
)
def test_a_value_exactly_at_its_limit_is_within_it(judge, peak, limit):
    """C1, C2: '>' and '<', as every package compares - exactly at the limit is no finding."""
    assert judge(peak, limit) is None


@pytest.mark.parametrize(
    "within",
    [
        cae_support.displacement(0.5, 1.0),
        cae_support.temperature(90.0, 100.0),
        cae_support.frequency(60.0, 50.0),
        cae_support.velocity(1.0, 2.0),
        cae_support.flow_rate(3e-5, 2e-5),
        cae_support.yields(0.0, 250e6),
        cae_support.safety_factor(0.0, 250e6, 1.5),
        # No limit set is nothing judged, whatever the peak.
        cae_support.displacement(9.0, None),
        # A limit that is not finite is compared as every package compares it (Q8 (a)):
        # NaN and an infinite ceiling judge nothing; an infinite floor judges nothing under minus infinity.
        cae_support.temperature(90.0, float("nan")),
        cae_support.temperature(90.0, float("inf")),
        cae_support.displacement(9.0, "inf"),
        cae_support.frequency(60.0, float("nan")),
        cae_support.frequency(60.0, float("-inf")),
        cae_support.yields(300e6, float("nan")),
        cae_support.safety_factor(200e6, 250e6, float("nan")),
        # A value not measured is not a value of 0 (C6): nothing is judged of it,
        # above a limit or below one.
        cae_support.velocity(None, 2.0),
        cae_support.turbulent(None),
        cae_support.frequency(None, 50.0),
        cae_support.flow_rate(None, 1e-5),
    ],
)
def test_within_the_limit_or_with_none_set_is_no_finding(within):
    assert within is None


@pytest.mark.parametrize(
    "found",
    [
        cae_support.yields(float("nan"), 250e6),
        cae_support.stress(float("inf"), 250e6, 1.5)[0],
        cae_support.displacement(float("nan"), 1.0),
        cae_support.temperature(float("nan"), 100.0),
        cae_support.frequency(float("nan"), 50.0),
        cae_support.velocity(float("-inf"), 2.0),
        cae_support.flow_rate(float("nan"), 1e-5),
        cae_support.turbulent(float("nan")),
        # Q8 (b): whether a limit is set or not - the mutant V6.
        cae_support.displacement(float("nan"), None),
        cae_support.temperature(float("inf"), None),
        cae_support.frequency(float("nan"), None),
        cae_support.velocity(float("nan"), None),
        cae_support.pressure_drop(float("nan"), None),
        cae_support.flow_rate(float("-inf"), None),
        cae_support.yields(float("nan"), None),
        cae_support.stress(float("nan"), None, None)[0],
    ],
)
def test_a_value_that_is_not_finite_is_an_error_of_its_own_and_plain_json(found):
    """P8 (c), decided: NaN passed every '>' check, and 'yields(nan, ...)' answered "peak": NaN, which is not JSON."""
    assert found["severity"] == "error"
    assert "which is not a finite number: its answer cannot be judged" in found["message"]
    # Q8 (c): no limit decided it, so none is named.
    assert "peak" not in found and "threshold" not in found and "limit" not in found
    _json(found)


def test_a_limit_that_is_no_number_fails_the_run_as_one_that_is_not_one_did():
    with pytest.raises(ValueError):
        cae_support.temperature(90.0, "hot")


@pytest.mark.parametrize(
    "found, threshold",
    [
        (cae_support.temperature(90.0, float("-inf")), None),
        (cae_support.displacement(0.1, "-inf"), None),
        (cae_support.frequency(60.0, float("inf")), None),
        (cae_support.velocity(0.0, float("-inf")), None),
    ],
)
def test_an_infinite_limit_on_the_wrong_side_finds_as_every_package_finds(found, threshold):
    """Q8 (a): a ceiling of minus infinity is passed by every value, as 'peak > float("-inf")' says in each package."""
    assert found is not None and found["severity"] == "warning"
    assert "threshold" not in found
    _json(found)


def test_where_on_the_part_is_a_point_in_floats():
    """C7: a point given as integers or a tuple is written as JSON numbers, three of them."""
    assert cae_support.displacement(2.0, 1.0, at=(1, 2, 3))["at"] == [1.0, 2.0, 3.0]


@pytest.mark.parametrize(
    "settled, iterations, advice, message",
    [
        (False, None, None, "The flow did not settle: these numbers are not a steady state."),
        (
            False,
            2000,
            "Raise 'iterations', or refine the mesh where the flow turns.",
            "The flow did not settle within 2000 iterations, so these numbers are not a steady state. Raise "
            "'iterations', or refine the mesh where the flow turns.",
        ),
        (
            False,
            500,
            "Raise 'iterations'.",
            "The flow did not settle within 500 iterations, so these numbers are not a steady state. Raise "
            "'iterations'.",
        ),
    ],
    ids=["elmer", "openfoam", "code_saturne"],
)
def test_a_flow_that_did_not_settle_is_said_as_each_package_says_it(settled, iterations, advice, message):
    found = cae_support.flow_not_settled(settled, iterations, advice)

    assert found == {"severity": "warning", "message": message, "kind": "flow_not_settled"}
    assert cae_support.flow_not_settled(True, iterations, advice) is None


@pytest.mark.parametrize("settled", [None, 1e-3, "no"])
def test_whether_a_flow_settled_is_true_or_false(settled):
    """A residual and a tolerance decided it, and None read as a pass: the package decides, and says which."""
    with pytest.raises(TypeError):
        cae_support.flow_not_settled(settled)


@pytest.mark.parametrize(
    "reached, advice, message",
    [
        (
            "covers no surface of the part",
            "Place the port on the face it means, or draw its interface with a sketch that lies on one.",
            "The port covers no surface of the part, so the condition on it did nothing. Place the port on the face "
            "it means, or draw its interface with a sketch that lies on one.",
        ),
        (
            "covers no surface of the part",
            "Draw its interface with a sketch that lies on a face, or place the port on the face it means.",
            "The port covers no surface of the part, so the condition on it did nothing. Draw its interface with a "
            "sketch that lies on a face, or place the port on the face it means.",
        ),
        (
            "covers no surface of the part",
            "Draw its interface with a sketch that lies on a face -- a circle of the bore's radius for a pipe's end "
            "-- or place the port on the face.",
            "The port covers no surface of the part, so the condition on it did nothing. Draw its interface with a "
            "sketch that lies on a face -- a circle of the bore's radius for a pipe's end -- or place the port on "
            "the face.",
        ),
        (
            "is not near any material",
            "Check where the port is placed, or raise 'port_radius'.",
            "The port is not near any material, so the condition on it did nothing. Check where the port is placed, "
            "or raise 'port_radius'.",
        ),
    ],
    ids=["elmer-aster-moose", "code_saturne", "openfoam", "calculix"],
)
def test_a_condition_that_reached_nothing_is_said_as_each_package_says_it(reached, advice, message):
    found = cae_support.nothing_covered({"interface_label": "inlet"}, advice, reached)

    assert (found["severity"], found["message"], found["where"]) == ("warning", message, "inlet")
    assert cae_support.nothing_covered({}, advice, reached)["where"] == "a port"


def test_turbulence_and_unmatched_surfaces_are_the_packages_words():
    assert cae_support.turbulent(4000.0)["message"] == (
        "The flow is likely turbulent (Reynolds number about 4000, past 2300), and this analysis is laminar."
    )
    assert cae_support.turbulent(4000.0, rate_reported=True)["message"].endswith(
        "laminar: the flow rate it reports is not what a turbulent flow would carry."
    )
    assert cae_support.turbulent(2300.0) is None
    assert cae_support.unmatched_surfaces(2) == {
        "severity": "info",
        "message": "2 surface(s) of the mesh match no face of the part and are treated as walls",
        "kind": "unmatched",
    }
    assert cae_support.unmatched_surfaces(0) is None


# --- A simulation's state, written one way -----------------------------------------


def test_a_state_is_yaml_with_its_vectors_on_one_line_or_json():
    state = {"bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}}

    assert simulation_state.text(state) == "bodies:\n  block:\n    pos: [0.0, 0.0, 9.9]\n"
    assert json.loads(simulation_state.text(state, "json")) == state
    assert simulation_state.format_of("after.JSON") == "json"
    assert simulation_state.format_of("after.yaml", as_json=True) == "json"
    assert simulation_state.format_of("after.txt") == "yaml"
    with pytest.raises(ValueError):
        simulation_state.text(state, "csv")


# --- The surviving mutants of the review of stage 3 part A (P12) --------------------


def test_a_state_s_text_is_as_pc_qual_test_writes_it():
    """T2, T4, T5: JSON ends its last line, and YAML keeps the order and the letters it was given."""
    state = {"zeta": {"pos": [1.0]}, "alpha": {"name": "Größe"}}

    assert simulation_state.text(state, "json").endswith("}\n")
    written = simulation_state.text(state)
    assert written.index("zeta") < written.index("alpha")
    assert "Größe" in written


def test_one_kept_file_in_a_subdirectory_is_one_file_beside_the_run_s_others(tmp_path):
    """R3: one file kept as 'out/job.frd' is '<stem>.frd', as one file kept is - not a directory of one."""
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "job.frd").write_text("frd")
    (tmp_path / records.MANIFEST).write_text(json.dumps({"kept": {"frd": ["out/job.frd"]}}))

    kept, _problems = records.files_of(str(tmp_path), records.read(str(tmp_path)), "frd")

    assert records.exported("b.fea", "frd", kept) == {
        "stem": "b.fea",
        "whole": False,
        "files": [("job.frd", "out/job.frd")],
    }


def test_a_kept_directory_s_files_are_in_sorted_order(tmp_path):
    """R9: in the order the file system lists them, an export of a case differed between two machines."""
    names = ["f%02d" % n for n in range(40)]
    (tmp_path / "case").mkdir()
    for name in reversed(names):
        (tmp_path / "case" / name).write_text(name)
    (tmp_path / records.MANIFEST).write_text(json.dumps({"kept": {"case": ["case"]}}))

    kept, _problems = records.files_of(str(tmp_path), records.read(str(tmp_path)), "case")

    assert kept[0].files == names


def test_a_directory_kept_again_replaces_what_was_kept(tmp_path):
    """W4: a file the first copy had and the second does not stayed in the record."""
    case = tmp_path / "case"
    case.mkdir()
    (case / "old").write_text("x")
    kept = record.Record(directory=str(tmp_path / "rec"))
    kept.keep("case", str(case))
    os.remove(case / "old")
    (case / "new").write_text("y")

    kept.keep("case", str(case))

    assert os.listdir(tmp_path / "rec" / "case") == ["new"]


def test_keeping_what_is_not_there_is_an_error_of_the_implementation(tmp_path):
    """W7: a missing file skipped silently is a type the export then says 'this run wrote none' of."""
    with pytest.raises(FileNotFoundError, match="does not exist"):
        record.Record(directory=str(tmp_path / "rec")).keep("inp", str(tmp_path / "job.inp"))


# --- A result the record names and that is not read is said (review of stage 6, L7) --------------


def _naming_a_result(directory, result=records.RESULT):
    (directory / records.MANIFEST).write_text(json.dumps({"version": 1, "kept": {}, records.RESULT_KEY: result}))


def _copied(tmp_path, **kwargs):
    """'records.result_copy' of the record at 'tmp_path' into a staging directory beside it: '(bytes or None, why)'."""
    with records.staging("test-result-", directory=str(tmp_path.parent)) as directory:
        path, why = records.result_copy(str(tmp_path), directory, **kwargs)
        if path is None:
            return None, why
        with open(path, "rb") as f:
            return f.read(), why


def test_a_result_is_copied_and_one_not_named_is_none_without_a_word(tmp_path):
    """Review K1: the result is copied to the process that draws it, never read into the daemon's memory."""
    record = tmp_path / "record"
    record.mkdir()
    _naming_a_result(record)
    (record / records.RESULT).write_bytes(b"glTF" * (records.COPY_PIECE // 2))
    assert _copied(record) == (b"glTF" * (records.COPY_PIECE // 2), None)
    (record / records.MANIFEST).write_text(json.dumps({"version": 1, "kept": {}}))
    assert _copied(record) == (None, None)


@pytest.mark.parametrize("what", ["link", "pipe", "directory"])
def test_a_result_that_is_no_regular_file_is_said_and_not_copied(tmp_path, what):
    record = tmp_path / "record"
    record.mkdir()
    _naming_a_result(record)
    at = record / records.RESULT
    if what == "link":
        (record / "elsewhere.glb").write_bytes(b"glTF")
        at.symlink_to(record / "elsewhere.glb")
    elif what == "pipe":
        if not hasattr(os, "mkfifo"):
            pytest.skip("no named pipes here")
        os.mkfifo(at)
    else:
        at.mkdir()
    data, why = _copied(record)
    assert data is None and "is not a regular file reached through no link" in why


def test_a_result_larger_than_a_result_may_be_is_said_naming_the_setting_and_not_copied(tmp_path):
    record = tmp_path / "record"
    record.mkdir()
    _naming_a_result(record)
    (record / records.RESULT).write_bytes(b"x" * (3 << 20))
    data, why = _copied(record, limit=2 << 20)
    assert data is None and "is 3.0 MB, more than the 2.0 MB a result may be" in why
    assert "the 'resultMaxSize' setting (PC_RESULT_MAX_SIZE)" in why


def test_a_manifest_naming_its_result_out_of_the_record_is_said(tmp_path):
    record = tmp_path / "record"
    record.mkdir()
    _naming_a_result(record, "../../etc/passwd")
    data, why = _copied(record)
    assert data is None and "names its result '../../etc/passwd'" in why


def test_a_record_copies_no_more_of_a_result_than_the_reader_reads_by_default():
    """The default limit is the reader's, and the setting's: 'resultMaxSize' (review K2)."""
    import partcad.cae as pc_cae
    from partcad_utils import user_config

    assert records.RESULT_LIMIT == pc_cae.result_module().MAX_BYTES == user_config.RESULT_MAX_SIZE


def test_a_held_output_directory_is_not_still_there_once_another_real_directory_is_in_its_place(tmp_path):
    """The reviewer's mutant M16 (the identity check answering True) survived: a link swapped in fails to open
    anyway, so only a real directory in the place of the one held tells the two apart."""
    out = tmp_path / "out"
    with records.held_output(str(out)) as held:
        assert held.still_there()
        os.rename(out, tmp_path / "away")
        out.mkdir()
        assert not held.still_there()
        # And the one held is what is read through, wherever the path points now.
        os.rename(out, tmp_path / "other")
        os.rename(tmp_path / "away", out)
        assert held.still_there()


@pytest.mark.parametrize(
    "larger, limit, said",
    [
        (3 << 20, 2 << 20, ("3.0 MB", "2.0 MB")),
        (4508876, 512 << 10, ("4.3 MB", "512.0 KB")),
        (1090519, 1 << 20, ("1.04 MB", "1.00 MB")),
        (3 << 20, 1 << 10, ("3.0 MB", "1.0 KB")),
        (1025, 1024, ("1.001 KB", "1.000 KB")),
        # Where no shorter words tell them apart: bytes.
        ((1 << 30) + 1, 1 << 30, ("1073741825 bytes", "1073741824 bytes")),
        (700, 600, ("700 bytes", "600 bytes")),
    ],
)
def test_a_size_past_its_limit_is_said_in_words_that_tell_them_apart(larger, limit, said):
    """Review N9: '3 MB, more than the 0 MB' - one function for every size, here and in the sandbox."""
    import os
    import sys

    import partcad

    assert records.sizes_said(larger, limit) == said
    sys.path.insert(0, os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
    import draw_bound

    assert draw_bound.sizes(larger, limit) == said


def test_a_file_of_the_user_s_is_read_where_set_blocking_is_for_pipes_only(tmp_path, monkeypatch):
    """CI, Windows, Python 3.15: 'os.set_blocking' is for pipes only there, and raised on every file read back.

    Where there is no O_NONBLOCK a file is not opened without waiting, and is
    not set to wait again either. Each such read was "not there": an assembly
    given to 'pc add part' was not known for one, and a file already in the
    package was "a different file".
    """
    real = getattr(os, "set_blocking", None)  # on Windows only from Python 3.12

    def pipes_only(fd, blocking):
        if real is None or not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "set_blocking is for pipes only here")
        return real(fd, blocking)

    monkeypatch.delattr(os, "O_NONBLOCK", raising=False)
    monkeypatch.setattr(os, "set_blocking", pipes_only, raising=False)
    mine = tmp_path / "mine.step"
    mine.write_bytes(b"ISO-10303-21;")
    assert records.read_back(str(mine)) == b"ISO-10303-21;"
    with records.open_back(str(mine)) as f:
        assert f.read() == b"ISO-10303-21;"


@pytest.fixture
def by_path(monkeypatch):
    """As where no directory can be held by a descriptor (Windows): each file of a record looked at, then opened, by path."""
    monkeypatch.setattr(records, "_BY_DIRECTORY", False)


def _held_elsewhere(monkeypatch, name, times=None):
    """'open' as Windows has it for 'name' while another handle holds it unshared: refused 'times' times (or always)."""
    real = open
    refused = []

    def busy(path, *args, **kwargs):
        if os.path.basename(path) == name and (times is None or len(refused) < times):
            refused.append(path)
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(records, "open", busy, raising=False)
    return refused


def test_a_file_another_handle_holds_for_a_moment_is_read_once_it_is_let_go(tmp_path, by_path, monkeypatch):
    """CI, Windows, Python 3.15: a frame renamed into place was "Permission denied" to the drain, and the run with it.

    The rename that put it at its name holds it until that handle is closed,
    which Windows says as it says a file nobody may read.
    """
    run = tmp_path / "run"
    run.mkdir()
    (run / "frame.json").write_bytes(b"{}")
    refused = _held_elsewhere(monkeypatch, "frame.json", times=3)
    with records.open_file(str(run), "frame.json") as f:
        assert f.read() == b"{}"
    assert len(refused) == 3


def test_a_file_that_goes_on_refusing_to_be_opened_is_none_once_the_wait_is_over(tmp_path, by_path, monkeypatch):
    run = tmp_path / "run"
    run.mkdir()
    (run / "frame.json").write_bytes(b"{}")
    monkeypatch.setattr(records, "BUSY_SECONDS", 0.05)
    refused = _held_elsewhere(monkeypatch, "frame.json")
    assert records.open_file(str(run), "frame.json") is None
    assert len(refused) > 1


def test_a_file_gone_since_its_name_was_looked_at_is_none_as_through_a_descriptor(tmp_path, by_path, monkeypatch):
    run = tmp_path / "run"
    run.mkdir()
    (run / "frame.json").write_bytes(b"{}")
    real = os.lstat

    def then_gone(path, *args, **kwargs):
        status = real(path, *args, **kwargs)
        if os.path.basename(path) == "frame.json":
            os.remove(path)
        return status

    monkeypatch.setattr(os, "lstat", then_gone)
    assert records.open_file(str(run), "frame.json") is None


def test_in_one_wait_a_file_that_never_opens_costs_the_wait_once_and_the_next_one_try(tmp_path, by_path, monkeypatch):
    """Review of 49677a3e: each file that refused waited 'BUSY_SECONDS' of its own, with no bound across them."""
    run = tmp_path / "run"
    run.mkdir()
    for name in ("a.json", "b.json"):
        (run / name).write_bytes(b"{}")
    monkeypatch.setattr(records, "BUSY_SECONDS", 0.2)
    first = _held_elsewhere(monkeypatch, "a.json")
    with records.one_wait():
        assert records.open_file(str(run), "a.json") is None
        second = _held_elsewhere(monkeypatch, "b.json")
        with records.one_wait():
            # Nested: the outer wait is the one shared, and it is spent.
            assert records.open_file(str(run), "b.json") is None
    assert len(first) > 1 and len(second) == 1


def test_a_cancelled_request_waits_no_longer_for_a_file_that_refuses(tmp_path, by_path, monkeypatch):
    import threading
    import time

    from partcad_utils import interruption

    run = tmp_path / "run"
    run.mkdir()
    (run / "frame.json").write_bytes(b"{}")
    monkeypatch.setattr(records, "BUSY_SECONDS", 60.0)
    _held_elsewhere(monkeypatch, "frame.json")
    scope = interruption.Scope()
    threading.Timer(0.2, scope.interrupt).start()
    started = time.monotonic()
    with interruption.serving(scope):
        assert records.open_file(str(run), "frame.json") is None
    assert time.monotonic() - started < 30


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symbolic links")
@pytest.mark.parametrize("afterwards", ["left", "put back"])
def test_where_a_file_is_opened_by_its_path_a_link_put_at_its_name_is_not_followed(
    tmp_path, by_path, monkeypatch, afterwards
):
    """Review of 49677a3e: by path, the name was asked of 'lstat' and then opened, and opening a link opens what it names."""
    run = tmp_path / "run"
    run.mkdir()
    frame = run / "frame.json"
    frame.write_bytes(b"{}")
    secret = tmp_path / "secret"
    secret.write_bytes(b"the user's")
    real = open

    def swapped(path, *args, **kwargs):
        if os.path.basename(path) != "frame.json":
            return real(path, *args, **kwargs)
        os.rename(path, str(tmp_path / "aside"))
        os.symlink(str(secret), path)
        try:
            return real(path, *args, **kwargs)
        finally:
            if afterwards == "put back":
                os.remove(path)
                os.rename(str(tmp_path / "aside"), path)

    with records.open_file(str(run), "frame.json") as f:
        assert f.read() == b"{}"
    monkeypatch.setattr(records, "open", swapped, raising=False)
    assert records.open_file(str(run), "frame.json") is None


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symbolic links")
def test_a_written_file_outside_any_directory_held_is_read_through_no_link_where_there_is_no_nofollow(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(records, "_NOFOLLOW", 0)
    written = tmp_path / "out.step"
    written.write_bytes(b"ISO-10303-21;")
    secret = tmp_path / "secret"
    secret.write_bytes(b"the user's")
    link = tmp_path / "link.step"
    os.symlink(str(secret), str(link))
    assert records.read_written(str(written)) == b"ISO-10303-21;"
    assert records.open_written(str(link)) is None
    real = open

    def swapped(path, *args, **kwargs):
        if os.path.basename(path) == "out.step":
            os.remove(path)
            os.symlink(str(secret), path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(records, "open", swapped, raising=False)
    assert records.open_written(str(written)) is None
