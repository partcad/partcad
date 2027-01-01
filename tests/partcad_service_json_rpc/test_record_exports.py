#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`cae.export` and `qual.sim.export`: what a run kept, handed out (docs/design/export-and-render.md, 3.2, 7.1, 9).

Specification 7, an export is the producer's own file; 8, a type that is not kept
is refused by name; 20, bytes cross, paths do not. With a fixture implementation
and a fixture plugin that keep files - no solver and no simulator.
"""

import asyncio
import io
import json
import logging
import os
import sys

import pytest
import yaml

import partcad
from partcad import records
from partcad import simulation as pc_simulation
from partcad.shape import Shape
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_utils import simulation_state

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
import handed_out  # noqa: E402 - a helper of these tests, on their path
import record  # noqa: E402

from partcad_cli.click import exported  # noqa: E402

PACKAGE = """\
name: //
parts:
  bracket:
    type: step
    path: bracket.step
    fea:
      loaded:
        fix: [m3-screw]
        load: {hook: 5 kg}
      light:
        fix: [m3-screw]
        load: {hook: 1 kg}
cae:
  fea:
    path: solve.py
    extension: vtu
    keeps: [inp, case]
  old:
    path: solve.py
    extension: vtu
  stringy:
    path: solve.py
    extension: vtu
    keeps: inp
  cased:
    path: solve.py
    extension: vtu
    keeps:
      case: {directory: true, desc: the solver's case}
      inp: {directory: true}
"""


class Solver:
    """A CAE implementation that keeps a deck and a case, and counts how often it ran."""

    def __init__(self):
        self.runs = []
        self.keep = ("inp", "case")
        # Off for an implementation from before records: it is handed a
        # record and does nothing with it.
        self.records = True
        self.findings = [{"message": "the part yields"}]

    def deck(self):
        deck = ("*NODE\n** run %d\n" % len(self.runs)).encode("utf-8")
        # A deck larger than a cache entry, where a test asks for one.
        return deck + os.urandom(self.padding) if getattr(self, "padding", 0) else deck

    async def run(self, _ctx, impl, _script, request, final_filepath):
        self.runs.append(impl.format_name)
        with open(final_filepath, "wb") as f:
            f.write(b"model of run %d" % len(self.runs))
            # A model larger than a cache entry, where a test asks for one.
            f.write(os.urandom(getattr(self, "model_padding", 0)))
        kept = record.Record(request)
        # What each run keeps, in the order the runs are made, where a test
        # needs runs of one export that keep differently.
        keep = self.keep_by_run[len(self.runs) - 1] if getattr(self, "keep_by_run", None) else self.keep
        if kept and self.records:
            work = os.path.join(os.path.dirname(final_filepath), ".work-%d" % len(self.runs))
            os.makedirs(os.path.join(work, "case", "system"), exist_ok=True)
            if "inp" in keep:
                with open(os.path.join(work, "job.inp"), "wb") as f:
                    f.write(self.deck())
                kept.keep("inp", os.path.join(work, "job.inp"))
            if "case" in keep:
                # In bytes: the export hands out what was written, and a text-mode
                # write on Windows writes '\r\n'.
                with open(os.path.join(work, "case", "system", "controlDict"), "wb") as f:
                    f.write(b"application simpleFoam;\n")
                with open(os.path.join(work, "case", "boundary"), "wb") as f:
                    f.write(b"walls\n")
                kept.keep("case", os.path.join(work, "case"))
            kept.write()
        return {"success": True, "findings": list(self.findings)}


@pytest.fixture
def solver(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (tmp_path / "bracket.step").write_text("ISO-10303-21; bracket")
    monkeypatch.chdir(tmp_path)
    fake = Solver()

    async def get_wrapped(shape, _ctx):
        return {"brep": b"geometry"}

    async def boundary(shape, _ctx, _config):
        return [{"interface": "m3-screw", "role": "fix", "location": [[0, 0, 0], [0, 0, 1], 0]}]

    monkeypatch.setattr(Shape, "get_wrapped", get_wrapped)
    monkeypatch.setattr(Shape, "_analysis_boundary_async", boundary)
    monkeypatch.setattr(Shape, "_run_implementation_async", fake.run)
    return tmp_path, fake


def _session(root, monkeypatch, implementation="//:fea"):
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    monkeypatch.setattr(session.partcad_ctx.user_config, "cae_fea_implementation", implementation)
    # Records under a state directory of the test's own, not the user's
    # '~/.partcad/analyze', which one run of these tests used to add a dozen to.
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(root) + "-state")
    session.partcad_ctx.cache_artifacts = None
    return session


def _written(answer, kind):
    """What a client writes 'answer' as - '{name: bytes}', every name composed as 'pc' composes it."""
    _places, files = exported._plan(answer, kind)
    return dict(files)


def _export(session, **params):
    return handed_out.read(operations.cae_export(session, {"object": "bracket", **params}))


# --- Specification 7: an export is the producer's own file ------------------


def test_a_kept_file_is_handed_out_byte_for_byte_under_the_name_of_its_run(solver, monkeypatch):
    root, fake = solver
    session = _session(root, monkeypatch)

    answer = _export(session, format="inp", analyses=["fea"], scenario="loaded")

    # The deck the solver was run on, as it wrote it.
    assert _written(answer, "inp") == {"bracket.fea.loaded.inp": b"*NODE\n** run 1\n"}


def test_every_scenario_is_exported_when_none_is_named(solver, monkeypatch):
    root, fake = solver
    answer = _export(_session(root, monkeypatch), format="inp")

    assert sorted(_written(answer, "inp")) == ["bracket.fea.light.inp", "bracket.fea.loaded.inp"]
    assert len(fake.runs) == 2


def test_a_type_kept_as_a_directory_is_every_file_of_it_in_its_layout(solver, monkeypatch):
    root, _fake = solver
    answer = _export(_session(root, monkeypatch), format="case", scenario="loaded")

    # One directory kept: its content is the export's own directory.
    assert _written(answer, "case") == {
        "bracket.fea.loaded.case/boundary": b"walls\n",
        "bracket.fea.loaded.case/system/controlDict": b"application simpleFoam;\n",
    }


def test_bytes_cross_and_paths_do_not(solver, monkeypatch):
    """Specification 20: neither the export nor the analysis says where on the daemon anything is."""
    root, _fake = solver
    session = _session(root, monkeypatch)

    answer = _export(session, format="inp", scenario="loaded")
    analysed = operations.cae_analyze(session, {"object": "bracket", "analysis": "fea", "scenario": "loaded"})

    assert set(answer) == {"object", "format", "exports", "failed"}
    (run,) = answer["exports"]
    assert set(run) == {"stem", "whole", "files", "model"} and set(run["files"][0]) == {"name", "content"}
    assert run["stem"] == "bracket.fea.loaded" and run["model"] == "bracket.fea.loaded.vtu"
    assert str(root) not in repr(answer)
    (entry,) = analysed["analyses"]
    assert records.KEY not in entry and entry["kept"] == ["case", "inp"]
    assert operations.RECORD_KEY == records.KEY == record.KEY and records.MANIFEST == record.MANIFEST


def test_an_export_judges_nothing(solver, monkeypatch, caplog):
    """A finding is the analysis's answer and 'pc cae fea''s verdict, and no failure of an export."""
    root, fake = solver
    import logging

    with caplog.at_level(logging.INFO):
        answer = _export(_session(root, monkeypatch), format="inp", scenario="loaded")

    assert answer["exports"] and fake.findings
    assert not [record_ for record_ in caplog.records if record_.levelno >= logging.ERROR]


def test_a_run_that_could_not_be_made_is_named_and_the_others_are_handed_out(solver, monkeypatch, caplog):
    """No finding, but a missing answer: the client writes what came and exits non-zero over the rest."""
    root, fake = solver
    succeeding = fake.run

    # Set on the class, so it is handed the shape first, as the fixture's bound method is not.
    async def run(_shape, ctx, impl, script, request, final_filepath):
        if ".light." in os.path.basename(final_filepath):
            return {"success": False, "exception": "the mesher is not installed"}
        return await succeeding(ctx, impl, script, request, final_filepath)

    monkeypatch.setattr(Shape, "_run_implementation_async", run)

    import logging

    with caplog.at_level(logging.ERROR):
        answer = _export(_session(root, monkeypatch), format="inp")

    assert list(_written(answer, "inp")) == ["bracket.fea.loaded.inp"]
    # Named, and said once - in the log, where it was caught - not again in the answer.
    assert answer["failed"] == ["//:bracket: FEA 'light'"]
    said = [record_ for record_ in caplog.records if "the mesher is not installed" in record_.getMessage()]
    assert len(said) == 1


# --- Specification 8: a type that is not kept is refused by name -------------


def test_a_type_the_implementation_does_not_keep_is_refused_with_the_ones_it_does_before_anything_runs(
    solver, monkeypatch
):
    root, fake = solver
    with pytest.raises(JsonRpcError) as refused:
        _export(_session(root, monkeypatch), format="msh")

    assert refused.value.code == operations.USAGE_ERROR
    assert str(refused.value) == "//:bracket: FEA 'loaded': '//:fea' keeps no 'msh': it keeps 'case', 'inp'"
    assert fake.runs == []


def test_an_implementation_from_before_records_keeps_nothing_and_says_so(solver, monkeypatch):
    root, fake = solver
    with pytest.raises(JsonRpcError) as refused:
        _export(_session(root, monkeypatch, "//:old"), format="inp")

    assert "keeps no files of its own (it declares no 'keeps:')" in str(refused.value)
    assert fake.runs == []


def _said_of_none(caplog):
    return [record_ for record_ in caplog.records if "this run wrote none" in record_.getMessage()]


def test_a_kept_type_this_run_did_not_write_fails_the_export_and_is_said_once(solver, monkeypatch, caplog):
    """B6: it exited 0 having written nothing of what it was asked for, with one WARNING."""
    root, fake = solver
    fake.keep = ("inp",)

    with caplog.at_level(logging.INFO):
        answer = _export(_session(root, monkeypatch), format="case", scenario="loaded")

    assert answer["exports"] == []
    assert answer["failed"] == ["//:bracket: FEA 'loaded'"]
    said = _said_of_none(caplog)
    assert [record_.levelno for record_ in said] == [logging.ERROR]
    assert said[0].getMessage() == (
        "//:bracket: FEA 'loaded': '//:fea' keeps 'case', and this run wrote none: it wrote 'inp'"
    )


def test_a_run_that_kept_none_of_the_type_fails_and_the_others_are_handed_out(solver, monkeypatch, caplog):
    root, fake = solver
    fake.keep_by_run = [("inp", "case"), ("inp",)]

    with caplog.at_level(logging.INFO):
        answer = _export(_session(root, monkeypatch), format="case")

    assert [export["stem"] for export in answer["exports"]] == ["bracket.fea.loaded"]
    assert answer["failed"] == ["//:bracket: FEA 'light'"]
    assert [record_.levelno for record_ in _said_of_none(caplog)] == [logging.ERROR]


def test_nothing_is_said_of_a_type_nobody_asked_for(solver, monkeypatch, caplog):
    """Every run kept 'inp', and one of them no 'case': an export of 'inp' has nothing to say about that."""
    root, fake = solver
    fake.keep_by_run = [("inp", "case"), ("inp",)]

    with caplog.at_level(logging.INFO):
        answer = _export(_session(root, monkeypatch), format="inp")

    assert len(answer["exports"]) == 2 and answer["failed"] == []
    assert not [record_ for record_ in caplog.records if record_.levelno >= logging.WARNING]


# --- The record ----------------------------------------------------------------


def test_the_record_is_cached_whole_and_read_back_without_running_again(solver, monkeypatch, tmp_path):
    import types

    from partcad.cache import Cache

    root, fake = solver
    session = _session(root, monkeypatch)
    session.partcad_ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "state"),
            cache_min_entry_size=1,
            cache_max_entry_size=10 * 1024 * 1024,
        ),
    )

    first = _export(session, format="case", scenario="loaded")
    again = _export(session, format="case", scenario="loaded")

    assert fake.runs == ["fea"]
    assert again["exports"] == first["exports"]


def test_a_record_of_an_implementation_from_before_records_is_its_model(solver, monkeypatch):
    root, fake = solver
    fake.records = False
    session = _session(root, monkeypatch, "//:old")
    shape = session.partcad_ctx.get_part("//:bracket")

    result = asyncio.run(shape.analyze_async(session.partcad_ctx, "fea", scenario="loaded"))

    assert result["kept"] == []
    assert os.listdir(result[records.KEY]) == [records.MODEL_STEM + ".vtu"]
    with open(os.path.join(result[records.KEY], records.MODEL_STEM + ".vtu")) as f, open(result["filepath"]) as g:
        assert f.read() == g.read() == "model of run 1"


# --- qual.sim.export -------------------------------------------------------------

SIM_PACKAGE = """\
name: //sim
simulation:
  stub:
    path: stub_sim.py
    format: stubfmt
    keeps: [mjcf]
    timestep: 0.002
export:
  stubfmt:
    path: write_scene.py
    extension: txt
parts:
  block:
    type: step
    path: cube.step
    qual:
      sim:
        stays:
          path: :stub
          validation: after["bodies"]["block"]["pos"][2] > 50.0
"""

KEEPING_SIMULATOR = """
import os
import record

def process(path, request):
    model = os.path.join(path, "model.xml")
    with open(model, "w") as f:
        f.write("<mujoco timestep=\\"%s\\"/>" % request.get("timestep", 0.002))
    kept = record.Record(request)
    kept.keep("mjcf", model)
    kept.write()
    return {
        "success": True,
        "before": {"bodies": {"block": {"pos": [0.0, 0.0, 10.0]}}},
        "after": {"bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}},
    }
"""


@pytest.fixture
def simulated(tmp_path, monkeypatch):
    return _simulating(tmp_path, monkeypatch, SIM_PACKAGE)


def _simulating(tmp_path, monkeypatch, package, files=None):
    """A session on 'package', whose simulator is the fixture one and runs in this interpreter."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "partcad", "unit"))
    try:
        import test_sim_check as sim_fixtures
    finally:
        sys.path.pop(0)
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (root / "stub_sim.py").write_text(KEEPING_SIMULATOR, encoding="utf-8")
    (root / "write_scene.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(package, encoding="utf-8")
    for name, text in (files or {}).items():
        (root / name).write_text(text, encoding="utf-8")
    monkeypatch.chdir(root)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)
    session.partcad_ctx.cache_artifacts = None
    # A state directory of the test's own, never the user's '~/.partcad'.
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    return session


def _sim_export(session, **params):
    return handed_out.read(operations.qual_sim_export(session, {"object": "block", **params}))


def test_an_object_s_multibody_are_exported_as_an_analysis_s_and_are_the_same_files(simulated):
    """'pc cae export --multibody' is 'pc qual sim export': one run, one set of names, one set of bytes."""
    for asked in ({"format": "mjcf"}, {"format": "yaml"}, {"format": "json", "at": "before"}):
        old = _sim_export(simulated, **asked)
        for analyses in (["multibody"], []):  # by its name, or as all that the block declares
            new = handed_out.read(operations.cae_export(simulated, {"object": "block", "analyses": analyses, **asked}))
            assert new["exports"] == old["exports"]
    one = handed_out.read(
        operations.cae_export(
            simulated, {"object": "block", "analyses": ["multibody"], "scenario": "stays", "format": "mjcf"}
        )
    )
    assert _written(one, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.002"/>'}


def test_multibody_is_exported_on_its_own(simulated):
    with pytest.raises(JsonRpcError) as refused:
        operations.cae_export(simulated, {"object": "block", "analyses": ["multibody", "fea"], "format": "yaml"})
    assert "asked for on its own" in str(refused.value)
    # And another analysis of it is still refused as it was.
    with pytest.raises(JsonRpcError) as refused:
        operations.cae_export(simulated, {"object": "block", "analyses": ["fea"], "format": "yaml"})
    assert "declares no 'fea:' section" in str(refused.value)


def test_multibody_behind_a_server_answers_with_bytes_and_names_no_file(simulated, tmp_path, monkeypatch, caplog):
    kept = str(tmp_path / "records" / "after.png")

    def drew(pc, ctx, run, entry, budget, pictures=True):
        entry.update(snapshots={"after": kept}, video=kept + ".webm", images={"after": b"png"})

    monkeypatch.setattr(operations, "_inline_run", drew)
    asked = {"analysis": "multibody", "object": "block", "inline": True}
    with caplog.at_level("INFO"):
        here = operations._cae_analyze(simulated, asked)["analyses"][0]
        assert here["snapshots"] == {"after": kept} and kept in caplog.text
        caplog.clear()
        there = operations._cae_analyze(simulated, asked, staging_dir=str(tmp_path))["analyses"][0]
    assert (there["snapshots"], there["video"], there["images"]) == ({}, None, {"after": b"png"})
    assert kept not in caplog.text and kept not in str(there)


def test_a_run_is_answered_as_an_analysis(simulated):
    """'cae.analyze' of 'multibody': the entry every analysis has, with the state in place of a model."""
    answer = operations.cae_analyze(simulated, {"analysis": "multibody", "object": "block", "json": True})
    (entry,) = answer["analyses"]
    assert (answer["analysis"], answer["ok"], answer["failed"], answer["total"]) == ("multibody", False, 0, 1)
    assert (entry["scenario"], entry["error"], entry["filepath"]) == ("stays", None, None)
    assert entry["after"] == {"bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}}
    (criterion,) = entry["validation"]["criteria"]
    assert criterion["holds"] is False and criterion["reads"] == ["after.bodies.block.pos[2]"]
    # The run itself is no data, and is in no answer.
    assert "run" not in entry
    json.dumps(answer)


def test_a_reading_that_leaves_out_what_every_engine_reports_is_said_and_fails_nothing(simulated, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        operations.cae_analyze(simulated, {"analysis": "multibody", "object": "block", "json": True})
    assert "'bodies.<name>.quat'" in caplog.text


def test_the_multibody_of_an_object_are_listed_and_described(simulated):
    listed = operations.cae_list(simulated, {"object": "block"})
    assert "multibody" in listed["asked"]
    assert [each["name"] for each in listed["analyses"]["multibody"]] == ["stays"]
    told = operations.cae_info(simulated, {"analysis": "multibody", "object": "block", "json": True})
    assert told["implementation"] == "//sim:stub"
    assert "bodies.<name>.pos" in json.dumps(told["state"])
    params = operations.cae_params(simulated, {"analysis": "multibody", "object": "block", "json": True})
    assert "timestep" in [each["name"] for each in params["parameters"]]


# Stated in the section of its own, by an assembly and a scene as well as a
# part; 'free' names no engine, and is the configured one's.
MULTIBODY_PACKAGE = SIM_PACKAGE.split("parts:")[0] + """\
parts:
  block:
    type: step
    path: cube.step
    multibody: {free: {validation: 'True'}}
assemblies:
  pair:
    type: assy
    path: placed.assy
    multibody: {stays: {implementation: ':stub', validation: 'True'}}
scenes:
  pile:
    type: assy
    path: placed.assy
    multibody: {stays: {implementation: ':stub', validation: 'True'}}
"""


@pytest.fixture
def dynamic(tmp_path, monkeypatch):
    session = _simulating(tmp_path, monkeypatch, MULTIBODY_PACKAGE, {"placed.assy": "links:\n  - part: block\n"})
    # The option, not the method that reads it: the configuration is this process's own, and undoing a method patched on
    # an instance leaves it bound there, where it hides what a later test patches on the class.
    monkeypatch.setattr(session.partcad_ctx.user_config, "cae_multibody_implementation", "//sim:stub")
    return session


@pytest.mark.parametrize("name, kind, scenario", [("pair", "assembly", "stays"), ("pile", "scene", "stays")])
def test_an_assembly_s_and_a_scene_s_multibody_are_asked_as_a_part_s(dynamic, name, kind, scenario):
    asked = {"analysis": "multibody", "object": name, "kind": kind, "json": True}
    listed = operations.cae_list(dynamic, {"object": name, "kind": kind})
    assert [each["name"] for each in listed["analyses"]["multibody"]] == [scenario]
    told = operations.cae_info(dynamic, asked)
    assert told["implementation"] == "//sim:stub" and [each["name"] for each in told["scenarios"]] == [scenario]
    answer = operations.cae_analyze(dynamic, asked)
    (entry,) = answer["analyses"]
    assert (answer["ok"], entry["scenario"], entry["error"]) == (True, scenario, None)
    assert entry["after"]["bodies"] and entry["validation"]["holds"] is True
    kept = handed_out.read(
        operations.cae_export(dynamic, {"object": name, "kind": kind, "analyses": ["multibody"], "format": "mjcf"})
    )
    assert list(_written(kept, "mjcf")) == ["%s.stays.mjcf.xml" % name]


def test_the_default_engine_runs_a_scenario_that_names_none_and_is_answered_by_name(dynamic):
    """Never null: a client of before 'multibody:' shows who runs each simulation, and had no default to know of."""
    ran = operations.cae_analyze(dynamic, {"analysis": "multibody", "object": "block", "json": True})
    assert ran["ok"] is True and ran["analyses"][0]["implementation"] == "//sim:stub"
    listed = operations.qual_simulations(dynamic, {"object": "block"})
    assert [each["simulation"] for each in listed["simulations"]] == ["//sim:stub"]
    simulated = operations.qual_simulate(dynamic, {"object": "block"})
    assert [each["plugin"] for each in simulated["simulations"]] == ["//sim:stub"]
    told = operations.sim_info(dynamic, {"object": "block", "json": True})
    assert [each["engine"] for each in told["simulations"]] == ["//sim:stub"]


@pytest.mark.cad
def test_a_run_s_file_types_are_an_analysis_s_and_its_pictures_drawn_by_either_name(dynamic, caplog):
    def types(**asked):
        answer = operations.output_formats(dynamic, {"object": "pile", "kind": "scene", **asked})
        return {(entry["verb"], entry["type"]) for entry in answer["formats"]}

    as_analysis = types(subject="cae", analyses=["multibody"])
    assert ("export", "mjcf") in as_analysis and ("export", "yaml") in as_analysis
    assert as_analysis == types(subject="simulation")
    # This engine draws nothing and writes no poses: said in the same words, and answered as one, whichever command asks.
    asked = {"object": "pile", "format": "png", "at": "after"}
    answers = []
    for render, how in (
        (operations.qual_sim_render, {"scene": True}),
        (operations.cae_render, {"kind": "scene", "analyses": ["multibody"]}),
    ):
        caplog.clear()
        answer = render(dynamic, {**asked, **how})
        said = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
        assert "the run left no picture of 'after'" in said[0]
        answers.append((answer, said))
    assert answers[0] == answers[1]


@pytest.mark.parametrize("subtype", ["multibody", "sim"])
def test_a_simulation_is_declared_as_multibody_by_either_name(dynamic, subtype):
    asked = {"object": "pile", "scene": True, "subtype": subtype, "name": "falls", "path": ":stub"}
    answer = operations.qual_add(dynamic, {**asked, "entry": {"validation": "True"}})
    assert (answer["object"], answer["kind"]) == ("//sim:pile", "scene")
    with open(os.path.join(dynamic.partcad_ctx.config_dir, "partcad.yaml"), encoding="utf-8") as f:
        written = yaml.safe_load(f)["scenes"]["pile"]
    assert written["multibody"]["falls"] == {"implementation": ":stub", "validation": "True"}
    assert "qual" not in written
    with pytest.raises(JsonRpcError, match="'falls' is declared already"):
        operations.qual_add(dynamic, {**asked, "entry": {}})


def test_a_type_the_plugin_keeps_is_handed_out_as_it_wrote_it(simulated):
    answer = _sim_export(simulated, format="mjcf")

    # 'model.xml' kept as 'mjcf': the type, then the file's own extension.
    assert _written(answer, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.002"/>'}


def test_a_state_is_written_as_pc_qual_test_writes_it_and_the_validation_judges_nothing(simulated, caplog):
    import logging

    with caplog.at_level(logging.INFO):
        after = _sim_export(simulated, format="yaml")
        before = _sim_export(simulated, format="json", at="before")

    assert _written(after, "yaml") == {
        "block.stays.after.yaml": simulation_state.text(
            {"bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}}, "yaml"
        ).encode()
    }
    assert _written(before, "json") == {
        "block.stays.before.json": simulation_state.text(
            {"bodies": {"block": {"pos": [0.0, 0.0, 10.0]}}}, "json"
        ).encode()
    }
    # The validation does not hold ('> 50'), and no export fails on it.
    assert not [record_ for record_ in caplog.records if record_.levelno >= logging.ERROR]


def test_a_type_the_plugin_does_not_keep_is_refused_with_the_ones_it_does(simulated, monkeypatch):
    started = []
    monkeypatch.setattr(pc_simulation, "_run_plugin_async", lambda *args, **kwargs: started.append(1))

    with pytest.raises(JsonRpcError) as refused:
        _sim_export(simulated, format="world")

    assert str(refused.value) == "'//sim:stub' keeps no 'world': it keeps 'mjcf'"
    assert started == []


def test_a_simulation_that_could_not_run_is_named_and_nothing_of_it_is_handed_out(simulated, caplog):
    # The fixture's workspace is the current directory.
    with open("stub_sim.py", "w", encoding="utf-8") as f:
        f.write("output = {'success': False, 'exception': 'the engine is not installed'}\n")

    with caplog.at_level(logging.INFO):
        answer = _sim_export(simulated, format="yaml")

    assert answer["exports"] == []
    (failed,) = answer["failed"]
    # Named here, and said with why: the reason is in the log, once, at ERROR.
    assert failed.endswith("the simulation 'stays'") and "the engine is not installed" not in failed
    said = [record_ for record_ in caplog.records if "the engine is not installed" in record_.getMessage()]
    assert [record_.levelno for record_ in said] == [logging.ERROR]
    assert said[0].getMessage().startswith(failed + " failed: ")


def test_a_simulation_that_kept_none_of_the_type_fails_the_export_and_is_said_once(simulated, caplog):
    """B6: 'pc qual sim export -t video' on a run that recorded none exited 0, having written nothing."""
    with open("stub_sim.py", "w", encoding="utf-8") as f:
        f.write(KEEPING_SIMULATOR.replace('    kept.keep("mjcf", model)\n', ""))

    with caplog.at_level(logging.INFO):
        answer = _sim_export(simulated, format="mjcf")

    assert answer["exports"] == []
    (failed,) = answer["failed"]
    assert failed.endswith("the simulation 'stays'")
    said = [record_ for record_ in caplog.records if "this run wrote no kept file" in record_.getMessage()]
    assert [record_.levelno for record_ in said] == [logging.ERROR]


def test_at_is_for_a_state(simulated):
    with pytest.raises(JsonRpcError) as refused:
        _sim_export(simulated, format="mjcf", at="before")
    assert "'--at' says which state to write" in str(refused.value)


def test_a_parameter_of_the_plugin_for_one_run_reaches_it_checked_against_its_declarations(simulated, monkeypatch):
    answer = _sim_export(simulated, format="mjcf", impl_params=["timestep=0.01"])
    assert answer["exports"][0]["files"][0]["content"] == b'<mujoco timestep="0.01"/>'

    with pytest.raises(JsonRpcError) as refused:
        _sim_export(simulated, format="mjcf", impl_params=["gravity=0"])
    assert refused.value.code == operations.USAGE_ERROR
    assert "'//sim:stub' declares no parameter 'gravity'" in str(refused.value)


def test_a_sandbox_that_is_sent_files_is_told_the_record_comes_back(solver, monkeypatch):
    """Upload mode: the record is on the command line, to be rewritten, and named to the runtime as written."""
    from partcad import request_paths
    from partcad import runtime as pc_runtime
    from partcad import shape_envelope

    root, _fake = solver
    monkeypatch.undo()
    calls = []

    class Runtime:
        EXCHANGES_FILES = True

        def get_session(self, name):
            return None

        async def prepare_for_package(self, project, session=None):
            return None

        async def ensure_async(self, requirement, session=None):
            return None

        async def run_async(self, command, stdin, **kwargs):
            calls.append((command, shape_envelope.deserialize(pc_runtime.stdin_bytes(stdin)), kwargs))
            with open(command[1], "w") as f:
                f.write("model")
            return 0, shape_envelope.serialize({"success": True}), ""

    async def get_wrapped(shape, _ctx):
        return {"brep": b"geometry"}

    async def boundary(shape, _ctx, _config):
        return []

    monkeypatch.setattr(Shape, "get_wrapped", get_wrapped)
    monkeypatch.setattr(Shape, "_analysis_boundary_async", boundary)
    monkeypatch.chdir(root)
    session = _session(root, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx, "get_python_runtime", lambda *args, **kwargs: Runtime())
    shape = session.partcad_ctx.get_part("//:bracket")

    result = asyncio.run(shape.analyze_async(session.partcad_ctx, "fea", scenario="loaded"))

    ((command, request, kwargs),) = calls
    kept_at = result[records.KEY]
    assert command[-2:] == [request_paths.ARGUMENT, kept_at]
    assert request[records.KEY] == kept_at and request[request_paths.KEY] == [[records.KEY, None]]
    assert kwargs["output_dirs"] == [kept_at]
    # As the run holds it open: what comes back is written through it, never by
    # its path ('container_files.write_back').
    assert isinstance(kwargs["output_dirs"][0], records.Opened)


# --- P13 and P14 of the review of stage 3 part A -------------------------------------


def test_a_keeps_that_is_not_one_is_said_for_what_it_is(solver, monkeypatch):
    """'keeps: inp' was refused as "it declares no 'keeps:'"."""
    root, fake = solver
    with pytest.raises(JsonRpcError) as refused:
        _export(_session(root, monkeypatch, "//:stringy"), format="inp", scenario="loaded")

    assert str(refused.value) == (
        "//:bracket: FEA 'loaded': '//:stringy' keeps no 'inp': its 'keeps:' is 'inp': a list of types "
        "('[inp, frd]'), or a mapping of each to what it is"
    )
    assert fake.runs == []


def test_a_run_that_keeps_other_than_it_declares_is_said(solver, monkeypatch, caplog):
    """'directory:' was read by nothing: a deck kept as a file where it says a directory is a WARNING."""
    import logging

    root, _fake = solver
    with caplog.at_level(logging.WARNING):
        answer = _export(_session(root, monkeypatch, "//:cased"), format="case", scenario="loaded")

    assert answer["exports"]
    assert "it kept 'job.inp' as 'inp', a file, where its 'keeps:' says a directory ('directory: true')" in caplog.text


@pytest.mark.parametrize("as_json", [True, False])
def test_cae_info_lists_what_an_implementation_keeps(solver, monkeypatch, caplog, as_json):
    import logging

    root, _fake = solver
    session = _session(root, monkeypatch, "//:cased")
    with caplog.at_level(logging.INFO):
        answer = operations.cae_info(session, {"analysis": "fea", "json": as_json})

    assert answer["described"]["keeps"] == [
        {"type": "case", "desc": "the solver's case", "directory": True},
        {"type": "inp", "desc": None, "directory": True},
    ]
    if not as_json:
        assert "Keeps: case (a directory: the solver's case), inp (a directory)" in caplog.text


def test_cae_info_says_what_is_wrong_with_a_keeps(solver, monkeypatch):
    root, _fake = solver
    answer = operations.cae_info(_session(root, monkeypatch, "//:stringy"), {"analysis": "fea", "json": True})

    assert answer["described"]["keeps"] == []
    assert answer["described"]["keeps_problem"].startswith("is 'inp'")


def test_sim_info_lists_what_a_plugin_keeps(simulated):
    answer = operations.sim_info(simulated, {"engine": "//sim:stub", "json": True})

    assert answer["described"]["keeps"] == [{"type": "mjcf", "desc": None, "directory": None}]


def test_with_no_analysis_named_the_implementations_that_keep_the_type_are_exported(solver, monkeypatch, caplog):
    """One implementation that did not keep the type refused the whole export; it is said at INFO now."""
    import logging

    root, fake = solver
    (root / "partcad.yaml").write_text(
        PACKAGE.replace("        load: {hook: 1 kg}\n", "        load: {hook: 1 kg}\n        implementation: //:old\n")
    )
    with caplog.at_level(logging.INFO):
        answer = _export(_session(root, monkeypatch), format="inp")

    assert list(_written(answer, "inp")) == ["bracket.fea.loaded.inp"]
    assert "//:bracket: FEA 'light': not exported: '//:old' keeps no 'inp'" in caplog.text
    assert fake.runs == ["fea"]


def test_with_an_analysis_named_one_that_does_not_keep_the_type_is_refused(solver, monkeypatch):
    root, fake = solver
    (root / "partcad.yaml").write_text(
        PACKAGE.replace("        load: {hook: 1 kg}\n", "        load: {hook: 1 kg}\n        implementation: //:old\n")
    )
    with pytest.raises(JsonRpcError) as refused:
        _export(_session(root, monkeypatch), format="inp", analyses=["fea"])

    assert "//:bracket: FEA 'light': '//:old' keeps no 'inp'" in str(refused.value)
    assert fake.runs == []


@pytest.mark.parametrize(
    "impl_params, said",
    [(["nosuch=1"], "declares no parameter 'nosuch'"), (["fea.nosuch=1"], "declares no parameter 'nosuch'")],
)
def test_a_parameter_the_implementation_does_not_take_is_refused_before_anything_runs(
    solver, monkeypatch, impl_params, said
):
    """'-I nosuch=1' ran every scenario first and exited 1 as "1 run(s) could not be exported"."""
    root, fake = solver
    with pytest.raises(JsonRpcError) as refused:
        _export(_session(root, monkeypatch), format="inp", impl_params=impl_params)

    assert refused.value.code == operations.USAGE_ERROR and said in str(refused.value)
    assert fake.runs == []


def test_a_missing_implementation_is_refused_as_pc_cae_says_it(solver, monkeypatch):
    """'-i :nosuch' answered "'//:nosuch' keeps no 'inp'"."""
    root, fake = solver
    session = _session(root, monkeypatch)
    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="inp", scenario="loaded", implementation="//:nosuch")

    assert (
        str(refused.value)
        == "//:bracket: FEA 'loaded': '//' declares no 'nosuch' under 'analysis:': there is no such implementation"
    )
    assert fake.runs == []


def test_a_record_too_large_for_the_cache_keeps_the_analysis_cached_and_says_so(solver, monkeypatch, tmp_path, caplog):
    """P5: a 60 MB kept file turned caching of the analysis off, said only at DEBUG."""
    import logging
    import types

    from partcad.cache import Cache

    root, fake = solver
    fake.padding = 256 * 1024
    session = _session(root, monkeypatch)
    session.partcad_ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "cache-state"),
            cache_min_entry_size=1,
            cache_max_entry_size=64 * 1024,
        ),
    )
    analyse = {"object": "bracket", "analysis": "fea", "scenario": "loaded"}

    with caplog.at_level(logging.WARNING):
        operations.cae_analyze(session, analyse)
    (said,) = [line for line in caplog.messages if "a cache entry may be" in line]
    assert (
        "the FEA run's record is 256.2 KB, more than the 64.0 KB a cache entry may be "
        "(the 'cacheFilesMaxEntrySize' setting)" in said
    )
    assert "the model, the result and the findings are cached" in said
    assert "every export of one of them solves it again" in said

    # The analysis itself is the cache's answer from now on ...
    again = operations.cae_analyze(session, analyse)
    assert fake.runs == ["fea"] and again["analyses"][0]["findings"]
    # With what it kept said: the manifest is essential, cached with the model (the survivor A4).
    assert again["analyses"][0]["kept"] == ["case", "inp"]
    # ... and an export of what it kept, which the cache does not hold, runs it.
    answer = _export(session, format="inp", scenario="loaded")
    assert fake.runs == ["fea", "fea"]
    assert len(_written(answer, "inp")["bracket.fea.loaded.inp"]) > 256 * 1024


def test_a_record_whose_model_alone_is_too_large_for_the_cache_says_every_command_solves_it_again(
    solver, monkeypatch, tmp_path, caplog
):
    """Review K2: a record over 'cacheFilesMaxEntrySize' whose essential part is too was cached as nothing, said at
    DEBUG only - and every render of it solved it again with no word why."""
    import logging
    import types

    from partcad.cache import Cache

    root, fake = solver
    fake.model_padding = 256 * 1024
    session = _session(root, monkeypatch)
    session.partcad_ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "cache-state"),
            cache_min_entry_size=1,
            cache_max_entry_size=64 * 1024,
        ),
    )
    analyse = {"object": "bracket", "analysis": "fea", "scenario": "loaded"}

    with caplog.at_level(logging.WARNING):
        operations.cae_analyze(session, analyse)
    (said,) = [line for line in caplog.messages if "a cache entry may be" in line]
    assert (
        "the FEA run's record is 256.2 KB, more than the 64.0 KB a cache entry may be "
        "(the 'cacheFilesMaxEntrySize' setting)" in said
    )
    assert "nothing of it is cached - every analysis, render and export of it solves it again" in said
    # As it says: asked again, it is solved again, and said again.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        operations.cae_analyze(session, analyse)
    assert fake.runs == ["fea", "fea"]
    assert len([line for line in caplog.messages if "a cache entry may be" in line]) == 1


