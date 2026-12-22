#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A scenario's `remesh:`: how it is read, and what part an analysis then meshes."""

import asyncio
import os
import re
import types

import pytest

import partcad as pc
from partcad import cae, cae_remesh, shape_envelope

QUADWILD = "//pub/feature/remesh/quadwild-bimdf:quadmesh"


# --------------------------------------------------------------------------- #
# Reading it                                                                  #
# --------------------------------------------------------------------------- #


def test_the_string_form_is_the_full_name_with_the_parameters_after_it():
    remesh = cae_remesh.parse(QUADWILD + ";quadSize=2,remesh=false,features=angle")
    assert remesh.plugin == QUADWILD
    # Each value as YAML reads it, so that it means what the mapping form's would.
    assert remesh.params == {"quadSize": 2, "remesh": False, "features": "angle"}


def test_the_two_forms_are_one_remesh_with_one_name():
    written = cae_remesh.parse(QUADWILD + ";remeshEdgeLength=1.5,quadSize=2")
    mapped = cae_remesh.parse({"plugin": QUADWILD, "with": {"quadSize": 2, "remeshEdgeLength": 1.5}})
    listed = cae_remesh.parse({"plugin": QUADWILD, "with": [{"quadSize": 2}, "remeshEdgeLength=1.5"]})
    assert written == mapped == listed
    # Sorted, which is what makes it one spelling.
    assert mapped.name == QUADWILD + ";quadSize=2,remeshEdgeLength=1.5"


def test_a_boolean_is_spelt_as_yaml_spells_it():
    assert cae_remesh.parse({"plugin": QUADWILD, "with": {"smooth": False}}).name == QUADWILD + ";smooth=false"


@pytest.mark.parametrize("text", ["false", "2", "1.5", "true", "'quoted'"])
def test_a_string_yaml_would_read_as_something_else_is_another_remesh_and_reads_back_as_itself(text):
    """'with: {smooth: "false"}' is not 'smooth: false': two names, so two parts, never one reused for the other."""
    as_string = cae_remesh.parse({"plugin": QUADWILD, "with": {"value": text}})
    assert as_string != cae_remesh.parse({"plugin": QUADWILD, "with": {"value": cae_remesh._read_value(text)}}) or (
        text.startswith("'")
    )
    assert cae_remesh.parse(as_string.name).params == {"value": text}


@pytest.mark.parametrize("text", ["2025-02-29", "2025-13-01 10:00"])
def test_a_value_yaml_cannot_make_what_it_looks_like_is_text(text):
    """An impossible date is read as text, in either form, rather than failing the remesh."""
    assert cae_remesh.parse(QUADWILD + ";value=" + text).params == {"value": text}
    mapped = cae_remesh.parse({"plugin": QUADWILD, "with": {"value": text}})
    assert cae_remesh.parse(mapped.name).params == {"value": text}


@pytest.mark.parametrize("text", ['"a\nb', "'tab\there", "2\n"])
def test_a_quoted_value_with_a_line_break_reads_back_as_itself(text):
    remesh = cae_remesh.parse({"plugin": QUADWILD, "with": {"value": text}})
    assert cae_remesh.parse(remesh.name).params == {"value": text}


def test_an_ordinary_string_is_spelt_as_it_is():
    assert cae_remesh.parse({"plugin": QUADWILD, "with": {"features": "angle"}}).name == QUADWILD + ";features=angle"


def test_with_is_over_the_parameters_the_plugin_s_name_carries():
    remesh = cae_remesh.parse({"plugin": QUADWILD + ";quadSize=2,alpha=0.01", "with": {"quadSize": 3}})
    assert remesh.params == {"quadSize": 3, "alpha": 0.01}


@pytest.mark.parametrize("value", [None, False, "", "   "])
def test_nothing_and_false_ask_for_no_remesh(value):
    assert cae_remesh.parse(value) is None


