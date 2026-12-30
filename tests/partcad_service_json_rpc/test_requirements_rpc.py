#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'requirements.add' and 'requirements.remove' -- 'pc req add' and 'pc req remove' -- as the daemon serves them.

Against a real context of a package written to a temporary directory, and read
back off the file: what is pinned is what lands in 'partcad.yaml', that the rest
of the file is left as it was written, and that what PartCAD then reads is the
requirement asked for. What each kind of requirement means is pinned beside
'partcad.requirements'; how each is written, beside 'partcad.requirements_edit'.
"""

import json
import threading

import pytest
import yaml

import partcad as pc
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_service_json_rpc.rpc.methods import build_registry

PACKAGE = """\
name: //reqdemo

interfaces:
  mount:
    desc: Where it is screwed down

parts:
  # What was here before anything was required of it.
  bracket:
    type: basic
    cuboid: [20, 10, 5]
    qual:
      sim:
        drop:
          path: sim:sim
          feature: holds
    requirements:
      features:
        holds: Holds a shelf
  old-bracket:
    type: basic
    cuboid: [20, 10, 6]
  copy:
    type: alias
    source: bracket
"""


@pytest.fixture
def package(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    return tmp_path


@pytest.fixture
def session(package):
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(package))
    return session


def _written(package) -> dict:
    return yaml.safe_load((package / "partcad.yaml").read_text())["parts"]


def _requirements(package, name="bracket"):
    return _written(package)[name].get("requirements")


def _add(session, **params):
    session.partcad_ctx = pc.Context(session.partcad_ctx.root_path)
    return operations.requirements_add(session, {"package": "//reqdemo", "object": "bracket", **params})


def _remove(session, **params):
    session.partcad_ctx = pc.Context(session.partcad_ctx.root_path)
    return operations.requirements_remove(session, {"package": "//reqdemo", "object": "bracket", **params})


def test_both_are_daemon_methods():
    registry = build_registry()
    assert registry["requirements.add"].__wrapped__ is operations.requirements_add
    assert registry["requirements.remove"].__wrapped__ is operations.requirements_remove


def test_each_kind_is_written_where_partcad_reads_it(session, package):
    _add(session, requirement="physics", name="mass", value=">0,<=0.05")
    _add(session, requirement="port", name="top", value={"direction": [0, 0, -1]})
    _add(session, requirement="interface", name="mount", instances=["left", "right"])
    _add(session, requirement="match", name=":old-bracket", value={"weight": 5})
    _add(session, requirement="has", name="private_dependencies", value=False)
    _add(session, requirement="feature", name="fits", value="Fits a 20 mm slot")

    assert _requirements(package) == {
        "features": {"holds": "Holds a shelf", "fits": "Fits a 20 mm slot"},
        "physics": {"mass": ">0,<=0.05"},
        "ports": {"top": {"direction": [0, 0, -1]}},
        "interfaces": {"mount": {"left": None, "right": None}},
        # 'weight' is the mass, and is written as what it is.
        "match": {":old-bracket": {"mass": 5}},
        "has_private_dependencies": False,
    }
    # And it is what PartCAD reads, with nothing it cannot.
    from partcad import requirements

    declaration = requirements.parse(_requirements(package))
    assert not declaration.problems
    assert [port.name for port in declaration.ports] == ["top"]


def test_a_comparison_is_quoted_so_that_it_reads_back(session, package):
    _add(session, requirement="physics", name="mass", value="!0")
    assert "mass: '!0'" in (package / "partcad.yaml").read_text()


def test_the_rest_of_the_file_is_left_as_it_was_written(session, package):
    _add(session, requirement="physics", name="mass", value=">0")
    text = (package / "partcad.yaml").read_text()
    assert "# What was here before anything was required of it." in text
    assert text.index("bracket:") < text.index("old-bracket:")


def test_what_is_there_already_is_replaced_only_when_asked(session, package):
    _add(session, requirement="physics", name="mass", value=">0")
    with pytest.raises(JsonRpcError, match="required already.*--replace"):
        _add(session, requirement="physics", name="mass", value=">1")
    assert _requirements(package)["physics"] == {"mass": ">0"}
    _add(session, requirement="physics", name="mass", value=">1", replace=True)
    assert _requirements(package)["physics"] == {"mass": ">1"}


def test_text_from_a_form_is_read_as_yaml_reads_it(session, package):
    """What the IDE sends: each field as typed, '5' the number and '>5' the comparison."""
    _add(session, requirement="port", name="top", value={"position": ["0", "0", ">5"], "angle": "90"}, text=True)
    assert _requirements(package)["ports"] == {"top": {"position": [0, 0, ">5"], "angle": 90}}


def test_a_requirement_partcad_could_not_read_is_not_written(session, package):
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError, match="would not read"):
        _add(session, requirement="physics", name="mass", value=">heavy")
    assert (package / "partcad.yaml").read_text() == before


def test_an_interface_or_an_object_to_match_that_is_not_there_is_refused(session, package):
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError, match="interface 'nowhere' is not found"):
        _add(session, requirement="interface", name="nowhere")
    with pytest.raises(JsonRpcError, match="object to match, ':nothing', is not found"):
        _add(session, requirement="match", name=":nothing", value={"mass": 5})
    assert (package / "partcad.yaml").read_text() == before


def test_a_feature_something_names_is_removed_only_with_what_names_it(session, package):
    with pytest.raises(JsonRpcError, match="named by 'qual: sim: drop'.*--with-references"):
        _remove(session, requirement="feature", name="holds")
    assert _requirements(package) == {"features": {"holds": "Holds a shelf"}}

    _remove(session, requirement="feature", name="holds", with_references=True)
    bracket = _written(package)["bracket"]
    # Nothing is left of the section, and the simulation names no feature.
    assert "requirements" not in bracket
    assert bracket["qual"]["sim"]["drop"] == {"path": "sim:sim"}


def test_one_amount_or_one_instance_is_removed_alone(session, package):
    _add(session, requirement="match", name=":old-bracket", value={"mass": 5, "volume": 10})
    _add(session, requirement="interface", name="mount", instances=["left", "right"])
    _remove(session, requirement="match", name=":old-bracket", amounts=["weight"])
    _remove(session, requirement="interface", name="mount", instances=["left"])
    assert _requirements(package)["match"] == {":old-bracket": {"volume": 10}}
    assert _requirements(package)["interfaces"] == {"mount": {"right": None}}


def test_removing_what_is_not_required_says_so(session):
    with pytest.raises(JsonRpcError, match="'has_material' is not required"):
        _remove(session, requirement="has", name="material")


def test_an_alias_is_refused_since_its_requirements_are_its_sources(session, package):
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError, match="alias of '//reqdemo:bracket'.*change them there"):
        operations.requirements_add(
            session,
            {"package": "//reqdemo", "object": "copy", "requirement": "has", "name": "material", "value": True},
        )
    assert (package / "partcad.yaml").read_text() == before


def test_requirements_check_says_what_is_written_and_whether_it_can_be_changed(session):
    answer = operations.requirements_check(session, {"package": "//reqdemo", "object": "bracket"})
    assert answer["section"] == {"features": {"holds": "Holds a shelf"}}
    assert answer["declared"] == answer["section"]
    assert answer["editable"] is None
    assert "mass" in answer["physics_fields"]
    assert "private_dependencies" in answer["has_names"]
    # And what its forms suggest: names, and what a feature may state for each kind of scenario.
    assert answer["interface_names"] == ["mount"]
    assert answer["object_names"] == [":old-bracket", ":copy"]
    assert answer["sketch_names"] == []
    fields = answer["condition_fields"]
    assert fields["fea"]["load"] == {"how": "values", "unit": "N"}
    assert fields["fea"]["fix"]["how"] == "set"
    assert fields["cfd"]["stream"]["members"] == {"speed": "m/s", "yaw": "degrees", "pitch": "degrees"}
    json.dumps(answer)

    alias = operations.requirements_check(session, {"package": "//reqdemo", "object": "copy"})
    assert alias["section"] is None
    assert alias["declared"] == {"features": {"holds": "Holds a shelf"}}
    assert "change them there" in alias["editable"]


def test_qual_add_replaces_an_entry_only_when_asked(session, package):
    params = {"package": "//reqdemo", "object": "bracket", "subtype": "topology", "name": "tolerance-surfaces"}
    operations.qual_add(session, {**params, "entry": {"minArea": 1.0}})
    session.partcad_ctx = pc.Context(str(package))
    with pytest.raises(JsonRpcError):
        operations.qual_add(session, {**params, "entry": {"minArea": 2.0}})
    assert _written(package)["bracket"]["qual"]["topology"] == {"tolerance-surfaces": {"minArea": 1.0}}
    operations.qual_add(session, {**params, "entry": {"minArea": 2.0}, "replace": True})
    assert _written(package)["bracket"]["qual"]["topology"] == {"tolerance-surfaces": {"minArea": 2.0}}


def test_a_requirement_shared_with_another_declaration_through_an_anchor_is_refused(tmp_path):
    """'ruamel' keeps an alias the object its anchor is: an edit of one would be an edit of both."""
    text = (
        "parts:\n"
        "  a:\n    type: basic\n    cuboid: 1\n    requirements: &shared\n      has_color: true\n"
        "  b:\n    type: basic\n    cuboid: 2\n    requirements: *shared\n"
        "  base: &base\n    type: basic\n    cuboid: 3\n    requirements:\n      has_finish: true\n"
        "  c:\n    <<: *base\n    cuboid: 4\n"
    )
    (tmp_path / "partcad.yaml").write_text(text)
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(tmp_path))
    for name in ("b", "c"):
        with pytest.raises(JsonRpcError, match="YAML anchor or a merge key"):
            operations.requirements_add(
                session, {"object": name, "requirement": "has", "name": "weight", "value": True}
            )
    assert (tmp_path / "partcad.yaml").read_text() == text


def test_consecutive_edits_are_read_by_the_same_warm_context(session, package):
    """What the IDE does: one context, kept across a change and the check after it."""
    params = {"package": "//reqdemo", "object": "bracket"}
    operations.requirements_add(session, {**params, "requirement": "has", "name": "material", "value": True})
    assert operations.requirements_check(session, params)["section"]["has_material"] is True
    operations.requirements_remove(session, {**params, "requirement": "has", "name": "material"})
    assert "has_material" not in operations.requirements_check(session, params)["section"]


def test_the_package_of_the_object_is_reloaded_whatever_the_requirement_names():
    """'name' is a requirement here ('//lib:mount'), not the editor's object: both packages are checked."""
    import types

    ctx = types.SimpleNamespace(resolve_package_path=lambda package: package)
    targets, _ = operations._config_check_targets(ctx, {"package": "//here", "object": "bracket", "name": "//lib:m"})
    assert targets == ["//here", "//lib"]
    # The editor's own 'name', with no 'object', is still the object, and its package the one.
    targets, _ = operations._config_check_targets(ctx, {"package": "//here", "name": "//there:bracket"})
    assert targets == ["//there"]