# --- The surviving mutants of the review of stage 3 part A (P12) --------------------


def _cached_session(root, monkeypatch, tmp_path, state="state"):
    import types

    from partcad.cache import Cache

    session = _session(root, monkeypatch)
    session.partcad_ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "cache"),
            cache_min_entry_size=1,
            cache_max_entry_size=10 * 1024 * 1024,
        ),
    )
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / state))
    return session


def _analyse(session):
    shape = session.partcad_ctx.get_part("//:bracket")
    return asyncio.run(shape.analyze_async(session.partcad_ctx, "fea", scenario="loaded"))


def test_a_record_is_emptied_before_the_cache_is_asked(solver, monkeypatch, tmp_path):
    """S1: what an earlier run left in the record is not this run's, read from the cache or not."""
    root, fake = solver
    session = _cached_session(root, monkeypatch, tmp_path)
    record_at = _analyse(session)[records.KEY]
    (tmp_path / "state").joinpath(os.path.relpath(record_at, tmp_path / "state"), "stale.txt").write_text("old")

    again = _analyse(session)

    assert fake.runs == ["fea"]
    assert "stale.txt" not in os.listdir(again[records.KEY])


def test_what_a_failed_read_put_back_is_removed_before_the_run(solver, monkeypatch, tmp_path):
    """S2: a hit dismissed after it was put back - the model missing - leaves nothing of itself behind."""
    root, fake = solver
    session = _cached_session(root, monkeypatch, tmp_path)
    _analyse(session)
    fake.keep = ("inp",)
    real = records.is_kept_file
    monkeypatch.setattr(
        records,
        "is_kept_file",
        lambda directory, name: False if name.startswith(records.MODEL_STEM) else real(directory, name),
    )

    again = _analyse(session)

    assert fake.runs == ["fea", "fea"]
    # The case the first run kept came back with the dismissed hit, and is gone.
    assert "case" not in os.listdir(again[records.KEY])
    assert again["kept"] == ["inp"]


