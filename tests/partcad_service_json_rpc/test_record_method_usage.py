#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the daemon's record methods refuse before anything is resolved or run, each said as the command's own words.

'cae.render', 'cae.export', 'qual.sim.render' and 'qual.sim.export' are reached
by 'pc', by the MCP server's 'execute' and by the editor extension, none of
which can be relied on to have checked a request first. What is missing - a
file type, an object - what names nothing, a flag that is no flag, and an
option of an analysis's result asked of a simulation's run, are refused as a
usage error naming it, before any implementation runs; the ones that render
reach the drawing only past all of that (the render tests, which need a video
encoder for most of what they draw).
"""

import pytest
import yaml

import partcad as pc
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.operations import USAGE_ERROR
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import INVALID_PARAMS, JsonRpcError


@pytest.fixture
def session(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "cube.step").write_text("ISO-10303-21;")
    (root / "partcad.yaml").write_text(
        yaml.safe_dump({"name": "//", "parts": {"cube": {"type": "step", "path": "cube.step"}}}, sort_keys=False)
    )
    monkeypatch.chdir(root)
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(root), search_root=False)
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    return session


@pytest.mark.parametrize(
    "method, params, code, said",
    [
        ("qual_sim_render", {}, USAGE_ERROR, "Name the type of file to render with '-t'"),
        ("qual_sim_render", {"format": "png"}, USAGE_ERROR, "Name the object whose simulation to render"),
        (
            "qual_sim_render",
            {"format": "png", "object": "cube", "live": "maybe"},
            INVALID_PARAMS,
            "'live' must be true or false, got: 'maybe'",
        ),
        ("qual_sim_render", {"format": "png", "object": "//nope:x"}, USAGE_ERROR, "Package //nope is not found"),
        ("qual_sim_render", {"format": "png", "object": "ghost"}, USAGE_ERROR, "//:ghost is not found"),
        (
            "qual_sim_render",
            {"format": "png", "object": "cube", "range": "auto"},
            USAGE_ERROR,
            "//:cube declares no simulation ('multibody:')",
        ),
        (
            "qual_sim_render",
            {"format": "png", "object": "cube", "range": "allowable"},
            USAGE_ERROR,
            "'--range allowable' is of an analysis's result: a simulation's run has no limit its values were "
            "judged against - '--range <low>:<high>' colours it on two numbers of your own",
        ),
        (
            "qual_sim_render",
            {"format": "png", "object": "cube", "field": "s"},
            USAGE_ERROR,
            "'--field' is of an analysis's result, which has fields; a simulation's run has none",
        ),
        ("cae_render", {}, USAGE_ERROR, "Name the type of file to render with '-t'"),
        ("cae_render", {"format": "png"}, USAGE_ERROR, "No object is given"),
        ("cae_render", {"format": "png", "object": "ghost"}, USAGE_ERROR, "Part //:ghost is not found"),
        ("qual_sim_export", {}, USAGE_ERROR, "Name the type of file to export with '-t'"),
        ("qual_sim_export", {"format": "csv"}, USAGE_ERROR, "Name the object whose simulation to export"),
        ("qual_sim_export", {"format": "csv", "object": "ghost"}, USAGE_ERROR, "//:ghost is not found"),
        ("cae_export", {}, USAGE_ERROR, "Name the type of file to export with '-t'"),
        ("cae_export", {"format": "vtu"}, USAGE_ERROR, "No object is given"),
        ("cae_export", {"format": "vtu", "object": "ghost"}, USAGE_ERROR, "Part //:ghost is not found"),
    ],
)
def test_a_request_that_cannot_be_answered_is_refused_naming_why(session, method, params, code, said):
    with pytest.raises(JsonRpcError) as refused:
        getattr(operations, method)(session, params)
    assert refused.value.code == code
    assert str(refused.value) == said