def test_an_instance_has_the_requirements_of_the_object_it_is_of():
    assert operations._declared_name("bracket;length=10") == "bracket"
    assert operations._declared_name("room;medium=//pub/std:air") == "room"
    assert operations._declared_name("bracket") == "bracket"


def test_qual_add_refuses_text_partcad_yaml_would_render(session, package):
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError):
        operations.qual_add(
            session,
            {
                "package": "//reqdemo",
                "object": "bracket",
                "subtype": "topology",
                "name": "tolerance-surfaces",
                "entry": {"desc": "{{ nope }}"},
            },
        )
    assert (package / "partcad.yaml").read_text() == before


@pytest.mark.parametrize(
    "requirements, params, left, gone",
    [
        # The spelling named goes; the other, written 'yes' by hand, stays as it was written.
        (
            "      has_weight: yes\n      has_mass: true\n",
            {"requirement": "has", "name": "mass"},
            "has_weight: yes",
            "has_mass",
        ),
        (
            "      match:\n        ':c': {volume: 0123, mass: 5}\n",
            {"requirement": "match", "name": ":c", "amounts": ["mass"]},
            "volume: 0123",
            "mass",
        ),
    ],
)
def test_a_hand_written_yaml_1_1_value_in_the_entry_a_removal_leaves_alone_does_not_stop_it(
    tmp_path, requirements, params, left, gone
):
    """'0123' is 123 to 'ruamel' and 83 to PartCAD, but the removal did not write it: what it took out is checked."""
    text = "parts:\n  b:\n    type: basic\n    cuboid: 1\n    requirements:\n" + requirements
    (tmp_path / "partcad.yaml").write_text(text)
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(tmp_path))
    operations.requirements_remove(session, {"object": "b", **params})
    written = (tmp_path / "partcad.yaml").read_text()
    assert left in written
    assert gone not in written


