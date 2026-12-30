#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'design.export' and 'design.render' with 'inline': the bytes of the file the verb writes.

'design.export' with 'inline' went through 'render.inline', which never handed
its verb on: the export of a drawing came back as the picture - one layer, the
credit line - and a render type was written for it rather than refused (the
review of the stage-2 fixes, F2's audit).
"""

import os
import shutil

import handed_out  # a helper of these tests, on their path
import pytest

import partcad
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

BOX = os.path.join(os.path.dirname(__file__), "..", "..", "examples", "produce_part_brep", "box.brep")


@pytest.fixture
def session(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text("parts:\n  box:\n    type: brep\n    path: box.brep\n")
    shutil.copy(BOX, tmp_path / "box.brep")
    monkeypatch.chdir(tmp_path)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(tmp_path))
    return session


@pytest.mark.slow
def test_an_inline_export_is_the_export_and_an_inline_render_the_picture(session):
    exported = handed_out.read(operations.design_export(session, {"object": "box", "format": "svg", "inline": True}))
    rendered = handed_out.read(operations.design_render(session, {"object": "box", "format": "svg", "inline": True}))

    data, picture = exported["content"].decode("utf-8"), rendered["content"].decode("utf-8")
    assert "partcad-object" in data and "partcad-credit" not in data
    assert "partcad-object" not in picture and "partcad-credit" in picture


@pytest.mark.parametrize("key", ["format", "output_dir", "options_package"])
@pytest.mark.parametrize("value", [{"output_dir": "/x"}, ["svg"], 3])
def test_a_name_sent_as_anything_but_a_string_is_refused_in_a_sentence(session, key, value):
    """'format: {"output_dir": "/x"}' was a raw "unhashable type: 'dict'" (the review of T, U7)."""
    for method in (operations.design_export, operations.design_render):
        for inline in (True, False):
            with pytest.raises(JsonRpcError) as refused:
                method(session, {"object": "box", "format": "svg", "inline": inline, key: value})
            assert refused.value.code == operations.INVALID_PARAMS
            assert str(refused.value).startswith("'%s' is the " % key), str(refused.value)
            assert "unhashable" not in str(refused.value)


def test_an_inline_export_of_a_render_type_is_refused_with_the_command_that_writes_it(session):
    with pytest.raises(JsonRpcError) as refused:
        handed_out.read(operations.design_export(session, {"object": "box", "format": "png", "inline": True}))

    assert "pc design render -t png" in str(refused.value)


# --- P4 of the review of stage 3 part A: both methods, inline and not ------------


@pytest.mark.parametrize("inline", [True, False], ids=["inline", "written"])
@pytest.mark.parametrize(
    "method, fmt, said",
    [
        (operations.design_render, "step", "'step' is an export type, not a render one: pc design export -t step"),
        (operations.design_render, "gltf", "'gltf' is an export type, not a render one: pc design export -t gltf"),
        (operations.design_export, "png", "'png' is a render type, not an export one: pc design render -t png"),
    ],
)
def test_a_type_of_the_other_verb_is_refused_inline_or_not(session, tmp_path, method, fmt, said, inline):
    """design.render {step, inline} answered with a STEP, and {gltf, inline} with the JSON alone."""
    asked = {"object": "box", "format": fmt}
    asked.update({"inline": True} if inline else {"output_dir": str(tmp_path / "out")})

    with pytest.raises(JsonRpcError) as refused:
        method(session, asked)

    assert str(refused.value) == said
    assert not (tmp_path / "out").exists()


def test_an_inline_export_answers_with_every_file_the_type_wrote(session):
    """A glTF is its JSON and the buffer it refers to: the JSON alone is a model with no geometry."""
    import json

    answer = handed_out.read(operations.design_export(session, {"object": "box", "format": "gltf", "inline": True}))

    assert answer["filename"] == "box.json"
    document = json.loads(answer["content"])
    assert [buffer["uri"] for buffer in document["buffers"]] == ["box.bin"]
    (buffer,) = answer["beside"]
    assert buffer["name"] == "box.bin" and len(buffer["content"]) == document["buffers"][0]["byteLength"]


def test_an_export_written_by_the_daemon_is_the_export(session, tmp_path):
    handed_out.read(
        operations.design_export(session, {"object": "box", "format": "step", "output_dir": str(tmp_path / "out")})
    )

    assert (tmp_path / "out" / "box.step").read_bytes().startswith(b"ISO-10303-21")


@pytest.mark.slow
def test_a_drawing_written_by_the_daemon_is_the_export_or_the_picture_as_the_method_says(session, tmp_path):
    handed_out.read(
        operations.design_export(session, {"object": "box", "format": "svg", "output_dir": str(tmp_path / "data")})
    )
    handed_out.read(
        operations.design_render(session, {"object": "box", "format": "svg", "output_dir": str(tmp_path / "picture")})
    )

    data = (tmp_path / "data" / "box.svg").read_text()
    picture = (tmp_path / "picture" / "box.svg").read_text()
    assert "partcad-object" in data and "partcad-credit" not in data
    assert "partcad-object" not in picture and "partcad-credit" in picture


# ---- a run of more than one file (section 13.1 of docs/design/server.md)

TWO = """
render:
  svg:
  readme:
export:
  brep:
parts:
  box: {type: brep, path: box.brep}
  crate: {type: brep, path: box.brep}
"""


@pytest.fixture
def two(tmp_path, monkeypatch, session):
    (tmp_path / "partcad.yaml").write_text(TWO)
    session.partcad_ctx = partcad.Context(str(tmp_path))
    return session


def _names(answer):
    return sorted(entry["name"] for entry in answer["files"])


def _left(root):
    """What the package's directory has that a run could have written."""
    return sorted(path.name for path in root.iterdir() if path.name not in ("partcad.yaml", "box.brep"))


def test_a_run_over_a_package_hands_every_file_back_and_writes_none(two, tmp_path):
    asked = {"package": "//", "inline": True}
    answer = handed_out.read(operations.design_export(two, {**asked, "recursive": True}))
    assert _names(answer) == ["box.brep", "crate.brep"]
    assert all(b"CASCADE Topology" in entry["content"] for entry in answer["files"])
    # The declared types of the verb, but the README, which links to what is beside it.
    answer = handed_out.read(operations.design_render(two, asked))
    assert _names(answer) == ["box.svg", "crate.svg"]
    # One object of it, in every type.
    assert _names(handed_out.read(operations.design_render(two, {**asked, "object": "box"}))) == ["box.svg"]
    assert _left(tmp_path) == []


def test_what_is_only_built_comes_back_by_name(two, tmp_path):
    for params in ({"recursive": True}, {"object": "box", "format": "brep"}):
        answer = operations.design_export(two, {"package": "//", "inline": True, "discard": True, **params})
        assert answer["files"] and all(set(entry) == {"name"} for entry in answer["files"])
    assert _left(tmp_path) == []


def test_a_readme_is_not_handed_back(two, tmp_path):
    asked = {"package": "//", "format": "readme", "inline": True}
    for more in ({}, {"recursive": True}, {"discard": True}):
        with pytest.raises(JsonRpcError, match="written into its package"):
            operations.design_render(two, {**asked, **more})
    with pytest.raises(JsonRpcError) as refused:
        operations.design_render(two, {**asked, "object": "box"})
    assert refused.value.code == operations.USAGE_ERROR
    assert _left(tmp_path) == []


def test_a_run_says_one_place_for_its_files(two, tmp_path):
    with pytest.raises(JsonRpcError, match="ask for one"):
        operations.design_export(two, {"package": "//", "inline": True, "output_dir": str(tmp_path)})


def test_a_run_is_held_to_what_one_export_may_hand_out(two, monkeypatch):
    """All of its files together: neither of these two is too much alone."""
    asked = {"package": "//", "inline": True, "format": "brep"}
    sizes = [len(entry["content"]) for entry in handed_out.read(operations.design_export(two, asked))["files"]]
    monkeypatch.setattr(two.partcad_ctx.user_config, "export_max_size", sum(sizes) - 1, raising=False)
    with pytest.raises(JsonRpcError, match="already read for this request"):
        operations.design_export(two, asked)
