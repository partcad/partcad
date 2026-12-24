#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""There is one table of the kinds of analysis, and every other list of them is it.

'partcad_utils.cae_kinds' is read by the core, the command line, the MCP server
and the linter. What cannot import it - the extension's TypeScript, the schema -
or keeps a list for a reason of its own is held to it here, so that a kind added
to the table is a kind added everywhere, and a place that was missed says so.
"""

import importlib
import json
import os
import re
import typing

import pytest

from partcad import cae, part_config_manufacturing
from partcad.qual import catalog, registry
from partcad_cli.click import engine
from partcad_client.mcp_server import server
from partcad_ide_client import protocol
from partcad_utils import cae_kinds, expression_sites, impl_params, user_config
from partcad_utils.assy_lint import PARTCAD_SCHEMA, get_schema, validate_source

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
MESSAGES_TS = os.path.join(ROOT, "ide", "vscode", "src", "webview", "messages.ts")


def _ts_table(name) -> dict:
    """An 'export const <name>: Record<...> = {key: ['a', 'b'], ...};' of 'messages.ts', each value a list or a word."""
    with open(MESSAGES_TS, encoding="utf-8") as f:
        block = re.search(r"export const %s[^=]*= \{(.*?)\n\}" % name, f.read(), re.S).group(1)
    return {
        key: tuple(re.findall(r"'([^']+)'", value)) if value.startswith("[") else value.strip("'")
        for key, value in re.findall(r"^\s*'?([\w-]+)'?: (\[.*?\]|'[^']*'),$", block, re.M | re.S)
    }


def test_every_python_list_of_the_kinds_is_the_table():
    names = cae_kinds.NAMES
    assert cae.ANALYSES == names
    assert impl_params.ANALYSES == names
    assert tuple(user_config.DEFAULT_CAE_IMPLEMENTATIONS) == names
    assert typing.get_args(server.Analysis) == names
    kind = typing.get_args(typing.get_args(typing.get_args(server.CaeKind)[0])[0])
    assert kind == cae_kinds.SUBJECTS
    assert {kind.name: kind.label for kind in cae_kinds.KINDS} == cae.LABELS
    # A part that is skipped keeps every analysis of it.
    assert set(names) <= set(part_config_manufacturing.SKIPPED_KEEPS)
    assert {steps[0] for steps in expression_sites.VALIDATION_SECTIONS} >= set(names) - {"warpage"}


def test_every_kind_is_a_command_a_check_and_a_page_of_the_catalog():
    checks = {test for name in ("basic", "topology", "sim") for test in registry.builtin_names(name)}
    for kind in cae_kinds.KINDS:
        assert importlib.import_module("partcad_cli.click.commands.cae.%s" % kind.name).cli
        assert kind.name in checks
        assert kind.name in catalog.TESTS
        assert importlib.import_module(kind.module)


def test_every_kind_has_the_option_that_says_who_runs_it():
    for kind in cae_kinds.KINDS:
        # Sent to the daemon with the rest of the caller's configuration.
        assert kind.option in user_config.OPTION_KEYS
        assert user_config.user_config.cae_implementation(kind.name)
    assert cae_kinds.BY_NAME["fea"].option == "caeFeaImplementation"


def test_every_kind_is_of_a_discipline_and_a_flow_of_the_study_its_fluid_is_in():
    assert tuple(dict.fromkeys(kind.discipline for kind in cae_kinds.KINDS)) == cae_kinds.DISCIPLINES
    tabs = [tab for kind in cae_kinds.KINDS for tab in kind.tabs]
    assert len(set(tabs)) == len(tabs)
    # Every domain there is, of one study each.
    domains = [domain for study in cae_kinds.BY_NAME["cfd"].studies for domain in study.domains]
    assert sorted(domains) == sorted(cae.DOMAINS)
    assert cae_kinds.title("cfd", "around") == "External CFD"
    assert cae_kinds.title("cfd", "inside") == cae_kinds.title("cfd", "self") == "Internal CFD"
    # Of no scenario it is what the kind is called, and of one whose domain is none it is the first.
    assert cae_kinds.title("cfd") == "CFD" and cae_kinds.title("cfd", "arround") == "Internal CFD"
    assert cae_kinds.title("fea") == "Static FEA" and cae_kinds.title("multibody") == "Multibody"
    scenario = cae.Scenario("cfd", "gale", {"domain": "around"})
    assert scenario.to_dict()["domain"] == "around" and scenario.said == "External CFD scenario 'gale'"
    assert cae.Scenario("cfd", "pipe", {}).domain == "self"
    assert cae.Scenario("fea", "held", {"domain": "around"}).domain is None


def test_the_extension_s_tables_are_the_same():
    assert _ts_table("ANALYSIS_SUBJECTS") == {kind.name: kind.subjects for kind in cae_kinds.KINDS}
    assert _ts_table("ANALYSIS_ON") == {tab: kind.name for kind in cae_kinds.KINDS for tab in kind.tabs}
    studies = [(kind, tab, study) for kind in cae_kinds.KINDS for tab, study in zip(kind.tabs, kind.studies or (None,))]
    assert _ts_table("STUDY_DOMAINS") == {
        tab: study.domains for _kind, tab, study in studies if study and study.domains
    }
    assert _ts_table("STUDY_TITLES") == {tab: study.title if study else kind.label for kind, tab, study in studies}
    labels = {discipline.tab: discipline.label for discipline in cae_kinds.DISCIPLINES}
    labels.update({tab: study.label for _kind, tab, study in studies if study})
    assert _ts_table("ANALYSIS_TAB_LABELS") == labels
    offered = _ts_table("CAE_IMPLEMENTATIONS")
    # The engines are a list of their own there, which the Multibody tab reads too.
    with open(MESSAGES_TS, encoding="utf-8") as f:
        source = f.read()
    assert "    multibody: SIMULATION_PLUGINS,\n" in source
    offered["multibody"] = tuple(
        re.findall(r"'([^']+)'", re.search(r"export const SIMULATION_PLUGINS = \[(.*?)\];", source, re.S).group(1))
    )
    # The default is what the field over the model has first.
    assert {name: listed[0] for name, listed in offered.items()} == {k.name: k.implementation for k in cae_kinds.KINDS}


def test_the_viewer_s_tabs_are_the_table_s():
    assert protocol.VIEWER_TABS["analysis"] == tuple(discipline.tab for discipline in cae_kinds.DISCIPLINES)
    studies = {
        discipline.tab: tuple(
            tab for kind in cae_kinds.KINDS if kind.discipline is discipline and kind.studies for tab in kind.tabs
        )
        for discipline in cae_kinds.DISCIPLINES
    }
    assert protocol.VIEWER_STUDIES == {tab: listed for tab, listed in studies.items() if listed}
    assert _ts_table("STUDY_TABS") == protocol.VIEWER_STUDIES
    # 'warpage' has no scenarios to select one of.
    assert "analysis-warpage" not in protocol.SCENARIO_TABS
    assert set(protocol.SCENARIO_TABS) - {"qualification-multibody"} == {
        tab for kind in cae_kinds.KINDS if kind.name != "warpage" for tab in (kind.discipline.tab, *kind.tabs)
    }


def test_the_table_of_the_documentation_is_the_table():
    path = os.path.join(ROOT, "docs", "source", "digital_thread", "lifecycle", "analysis.rst")
    with open(path, encoding="utf-8") as f:
        block = re.search(r"  \* - Tab\n    - Study\n(.*?)\n\n(?=\S)", f.read(), re.S).group(1)
    rows = [
        tuple(cell.strip() for cell in re.split(r"\n    -", "\n    -" + row)[1:])
        for row in re.split(r"\n  \* -", block)[1:]
    ]
    expected = []
    for kind in cae_kinds.KINDS:
        for study in kind.studies or (None,):
            where = ", ``domain: %s``" % "`` or ``".join(study.domains) if study and study.domains else ""
            expected.append(
                (
                    kind.discipline.label,
                    # A study of a discipline of its own is no choice, and is not on a strip.
                    study.label if study else "",
                    "``%s:``%s (``pc cae %s``)" % (kind.name, where, kind.name),
                    cae_kinds.subjects_text(kind.name),
                )
            )
    assert rows == expected


# A declaration of each section of an object, and of a plugin's type of each.
_DECLARED = {
    "part": ("parts", ("step", ":custom")),
    "assembly": ("assemblies", ("assy", ":custom")),
    "scene": ("scenes", ("assy", ":custom")),
    "sketch": ("sketches", ("svg", ":custom")),
}


@pytest.mark.parametrize("subject", list(_DECLARED))
@pytest.mark.parametrize("name", cae_kinds.NAMES)
def test_the_schema_takes_a_section_on_what_its_kind_is_asked_of_and_on_nothing_else(subject, name):
    """'pc lint' and the editor say what PartCAD does: a structural analysis is a part's, a flow an assembly's too."""
    section, types = _DECLARED[subject]
    conditions = {"temperature": {"m3": 20}} if name == "thermal" else {"fix": ["m3"]}
    stated = {
        "warpage": {"params": {}},
        "cfd": {"flows": {"domain": "around"}},
        "multibody": {"stands": {"validation": "after"}},
    }.get(name, {"held": conditions})
    for declared in types:
        document = {section: {"thing": {"type": declared, name: stated}}}
        found = validate_source(json.dumps(document), get_schema(PARTCAD_SCHEMA))
        # A plugin's type of a part may take whatever the plugin reads.
        if cae_kinds.takes(name, subject) or (subject == "part" and declared == ":custom"):
            assert not found, [d.message for d in found]
        else:
            assert len(found) == 1, [d.message for d in found]
            assert "is a part's" in found[0].message or "asked of a part" in found[0].message


def test_what_a_kind_is_asked_of_is_said_one_way():
    assert cae_kinds.not_asked_of("fea", "assembly") == (
        "only a part is analysed by FEA; an assembly is analysed part by part"
    )
    assert cae_kinds.not_asked_of("cfd", "scene") == "only a part or an assembly is analysed by CFD"
    assert cae_kinds.of_subject("assembly") == ("cfd", "multibody")
    assert engine.cae_request(None, None, None, "cfd", "chair", assembly=True)["kind"] == "assembly"
    assert "kind" not in engine.cae_request(None, None, None, "cfd", "chair")