def _require(name, mass):
    def edit(project):
        def change(declaration):
            declaration.setdefault("requirements", {})["physics"] = {"mass": mass}

        project.edit_object_declaration("part", name, change)

    return edit


@pytest.mark.parametrize(
    "second, written",
    [
        (_require("old-bracket", 2), lambda parts: parts["old-bracket"]["requirements"] == {"physics": {"mass": 2}}),
        # Any other writer of the file waits for it too: 'pc add part' here.
        (
            lambda project: project.add_object_config("parts", "new", {"type": "basic", "cuboid": [1, 1, 1]}),
            lambda parts: parts["new"] == {"type": "basic", "cuboid": [1, 1, 1]},
        ),
    ],
)
def test_a_second_edit_of_the_file_waits_for_the_first_so_both_are_written(package, monkeypatch, second, written):
    """Two processes, or two contexts of one, can edit a file at once: they read it one after the other."""
    from partcad.project import Project

    load, editing = Project._load_to_edit, Project._editing
    read, finish, waiting = threading.Event(), threading.Event(), threading.Event()

    def first_read_waits(self, what):
        loaded = load(self, what)
        if not read.is_set():
            read.set()
            finish.wait(30)
        return loaded

    def asked_for(self):
        # The second edit has come for the lock the first one holds.
        if read.is_set():
            waiting.set()
        return editing(self)

    monkeypatch.setattr(Project, "_load_to_edit", first_read_waits)
    monkeypatch.setattr(Project, "_editing", asked_for)
    project = pc.Context(str(package)).get_project("//reqdemo")

    first = threading.Thread(target=_require("bracket", 1), args=(project,))
    later = threading.Thread(target=second, args=(project,))
    first.start()
    assert read.wait(30)
    later.start()
    assert waiting.wait(30)
    # Held up for as long as the first edit is, rather than reading the file it is about to replace.
    later.join(1)
    assert later.is_alive()
    finish.set()
    first.join(30)
    later.join(30)
    parts = _written(package)
    assert parts["bracket"]["requirements"]["physics"] == {"mass": 1}
    assert written(parts)


