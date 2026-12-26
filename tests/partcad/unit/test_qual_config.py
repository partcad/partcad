#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an object declares under 'qual:', and the older keys it still reads (see 'partcad.qual.config')."""

import pytest

from partcad.qual import config as qual_config
from partcad.qual import registry


def test_a_built_in_checks_parameters_are_read_under_its_subtype():
    config = {"qual": {"topology": {"interference": {"minVolume": 0.01}}}}
    assert qual_config.params(config, "topology", "interference") == {"minVolume": 0.01}
    assert qual_config.params(config, "basic", "interference") == {}


@pytest.mark.parametrize(
    "key, value, said",
    [
        ("interference", {"minVolume": 1.0}, "'qual: topology: interference:'"),
        ("connectivity", {"requireAnchored": False}, "'qual: basic: connectivity:'"),
        ("cmf", {"require": True}, "'qual: basic: cmf:'"),
    ],
)
def test_the_keys_qual_replaced_are_still_read_and_say_what_to_write(caplog, key, value, said):
    """Until the index's packages have moved to 'qual:' (see 'qual_config.LEGACY')."""
    qual_config._reported.clear()
    config = {"name": "bracket", key: value}
    subtype, name = qual_config.LEGACY[key]
    assert qual_config.params(config, subtype, name) == value
    assert "bracket: '%s:' is the old spelling of %s" % (key, said) in caplog.text
    # A warning, not an error: nothing an old package says fails a command for being said that way.
    assert all(record.levelname == "WARNING" for record in caplog.records if "old spelling" in record.message)


def test_the_oldest_spelling_of_a_simulation_is_read_and_not_sent_to_the_one_after_it(caplog):
    """'qual: sim:' is itself an old spelling: what to write is 'multibody:' ('test_multibody.py')."""
    config = {"name": "bracket", "simulate": {"stands": {"simulation": "x:y"}}}
    assert qual_config.simulations(config) == [("stands", {"path": "x:y"})]
    assert qual_config.old_spellings(config) == ["simulate"]
    assert qual_config.legacy(config) == [] and "qual: sim" not in caplog.text


def test_what_qual_says_wins_over_the_old_spelling():
    config = {
        "connectivity": {"requireAnchored": False},
        "simulate": {"stands": {"simulation": "old:one"}, "slides": {"simulation": "old:two"}},
        "qual": {
            "basic": {"connectivity": {"requireAnchored": True}},
            "sim": {"stands": {"path": "new:one"}},
        },
    }
    assert qual_config.params(config, "basic", "connectivity") == {"requireAnchored": True}
    assert qual_config.simulations(config) == [("stands", {"path": "new:one"}), ("slides", {"path": "old:two"})]
    # Nothing written back into the declaration it was read from.
    assert config["qual"]["sim"] == {"stands": {"path": "new:one"}}


def test_an_entry_that_names_a_plugin_is_a_declaration_not_parameters():
    config = {
        "qual": {
            "other": {"budgets": {"path": "//pub/qual/lockwire:lockwire", "desc": "Budgets", "lockfile": "rover.yaml"}},
            "topology": {"tolerance-surfaces": {"minArea": 1.0}},
        }
    }
    (declaration,) = qual_config.declared(config, "other")
    assert (declaration.subtype, declaration.name, declaration.path, declaration.desc) == (
        "other",
        "budgets",
        "//pub/qual/lockwire:lockwire",
        "Budgets",
    )
    # Everything but what is about the entry is the plugin's.
    assert declaration.params == {"lockfile": "rover.yaml"}
    # A built-in check's parameters are not a declaration.
    assert qual_config.declared(config, "topology", builtin_names=["tolerance-surfaces"]) == []


def test_a_plugin_cannot_take_a_built_in_checks_name(caplog):
    # Said once per command; another test in this process may have said it already.
    qual_config._reported.clear()
    config = {"qual": {"topology": {"interference": {"path": "x:y"}}}}
    assert qual_config.declared(config, "topology", builtin_names=["interference"]) == []
    assert "is a built-in check" in caplog.text


def test_an_entry_that_is_neither_is_reported(caplog):
    # Said once per command; another test in this process may have said it already.
    qual_config._reported.clear()
    assert qual_config.declared({"qual": {"basic": {"nothing": {"a": 1}}}}, "basic", builtin_names=["cad"]) == []
    assert "names no built-in check and no plugin" in caplog.text


def test_an_unknown_subtype_is_reported(caplog):
    # Said once per command; another test in this process may have said it already.
    qual_config._reported.clear()
    qual_config.section({"qual": {"validation": {}}})
    assert "is not a subtype of qualification" in caplog.text


def test_simulations_are_read_from_qual_sim_in_order():
    config = {"qual": {"sim": {"stands": {"path": "sim-mujoco:mujoco"}, "floats": {"path": "sim-mujoco:mujoco"}}}}
    assert [name for name, _ in qual_config.simulations(config)] == ["stands", "floats"]


def test_a_simulation_declaration_names_its_plugin_by_path():
    from partcad import simulation

    assert simulation.SimulationDeclaration("a", {"path": "p:q"}).simulation == "p:q"
    # The older key names nothing now.
    assert simulation.SimulationDeclaration("a", {"simulation": "p:q"}).simulation is None
    (declared,) = simulation.declared({"qual": {"sim": {"a": {"path": "p:q", "validation": "True"}}}})
    assert (declared.name, declared.simulation, declared.validation) == ("a", "p:q", "True")