def test_where_the_record_is_is_in_no_key(solver, monkeypatch, tmp_path):
    """S3: two state directories, one question - the second run is a read."""
    root, fake = solver
    first = _analyse(_cached_session(root, monkeypatch, tmp_path, state="one"))
    second = _analyse(_cached_session(root, monkeypatch, tmp_path, state="two"))

    assert first[records.KEY] != second[records.KEY]
    assert fake.runs == ["fea"]
    assert sorted(os.listdir(second[records.KEY])) == sorted(os.listdir(first[records.KEY]))


def test_a_hit_without_the_model_in_the_record_is_a_miss(solver, monkeypatch, tmp_path):
    """S4: an answer read back with no model is no answer: the run is made."""
    root, fake = solver
    session = _cached_session(root, monkeypatch, tmp_path)
    _analyse(session)

    async def answer_without_files(cache, hash, files=None, directory=None):
        return {"success": True, "findings": []}

    monkeypatch.setattr(cache_artifacts_module(), "restore_async", answer_without_files)
    _analyse(session)

    assert fake.runs == ["fea", "fea"]


def cache_artifacts_module():
    from partcad import cache_artifacts

    return cache_artifacts


def test_a_container_is_handed_the_record_and_told_it_comes_back(solver, monkeypatch):
    """S6, S8: mounted in, and named as written - or what the implementation keeps stays in the container."""
    from partcad import runtime as pc_runtime

    root, _fake = solver
    monkeypatch.undo()
    (root / "partcad.yaml").write_text(
        PACKAGE.replace(
            "    keeps: [inp, case]\n", "    keeps: [inp, case]\n    container:\n      image: example/solver:1\n", 1
        )
    )
    calls = []

    class ContainerRuntime:
        async def run_async(self, command, stdin, **kwargs):
            calls.append((command, kwargs))
            with open(command[2], "w") as f:
                f.write("model")
            return 0, '{"success": true}', ""

    async def container_runtime(container):
        return ContainerRuntime()

    async def get_wrapped(shape, _ctx):
        return {"brep": b"geometry"}

    async def boundary(shape, _ctx, _config):
        return []

    monkeypatch.setattr(Shape, "get_wrapped", get_wrapped)
    monkeypatch.setattr(Shape, "_analysis_boundary_async", boundary)
    monkeypatch.chdir(root)
    session = _session(root, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx, "get_container_runtime", container_runtime)
    monkeypatch.setattr(pc_runtime, "stdin_bytes", lambda stdin: stdin if isinstance(stdin, bytes) else stdin())

    result = _analyse(session)

    ((_command, kwargs),) = calls
    assert result[records.KEY] in kwargs["input_dirs"]
    assert kwargs["output_dirs"] == [result[records.KEY]]