def test_a_writer_called_inside_an_edit_of_the_same_file_does_not_wait_for_it(package, monkeypatch):
    from partcad import edit_lock

    monkeypatch.setattr(edit_lock, "TIMEOUT", 1)
    project = pc.Context(str(package)).get_project("//reqdemo")
    with project._editing():
        assert project.add_object_config("parts", "inner", {"type": "basic", "cuboid": [1, 1, 1]})
    assert "inner" in _written(package)


def test_a_hand_written_yaml_1_1_value_does_not_stop_an_edit_beside_it(tmp_path):
    """'has_material: yes' is the boolean PartCAD reads; an edit of another requirement leaves it so."""
    text = "parts:\n  b:\n    type: basic\n    cuboid: 1\n    requirements:\n      has_material: yes\n"
    (tmp_path / "partcad.yaml").write_text(text)
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(tmp_path))
    operations.requirements_add(session, {"object": "b", "requirement": "physics", "name": "mass", "value": ">0"})
    written = (tmp_path / "partcad.yaml").read_text()
    assert "has_material: yes" in written
    from partcad_utils import config_yaml

    assert config_yaml.load(written)["parts"]["b"]["requirements"] == {"has_material": True, "physics": {"mass": ">0"}}


def test_a_parameter_is_written_where_partcad_reads_it_and_from_a_form_its_description_is_prose(session, package):
    _add(session, requirement="param", name="length")
    # What the IDE sends: every field as typed. '10' as a description is the
    # sentence '10', not the number.
    _add(
        session,
        requirement="param",
        name="width",
        value={"desc": " 10 ", "type": "float", "min": "<=5", "max": "90", "enum": ["5", "90"]},
        text=True,
    )
    assert _requirements(package)["parameters"] == {
        "length": None,
        "width": {"desc": "10", "type": "float", "min": "<=5", "max": 90, "enum": [5, 90]},
    }
    _remove(session, requirement="param", name="length")
    assert list(_requirements(package)["parameters"]) == ["width"]


