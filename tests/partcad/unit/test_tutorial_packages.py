#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The packages of the tutorials: each is what the schema takes, and says of everything slow in it that it is."""

import json
import os
import re

import jsonschema
import pytest
import yaml

import partcad_utils
from partcad import cae
from partcad_utils import cae_kinds

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
EXAMPLES = os.path.join(ROOT, "examples")
PACKAGES = ["wind_garden_chair", "wind_carport", "drag_van", "quadcopter_frame", "glider", "boat_and_submersible"]
PACKAGES = [each for each in PACKAGES if os.path.isdir(os.path.join(EXAMPLES, each))]
# What takes hours, or is not released with what these ask of it, so that nothing recursive may ask it.
SLOW = ("cae/openfoam:", "simulate/mujoco:", "capytaine:")


@pytest.mark.parametrize("package", PACKAGES)
def test_a_tutorial_s_package_is_one_the_schema_takes_and_says_what_is_slow(package):
    with open(os.path.join(EXAMPLES, package, "partcad.yaml"), encoding="utf-8") as f:
        document = yaml.safe_load(f)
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
                for scenario in cae.declared(kind, config[kind], "part" if section == "parts" else "assembly"):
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