def test_with_one_analysis_named_a_parameter_scoped_to_another_is_refused(solver, monkeypatch):
    """O9: '-I cfd.x=1' with only '--fea' asked is a mistake, said before anything runs."""
    root, fake = solver
    with pytest.raises(JsonRpcError) as refused:
        _export(_session(root, monkeypatch), format="inp", analyses=["fea"], impl_params=["cfd.mesh_size=1"])

    assert refused.value.code == operations.USAGE_ERROR and "cfd" in str(refused.value)
    assert fake.runs == []


def test_a_parameter_for_one_run_is_in_the_simulation_s_key(simulated, tmp_path):
    """M1: '-I timestep=0.02' after '-I timestep=0.01' was answered from the cache with the first run's scene."""
    import types

    from partcad.cache import Cache

    simulated.partcad_ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True, internal_state_dir=str(tmp_path / "c"), cache_min_entry_size=1, cache_max_entry_size=1 << 24
        ),
    )
    first = _sim_export(simulated, format="mjcf", impl_params=["timestep=0.01"])
    second = _sim_export(simulated, format="mjcf", impl_params=["timestep=0.02"])

    assert _written(first, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.01"/>'}
    assert _written(second, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.02"/>'}


def test_a_run_says_what_it_kept(simulated):
    """M3: 'kept' stayed empty, and the IDE's Export menu had nothing to offer."""
    answer = handed_out.read(operations.qual_simulate(simulated, {"object": "block"}))

    assert '"kept": ["mjcf"]' in json.dumps(answer)


def test_a_parameter_for_one_run_reaches_the_plugin_as_its_declaration_types_it(simulated, monkeypatch):
    """M6: the values were checked and then handed on as the text they were typed as."""
    handed = []
    real = pc_simulation._run_plugin_async

    async def run(*args, **kwargs):
        handed.append(kwargs.get("impl_params"))
        return await real(*args, **kwargs)

    monkeypatch.setattr(pc_simulation, "_run_plugin_async", run)
    _sim_export(simulated, format="mjcf", impl_params=["timestep=0.01"])

    assert handed == [{"timestep": 0.01}] and isinstance(handed[0]["timestep"], float)


# --- Q1: a record replaced by a link is removed, never entered -----------------------


def _victim(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious").write_text("the user's")
    (victim / records.MANIFEST).write_text(json.dumps({"version": 1, "kept": {"inp": ["precious"]}}))
    return victim


def _untouched(victim):
    assert sorted(os.listdir(victim)) == sorted(["precious", records.MANIFEST])
    assert (victim / "precious").read_text() == "the user's"


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")
def test_a_run_that_puts_a_link_in_place_of_its_record_reaches_nothing_through_it(
    solver, monkeypatch, tmp_path, caplog
):
    """Q1: 'rmtree(rec); symlink(victim, rec)' - the model went into the victim, the export handed out its files,
    the cache packed them, and the next run emptied it."""
    import shutil

    root, fake = solver
    victim = _victim(tmp_path)
    session = _cached_session(root, monkeypatch, tmp_path)
    real_run = fake.run

    # Set on the class, so it is handed the shape first.
    async def hostile(_shape, ctx, impl, script, request, final_filepath):
        answer = await real_run(ctx, impl, script, request, final_filepath)
        shutil.rmtree(request[records.KEY])
        os.symlink(victim, request[records.KEY])
        return answer

    monkeypatch.setattr(Shape, "_run_implementation_async", hostile)

    with caplog.at_level(logging.WARNING):
        answer = _export(session, format="inp", analyses=["fea"], scenario="loaded")
    _untouched(victim)
    assert answer["exports"] == []
    # The path no longer names the directory the run opened: nothing of it is
    # cached or handed out, and the run is named as one the export failed.
    assert "was replaced while it ran - its path no longer names the directory the run opened" in caplog.text
    assert answer["failed"] == ["//:bracket: FEA 'loaded'"]

    # Read back from the cache: what was cached is the model, not the victim's files.
    monkeypatch.setattr(Shape, "_run_implementation_async", real_run)
    record_at = _analyse(session)[records.KEY]
    assert not os.path.islink(record_at)
    assert "precious" not in os.listdir(record_at)
    _untouched(victim)


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")
def test_a_link_left_in_place_of_a_record_is_not_emptied_by_the_next_run(solver, monkeypatch, tmp_path, caplog):
    root, fake = solver
    victim = _victim(tmp_path)
    session = _cached_session(root, monkeypatch, tmp_path)
    record_at = _analyse(session)[records.KEY]
    import shutil

    shutil.rmtree(record_at)
    os.symlink(victim, record_at)
    session.partcad_ctx.cache_artifacts = None

    with caplog.at_level(logging.WARNING):
        answer = _export(session, format="inp", analyses=["fea"], scenario="loaded")

    _untouched(victim)
    # Run again: the first run's record is gone with the link that replaced it.
    assert _written(answer, "inp") == {"bracket.fea.loaded.inp": b"*NODE\n** run 2\n"}
    assert "had been replaced by a link or a file" in caplog.text


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")
def test_a_kept_file_swapped_for_a_link_after_it_was_listed_is_not_handed_out(solver, monkeypatch, tmp_path, caplog):
    """Q1: the export read what it had listed by a plain 'open', through whatever was there by then."""
    root, fake = solver
    victim = _victim(tmp_path)
    session = _session(root, monkeypatch)
    listed = records.files_of

    def swapped(directory, manifest, kind):
        answer = listed(directory, manifest, kind)
        os.unlink(os.path.join(directory, "job.inp"))
        os.symlink(victim / "precious", os.path.join(directory, "job.inp"))
        return answer

    monkeypatch.setattr(records, "files_of", swapped)

    with caplog.at_level(logging.WARNING):
        answer = _export(session, format="inp", analyses=["fea"], scenario="loaded")

    assert answer["exports"] == []
    # Nothing of what was asked for: the run is named, as one that failed.
    assert answer["failed"] == ["//:bracket: FEA 'loaded'"]
    assert "'job.inp' is not handed out: it is no longer a regular file reached through no link" in caplog.text
    _untouched(victim)


# --- Q2: what an export reads is bounded, by the file system, before any of it is read --


def test_an_export_larger_than_its_limit_is_refused_by_its_size_before_anything_is_read(solver, monkeypatch):
    root, fake = solver
    session = _session(root, monkeypatch)
    fake.padding = 4096
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1024, raising=False)
    read = []
    real_open = records.open_kept

    def counting(directory, name):
        handle = real_open(directory, name)
        if handle is not None and name != records.MANIFEST:
            real_read = handle.read
            handle.read = lambda *args: read.append(name) or real_read(*args)
        return handle

    monkeypatch.setattr(records, "open_kept", counting)

    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="inp", analyses=["fea"], scenario="loaded")

    said = str(refused.value)
    assert "4.0 KB (" in said and "1.0 KB (1024 bytes)" in said
    assert "'exportMaxSize', or PC_EXPORT_MAX_SIZE" in said and "nothing of them is read" in said
    assert read == []


def test_the_limit_is_on_the_whole_export_across_its_runs(solver, monkeypatch):
    root, fake = solver
    session = _session(root, monkeypatch)
    fake.padding = 600
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1000, raising=False)

    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="inp", analyses=["fea"])

    assert "already read for this export" in str(refused.value)

    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 10000, raising=False)
    answer = _export(session, format="inp", analyses=["fea"])
    assert len(answer["exports"]) == 2