def test_a_parameter_requirement_partcad_could_not_read_is_not_written(session, package):
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError, match="no value is both"):
        _add(session, requirement="param", name="width", value={"min": 5, "max": 1})
    assert (package / "partcad.yaml").read_text() == before


def test_requirements_check_names_the_parameters_an_object_declares(tmp_path):
    (tmp_path / "partcad.yaml").write_text(
        "name: //reqdemo\n"
        "parts:\n"
        "  spacer:\n"
        "    type: basic\n"
        "    parameters:\n"
        "      length: {type: float, default: 10}\n"
        "      radius: {type: float, default: 4}\n"
        "    cylinder: {radius: '%radius%', height: '%length%'}\n"
        "    requirements:\n"
        "      parameters:\n"
        "        length: {desc: How long it is, min: 5}\n"
    )
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(tmp_path))
    answer = operations.requirements_check(session, {"package": "//reqdemo", "object": "spacer", "verify": True})
    assert answer["parameter_names"] == ["length", "radius"]
    (check,) = [check for check in answer["requirements"] if check["section"] == "parameters"]
    assert check["desc"] == "How long it is"
    assert check["passed"] is False
    assert check["detail"] == "it states no min (it takes any value below), and its min has to be 5"


def test_a_feature_with_conditions_is_written_as_a_form_sends_it(session, package):
    """The Requirements tab sends the conditions, and a map of what to expect, as the text of a field."""
    _add(
        session,
        requirement="feature",
        name="stiff",
        text=True,
        value={
            "desc": "yes",
            "conditions": '{kind: fea, load: {mount: ">=20 N"}}',
            "expect": "{small: peak_displacement <= 1}",
        },
    )
    assert _requirements(package)["features"]["stiff"] == {
        "desc": "yes",
        "conditions": {"kind": "fea", "load": {"mount": ">=20 N"}},
        "expect": {"small": "peak_displacement <= 1"},
    }
    # And as its rows send them: a mapping, every value of it as typed.
    rows = {"kind": "fea", "fix": "mount", "load": {"mount": ">=20 N"}, "gravity": ["", None, "<=-9"]}
    _add(
        session, requirement="feature", name="rows", text=True, value={"desc": "x", "conditions": rows, "expect": None}
    )
    assert _requirements(package)["features"]["rows"] == {
        "desc": "x",
        "conditions": {"kind": "fea", "fix": "mount", "load": {"mount": ">=20 N"}, "gravity": [None, None, "<=-9"]},
    }
    # An expression that starts as a list does is an expression still.
    _add(session, requirement="feature", name="odd", text=True, value={"desc": "x", "expect": "[1, 2][0] < mass"})
    assert _requirements(package)["features"]["odd"]["expect"] == "[1, 2][0] < mass"
    with pytest.raises(JsonRpcError, match="no condition of a 'fea' scenario"):
        _add(session, requirement="feature", name="no", value={"conditions": {"kind": "fea", "medium": ":air"}})


def test_an_unverified_answer_says_what_a_feature_states_and_runs_nothing(session, package):
    _add(session, requirement="feature", name="stiff", value={"desc": "Is stiff", "conditions": {"kind": "fea"}})
    session.partcad_ctx = pc.Context(session.partcad_ctx.root_path)
    answer = operations.requirements_check(session, {"package": "//reqdemo", "object": "bracket"})
    stiff = {each["name"]: each for each in answer["features"]}["stiff"]
    assert (stiff["conditions"], stiff["ensured"]) == ([{"name": "kind", "required": "fea"}], None)
    assert answer["feature_counts"] == {"ensured": 0, "not_ensured": 0, "not_known": 0, "no_conditions": 1}


