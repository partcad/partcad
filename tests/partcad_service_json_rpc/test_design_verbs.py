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


def _two_packages(tmp_path, monkeypatch, root_sections, other_sections, cube="", bolt=""):
    """'//' with a part 'cube', and '//other' beside it with a part 'bolt', each declaring its own sections.

    The two disagree wherever a test says they do, which is how what decides is
    told apart from what happens to come first.
    """
    (tmp_path / "partcad.yaml").write_text(
        "name: //\nparts:\n  cube:\n    type: stl\n"
        + cube
        + "dependencies:\n  other:\n    type: local\n    path: other\n"
        + root_sections
    )
    (tmp_path / "cube.stl").write_bytes(STL)
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "partcad.yaml").write_text("parts:\n  bolt:\n    type: stl\n" + bolt + other_sections)
    (tmp_path / "other" / "bolt.stl").write_bytes(STL)
    monkeypatch.chdir(tmp_path)
    return tmp_path


# A file type each package implements itself: a render in '//', an export in '//other'.
SHEET_RENDER = "render:\n  sheet:\n    path: sheet.py\n"
SHEET_EXPORT = "export:\n  sheet:\n    path: sheet.py\n"


@pytest.fixture
def package(tmp_path, monkeypatch):
    """Specification 2's package: 'export: step:' and 'render: png:', and a README."""
    return _package(tmp_path, monkeypatch, "export:\n  step:\nrender:\n  png:\n  readme:\n")


class Recorded:
    """What a run asked to be written, instead of writing it."""

    def __init__(self, monkeypatch):
        self.files = []
        self.sections = []
        self.options = []
        self.readmes = 0
        self.warnings = []
        recorded = self

        async def render_async(shape, ctx, format_name, *args, section=None, **kwargs):
            names = list(format_name) if isinstance(format_name, (list, tuple)) else [format_name]
            recorded.files.extend((shape.name, name) for name in names)
            recorded.sections.append(section)
            recorded.options.append(kwargs)
            return {}

        def render_readme_async(project, render_cfg, output_dir, passed_over=None):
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


# Everything a request without a verb logged at info and above at cc85f43, the
# commit before there were verbs - printed from that tree, for these packages
# and requests, and written out, so that 'pc render' and 'pc export' cannot
# come to say more than they did along with the code that says it. The time
# each took is left out of its 'DONE:' line.
SAID_WITHOUT_A_VERB = [
    ("export:\n  step:\nrender:\n  png:\n  readme:\n", None, {}, []),
    (
        "export:\n  step:\nrender:\n  png:\n  readme:\n",
        None,
        {"format": "dxf", "object": "cube", "style": "shaded"},
        [],
    ),
    (
        "export:\n  step:\nrender:\n  png:\n",
        None,
        {"format": "step", "object": "cube", "view": "top", "with_ports": True},
        [],
    ),
    ("export:\n  step:\nrender:\n  png:\n", None, {"format": "png", "object": "cube", "visuals": False, "fps": 12}, []),
    (SHEET_RENDER, SHEET_EXPORT, {"format": "sheet", "recursive": True}, []),
    ("render:\n  dxf:\n    path: dxf.py\n", "", {"format": "dxf", "recursive": True, "style": "shaded"}, []),
    (
        SHEET_RENDER,
        "",
        {"format": "sheet", "object": "//other:bolt"},
        [("error", "Nothing is written for the part '//other:bolt': it is not written as 'sheet'")],
    ),
]


@pytest.mark.parametrize("as_export", [False, True], ids=["pc render", "pc export"])
@pytest.mark.parametrize("root, other, params, said", SAID_WITHOUT_A_VERB)
def test_without_a_verb_a_run_says_what_it_said_before_there_were_verbs(
    tmp_path, monkeypatch, root, other, params, said, as_export
):
    """'pc export' asks for exports ('as_export') and says nothing more for it."""
    if other is None:
        package = _package(tmp_path, monkeypatch, root)
    else:
        package = _two_packages(tmp_path, monkeypatch, root, other)
    Recorded(monkeypatch)
    logged = []
    for level in ("info", "warning", "error"):
        monkeypatch.setattr(
            pc_logging,
            level,
            lambda message, *args, level=level: logged.append((level, message % args if args else message)),
        )

    render(package, **params, **({"as_export": True} if as_export else {}))

    assert [line for line in logged if not line[1].startswith("DONE: ")] == said
    # The run's own, beside the one of loading the context the helper above makes.
    done = [message.rsplit(":", 1)[0] for _, message in logged if message.startswith("DONE: Render")]
    assert done == ["DONE: Render: //"]