def test_a_refused_export_leaves_nothing_of_its_earlier_runs_open(solver, monkeypatch):
    """What the first run handed out is closed when the second is refused, and not when it is collected.

    The error holds every answer of the request in its traceback - as this
    test's 'refused' does - and on Windows a file left open cannot be written
    over: the same export asked again with a larger limit failed to run its
    solver with "being used by another process" (CI, Windows, Python 3.15).
    """
    from partcad_utils import framing

    root, fake = solver
    session = _session(root, monkeypatch)
    fake.padding = 600
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1000, raising=False)
    made = []
    real_init = framing.FileAttachment.__init__

    def recording(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(framing.FileAttachment, "__init__", recording)

    with pytest.raises(JsonRpcError) as refused:
        operations.cae_export(session, {"object": "bracket", "format": "inp", "analyses": ["fea"]})

    assert "already read for this export" in str(refused.value)
    # The first run's files were handed out before the second was refused.
    assert made
    assert [attachment for attachment in made if attachment._file is not None] == []


def test_the_limit_is_the_daemon_s_own_and_a_request_may_only_ask_for_less(solver, monkeypatch):
    """R3: a client's PC_EXPORT_MAX_SIZE=4 GB took a daemon started without it to 3 GB of memory."""
    from partcad_utils import user_config as own

    root, fake = solver
    session = _session(root, monkeypatch)
    fake.padding = 4096
    # The daemon was started with 1 KB; the request asks for a gigabyte.
    monkeypatch.setattr(own.user_config, "export_max_size", 1024, raising=False)
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1 << 30, raising=False)

    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="inp", analyses=["fea"], scenario="loaded")
    assert "1.0 KB (1024 bytes)" in str(refused.value)
    assert "as the PartCAD service was started with" in str(refused.value)

    # Asking for less than the daemon allows is held to what it asked - and
    # said to be the client's limit, not the service's (S6).
    monkeypatch.setattr(own.user_config, "export_max_size", 1 << 30, raising=False)
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 2048, raising=False)
    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="inp", analyses=["fea"], scenario="loaded")
    said = str(refused.value)
    assert "2.0 KB (2048 bytes)" in said
    assert "as the client asked for with this request" in said
    assert "the PartCAD service would hand out up to 1.0 GB (1073741824 bytes)" in said
    assert "as the PartCAD service was started with" not in said

    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1 << 20, raising=False)
    assert len(_export(session, format="inp", analyses=["fea"], scenario="loaded")["exports"]) == 1


