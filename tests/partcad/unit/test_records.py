#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a run keeps, written in its sandbox and read by PartCAD (docs/design/export-and-render.md, 3.2, 11.1)."""

import json
import os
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
    assert os.path.isdir(one) and os.path.dirname(one) == os.path.join(str(tmp_path), "analyze")


# --- The verdicts ----------------------------------------------------------------


def test_a_part_that_yields_is_one_finding_with_its_numbers_and_where():
    found = cae_support.yields(312e6, 250e6, where=[10.0, 0.0, 5.0])

    assert found == {
        "kind": "yield",
        "quantity": "von Mises stress",
        "peak": 312e6,
        "limit": 250e6,
        "unit": "Pa",
        "where": [10.0, 0.0, 5.0],
        "message": "The part yields: the peak von Mises stress, 3.12e+08 Pa, exceeds the yield strength, 2.5e+08 Pa",
    }
    assert cae_support.yields(200e6, 250e6) is None


@pytest.mark.parametrize(
    "found, kind, peak, limit",
    [
        (cae_support.safety_factor(200e6, 250e6, 1.5), "safety_factor", 1.25, 1.5),
        (cae_support.displacement(0.003, 0.001), "displacement", 0.003, 0.001),
        (cae_support.frequency(40.0, 50.0), "frequency", 40.0, 50.0),
        (cae_support.temperature(400.0, 373.15), "temperature", 400.0, 373.15),
        (cae_support.flow_not_settled(1e-2, 1e-4), "flow_not_settled", 1e-2, 1e-4),
    ],
)
def test_every_limit_is_reported_as_one_structure(found, kind, peak, limit):
    assert found["kind"] == kind
    assert found["peak"] == pytest.approx(peak) and found["limit"] == pytest.approx(limit)
    assert set(found) >= {"kind", "quantity", "peak", "limit", "unit", "message"}


@pytest.mark.parametrize(
    "within",
    [
        cae_support.safety_factor(100e6, 250e6, 1.5),
        cae_support.displacement(0.0005, 0.001),
        cae_support.frequency(60.0, 50.0),
        cae_support.temperature(300.0, 373.15),
        cae_support.flow_not_settled(1e-5, 1e-4),
        cae_support.yields(None, 250e6),
    ],
)
def test_within_the_limit_is_no_finding(within):
    assert within is None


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