def test_a_type_a_package_declares_is_held_to_the_section_it_declares_it_in(tmp_path, monkeypatch):
    package = _package(tmp_path, monkeypatch, "render:\n  sheet:\n    path: sheet.py\n")
    Recorded(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb="export", format="sheet", object="cube")

    assert "pc design render -t sheet" in refused.value.message


# --- Specification 1: which verb a type is, is each object's to say ------------


@pytest.mark.parametrize("verb, written", [("export", [("bolt", "sheet")]), ("render", None)])
def test_a_qualified_object_is_held_to_its_own_packages_verb(tmp_path, monkeypatch, verb, written):
    """'//other:bolt' writes '//other's export 'sheet', whatever '//', where the command is typed, says it is."""
    package = _two_packages(tmp_path, monkeypatch, SHEET_RENDER, SHEET_EXPORT)
    recorded = Recorded(monkeypatch)

    if written is None:
        with pytest.raises(JsonRpcError) as refused:
            render(package, verb=verb, format="sheet", object="//other:bolt")
        assert "pc design export -t sheet" in refused.value.message
        assert recorded.files == []
    else:
        render(package, verb=verb, format="sheet", object="//other:bolt")
        assert recorded.files == written
        assert recorded.warnings == []


@pytest.mark.parametrize(
    "obj, options_package, verb, written",
    [
        # The object's package says more than the options package does: '//'
        # declares 'sheet' a render, and the export '-e //other' brings is not it.
        ("cube", "//other", "render", [("cube", "sheet")]),
        ("cube", "//other", "export", None),
        # And the other way round, with '//' as the options package.
        ("//other:bolt", "//", "export", [("bolt", "sheet")]),
        ("//other:bolt", "//", "render", None),
    ],
)
def test_the_objects_package_says_more_than_the_options_package(
    tmp_path, monkeypatch, obj, options_package, verb, written
):
    package = _two_packages(tmp_path, monkeypatch, SHEET_RENDER, SHEET_EXPORT)
    recorded = Recorded(monkeypatch)

    if written is None:
        with pytest.raises(JsonRpcError) as refused:
            render(package, verb=verb, format="sheet", object=obj, options_package=options_package)
        assert "pc design %s -t sheet" % ("render" if verb == "export" else "export") in refused.value.message
        assert recorded.files == []
    else:
        render(package, verb=verb, format="sheet", object=obj, options_package=options_package)
        assert recorded.files == written


def test_a_named_assemblys_type_of_the_other_verb_is_refused_before_anything_is_built(tmp_path, monkeypatch):
    """Its sub-assemblies would be staged first, and the answer is the same after them: it comes before."""
    package = _package(
        tmp_path, monkeypatch, SHEET_RENDER + "assemblies:\n  top:\n    type: assy\n  sub:\n    type: assy\n"
    )
    (package / "top.assy").write_text("links:\n  - assembly: sub\n")
    (package / "sub.assy").write_text("links:\n  - part: cube\n")
    Recorded(monkeypatch)
    staged = []
    monkeypatch.setattr(operations, "_stage_subassemblies", lambda *args: staged.append(args))

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb="export", format="sheet", object="top")

    assert refused.value.code == operations.USAGE_ERROR
    assert refused.value.message == "'sheet' is a render type, not an export one: pc design render -t sheet"
    assert staged == []


def test_the_object_says_more_than_its_package(tmp_path, monkeypatch):
    package = _two_packages(
        tmp_path, monkeypatch, SHEET_RENDER, "", cube="    " + SHEET_EXPORT.replace("\n  ", "\n      ")
    )
    recorded = Recorded(monkeypatch)

    render(package, verb="export", format="sheet", object="cube")

    assert recorded.files == [("cube", "sheet")]


@pytest.mark.parametrize(
    "verb, written, passed_over",
    [
        (
            "export",
            [("bolt", "sheet")],
            "'sheet' is a render type for the part 'cube' of '//', which is not written: " "pc design render -t sheet",
        ),
        (
            "render",
            [("cube", "sheet")],
            "'sheet' is an export type for the part 'bolt' of '//other', which is not "
            "written: pc design export -t sheet",
        ),
    ],
)
def test_a_recursive_run_decides_object_by_object_and_says_once_per_package_what_it_passed_over(
    tmp_path, monkeypatch, verb, written, passed_over
):
    package = _two_packages(tmp_path, monkeypatch, SHEET_RENDER, SHEET_EXPORT)
    recorded = Recorded(monkeypatch)

    render(package, verb=verb, format="sheet", recursive=True)

    assert recorded.files == written
    assert recorded.warnings == [passed_over]