@pytest.mark.parametrize(
    "value, said",
    [
        ("quadwild", "named as '<package>:<part type>'"),
        ("//pub/feature/remesh/quadwild-bimdf", "named as '<package>:<part type>'"),
        ("//pub/feature/remesh/quadwild-bimdf:", "named as '<package>:<part type>'"),
        ({"plugin": QUADWILD, "using": {}}, "does not take 'using:'"),
        ({"with": {"quadSize": 2}}, "names no plugin"),
        ({"plugin": QUADWILD, "with": 2}, "is not the plugin's parameters"),
        ({"plugin": QUADWILD, "with": ["quadSize"]}, "each of its items is one parameter"),
        (QUADWILD + ";path=elsewhere.step", "gives the plugin 'path'"),
        ({"plugin": QUADWILD, "with": {"type": "step"}}, "gives the plugin 'type'"),
        ({"plugin": QUADWILD, "with": {"quad size": 2}}, "which is not a name"),
        (5, "is not a remesh plugin"),
        (True, "is not a remesh plugin"),
    ],
)
def test_what_is_not_a_remesh_is_refused_saying_why(value, said):
    with pytest.raises(cae_remesh.RemeshError, match=re.escape(said)):
        cae_remesh.parse(value, "'fea: loaded: remesh:'")


def test_a_plugin_of_the_analysed_part_s_own_package_may_be_named_relative_to_it():
    """':<type>' and 'sub:<type>', resolved against the part's package where it is known, as a 'type:' is."""
    assert cae_remesh.parse(":scaled;factor=2").plugin == ":scaled"
    assert cae_remesh.parse("remesh/mine:quads").plugin == "remesh/mine:quads"


def test_a_listing_reads_what_it_can_and_never_raises():
    assert cae_remesh.lenient(QUADWILD).plugin == QUADWILD
    assert cae_remesh.lenient("quadwild") is None


def test_the_remeshed_part_is_named_after_the_analysed_one_without_its_parameters():
    assert cae_remesh.part_name("bracket;length=10", "abc") == "bracket/remeshed-abc"


def test_the_default_is_the_first_plugin_registered():
    assert cae_remesh.DEFAULT_PLUGIN == QUADWILD
    assert cae_remesh.REMESH_PLUGINS[0] == QUADWILD


# --------------------------------------------------------------------------- #
# As a key of a scenario                                                      #
# --------------------------------------------------------------------------- #

LOADED = {"fix": ["m3-screw"], "load": {"hook": "5 kg"}}


def test_it_is_a_key_of_every_analysis_s_scenarios():
    # Every one that has scenarios: 'warpage' follows the printer's program,
    # which there is nothing to remesh of.
    assert [analysis for analysis in cae.ANALYSES if "remesh" not in cae.section_keys(analysis)] == [cae.WARPAGE]


def test_a_scenario_reads_it_and_does_not_send_it_as_a_condition():
    config = cae.AnalysisConfig(cae.FEA, dict(LOADED, remesh=QUADWILD + ";quadSize=2"), name="loaded")
    assert config.remesh == cae_remesh.Remesh(QUADWILD, {"quadSize": 2})
    # What it changes is the shape the implementation is handed, which the
    # cached answer is keyed on already.
    assert "remesh" not in config.to_data()
    assert cae.AnalysisConfig(cae.FEA, LOADED, name="loaded").remesh is None


def test_a_remesh_that_cannot_be_read_is_the_scenario_s_error():
    with pytest.raises(cae.CaeConfigError, match=re.escape("'fea: loaded: remesh:' names 'quadwild'")):
        cae.AnalysisConfig(cae.FEA, dict(LOADED, remesh="quadwild"), name="loaded")


def test_a_listing_says_what_each_scenario_is_remeshed_with():
    loaded, plain, broken = cae.declared(
        cae.FEA,
        {
            "loaded": dict(LOADED, remesh={"plugin": QUADWILD, "with": {"quadSize": 2}}),
            "plain": LOADED,
            "broken": dict(LOADED, remesh="quadwild"),
        },
    )
    assert loaded.to_dict()["remesh"] == QUADWILD + ";quadSize=2"
    assert plain.to_dict()["remesh"] is None
    # Listed all the same; its run says what is wrong with it.
    assert broken.to_dict()["remesh"] is None
    with pytest.raises(cae.CaeConfigError):
        broken.conditions()


