#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A flow around a part asked at several points, through the service: `cae.analyze`, `cae.render`, `cae.export`, `qual.run`.

Each point of a sweep is a run of its own, with a record of its own
(docs/design/analysis-framework.md, 4.5): the answer lists them, a picture or an
export is of each, and `point` names one. The solver is a script that is really
run, and answers with a drag it works out of what it is handed.
"""

import os
import sys

import pytest

import partcad
from partcad.shape import Shape
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "partcad", "unit"))
import test_sim_check as sim_fixtures  # noqa: E402

sys.path[0] = os.path.dirname(__file__)
import test_record_renders as record_fixtures  # noqa: E402

sys.path.pop(0)
sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))

import handed_out  # noqa: E402 - a helper of these tests, on their path

from partcad_cli.click import exported  # noqa: E402

pytestmark = pytest.mark.cad

PACKAGE = """
name: //
materials:
  air: {density: 1.225, viscosity: 1.8e-05}
  foam: {density: 125, mu: %(mu)s}
  gravel: {mu: 0.9}
cae:
  bluff: {path: bluff.py, extension: glb, reads: [domain.around, sweep], keeps: [log]}
scenes:
  yard:
    type: assy
    path: yard.assy
    gravity: [0, 0, -9.81]
    medium: :air
    ground: {height: %(height)s, material: ":gravel"}
    parameters: {subject: {type: string, default: ""}, subject_kind: {type: string, default: part}}
parts:
  sign:
    type: basic
    cuboid: [200, 400, 1000]
    properties: {material: ":foam"}
    cfd:
      gale:
        implementation: ":bluff"
        domain: around
        scene: ":yard"
        stream: {speed: 10, yaw: [0, 90]}
        validation: max(drag) < 100
      calm: {implementation: ":bluff", domain: around, scene: ":yard", stream: {speed: 1}}
"""

YARD = """
links:
  - {{ param_subject_kind }}: "{{ param_subject }}"
    location: [[0, 0, %s], [0, 0, 1], 0]
"""

BLUFF = """
import os, shutil
import record

def process(path, request):
    stream = request["stream"]
    pressing = 0.5 * 1.225 * stream["speed"] ** 2 * request["silhouette"]["area"] * 1e-6
    shutil.copyfile(%r, path)
    kept = record.Record(request)
    log = os.path.join(os.path.dirname(path), "solver.log")
    with open(log, "w", newline="") as f:
        f.write("yaw %%.0f" %% abs(stream["direction"][1]))
    kept.keep("log", log)
    kept.write()
    force = [pressing * d for d in stream["direction"]]
    quality = {"cells": 1000, "residual": 0.00123456}
    return {"success": True, "findings": [], "measurements": {"force": force}, "quality": quality}