def test_a_recursive_run_nothing_of_which_is_the_verbs_is_refused(tmp_path, monkeypatch):
    package = _two_packages(tmp_path, monkeypatch, SHEET_RENDER, SHEET_RENDER)
    recorded = Recorded(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb="export", format="sheet", recursive=True)

    assert refused.value.message == "'sheet' is a render type, not an export one: pc design render -t sheet"
    assert recorded.files == []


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
    """'pc design render -t dxf --style shaded' warns that 'dxf' reads no '--style'."""
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="dxf", object="cube", style="shaded")

    assert recorded.files == [("cube", "dxf")]
    assert recorded.warnings == ["'dxf' reads no '--style': it is written without it"]


def test_an_option_is_named_as_it_is_typed_and_counted_by_its_names(package, monkeypatch):
    """'visuals' is only ever asked for as '--no-visuals'; two names are 'them', and one is 'it'."""
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="dxf", object="cube", style="shaded", visuals=False)

    assert recorded.warnings == ["'dxf' reads no '--no-visuals' or '--style': it is written without them"]


def test_a_view_is_said_by_the_name_it_was_asked_by(package, monkeypatch):
    """'--view' sets two fields of the type, and is one option: 'it', by the name it was typed as."""
    recorded = Recorded(monkeypatch)

    render(package, verb="export", format="step", object="cube", view="top")

    assert recorded.files == [("cube", "step")]
    assert recorded.warnings == ["'step' reads no '--view': it is written without it"]


def test_a_view_a_type_reads_is_not_said(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="mp4", object="cube", view="top", with_ports=True, with_port_names=False)

    assert recorded.warnings == ["'mp4' reads no '--with-ports' or '--without-port-names': it is written without them"]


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
    assert recorded.warnings == ["No file type this run writes reads '--fps' (it writes png, svg): it is ignored"]


def test_a_file_type_that_says_nothing_of_what_it_reads_is_warned_about_nothing(tmp_path, monkeypatch):
    package = _package(tmp_path, monkeypatch, "render:\n  sheet:\n    path: sheet.py\n")
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="sheet", object="cube", style="shaded", fps=12)

    assert recorded.warnings == []


# 'dxf' replaced by a script that says nothing of what it reads.
DXF_REPLACED = "render:\n  dxf:\n    path: dxf.py\n"


def test_what_a_type_reads_is_what_the_package_its_script_comes_from_says_object_by_object(tmp_path, monkeypatch):
    """'//' replaces 'dxf' and says nothing, '//other' keeps PartCAD's: only the bolt is warned about."""
    package = _two_packages(tmp_path, monkeypatch, DXF_REPLACED, "")
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="dxf", recursive=True, style="shaded")

    assert sorted(recorded.files) == [("bolt", "dxf"), ("cube", "dxf")]
    assert recorded.warnings == ["'dxf' reads no '--style' for the part '//other:bolt': it is written without it"]


@pytest.mark.parametrize(
    "root, other, warned",
    [
        # Typed in '//', which keeps PartCAD's 'dxf'; the bolt's package replaced it.
        ("", DXF_REPLACED, []),
        # Typed in '//', which replaced it; the bolt's package keeps PartCAD's.
        (DXF_REPLACED, "", ["'dxf' reads no '--style': it is written without it"]),
    ],
)
def test_what_a_qualified_object_reads_is_its_own_packages_to_say(tmp_path, monkeypatch, root, other, warned):
    package = _two_packages(tmp_path, monkeypatch, root, other)
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="dxf", object="//other:bolt", style="shaded")

    assert recorded.files == [("bolt", "dxf")]
    assert recorded.warnings == warned


def test_what_an_object_that_replaces_a_script_reads_is_what_it_says(tmp_path, monkeypatch):
    """The object's own 'dxf', which reads the look and not the overlays."""
    package = _two_packages(
        tmp_path, monkeypatch, "", "", cube="    render:\n      dxf:\n        path: dxf.py\n        reads: [look]\n"
    )
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="dxf", object="cube", style="shaded", with_ports=True)

    assert recorded.warnings == ["'dxf' reads no '--with-ports': it is written without it"]