def test_no_scenario_can_be_called_remesh():
    """A section with a 'remesh:' key is the unnamed set of conditions, so beside a named scenario it is refused."""
    with pytest.raises(cae.CaeConfigError, match="mixes boundary conditions"):
        cae.declared(cae.FEA, {"remesh": QUADWILD, "loaded": LOADED})


# --------------------------------------------------------------------------- #
# What a run is remeshed with                                                 #
# --------------------------------------------------------------------------- #

PACKAGE = """
name: //cae-remesh-test
cae:
  fea:
    path: solve.py
    extension: vtu
parts:
  bracket:
    type: step
    path: bracket.step
    interfaces: {}
    fea:
      loaded:
        fix:
          - m3-screw
        load:
          hook: 5 kg
        remesh: //pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=2
      plain:
        fix:
          - m3-screw
        load:
          hook: 5 kg
"""


@pytest.fixture
def package(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (tmp_path / "bracket.step").write_text("")
    ctx = pc.Context(str(tmp_path))
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//cae-remesh-test:fea")
    return ctx


def _capture(part, monkeypatch):
    asked = []

    async def run_async(ctx, analysis, scenario, config, project, options_project, format_name, *args, **kwargs):
        asked.append((scenario.name, kwargs.get("remesh")))
        return {"findings": [], "filepath": "model"}

    monkeypatch.setattr(part, "_analysis_run_async", run_async)
    return asked


def test_a_run_is_remeshed_as_its_scenario_says_unless_the_run_says_otherwise(package, monkeypatch):
    part = package.get_part(":bracket")
    asked = _capture(part, monkeypatch)
    asyncio.run(part.analyze_async(package, cae.FEA, scenario="loaded"))
    asyncio.run(part.analyze_async(package, cae.FEA, scenario="loaded", remesh=False))
    asyncio.run(part.analyze_async(package, cae.FEA, scenario="loaded", remesh=""))
    asyncio.run(part.analyze_async(package, cae.FEA, scenario="plain"))
    asyncio.run(part.analyze_async(package, cae.FEA, scenario="plain", remesh=QUADWILD))
    asyncio.run(
        part.analyze_async(package, cae.FEA, scenario="plain", remesh={"plugin": QUADWILD, "with": {"quadSize": 1}})
    )
    assert asked == [
        ("loaded", cae_remesh.Remesh(QUADWILD, {"quadSize": 2})),
        ("loaded", None),
        ("loaded", None),
        ("plain", None),
        ("plain", cae_remesh.Remesh(QUADWILD)),
        ("plain", cae_remesh.Remesh(QUADWILD, {"quadSize": 1})),
    ]


def test_a_run_s_remesh_that_cannot_be_read_is_refused_before_anything_runs(package, monkeypatch):
    part = package.get_part(":bracket")
    asked = _capture(part, monkeypatch)
    with pytest.raises(cae.CaeConfigError, match="The remesh asked for names 'quadwild'"):
        asyncio.run(part.analyze_async(package, cae.FEA, scenario="plain", remesh="quadwild"))
    assert asked == []


# --------------------------------------------------------------------------- #
# The part that is meshed                                                     #
# --------------------------------------------------------------------------- #


class _Source:
    """What an analysis would mesh: a part, as far as remeshing it goes."""

    def __init__(self, name="bracket", project_name="//pkg", brep=b"brep of the bracket", failing=None):
        self.name = name
        self.project_name = project_name
        self.brep = brep
        self.written = []
        self.failing = failing

    async def get_wrapped(self, ctx):
        return shape_envelope.make_shape(shape_envelope.brep_compressed(self.brep), name=self.name)

    async def render_async(self, ctx, format_name, project=None, filepath=None, **kwargs):
        """What 'Shape.render_async' answers: each file type's result, by its name; a failure logged, not raised."""
        self.written.append((format_name, filepath))
        with open(filepath, "w") as f:
            f.write("ISO-10303-21; the bracket")
        # What an exporter may write beside the file, named after it: an OBJ's library.
        with open(os.path.splitext(filepath)[0] + ".mtl", "w") as f:
            f.write("newmtl steel")
        if self.failing:
            return {format_name: {"success": False, "exception": self.failing}}
        return {format_name: {"success": True}}


class _Project:
    def __init__(self, name, part_types=None):
        self.name = name
        self.part_types = part_types or {}
        self.parts = {}
        self.materialized = []

    def get_part_type_config(self, name):
        return self.part_types.get(name)

    def objects(self, kind):
        assert kind == "part"
        return self.parts

    def materialize_part_by_config(self, config):
        self.materialized.append(config)
        part = types.SimpleNamespace(name=config["name"], config=config, artifact=False)
        self.parts[config["name"]] = part
        return part


def _ctx(tmp_path, projects):
    from partcad_utils.user_config import user_config

    config = types.SimpleNamespace(internal_state_dir=str(tmp_path), parameter_config=user_config.parameter_config)
    return types.SimpleNamespace(user_config=config, get_project=lambda name: projects.get(name))


def _subject(source, fraction=None, note=None):
    from partcad.cae_material import Subject

    return Subject(source, fraction, note)


def test_the_part_is_written_as_the_plugin_reads_it_and_remade_by_it(tmp_path):
    plugin = _Project("//pub/feature/remesh/quadwild-bimdf", {"quadmesh": {"extension": "step"}})
    own = _Project("//pkg")
    ctx = _ctx(tmp_path, {plugin.name: plugin, own.name: own})
    source = _Source()
    remesh = cae_remesh.parse(QUADWILD + ";quadSize=2")

    subject = asyncio.run(cae_remesh.subject_async(ctx, source, _subject(source, 0.5), remesh))

    ((format_name, written),) = source.written
    assert format_name == "step"
    (config,) = own.materialized
    assert config["type"] == QUADWILD
    assert config["quadSize"] == 2
    assert config["manufacturable"] is False
    # Read from the file the export wrote, which is where the digest says.
    assert config["path"].startswith(os.path.join(str(tmp_path), cae_remesh.FOLDER))
    assert config["path"].endswith(".step") and os.path.isfile(config["path"])
    assert not os.path.exists(written)
    # Written in a directory of its own, so that two exports of it at once do
    # not move each other's away, under the name it has once it is in place;
    # what was written beside it is beside it there too, named after it.
    assert os.path.basename(os.path.dirname(written)).startswith("writing-")
    assert os.path.basename(written) == os.path.basename(config["path"])
    assert os.path.isfile(os.path.splitext(config["path"])[0] + ".mtl")
    assert not os.path.exists(os.path.dirname(written))
    assert re.match(r"^bracket/remeshed-[0-9a-f]{16}$", config["name"])
    # Left out of what lists the package's declarations.
    assert subject.shape.artifact is True
    # A print's fraction is the print's still.
    assert subject.fraction == 0.5
    assert subject.note == "remeshed by %s;quadSize=2" % QUADWILD

    # Asked again, it is the part already made, of the file already written.
    again = asyncio.run(cae_remesh.subject_async(ctx, source, _subject(source), remesh))
    assert again.shape is subject.shape
    assert len(source.written) == 1 and len(own.materialized) == 1


def test_another_remesh_or_another_shape_is_another_part(tmp_path):
    plugin = _Project("//pub/feature/remesh/quadwild-bimdf", {"quadmesh": {"extension": "step"}})
    own = _Project("//pkg")
    ctx = _ctx(tmp_path, {plugin.name: plugin, own.name: own})
    source = _Source()
    first = asyncio.run(cae_remesh.subject_async(ctx, source, _subject(source), cae_remesh.parse(QUADWILD)))
    finer = asyncio.run(
        cae_remesh.subject_async(ctx, source, _subject(source), cae_remesh.parse(QUADWILD + ";quadSize=1"))
    )
    edited = _Source(brep=b"brep of the bracket, edited")
    later = asyncio.run(cae_remesh.subject_async(ctx, edited, _subject(edited), cae_remesh.parse(QUADWILD)))
    assert len({first.shape.name, finer.shape.name, later.shape.name}) == 3


def test_an_export_that_said_it_failed_is_not_kept_and_is_tried_again(tmp_path):
    plugin = _Project("//pub/feature/remesh/quadwild-bimdf", {"quadmesh": {"extension": "step"}})
    own = _Project("//pkg")
    ctx = _ctx(tmp_path, {plugin.name: plugin, own.name: own})
    source = _Source(failing="the kernel ran out of memory")
    with pytest.raises(Exception, match="could not be written as STEP: the kernel ran out of memory"):
        asyncio.run(cae_remesh.subject_async(ctx, source, _subject(source), cae_remesh.parse(QUADWILD)))
    # Nothing it left behind is kept, partial or not, and nothing was made of it.
    assert [name for _dirs, _subdirs, files in os.walk(str(tmp_path)) for name in files] == []
    assert own.materialized == []
    source.failing = None
    subject = asyncio.run(cae_remesh.subject_async(ctx, source, _subject(source), cae_remesh.parse(QUADWILD)))
    assert len(source.written) == 2 and os.path.isfile(subject.shape.config["path"])


def test_one_name_two_packages_resolve_to_is_two_plugins_and_two_parts(tmp_path):
    """Two parts printed from one design, each naming ':quads' of its own package: neither is handed the other's."""
    design = _Project("//designs")
    first, second = _Project("//a", {"quads": {"extension": "step"}}), _Project("//b", {"quads": {"extension": "step"}})
    ctx = _ctx(tmp_path, {project.name: project for project in (design, first, second)})
    source = _Source(project_name="//designs")
    made = [
        asyncio.run(
            cae_remesh.subject_async(
                ctx, types.SimpleNamespace(project_name=analysed), _subject(source), cae_remesh.parse(":quads")
            )
        )
        for analysed in ("//a", "//b")
    ]
    assert made[0].shape is not made[1].shape
    assert [subject.shape.config["type"] for subject in made] == ["//a:quads", "//b:quads"]


def test_no_remesh_meshes_what_it_would_have_meshed(tmp_path):
    source = _Source()
    subject = _subject(source)
    assert asyncio.run(cae_remesh.subject_async(_ctx(tmp_path, {}), source, subject, None)) is subject


@pytest.mark.parametrize(
    "projects, said",
    [
        ({}, "is not found: no package '//pub/feature/remesh/quadwild-bimdf'"),
        ({"//pub/feature/remesh/quadwild-bimdf": _Project("x", {})}, "declares no part type 'quadmesh'"),
        ({"//pub/feature/remesh/quadwild-bimdf": _Project("x", {"quadmesh": {}})}, "a part type that reads no file"),
    ],
)
def test_a_plugin_that_cannot_remesh_is_said_to_be_one(tmp_path, projects, said):
    source = _Source()
    with pytest.raises(Exception, match=re.escape(said)):
        asyncio.run(
            cae_remesh.subject_async(_ctx(tmp_path, projects), source, _subject(source), cae_remesh.parse(QUADWILD))
        )


def test_the_ide_offers_the_remesh_plugins_partcad_knows_of_in_its_order():
    """'REMESH_PLUGINS' in the extension's 'messages.ts' is this list: "Remeshed with" offers it, the first selected."""
    path = os.path.join(os.path.dirname(__file__), "..", "..", "..", "ide", "vscode", "src", "webview", "messages.ts")
    with open(path, encoding="utf-8") as f:
        source = f.read()
    found = re.search(r"export const REMESH_PLUGINS = \[([^\]]*)\];", source)
    assert found, "REMESH_PLUGINS is not where this test looks for it in %s" % path
    assert re.findall(r"'([^']+)'", found.group(1)) == list(cae_remesh.REMESH_PLUGINS)