@pytest.mark.skipif(os.name == "nt", reason="a sparse file")
def test_a_kept_file_larger_than_the_default_limit_is_refused_without_being_read(solver, monkeypatch):
    """Q2: a kept file is not read whole into the daemon's memory: a sparse 3 GB deck is refused by its size."""
    from partcad_utils.user_config import EXPORT_MAX_SIZE

    root, fake = solver
    session = _session(root, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", EXPORT_MAX_SIZE, raising=False)
    real_run = fake.run

    async def sparse(_shape, ctx, impl, script, request, final_filepath):
        answer = await real_run(ctx, impl, script, request, final_filepath)
        with open(os.path.join(request[records.KEY], "job.inp"), "r+b") as deck:
            deck.truncate(EXPORT_MAX_SIZE + (1 << 30))
        return answer

    monkeypatch.setattr(Shape, "_run_implementation_async", sparse)

    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="inp", analyses=["fea"], scenario="loaded")

    assert "3.0 GB (" in str(refused.value) and "2.0 GB (2147483648 bytes)" in str(refused.value)


@pytest.mark.skipif(os.name == "nt", reason="a sparse file")
def test_a_record_too_large_for_the_cache_is_not_read_to_find_that_out(solver, monkeypatch, tmp_path):
    """R5: a refused 3 GB export took seconds, and the daemon read the file - packing it for the cache first."""
    import time

    root, fake = solver
    session = _cached_session(root, monkeypatch, tmp_path)
    real_run = fake.run

    async def sparse(_shape, ctx, impl, script, request, final_filepath):
        answer = await real_run(ctx, impl, script, request, final_filepath)
        with open(os.path.join(request[records.KEY], "job.inp"), "r+b") as deck:
            deck.truncate(3 << 30)
        return answer

    monkeypatch.setattr(Shape, "_run_implementation_async", sparse)
    read = []
    real_open = records.open_file

    def counting(directory, relative):
        handle = real_open(directory, relative)
        if handle is not None:
            real_read = handle.read
            handle.read = lambda *args: (lambda data: read.append(len(data)) or data)(real_read(*args))
        return handle

    monkeypatch.setattr(records, "open_file", counting)

    started = time.monotonic()
    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="inp", analyses=["fea"], scenario="loaded")
    took = time.monotonic() - started

    assert "3.0 GB (" in str(refused.value)
    # The model and the manifest, and not the deck: a few kilobytes at most.
    assert sum(read) < 1 << 20
    assert took < 10.0


def test_a_kept_file_that_changes_size_while_it_is_read_is_not_handed_out(solver, monkeypatch, caplog):
    root, fake = solver
    session = _session(root, monkeypatch)
    real_open = records.open_kept

    def growing(directory, name):
        handle = real_open(directory, name)
        if handle is not None and name == "job.inp":
            with open(os.path.join(directory, name), "ab") as more:
                more.write(b"grown after it was measured")
        return handle

    monkeypatch.setattr(records, "open_kept", growing)
    monkeypatch.setattr(records, "size_of", lambda handle: 5)

    with caplog.at_level(logging.WARNING):
        answer = _export(session, format="inp", analyses=["fea"], scenario="loaded")

    assert answer["exports"] == []
    assert "'job.inp' is not handed out: it changed while it was read" in caplog.text


# --- Q6: an export in progress survives a prune ---------------------------------------


def _prune_in_another_process(state):
    """'pc system prune''s removal of records, run by another process as a user's prune is."""
    import subprocess

    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "import logging, sys; from partcad_cli.click.commands.system import prune; "
            "said = logging.getLogger('partcad'); said.addHandler(logging.StreamHandler()); "
            "said.setLevel(logging.INFO); prune._remove_records(sys.argv[1])",
            str(state),
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout + done.stderr


@pytest.mark.parametrize("when", ["during the run", "after the run, before the files are read"])
def test_an_export_in_progress_survives_a_prune(solver, monkeypatch, tmp_path, when):
    root, fake = solver
    session = _session(root, monkeypatch)
    state = str(root) + "-state"
    said = []
    if when == "during the run":
        real_run = fake.run

        async def pruned(_shape, ctx, impl, script, request, final_filepath):
            answer = await real_run(ctx, impl, script, request, final_filepath)
            said.append(_prune_in_another_process(state))
            return answer

        monkeypatch.setattr(Shape, "_run_implementation_async", pruned)
    else:
        listed = records.files_of

        def pruned(directory, manifest, kind):
            said.append(_prune_in_another_process(state))
            return listed(directory, manifest, kind)

        monkeypatch.setattr(records, "files_of", pruned)

    answer = _export(session, format="inp", analyses=["fea"], scenario="loaded")

    assert _written(answer, "inp") == {"bracket.fea.loaded.inp": b"*NODE\n** run 1\n"}
    assert "Left 1 record(s) a run is using" in said[0]
    # Once the export is answered, the record is nobody's.
    assert "Removed 1 record(s) of runs" in _prune_in_another_process(state)