# A package's own 'sheet', whose 'reads:' has a word that is no option in it.
SHEET_MISREAD = "render:\n  sheet:\n    path: sheet.py\n    reads: [camra, look]\n"
THREE_PARTS = "parts:\n" + "".join("  %s:\n    type: stl\n" % name for name in ("cube", "box", "brick"))


def _three_parts(tmp_path, monkeypatch, sections):
    (tmp_path / "partcad.yaml").write_text("name: //\n" + THREE_PARTS + sections)
    for name in ("cube", "box", "brick"):
        (tmp_path / ("%s.stl" % name)).write_bytes(STL)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _errors(monkeypatch):
    errors = []
    monkeypatch.setattr(pc_logging, "error", lambda message, *args: errors.append(message % args if args else message))
    return errors


def test_a_reads_that_names_no_option_is_not_read_by_a_run_that_asks_for_none(tmp_path, monkeypatch):
    package = _three_parts(tmp_path, monkeypatch, SHEET_MISREAD)
    recorded = Recorded(monkeypatch)
    errors = _errors(monkeypatch)

    render(package, verb="render")

    assert sorted(recorded.files) == [("box", "sheet"), ("brick", "sheet"), ("cube", "sheet")]
    assert recorded.warnings == [] and errors == []


def test_a_reads_that_names_no_option_is_said_once_with_its_type_and_package(tmp_path, monkeypatch):
    package = _three_parts(tmp_path, monkeypatch, SHEET_MISREAD)
    recorded = Recorded(monkeypatch)
    errors = _errors(monkeypatch)

    render(package, verb="render", format="sheet", style="shaded")

    assert len(recorded.files) == 3
    assert errors == []
    # Said once for the three parts; '--style' is 'look', which it does read.
    assert recorded.warnings == [
        "'reads:' of the file type 'sheet' of '//' names 'camra', which is no option group "
        "(camera, look, canvas, overlays, video, data, moment) and no option: it is read as if it were not there"
    ]


# A package whose 'pdf' is a drawing a script of its own writes, and an
# assembly 'odd' whose own 'render: pdf:' is the instruction book.
PDF_EXPORT = "export:\n  pdf:\n    path: drawing.py\nassemblies:\n  odd:\n    type: assy\n    render:\n      pdf:\n"


def _guides(monkeypatch):
    guides = []

    async def render_assembly_guide_async(project, name, document_format, *args, **kwargs):
        guides.append((name, document_format))

    monkeypatch.setattr(Project, "render_assembly_guide_async", render_assembly_guide_async)
    return guides


@pytest.mark.parametrize("recursive", [False, True], ids=["before anything is built", "as the run writes it"])
def test_a_named_object_whose_document_shares_the_name_of_an_export_is_told_the_command_that_writes_it(
    tmp_path, monkeypatch, recursive
):
    package = _package(tmp_path, monkeypatch, PDF_EXPORT)
    (package / "odd.assy").write_text("links:\n  - part: cube\n")
    recorded = Recorded(monkeypatch)
    guides = _guides(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, verb="export", format="pdf", object="odd", recursive=recursive)

    assert refused.value.message == "'pdf' is a render type, not an export one: pc design render -t pdf"
    assert recorded.files == [] and guides == []


def test_an_object_whose_document_was_written_is_not_said_to_be_passed_over(tmp_path, monkeypatch):
    """'pc design render -t pdf -a rig' writes rig's instruction book, whatever the package's export 'pdf' is."""
    package = _package(tmp_path, monkeypatch, PDF_EXPORT.replace("odd", "rig").replace("    render:\n      pdf:\n", ""))
    (package / "rig.assy").write_text("links:\n  - part: cube\n")
    recorded = Recorded(monkeypatch)
    guides = _guides(monkeypatch)
    monkeypatch.setattr(operations, "_stage_subassemblies", lambda *args: None)

    render(package, verb="render", format="pdf", object="rig")

    assert guides == [("rig", "pdf")]
    assert recorded.files == []
    assert recorded.warnings == []


