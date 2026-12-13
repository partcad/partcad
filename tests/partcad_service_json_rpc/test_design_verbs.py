#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# 'render.objects' with a 'verb': what 'pc design export' and 'pc design render'
# ask, and what 'pc export' and 'pc render' do not.
#
# Specifications 1, 2 and 14 of 'docs/design/export-and-render.md', at the
# daemon, against a real package: which file types a run writes, which it
# refuses and with what, and which options it says a file type does not read.
# Nothing is drawn - 'Shape.render_async' and the README are recorded rather
# than run - because what is pinned is the choice, and the sandbox that would
# carry it out is the 'design' feature's to need.
#

import pytest

import partcad
import partcad.logging as pc_logging
from partcad.project import Project
from partcad.shape import Shape
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

STL = b"solid cube\nendsolid cube\n"


def _package(tmp_path, monkeypatch, sections):
    (tmp_path / "partcad.yaml").write_text("name: //\nparts:\n  cube:\n    type: stl\n" + sections)
    (tmp_path / "cube.stl").write_bytes(STL)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def package(tmp_path, monkeypatch):
    """Specification 2's package: 'export: step:' and 'render: png:', and a README."""
    return _package(tmp_path, monkeypatch, "export:\n  step:\nrender:\n  png:\n  readme:\n")


class Recorded:
    """What a run asked to be written, instead of writing it."""

    def __init__(self, monkeypatch):
        self.files = []
        self.sections = []
        self.readmes = 0
        self.warnings = []
        recorded = self

        async def render_async(shape, ctx, format_name, *args, section=None, **kwargs):
            names = list(format_name) if isinstance(format_name, (list, tuple)) else [format_name]
            recorded.files.extend((shape.name, name) for name in names)
            recorded.sections.append(section)
            return {}

        def render_readme_async(project, render_cfg, output_dir):
            recorded.readmes += 1

        def warning(message, *args):
            recorded.warnings.append(message % args if args else message)

        monkeypatch.setattr(Shape, "render_async", render_async)
        monkeypatch.setattr(Project, "render_readme_async", render_readme_async)
        monkeypatch.setattr(pc_logging, "warning", warning)

    @property
    def types(self):
        return sorted(name for _, name in self.files)


def render(package, **params):
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.init(str(package))
    return operations.render_objects(session, {"label": "Render", **params})


# --- Specification 1: a verb accepts its own types --------------------------


@pytest.mark.parametrize(
    "verb, fmt, other",
    [("export", "png", "render"), ("export", "readme", "render"), ("render", "step", "export")],
)
def test_a_verb_refuses_the_other_verbs_type_and_names_the_command_that_writes_it(
    package, monkeypatch, verb, fmt, other
):
    recorded = Recorded(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb=verb, format=fmt, object="cube")

    assert refused.value.code == operations.USAGE_ERROR
    assert "pc design %s -t %s" % (other, fmt) in refused.value.message
    assert recorded.files == []


def test_without_a_verb_any_type_is_written_as_it_always_was(package, monkeypatch):
    """'pc export -t png :cube' writes cube.png, as today."""
    recorded = Recorded(monkeypatch)

    render(package, format="png", object="cube")

    assert recorded.files == [("cube", "png")]


def test_a_type_a_package_declares_is_held_to_the_section_it_declares_it_in(tmp_path, monkeypatch):
    package = _package(tmp_path, monkeypatch, "render:\n  sheet:\n    path: sheet.py\n")
    Recorded(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb="export", format="sheet", object="cube")

    assert "pc design render -t sheet" in refused.value.message


def test_a_type_the_built_in_packages_own_is_theirs_wherever_a_package_lists_it(tmp_path, monkeypatch):
    """A 'render: stl:' from before 'export:' existed is the STL export, re-tuned: 'pc design export' writes it."""
    package = _package(tmp_path, monkeypatch, "render:\n  stl:\n    ascii: true\n  svg:\n")
    recorded = Recorded(monkeypatch)

    render(package, verb="export", object="cube")

    assert recorded.types == ["stl"]