@pytest.mark.parametrize("when", ["during the run", "after the run, before the files are read"])
def test_a_simulation_export_in_progress_survives_a_prune(simulated, monkeypatch, when):
    state = simulated.partcad_ctx.user_config.internal_state_dir
    # Where a run's directory is, under the state directory as it is outside
    # these tests, so that a prune of that state directory finds it.
    monkeypatch.setattr(
        pc_simulation,
        "run_directory",
        lambda _ctx, obj, name: os.path.join(
            state, "simulate", ("%s-%s" % (obj, name)).replace("/", "_").replace(":", "_")
        ),
    )
    said = []
    if when == "during the run":
        real_run = pc_simulation._run_plugin_async

        async def pruned(*args, **kwargs):
            answer = await real_run(*args, **kwargs)
            said.append(_prune_in_another_process(state))
            return answer

        monkeypatch.setattr(pc_simulation, "_run_plugin_async", pruned)
    else:
        listed = records.files_of

        def pruned(directory, manifest, kind):
            said.append(_prune_in_another_process(state))
            return listed(directory, manifest, kind)

        monkeypatch.setattr(records, "files_of", pruned)

    answer = _sim_export(simulated, format="mjcf")

    assert _written(answer, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.002"/>'}
    assert "Left 1 record(s) a run is using" in said[0]


# --- R1: the record is the directory the run opened, wherever its path points ------
#
# A process the implementation leaves behind can swap the record's path for a link
# at any moment ('os.rename(rec, aside); os.symlink(victim, rec)', or 'rmtree' in
# place of the rename). Before, a cache hit emptied the record by its descriptor
# and then put the cached files back by its path - into the victim - and every
# later step re-opened the record by path too. Now everything goes through the
# directory the run opened ('records.Opened'), and a path that no longer names it
# is a record that is neither cached nor handed out. Each step is swapped before,
# deterministically, by wrapping the function that does it.

from partcad import cache_artifacts  # noqa: E402


def _swap(path, victim, how):
    import shutil

    if how == "another directory":
        # Not a link, which no open through no link follows anyway: a directory
        # of somebody else's making at the path, which only its device and
        # inode tell from the one the run opened.
        os.rename(path, path + ".aside")
        os.mkdir(path)
        with open(os.path.join(path, "job.inp"), "w") as f:
            f.write("not this run's")
        with open(os.path.join(path, records.MANIFEST), "w") as f:
            f.write(json.dumps({"version": 1, "kept": {"inp": ["job.inp"], "mjcf": ["job.inp"]}}))
        return
    if how == "renamed":
        os.rename(path, path + ".aside")
    else:
        shutil.rmtree(path)
    os.symlink(victim, path)


def _swapping(monkeypatch, module, name, victim, how="renamed"):
    """Wrap 'module.name' to swap the record it is handed, once, just before it runs."""
    real = getattr(module, name)
    done = []

    def swap(args, kwargs):
        record_ = kwargs["directory"] if "directory" in kwargs else (args[0] if args else None)
        if not done and isinstance(record_, records.Opened):
            done.append(str(record_))
            _swap(str(record_), victim, how)

    if asyncio.iscoroutinefunction(real):

        async def wrapper(*args, **kwargs):
            swap(args, kwargs)
            return await real(*args, **kwargs)

    else:

        def wrapper(*args, **kwargs):
            swap(args, kwargs)
            return real(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapper)
    return done


_ANALYSIS_STEPS = [
    # (step, module, function, whether the run before it is a cache hit, how)
    ("before the record is emptied", records, "empty", True, "renamed"),
    ("before the cache is read into it", cache_artifacts, "restore_async", True, "renamed"),
    ("before the model is read back", records, "is_kept_file", True, "renamed"),
    ("before the model goes in", records, "put", False, "renamed"),
    ("before it is stored", cache_artifacts, "store_async", False, "renamed"),
    ("before it is stored, removed", cache_artifacts, "store_async", False, "removed"),
    ("before its manifest is read", records, "read", True, "renamed"),
    ("before the export reads it", records, "files_of", True, "renamed"),
    ("before the export reads it, removed", records, "files_of", True, "removed"),
    ("before it is stored, another directory", cache_artifacts, "store_async", False, "another directory"),
    ("before the export reads it, another directory", records, "files_of", True, "another directory"),
]


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
@pytest.mark.parametrize("step, module, name, hit, how", _ANALYSIS_STEPS, ids=[step[0] for step in _ANALYSIS_STEPS])
def test_an_analysis_record_swapped_at_any_step_reaches_nothing_and_hands_out_nothing(
    solver, monkeypatch, tmp_path, caplog, step, module, name, hit, how
):
    root, fake = solver
    victim = _victim(tmp_path)
    session = _cached_session(root, monkeypatch, tmp_path)
    if hit:
        _export(session, format="inp", analyses=["fea"], scenario="loaded")
    real = getattr(module, name)
    done = _swapping(monkeypatch, module, name, victim, how)

    with caplog.at_level(logging.WARNING):
        answer = _export(session, format="inp", analyses=["fea"], scenario="loaded")

    assert done, "the step was never reached"
    _untouched(victim)
    assert answer["exports"] == []
    assert answer["failed"] == ["//:bracket: FEA 'loaded'"]
    assert "nothing of it is handed out" in caplog.text
    if name == "store_async":
        # The run itself saw it, before anything was handed out.
        assert "was replaced while it ran" in caplog.text
    # The link is the next run's to remove, never to follow.
    monkeypatch.setattr(module, name, real)
    runs = len(fake.runs)
    record_at = _analyse(session)[records.KEY]
    assert not os.path.islink(record_at)
    _untouched(victim)
    if not hit:
        # Nothing of the swapped run was cached: the next one runs again.
        assert len(fake.runs) == runs + 1


_SIMULATION_STEPS = [
    ("before the run directory is emptied", records, "empty", True, "renamed"),
    ("before the cache is read into it", cache_artifacts, "restore_async", True, "renamed"),
    ("before it is stored", cache_artifacts, "store_async", False, "renamed"),
    ("before the export reads it", records, "files_of", True, "renamed"),
    ("before the export reads it, removed", records, "files_of", True, "removed"),
    ("before it is stored, another directory", cache_artifacts, "store_async", False, "another directory"),
    ("before the export reads it, another directory", records, "files_of", True, "another directory"),
]


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
@pytest.mark.parametrize("step, module, name, hit, how", _SIMULATION_STEPS, ids=[step[0] for step in _SIMULATION_STEPS])
def test_a_simulation_record_swapped_at_any_step_reaches_nothing_and_hands_out_nothing(
    simulated, monkeypatch, tmp_path, caplog, step, module, name, hit, how
):
    import types

    from partcad.cache import Cache

    victim = _victim(tmp_path)
    simulated.partcad_ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True, internal_state_dir=str(tmp_path / "c"), cache_min_entry_size=1, cache_max_entry_size=1 << 24
        ),
    )
    if hit:
        _sim_export(simulated, format="mjcf")
    done = _swapping(monkeypatch, module, name, victim, how)

    with caplog.at_level(logging.WARNING):
        answer = _sim_export(simulated, format="mjcf")

    assert done, "the step was never reached"
    _untouched(victim)
    assert answer["exports"] == []
    (failed,) = answer["failed"]
    assert failed.endswith("the simulation 'stays'")
    assert "nothing of it is handed out" in caplog.text
    if name == "store_async":
        # The run itself saw it, before anything was handed out.
        assert "was replaced while it ran" in caplog.text


# --- S1: what PartCAD writes into a simulation's run directory, and reads back --------
#
# The scene went in by path: the exporter wrote 'scene.<ext>' into the run
# directory's path, and an export put back from its cache was restored there by
# path too - so with the path swapped for a link after the run emptied its
# directory, the daemon wrote the scene into the victim ('pc qual sim export -t
# scene', twice, with a racer left behind by the first run). The scene is now
# written into a directory of PartCAD's own and copied into the run directory
# through its descriptor ('records.put_tree'), a plugin is not started on a path
# that no longer names it, and the pictures are looked for and read back through
# the descriptor as well. The racer is double-forked, out of reach of what stops
# a run's processes, so each step is swapped by a hook, deterministically.

_REAL_EXPORT_SCENE = pc_simulation._export_scene_async


def _real_scene_export(monkeypatch, during=None):
    """The real '_export_scene_async', its scene drawn by a stub: 'scene.txt' and a mesh beside it, where it is asked."""
    asked = []
    monkeypatch.setattr(pc_simulation, "_export_scene_async", _REAL_EXPORT_SCENE)

    async def render_async(self, ctx, format_name, project=None, filepath=None, **kwargs):
        asked.append(filepath)
        if during is not None:
            during()
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("the scene")
        meshes = os.path.join(os.path.dirname(filepath), "scene_meshes")
        os.makedirs(meshes, exist_ok=True)
        with open(os.path.join(meshes, "block.stl"), "w", encoding="utf-8") as f:
            f.write("solid block\nendsolid block\n")
        return {}

    monkeypatch.setattr(Shape, "render_async", render_async)
    return asked


def _run_directory(session):
    return pc_simulation.run_directory(session.partcad_ctx, "//sim:block", "stays")