def test_a_run_that_wrote_only_a_document_is_not_refused_for_what_it_passed_over(monkeypatch):
    """A document of this verb is something of the run that was this verb's: what was passed over is said."""
    warnings = []
    monkeypatch.setattr(
        pc_logging, "warning", lambda message, *args: warnings.append(message % args if args else message)
    )
    tally = partcad.output.VerbTally()
    tally.documents = 1
    tally.pass_over("//", "part", "cube", "pdf")

    operations._say_tally(partcad, {}, "pdf", "render", tally, {})

    assert warnings == [
        "'pdf' is an export type for the part 'cube' of '//', which is not written: pc design export -t pdf"
    ]


def test_an_export_writes_no_document_even_of_a_type_a_package_writes_with_a_script(tmp_path, monkeypatch):
    """'pc design export -t pdf -a rig' writes the package's drawing of rig, and not rig's instruction book."""
    package = _package(tmp_path, monkeypatch, PDF_EXPORT.replace("odd", "rig").replace("    render:\n      pdf:\n", ""))
    (package / "rig.assy").write_text("links:\n  - part: cube\n")
    recorded = Recorded(monkeypatch)
    guides = _guides(monkeypatch)
    monkeypatch.setattr(operations, "_stage_subassemblies", lambda *args: None)

    render(package, verb="export", format="pdf", object="rig")

    assert recorded.files == [("rig", "pdf")]
    assert guides == []


def test_what_was_passed_over_names_a_few_objects_and_counts_the_rest(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text(
        "name: //\nparts:\n"
        + "".join("  p%d:\n    type: stl\n" % n for n in range(6))
        + "dependencies:\n  other:\n    type: local\n    path: other\n"
        + SHEET_RENDER
    )
    for n in range(6):
        (tmp_path / ("p%d.stl" % n)).write_bytes(STL)
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "partcad.yaml").write_text("parts:\n  bolt:\n    type: stl\n" + SHEET_EXPORT)
    (tmp_path / "other" / "bolt.stl").write_bytes(STL)
    monkeypatch.chdir(tmp_path)
    recorded = Recorded(monkeypatch)

    render(tmp_path, verb="export", format="sheet", recursive=True)

    assert recorded.files == [("bolt", "sheet")]
    assert recorded.warnings == [
        "'sheet' is a render type for the part 'p0', the part 'p1', the part 'p2' and 3 more of '//', "
        "which are not written: pc design render -t sheet"
    ]


def test_what_was_not_read_names_a_few_objects_and_counts_the_rest(tmp_path, monkeypatch):
    replaced = "".join("  q%d:\n    type: stl\n    render:\n      dxf:\n        path: dxf.py\n" % n for n in range(5))
    (tmp_path / "partcad.yaml").write_text(
        "name: //\nparts:\n" + "".join("  p%d:\n    type: stl\n" % n for n in range(5)) + replaced
    )
    for n in range(5):
        (tmp_path / ("p%d.stl" % n)).write_bytes(STL)
        (tmp_path / ("q%d.stl" % n)).write_bytes(STL)
    monkeypatch.chdir(tmp_path)
    recorded = Recorded(monkeypatch)

    render(tmp_path, verb="render", format="dxf", style="shaded")

    assert len(recorded.files) == 10
    assert recorded.warnings == [
        "'dxf' reads no '--style' for the part '//:p0', the part '//:p1', the part '//:p2' and 2 more: "
        "they are written without it"
    ]


# --- the credit line -------------------------------------------------------------


def test_no_credit_reaches_the_file_as_an_option_and_a_credit_asked_for_is_not_sent(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="render", format="png", object="cube", credit=False)
    render(package, verb="render", format="png", object="cube", credit=True)

    assert recorded.options[0]["credit"] is False
    assert "credit" not in recorded.options[1]
    # A PNG reads it: nothing to say.
    assert recorded.warnings == []


def test_no_credit_on_an_export_is_said_by_its_name(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, verb="export", format="step", object="cube", credit=False)

    assert recorded.warnings == ["'step' reads no '--no-credit': it is written without it"]


# --- 'pc export': exports, and no credit line (the owner, 2026-12-15) ---------------


def test_pc_export_asks_every_object_for_its_exports_of_every_type_the_shim_writes(package, monkeypatch):
    """The types of both sections, as 'pc export' always wrote, each asked for as the object's data."""
    recorded = Recorded(monkeypatch)

    render(package, as_export=True)

    assert recorded.types == ["png", "step"]
    assert [options.get("as_export") for options in recorded.options] == [True]
    assert recorded.readmes == 1


def test_pc_render_asks_for_nothing_of_the_kind(package, monkeypatch):
    recorded = Recorded(monkeypatch)

    render(package, format="png", object="cube")

    assert "as_export" not in recorded.options[0]


