#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The schema of a record's render types: what 'cae: render:', a scenario's and a 'qual: sim:' entry's 'render:' take.

Found in the review of stage 4: a nested render type took 'from: x', 'legend: maybe'
and 'size: 12' - the schema typed none of a record's fields of one run.
"""

import os
import sys

import jsonschema
import pytest

import partcad
from partcad.lint.all import get_partcad_schema

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "builtin", "render"))
import render_raster  # noqa: E402


def _errors(document):
    return list(jsonschema.Draft7Validator(get_partcad_schema()).iter_errors(document))


def _places(render):
    """A record's render type at every place one is written."""
    return [
        {"cae": {"render": render}},
        {"cae": {"fea": {"path": "solve.py", "render": render}}},
        {"simulation": {"render": render}},
        {"parts": {"p": {"type": "step", "path": "p.step", "fea": {"loaded": {"render": render}}}}},
        {
            "parts": {
                "p": {"type": "step", "path": "p.step", "qual": {"sim": {"rests": {"path": ":m", "render": render}}}}
            }
        },
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {"png": {"from": "x"}},
        {"png": {"legend": "maybe"}},
        {"png": {"size": 12}},
        {"png": {"size": "12"}},
        {"webm": {"to": -1}},
        {"png": {"at": "middle"}},
        {"png": {"at": True}},
        {"jpeg": {"quality": 101}},
        {"png": {"background": "red-ish"}},
        {"png": {"size": [100]}},
    ],
)
def test_a_record_s_render_type_refuses_a_field_it_cannot_read(bad):
    for document in _places(bad):
        assert _errors(document), document


@pytest.mark.parametrize(
    "good",
    [
        {"png": {"legend": False, "size": "640x480", "at": "after", "background": "#102030"}},
        {"webm": {"from": 2, "to": 8.5, "size": "1080p", "fps": 25}},
        {"png": {"at": 1.5, "size": [320, 240], "quality": 90}},
        {"png": None},
        {"mine": {"path": "mine.py", "anything": {"of": "its own"}}},
    ],
)
def test_a_record_s_render_type_takes_what_it_reads(good):
    for document in _places(good):
        assert not _errors(document), (document, [e.message for e in _errors(document)])


def test_every_size_a_picture_names_is_one_the_schema_takes():
    for name in render_raster.SIZES:
        assert not _errors({"cae": {"render": {"png": {"size": name}}}}), name
