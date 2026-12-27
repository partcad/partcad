#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The packages of the tutorials: each is what the schema takes, and says of everything slow in it that it is."""

import json
import os
import re
import types

import jsonschema
import pytest
import yaml

import partcad
import partcad_utils
from partcad import cae
from partcad_utils import cae_kinds, config_template, template_render

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
EXAMPLES = os.path.join(ROOT, "examples")
PACKAGES = ["wind_garden_chair", "wind_carport", "drag_van", "quadcopter_frame", "glider", "boat_and_submersible"]
PACKAGES = [each for each in PACKAGES if os.path.isdir(os.path.join(EXAMPLES, each))]
# What takes hours, or is not released with what these ask of it, so that nothing recursive may ask it.
SLOW = ("cae/openfoam:", "simulate/mujoco:", "capytaine:")


def declared(package):
    """What the 'partcad.yaml' of a tutorial's package declares: rendered first, since it is a template."""
    with open(os.path.join(EXAMPLES, package, "partcad.yaml"), encoding="utf-8") as f:
        text = f.read()
    return yaml.safe_load(template_render.render_plain(text, config_template.render_context("", partcad.__version__)))


@pytest.mark.parametrize("package", PACKAGES)
def test_a_tutorial_s_package_is_one_the_schema_takes_and_says_what_is_slow(package):
    document = declared(package)
    with open(os.path.join(os.path.dirname(partcad_utils.__file__), "schema", "partcad.json"), encoding="utf-8") as f:
        schema = json.load(f)
    problems = [each.message for each in jsonschema.Draft7Validator(schema).iter_errors(document)]
    assert problems == []
    found = []
    for section in ("parts", "assemblies"):
        for name, config in (document.get(section) or {}).items():
            for kind in cae_kinds.BY_NAME:
                if kind == cae.WARPAGE or kind not in config:
                    continue
                shape = types.SimpleNamespace(
                    config=config, kind="part" if section == "parts" else "assembly", project_name="", name=name
                )
                for scenario in cae.of_shape(shape, kind):
                    found.append(scenario)
                    # Reads, but for the numbers another has yet to work out.
                    scenario.conditions()
                    slow = any(each in str(scenario.implementation) for each in SLOW)
                    borrowed = "'from':" in str(scenario.config)
                    if slow or borrowed:
                        assert scenario.timeout is not None, "%s: %s says nothing of being slow" % (
                            name,
                            scenario.label,
                        )
    assert found


@pytest.mark.parametrize("package", PACKAGES)
def test_what_a_tutorial_s_analyses_write_is_not_checked_in(package):
    """A solver's model is that machine's: checked in, it changes with the next run, which fails 'Examples (PartCAD)'."""
    folder = os.path.join(EXAMPLES, package)
    document = declared(package)
    with open(os.path.join(folder, ".gitignore"), encoding="utf-8") as f:
        ignored = set(f.read().split("\n"))
    asked = {
        kind
        for section in ("parts", "assemblies")
        for config in (document.get(section) or {}).values()
        for kind in cae_kinds.BY_NAME
        if kind in config and kind != cae.MULTIBODY
    }
    assert asked and {"*.%s.*.glb" % kind for kind in asked} <= ignored


def test_every_tutorial_shows_the_package_there_is():
    """What a page includes of a package begins and ends where the page says it does."""
    pages = os.path.join(ROOT, "docs", "source", "tutorials")
    for page in sorted(os.listdir(pages)):
        with open(os.path.join(pages, page), encoding="utf-8") as f:
            text = f.read()
        for path, options in re.findall(r"^\.\. literalinclude:: (\S+)\n((?:  +:.*\n)*)", text, re.M):
            with open(os.path.normpath(os.path.join(pages, path)), encoding="utf-8") as f:
                included = f.read()
            for option in ("start-at", "end-before"):
                for wanted in re.findall(r":%s: (.*)" % option, options):
                    assert wanted in included, "%s: '%s' is not in %s" % (page, wanted, path)


def test_what_the_index_does_not_pin_yet_is_listed_and_nothing_is_taken_from_the_incubator():
    """What is to be changed once those are released is in the record (section 13.1), all of it and nothing else."""
    with open(os.path.join(ROOT, "docs", "design", "analysis-framework.md"), encoding="utf-8") as f:
        record = f.read()
    section = record.split("### 13.1 Before this is released", 1)[1].split("\n## ", 1)[0]
    listed = {each for each in re.findall(r"`([\w./-]+\.(?:rst|yaml|md))`", section) if "/" in each}
    # Three packages moved out of 'incubator/' into repositories of their own (D18), and are nowhere else any more.
    moved = re.compile(r"incubator/partcad-cae-(?:screening|aerosandbox|capytaine)")
    # On a branch of its own, or on the 'main' of a repository the index pins an older revision of.
    waiting = re.compile(
        r"claude/analysis-framework|branch of its (?:package|repository)"
        r"|`main`+ of (?:its package|`+partcad/partcad-sim-mujoco)"
    )
    naming = set()
    gone = set()
    for top in ("docs/source/tutorials", "docs/source/digital_thread", "examples", "ai-agents/common/skills"):
        for folder, _folders, files in os.walk(os.path.join(ROOT, *top.split("/"))):
            for name in files:
                path = os.path.join(folder, name)
                relative = os.path.relpath(path, ROOT).replace(os.sep, "/")
                if not name.endswith((".rst", ".yaml", ".md")) or relative.startswith("examples/partcad-"):
                    continue
                if name == "README.md" and "feature_cae_flow" not in relative:
                    continue
                with open(path, encoding="utf-8") as f:
                    text = " ".join(f.read().split())
                if moved.search(text):
                    gone.add(relative)
                if waiting.search(text) and re.search(r"cae|mujoco|screening|bluff", text):
                    naming.add(relative)
    assert gone == set()
    assert naming - listed == set()
    assert {each for each in listed if each not in naming and not each.startswith("tests/")} == set()