"""


@pytest.fixture
def sweep(tmp_path, monkeypatch):
    """A session on the package, and how often its solver has run; called again, with the package written anew."""
    root = tmp_path / "workspace"
    root.mkdir()
    ran = []
    real = Shape._run_implementation_async

    async def counted(shape, ctx, impl, script, request, path):
        if impl.section == "cae":
            ran.append(request["stream"]["direction"])
        return await real(shape, ctx, impl, script, request, path)

    monkeypatch.setattr(Shape, "_run_implementation_async", counted)
    monkeypatch.chdir(root)

    def load(mu=0.5, height=0, standing=500):
        (root / "partcad.yaml").write_text(PACKAGE % {"mu": mu, "height": height}, encoding="utf-8")
        (root / "yard.assy").write_text(YARD % standing, encoding="utf-8")
        (root / "bluff.py").write_text(BLUFF % str(root / "cube.glb"), encoding="utf-8")
        (root / "cube.glb").write_bytes(record_fixtures.cube_glb())
        session = Session()
        session.partcad = partcad
        ctx = session.partcad_ctx = partcad.Context(str(root))
        monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
        monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: sim_fixtures.HostRuntime())
        ctx.cache_artifacts = sim_fixtures._cache(tmp_path, "artifacts")
        ctx.cache_tests = sim_fixtures._cache(tmp_path, "tests")
        return session, ran

    return load


def _answer(session, **params):
    return operations.cae_analyze(session, {"object": "sign", "analysis": "cfd", **params})


def test_a_sweep_answers_with_every_point_and_the_model_of_the_one_asked_for(sweep, caplog):
    session, ran = sweep()
    with caplog.at_level("INFO"):
        gale, calm = _answer(session)["analyses"]
    assert [point["point"] for point in gale["points"]] == ["yaw=0", "yaw=90"] and "points" not in calm
    assert gale["ok"] is True and gale["validation"]["holds"] is True
    # A line a point, under the scenario's name.
    said = caplog.text
    assert "CFD 'gale', at each of its 2 points:" in said and "yaw=90: drag 12.25 N, " in said
    assert "its quality: cells 1000, residual 0.001235" in said
    # And of one that is no sweep and is held to nothing, on one line.
    assert "CFD 'calm': drag 0.245 N, " in said
    # No path of this machine's records, in any of the points either.
    assert "record" not in gale and all("record" not in point for point in gale["points"])
    # The rows of the whole are lists, and of a point numbers.
    drag = next(row for row in gale["results"] if row["name"] == "drag")
    assert drag["values"] == pytest.approx([24.5, 12.25])
    assert next(row for row in gale["points"][1]["results"] if row["name"] == "drag")["value"] == pytest.approx(12.25)
    assert len(ran) == 3
    # What it is asked under, which is on no port of it.
    under = {each["name"]: each["text"] for each in gale["asked_under"]}
    assert under["stream: yaw"] == "[0, 90] degrees" and under["ground"] == "fixed" and under["medium"] == "//:air"

    other = _answer(session, scenario="gale", point="yaw=90", inline=True)["analyses"][0]
    assert other["filepath"].endswith("sign.cfd.gale.yaw_90.glb") and other["content"]
    # Of every point still, and judged as it is: over all of them.
    assert other["measurements"]["drag"] == gale["measurements"]["drag"] and other["validation"]["holds"] is True
    assert len(ran) == 3


def test_a_sweep_behind_a_server_names_no_file_of_any_point(sweep, tmp_path, caplog):
    """An inline run of a client on another machine, whose models are in a directory that goes with the answer."""
    session, _ran = sweep()
    staging = tmp_path / "staging"
    staging.mkdir()
    asked = {"object": "sign", "analysis": "cfd", "scenario": "gale", "point": "yaw=90", "inline": True}
    with caplog.at_level("INFO"):
        gale = operations._cae_analyze(session, asked, staging_dir=str(staging))["analyses"][0]
    assert gale["content"] and gale["filepath"] is None
    assert [point["filepath"] for point in gale["points"]] == [None, None]
    assert str(staging) not in caplog.text and str(staging) not in str({**gale, "content": None})
    assert not list((tmp_path / "workspace").glob("*yaw*"))


def test_a_picture_and_an_export_are_of_each_point_or_of_the_one_named(sweep):
    session, ran = sweep()
    asked = {"object": "sign", "analyses": ["cfd"], "format": "log"}
    answer = handed_out.read(operations.cae_export(session, dict(asked)))
    assert dict(exported._plan(answer, "log")[1]) == {
        "sign.cfd.gale.yaw_0.log": b"yaw 0",
        "sign.cfd.gale.yaw_90.log": b"yaw 1",
        "sign.cfd.calm.log": b"yaw 0",
    }
    answer = handed_out.read(operations.cae_export(session, dict(asked, point="yaw=90")))
    assert list(dict(exported._plan(answer, "log")[1])) == ["sign.cfd.gale.yaw_90.log"]
    picture = handed_out.read(
        operations.cae_render(session, dict(asked, format="png", scenario="gale", point="yaw=90"))
    )
    (one,) = picture["exports"]
    assert one["stem"] == "sign.cfd.gale.yaw_90"
    assert one["legend"][0]["text"] == "//:sign - CFD 'gale' at yaw=90"
    # Its scenario's criteria are over both of its points, so it is said neither to pass nor to fail.
    assert not {row["role"] for row in one["legend"]} & {"passed", "failed"}
    assert any("not judged by itself" in row["text"] for row in one["legend"])
    picture = handed_out.read(operations.cae_render(session, dict(asked, format="png", scenario="calm")))
    assert any(row["role"] == "passed" for row in picture["exports"][0]["legend"])
    assert len(ran) == 3

    with pytest.raises(JsonRpcError, match="'cfd: gale:' has no point 'yaw=45': it has 'yaw=0', 'yaw=90'"):
        operations.cae_export(session, dict(asked, scenario="gale", point="yaw=45"))
    with pytest.raises(JsonRpcError, match="'cfd: calm:' has no point 'yaw=0', and is no sweep"):
        operations.cae_render(session, dict(asked, format="png", scenario="calm", point="yaw=0"))
    with pytest.raises(JsonRpcError, match="//:sign has no point 'yaw=45' in cfd"):
        operations.cae_export(session, dict(asked, point="yaw=45"))
    with pytest.raises(JsonRpcError, match="'--point' is one of a sweep"):
        operations.cae_render(session, {"object": "sign", "analyses": ["multibody"], "format": "png", "point": "x"})


def test_the_check_of_a_flow_is_kept_until_what_it_stands_in_changes(sweep):
    def judged(**changed):
        session, ran = sweep(**changed)
        before = len(ran)
        answer = operations.qual_run(session, {"object": "sign", "filter": "cfd"})
        assert answer["ok"] is True, answer
        shape = session.partcad_ctx.get_part("//:sign")
        return len(ran) - before, _suffix(session, shape)

    first = judged()
    assert first[0] == 3 and judged() == (0, first[1])
    # How it grips is no question of the solver's, and is one of the check's: its margins are worked out anew.
    gripping = judged(mu=0.7)
    assert gripping[1] != first[1]
    # And where it stands, which the scene alone says, is of both.
    assert judged(standing=600)[1] not in (first[1], gripping[1])
    assert judged(height=-100)[1] not in (first[1], gripping[1])


def _suffix(session, shape):
    import asyncio

    from partcad.qual.basic.cae import CaeTest

    return asyncio.run(CaeTest("cfd").cache_key_suffix(session.partcad_ctx, shape))