def test_a_verb_that_is_neither_is_refused(package, monkeypatch):
    Recorded(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb="draw", object="cube")

    assert refused.value.code == operations.USAGE_ERROR


# --- Specification 2: no '-t' writes the verb's declared types --------------


def test_an_export_writes_the_declared_export_types_only(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="export")

    assert recorded.types == ["step"]
    assert recorded.readmes == 0


def test_a_render_writes_the_declared_render_types_and_the_documents_only(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="render")

    assert recorded.types == ["png"]
    assert recorded.readmes == 1


def test_without_a_verb_both_are_written(package, monkeypatch):
    """'pc render' and 'pc export', which send no verb."""
    recorded = Recorded(monkeypatch)

    render(package)

    assert recorded.types == ["png", "step"]
    assert recorded.readmes == 1


def test_an_object_named_and_declaring_nothing_of_the_verb_is_said_to_be(package, monkeypatch):
    errors = []
    monkeypatch.setattr(pc_logging, "error", lambda message, *args: errors.append(message % args if args else message))
    (package / "partcad.yaml").write_text("name: //\nparts:\n  cube:\n    type: stl\nrender:\n  png:\n")
    recorded = Recorded(monkeypatch)

    render(package, verb="export", object="cube")

    assert recorded.files == []
    assert any("pc design render" in error and "'//:cube'" in error for error in errors), errors


# --- Specification 14: an unread option is said -----------------------------


def test_an_option_a_file_type_does_not_read_is_said(package, monkeypatch):
    """'pc design render -t dxf --style shaded' warns that 'dxf' reads no 'style'."""
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="dxf", object="cube", style="shaded")

    assert recorded.files == [("cube", "dxf")]
    assert any("'dxf' reads no 'style'" in warning for warning in recorded.warnings), recorded.warnings


def test_a_view_is_said_by_its_own_name(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="mp4", object="cube", view="top", with_ports=True)

    assert any("'mp4' reads no 'with_ports'" in warning for warning in recorded.warnings), recorded.warnings
    assert not any("view" in warning for warning in recorded.warnings), recorded.warnings


def test_an_option_the_file_type_reads_is_not_said(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="png", object="cube", style="shaded", size="64x64", view="top")

    assert recorded.warnings == []


def test_pc_render_says_nothing_more_than_it_always_did(package, monkeypatch):
    """No verb, no warning: 'pc render -t dxf --style shaded' is what it was."""
    recorded = Recorded(monkeypatch)

    render(package, format="dxf", object="cube", style="shaded")

    assert recorded.warnings == []


def test_with_no_type_named_only_an_option_no_type_reads_is_said(tmp_path, monkeypatch):
    package = _package(tmp_path, monkeypatch, "render:\n  svg:\n  png:\n")
    recorded = Recorded(monkeypatch)

    render(package, verb="render", style="shaded")
    assert recorded.warnings == []

    render(package, verb="render", fps=12)
    assert any("reads 'fps'" in warning for warning in recorded.warnings), recorded.warnings


def test_a_file_type_that_says_nothing_of_what_it_reads_is_warned_about_nothing(tmp_path, monkeypatch):
    package = _package(tmp_path, monkeypatch, "render:\n  sheet:\n    path: sheet.py\n")
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="sheet", object="cube", style="shaded", fps=12)

    assert recorded.warnings == []


# --- '--section' --------------------------------------------------------------


def test_a_section_reaches_every_file_the_run_writes(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="render", object="cube", section={"z": [0, 5]})

    assert recorded.sections == [{"z": [0.0, 5.0]}]


def test_a_section_that_is_none_is_refused(package, monkeypatch):
    Recorded(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb="render", object="cube", section={"w": [0, 5]})

    assert refused.value.code == operations.USAGE_ERROR