def test_cae_info_says_what_each_scenario_is_asked_under(session, package):
    text = (package / "partcad.yaml").read_text()
    fea = "    fea: {hung: {fix: mount, load: {mount: 1 kg}}}\n"
    solver = "cae: {fea: {path: solve.py, extension: glb}}\n"
    (package / "partcad.yaml").write_text(text.replace("  old-bracket:", fea + "  old-bracket:", 1) + solver)
    session.partcad_ctx = pc.Context(str(package))
    request = {"package": "//reqdemo", "object": "bracket", "analysis": "fea", "implementation": "//reqdemo:fea"}
    [hung] = operations.cae_info(session, {**request, "json": True})["scenarios"]
    assert [(each["name"], each["text"]) for each in hung["asked_under"]] == [
        ("fix: mount", "every instance"),
        ("load: mount", "9.8 N"),
    ]


SHELF = """\
name: //reqdemo
cae:
  solver: {path: solve.py, extension: glb, reads: [gravity]}
  slow: {path: solve.py, extension: glb, timeout: 1800}
parts:
  bracket:
    type: basic
    cuboid: [20, 10, 5]
    requirements:
      features:
        looks: Matches the kitchen
        holds: {conditions: {kind: fea, load: {shelf: ">=200 N"}}, expect: peak_displacement <= 1}
        lasts: {conditions: {kind: thermal}}
    fea:
      loaded: {implementation: ":solver", feature: holds, fix: wall, load: {shelf: 200 N}}
    thermal:
      warm: {implementation: ":slow", feature: lasts, temperature: {wall: 20 C}}
"""


def test_a_feature_is_checked_over_the_wire_in_as_many_steps_as_it_is_asked(session, package, monkeypatch):
    from partcad.shape import Shape

    ran = []

    async def analyze(self, ctx, analysis, scenario=None, stored=False, **kwargs):
        if stored:
            raise pc.cae.NotRun("not run")
        ran.append(scenario)
        measured = {"peak_displacement": 0.5} if analysis == "fea" else {}
        return {"findings": [], "measurements": measured}

    monkeypatch.setattr(Shape, "analyze_async", analyze)
    (package / "partcad.yaml").write_text(SHELF)
    session.partcad_ctx = pc.Context(str(package))

    def check(**params):
        asked = {"package": "//reqdemo", "object": "bracket", "kind": "part", "verify": True, **params}
        answer = operations.requirements_check(session, asked)
        found = {each["name"]: each["ensured"] for each in answer["features"] if each["ensured"]}
        return answer, {name: each["verdict"] for name, each in found.items()}, found

    def recorded():
        found = [path for path in package.iterdir() if "qual" in path.name]
        return yaml.safe_load(found[0].read_text())["objects"]["bracket"] if found else None

    # What takes no run first, and which of the rest is slow.
    answer, verdicts, found = check(run=False)
    assert verdicts == {"holds": "not-run", "lasts": "not-run"} and ran == []
    assert (found["holds"]["slow"], found["lasts"]["slow"]) == (False, True)
    assert answer["verified"] and not answer["complete"] and recorded() is None
    # Then one feature, and only that.
    answer, verdicts, _found = check(only=["holds"])
    assert verdicts == {"holds": "ensured"} and ran == ["loaded"]
    assert [each["name"] for each in answer["requirements"]] == ["holds"] and recorded() is None
    # And all of it, which is a verdict and is recorded as one.
    answer, verdicts, _found = check()
    assert verdicts == {"holds": "ensured", "lasts": "ensured"} and answer["complete"]
    assert recorded()["features"]["holds"] == {"verdict": "ensured", "by": "fea: loaded"}
    for wrong in ({"run": "all"}, {"only": "holds"}):
        with pytest.raises(JsonRpcError):
            check(**wrong)


def test_a_package_s_feature_states_no_conditions(session, package):
    with pytest.raises(JsonRpcError, match="a package is not analysed"):
        operations.requirements_add(
            session,
            {
                "package": "//reqdemo",
                "kind": "package",
                "requirement": "feature",
                "name": "fast",
                "value": {"desc": "Fast", "conditions": {"kind": "cfd"}},
            },
        )
    assert "fast" not in (package / "partcad.yaml").read_text()
    # So its form offers none.
    answer = operations.requirements_check(session, {"package": "//reqdemo", "kind": "package"})
    assert answer["condition_fields"] == {}