@pytest.mark.parametrize(
    "selection, chosen",
    [
        (None, ("basic", "topology", "sim", "other")),
        ([], ("basic", "topology", "sim", "other")),
        ("other", ("other",)),
        (["other", "basic"], ("basic", "other")),
        (["simulation"], ("sim",)),
    ],
)
def test_a_selection_of_subtypes_is_read_in_presentation_order(selection, chosen):
    assert qual_config.subtypes_of(selection) == chosen


def test_an_unknown_subtype_is_refused():
    with pytest.raises(ValueError, match="is not a subtype"):
        qual_config.subtypes_of(["validation"])


def test_every_built_in_check_is_of_a_subtype_and_those_that_point_at_geometry_are_topology():
    subtypes = {qual.name: qual.SUBTYPE for qual in registry.builtin()}
    assert set(subtypes.values()) <= set(qual_config.SUBTYPES)
    assert {name for name, subtype in subtypes.items() if subtype == "topology"} == {
        "defects",
        "interference",
        "tolerance-surfaces",
        "tolerance-edges",
        "printability",
    }
    assert subtypes["multibody"] == "sim"
    assert subtypes["cad"] == subtypes["manufacturability"] == "basic"


def test_a_run_of_one_subtype_selects_its_checks():
    quals = registry.builtin()
    assert [qual.name for qual in registry.select(quals, ["topology"])] == [
        "defects",
        "interference",
        "tolerance-surfaces",
        "tolerance-edges",
        "printability",
    ]
    assert [qual.name for qual in registry.select(quals, None, "print")] == ["printability", "print-time"]
    assert [qual.name for qual in registry.select(quals, None, "tolerance")] == [
        "tolerance-surfaces",
        "tolerance-edges",
    ]
    assert registry.select(quals, ["other"]) == []


def test_the_old_names_are_gone():
    """Qualification is all there is: no 'partcad.test' package and no 'Test' class to reach it by."""
    import importlib

    from partcad.qual import qualification

    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("partcad.test")
    assert not hasattr(qualification, "Test")


def test_an_entry_is_written_into_the_objects_qual_section(tmp_path):
    import yaml

    import partcad as pc

    (tmp_path / "partcad.yaml").write_text(
        "# kept as written\nparts:\n  bracket:\n    type: brep\n    path: bracket.brep\n"
    )
    project = pc.Context(str(tmp_path)).get_project("//")

    assert project.add_qual_config("part", "bracket", "topology", "tolerance-surfaces", {"minArea": 1.0})
    assert project.add_qual_config("part", "bracket", "other", "budgets", {"path": "lockwire:lockwire"})
    # Nowhere to write it: the file declares no such object.
    assert not project.add_qual_config("part", "absent", "other", "budgets", {"path": "lockwire:lockwire"})
    assert not project.add_qual_config("part", "bracket", "validation", "x", {})

    text = (tmp_path / "partcad.yaml").read_text()
    assert text.startswith("# kept as written")
    assert yaml.safe_load(text)["parts"]["bracket"]["qual"] == {
        "topology": {"tolerance-surfaces": {"minArea": 1.0}},
        "other": {"budgets": {"path": "lockwire:lockwire"}},
    }


_OLD_STANDS = "qual: {sim: {stands: {path: ':x', validation: 'a'}%s}}"
_OLDEST_STANDS = "simulate: {stands: {simulation: ':x', validation: 'a'}%s}"


@pytest.mark.parametrize("older", [_OLD_STANDS, _OLDEST_STANDS])
@pytest.mark.parametrize("subtype", ["multibody", "sim"])
def test_a_simulation_is_written_as_multibody_and_one_of_an_older_spelling_is_moved(tmp_path, older, subtype):
    import yaml

    import partcad as pc

    def written():
        return yaml.safe_load((tmp_path / "partcad.yaml").read_text())["parts"]["b"]

    def declared(more):
        (tmp_path / "partcad.yaml").write_text("parts:\n  b:\n    type: brep\n    path: b.brep\n    " + older % more)
        return pc.Context(str(tmp_path)).get_project("//")

    entry = {"implementation": ":y", "validation": "b"}
    # Refused where it is, whichever spelling it is in; and nothing is written.
    assert not declared("").add_qual_config("part", "b", subtype, "stands", entry)
    assert "multibody" not in written()
    # Moved: no twin, and no empty section left where it was.
    assert declared("").add_qual_config("part", "b", subtype, "stands", entry, replace=True)
    assert written() == {"type": "brep", "path": "b.brep", "multibody": {"stands": entry}}
    # And the others stay where they are.
    assert declared(", falls: {}").add_qual_config("part", "b", subtype, "stands", entry, replace=True)
    left = written()
    assert left["multibody"] == {"stands": entry}
    assert (left.get("simulate") or left["qual"]["sim"]) == {"falls": {}}


@pytest.mark.parametrize(
    "declaration, held",
    [
        ({}, True),
        ({"qual": {"basic": {"connectivity": {"requireAnchored": False}}}}, False),
        ({"qual": {"basic": {"connectivity": {"requireAnchored": True}}}}, True),
        # The old spelling, which the check still reads, and so does the editor.
        ({"connectivity": {"requireAnchored": False}}, False),
        # And what 'qual:' says wins over it, there as in the check.
        ({"connectivity": {"requireAnchored": False}, "qual": {"basic": {"connectivity": {}}}}, True),
    ],
)
def test_the_editor_reads_connectivity_where_the_check_does(declaration, held):
    from partcad_utils.lint_context import _held_to_connectivity

    assert _held_to_connectivity(declaration) is held