@pytest.mark.parametrize(
    "params, said",
    [
        ({"verb": "render"}, "'as_export' asks for exports, and 'verb' for renders: ask for one"),
        ({"as_export": "perhaps"}, "as_export"),
    ],
)
def test_as_export_beside_the_render_verb_or_that_is_no_flag_is_refused(package, monkeypatch, params, said):
    recorded = Recorded(monkeypatch)

    with pytest.raises(JsonRpcError) as refused:
        render(package, format="png", object="cube", **{"as_export": True, **params})

    assert refused.value.code == operations.USAGE_ERROR and said in str(refused.value)
    assert recorded.files == []


def _inline(package, monkeypatch, **params):
    """'render.inline' of the cube, its file written by a stub: what 'Shape.render_async' was asked."""
    import os

    asked = {}

    async def render_async(shape, ctx, format_name, *args, output_dir=None, **kwargs):
        asked.update(kwargs, format=format_name)
        with open(os.path.join(output_dir, "cube.png"), "wb") as f:
            f.write(b"png")
        return {}

    monkeypatch.setattr(Shape, "render_async", render_async)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.init(str(package))
    answer = operations.render_inline(session, {"object": "cube", "format": "png", **params})
    return answer, asked


def test_render_inline_with_as_export_is_pc_export_of_one_object(package, monkeypatch):
    """The MCP 'export' tool (S7): any type, the export of svg and dxf, nothing with the credit line."""
    answer, asked = _inline(package, monkeypatch, as_export=True)

    assert answer["content"] == b"png"
    assert asked["as_export"] is True and "verb" not in asked


def test_render_inline_without_it_asks_as_it_always_did(package, monkeypatch):
    _answer, asked = _inline(package, monkeypatch)

    assert "as_export" not in asked


def test_render_inline_with_as_export_beside_the_render_verb_is_refused(package, monkeypatch):
    with pytest.raises(JsonRpcError) as refused:
        _inline(package, monkeypatch, as_export=True, verb="render")

    assert refused.value.code == operations.USAGE_ERROR


def test_render_inline_is_held_to_the_budget_an_export_is(package, monkeypatch):
    """One budget for everything a method hands out: the MCP 'export' tool's files and the IDE's pictures too."""
    from partcad_utils import user_config as own

    monkeypatch.setattr(own.user_config, "export_max_size", 2, raising=False)
    with pytest.raises(JsonRpcError) as refused:
        _inline(package, monkeypatch, as_export=True)
    assert refused.value.code == operations.USAGE_ERROR
    assert "more than the 2 bytes an export may hand out" in str(refused.value)
    with pytest.raises(JsonRpcError) as refused:
        _inline(package, monkeypatch, verb="render")
    assert "a render may hand out" in str(refused.value)
    monkeypatch.setattr(own.user_config, "export_max_size", 3, raising=False)
    answer, _asked = _inline(package, monkeypatch)
    assert answer["content"] == b"png"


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


# --- Review P4: every spelling of a type gets the answer its shim gives ------------------------


@pytest.mark.parametrize("verb", [None, "render"])
@pytest.mark.parametrize("spelling", ["named", "options"])
def test_a_type_the_package_excludes_the_object_from_is_said_so_however_it_is_spelled(
    tmp_path, monkeypatch, verb, spelling
):
    """'pc design render -t //builtin/draft:dxf cube', of a package whose 'dxf' excludes parts, was refused as "'dxf' is
    an export type ... pc design render -t //builtin/draft:dxf" - untrue, and the very command typed. Under '-e' and
    under the shim it said what was so: the type excludes parts. Every spelling says that now."""
    package = _package(tmp_path, monkeypatch, "render:\n  dxf:\n    exclude: [parts]\n")
    recorded = Recorded(monkeypatch)
    errors = []
    monkeypatch.setattr(pc_logging, "error", lambda message, *args: errors.append(message % args if args else message))
    params = {"object": "cube", **({"verb": verb} if verb else {})}
    if spelling == "named":
        params["format"] = "//builtin/draft:dxf"
    else:
        params.update(format="dxf", options_package="//builtin/draft")

    render(package, **params)

    assert recorded.files == []
    said = [e for e in errors if "configured to exclude parts" in e]
    assert len(said) == 1, errors
    assert not [w for w in recorded.warnings if "export type" in w], recorded.warnings