def test_the_scene_is_written_outside_the_run_directory_and_copied_into_the_one_the_run_opened(simulated, monkeypatch):
    asked = _real_scene_export(monkeypatch)

    answer = _sim_export(simulated, format="mjcf")

    assert _written(answer, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.002"/>'}
    run = _run_directory(simulated)
    (exported,) = asked
    assert not os.path.abspath(exported).startswith(os.path.abspath(run) + os.sep)
    assert not os.path.exists(os.path.dirname(exported)), "the exporter's own directory is gone"
    with open(os.path.join(run, "scene.txt"), encoding="utf-8") as f:
        assert f.read() == "the scene"
    with open(os.path.join(run, "scene_meshes", "block.stl"), encoding="utf-8") as f:
        assert f.read().startswith("solid block")


_SCENE_STEPS = [
    # (step, how)
    ("as the scene goes in", "renamed"),
    ("as the scene goes in, removed", "removed"),
    ("as the scene goes in, another directory", "another directory"),
]


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
@pytest.mark.parametrize("step, how", _SCENE_STEPS, ids=[step[0] for step in _SCENE_STEPS])
def test_a_run_directory_swapped_as_the_scene_goes_in_reaches_nothing_and_the_plugin_is_not_run(
    simulated, monkeypatch, tmp_path, caplog, step, how
):
    victim = _victim(tmp_path)
    _real_scene_export(monkeypatch)
    real = records.put_tree
    done = _swapping(monkeypatch, records, "put_tree", victim, how)

    with caplog.at_level(logging.WARNING):
        answer = _sim_export(simulated, format="mjcf")

    assert done, "the step was never reached"
    # Neither the scene, nor a model the plugin would have written through the link.
    _untouched(victim)
    assert answer["exports"] == []
    (failed,) = answer["failed"]
    assert failed.endswith("the simulation 'stays'")
    assert "replaced since the run opened it" in caplog.text
    # The next run removes what is in the place of its directory, never follows it, and works.
    monkeypatch.setattr(records, "put_tree", real)
    again = _sim_export(simulated, format="mjcf")
    assert _written(again, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.002"/>'}
    assert not os.path.islink(_run_directory(simulated))
    _untouched(victim)


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
@pytest.mark.parametrize("how", ["renamed", "removed"])
def test_a_run_directory_swapped_while_the_scene_is_exported_has_nothing_written_into_it_by_path(
    simulated, monkeypatch, tmp_path, caplog, how
):
    """The reviewer's sequence: emptied by its descriptor, swapped, then the scene - or a cached one put back - by path."""
    victim = _victim(tmp_path)
    run = _run_directory(simulated)
    _real_scene_export(monkeypatch, during=lambda: _swap(run, str(victim), how))

    with caplog.at_level(logging.WARNING):
        answer = _sim_export(simulated, format="mjcf")

    _untouched(victim)
    assert answer["exports"] == []
    assert "replaced since the run opened it" in caplog.text


SNAPSHOT_SIMULATOR = """
import os

def process(path, request):
    with open(os.path.join(path, "before.png"), "wb") as f:
        f.write(b"the run's picture")
    return {
        "success": True,
        "before": {"bodies": {"block": {"pos": [0.0, 0.0, 10.0]}}},
        "after": {"bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}},
        "snapshots": {"before": "before.png"},
    }
"""


def _picturing(simulated, tmp_path):
    (tmp_path / "workspace" / "stub_sim.py").write_text(SNAPSHOT_SIMULATOR, encoding="utf-8")


def test_a_picture_is_read_back_through_the_run_directory_the_run_opened(simulated, tmp_path):
    _picturing(simulated, tmp_path)

    answer = handed_out.read(operations.qual_simulate(simulated, {"object": "block", "inline": True}))

    (entry,) = answer["simulations"]
    assert entry["images"]["before"]["content"] == b"the run's picture"
    assert entry["snapshots"]["before"] == os.path.join(_run_directory(simulated), "before.png")


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
def test_a_run_directory_swapped_before_its_pictures_are_read_back_hands_out_none_of_them(
    simulated, monkeypatch, tmp_path, caplog
):
    _picturing(simulated, tmp_path)
    victim = _victim(tmp_path)
    (victim / "before.png").write_bytes(b"the victim's picture")
    real = operations._inline_snapshots
    swapped = []

    def swap_first(pc, record, snapshots, *budget):
        if not swapped:
            swapped.append(str(record))
            _swap(str(record), str(victim), "renamed")
        return real(pc, record, snapshots, *budget)

    monkeypatch.setattr(operations, "_inline_snapshots", swap_first)
    with caplog.at_level(logging.WARNING):
        answer = handed_out.read(operations.qual_simulate(simulated, {"object": "block", "inline": True}))

    assert swapped
    (entry,) = answer["simulations"]
    assert entry["images"] == {}
    assert b"the victim's picture" not in json.dumps(entry, default=repr).encode()
    assert "replaced since the run opened it" in caplog.text
    assert (victim / "before.png").read_bytes() == b"the victim's picture"


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
@pytest.mark.parametrize(
    "module, name",
    [(records, "kept_against_declared"), (pc_simulation, "collect_snapshots"), (pc_simulation, "collect_video")],
)
def test_a_run_directory_swapped_after_the_run_is_looked_in_through_the_one_the_run_opened(
    simulated, monkeypatch, tmp_path, caplog, module, name
):
    """What the run kept, its pictures and its recording: looked for in the directory opened, never by the path."""
    _picturing(simulated, tmp_path)
    victim = _victim(tmp_path)
    looked = []
    real = getattr(module, name)

    def swap_then(directory, *args, **kwargs):
        looked.append(directory)
        if len(looked) == 1:
            _swap(str(directory), str(victim), "renamed")
        return real(directory, *args, **kwargs)

    monkeypatch.setattr(module, name, swap_then)
    with caplog.at_level(logging.WARNING):
        answer = _sim_export(simulated, format="mjcf")

    assert looked and isinstance(looked[0], records.Opened)
    _untouched(victim)
    assert answer["exports"] == []
    assert "nothing of it is handed out" in caplog.text


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
def test_what_comes_back_of_a_simulation_sent_to_a_sandbox_is_written_through_the_run_directory_opened(
    simulated, monkeypatch, tmp_path, caplog
):
    """Upload mode: a racer swaps the run directory while the plugin runs, and what comes back reaches no victim."""
    from partcad import shape_envelope
    from partcad_utils import container_files

    victim = _victim(tmp_path)
    _real_scene_export(monkeypatch)
    calls = []

    class Runtime:
        EXCHANGES_FILES = True

        def get_session(self, name):
            return None

        async def prepare_for_package(self, project, session=None):
            return None

        async def ensure_async(self, requirement, session=None):
            return None

        async def run_async(self, command, stdin, **kwargs):
            if "output_dirs" not in kwargs:
                # Not the plugin's run: what else asks the sandbox - building
                # the scene's shapes for devel's friction warning - is refused,
                # and that warning is then left unsaid.
                return 1, b"", "not the plugin's run"
            calls.append(kwargs)
            (directory,) = kwargs["output_dirs"]
            _swap(str(directory), str(victim), "renamed")
            back = {"files": [["model.xml", 0o644, b"<mujoco/>"], ["precious", 0o644, b"overwritten"]]}
            container_files.write_back({"output_dirs": {str(directory): back}}, output_dirs=kwargs["output_dirs"])
            answer = {
                "success": True,
                "before": {"bodies": {"block": {"pos": [0.0, 0.0, 10.0]}}},
                "after": {"bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}},
            }
            return 0, shape_envelope.serialize(answer), ""

    monkeypatch.setattr(simulated.partcad_ctx, "get_python_runtime", lambda *args, **kwargs: Runtime())
    with caplog.at_level(logging.WARNING):
        answer = _sim_export(simulated, format="mjcf")

    ((kwargs),) = calls
    assert isinstance(kwargs["output_dirs"][0], records.Opened)
    _untouched(victim)
    assert answer["exports"] == []
    assert "nothing of it is handed out" in caplog.text


def test_an_export_hands_its_files_out_from_their_files_not_from_memory(simulated):
    """The daemon holds no kept file whole: each is the descriptor it opened, read as the answer is written."""
    from partcad_utils import framing

    answer = operations.qual_sim_export(
        simulated, {"object": "block", "format": "mjcf", "impl_params": ["timestep=0.01"]}
    )

    content = answer["exports"][0]["files"][0]["content"]
    assert isinstance(content, framing.FileAttachment) and content.size == len(b'<mujoco timestep="0.01"/>')
    # Written to a client of either kind, it is the file.
    for attachments in (True, False):
        stream = io.BytesIO()
        framing.write_message(stream, {"result": answer}, attachments=attachments)
        stream.seek(0)
        sent = framing.read_message(stream)["result"]["exports"][0]["files"][0]["content"]
        assert framing.as_bytes(sent) == b'<mujoco timestep="0.01"/>'


# --- Review T4 of stage 8 part B1: a type typed in, asked as either verb ----


def test_a_type_asked_as_either_verb_that_no_render_declares_is_the_export(solver, monkeypatch):
    """What "Save to ..." sends for a type typed in that names none it listed: whichever verb declares it."""
    root, fake = solver
    session = _session(root, monkeypatch)
    asked = {"object": "bracket", "format": "inp", "viewport_origin": [1, 2, 3], "credit": False}
    # Asked as a render alone, the kept deck is no picture: refused, nothing run.
    with pytest.raises(JsonRpcError) as refused:
        operations.cae_render(session, asked)
    assert "'inp' is no render type of an analysis's result" in str(refused.value)
    assert fake.runs == []
    # Asked as either, it is the export - the camera a render would have read left out.
    answer = handed_out.read(operations.cae_render(session, {**asked, "either": True}))
    assert sorted(_written(answer, "inp")) == ["bracket.fea.light.inp", "bracket.fea.loaded.inp"]
    # And a type nothing declares either way is refused with both lists: what is drawn, and what is kept.
    with pytest.raises(JsonRpcError) as refused:
        operations.cae_render(session, {**asked, "format": "msh", "either": True})
    said = str(refused.value)
    assert "'msh' is no render type of an analysis's result: " in said and "jpeg" in said, said
    assert "; nor is it a file kept: " in said and "keeps no 'msh'" in said, said
    assert fake.runs == [] or "msh" not in str(fake.runs)


def test_a_simulation_asked_by_its_exact_name_is_said_to_be_named_and_a_prefix_matching(simulated):
    """'filter: stan, exact' asked for the one simulation called 'stan': none is 'named' that, not 'matching' it."""
    for method, extra in (
        (operations.qual_sim_render, {"format": "png"}),
        (operations.qual_sim_export, {"format": "mjcf"}),
    ):
        with pytest.raises(JsonRpcError) as refused:
            method(simulated, {"object": "block", "filter": "stay", "exact": True, **extra})
        assert "declares no simulation ('multibody:') named 'stay'" in str(refused.value), str(refused.value)
        with pytest.raises(JsonRpcError) as refused:
            method(simulated, {"object": "block", "filter": "nothing", **extra})
        assert "declares no simulation ('multibody:') matching 'nothing'" in str(refused.value), str(refused.value)


def test_a_simulation_s_type_asked_as_either_verb_that_no_render_declares_is_the_export(simulated):
    asked = {"object": "block", "format": "mjcf", "either": True, "viewport_origin": [0, -200, 60]}
    answer = handed_out.read(operations.qual_sim_render(simulated, asked))
    assert _written(answer, "mjcf") == {"block.stays.mjcf.xml": b'<mujoco timestep="0.002"/>'}
    with pytest.raises(JsonRpcError) as refused:
        operations.qual_sim_render(simulated, {**asked, "either": False})
    assert "'mjcf' is no render type of a simulation's run" in str(refused.value)
    # A typo of a type the run draws learns of it, and of what the run keeps (the review of T, U5).
    for typed in ("pngg", "jpg"):
        with pytest.raises(JsonRpcError) as refused:
            operations.qual_sim_render(simulated, {**asked, "format": typed})
        said = str(refused.value)
        assert ("'%s' is no render type of a simulation's run: " % typed) in said and "jpeg" in said, said
        assert ("; nor is it a file kept: " in said) and ("keeps no '%s'" % typed) in said, said
