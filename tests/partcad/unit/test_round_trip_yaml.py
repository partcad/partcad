#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The YAML a 'partcad.yaml' is edited with ('partcad.round_trip_yaml'): a null is written back as it was spelled."""

import io

from partcad import round_trip_yaml

READ = """\
parts:
  stand:
    cae:
      fea:
        max_displacement: null   # strength first
        a: ~
        b:
        c: Null
        d: 1
    list:
      - null
      - ~
      - 3
    flow: {a: null, b: ~}
"""


def _written(edit=None) -> str:
    yaml = round_trip_yaml.editor(width=4096)
    config = yaml.load(READ)
    if edit is not None:
        edit(config)
    out = io.StringIO()
    yaml.dump(config, out)
    return out.getvalue()


def test_every_null_is_written_back_as_it_was_spelled():
    written = _written()
    assert "max_displacement: null   # strength first\n" in written
    assert "a: ~\n" in written and "c: Null\n" in written
    # Nothing stays nothing.
    assert "        b:\n" in written
    assert "- null\n" in written and "- ~\n" in written
    assert "flow: {a: null, b: ~}" in written


def test_a_null_an_edit_writes_is_spelled_null():
    def edit(config):
        fea = config["parts"]["stand"]["cae"]["fea"]
        fea["d"] = None
        fea["added"] = None
        config["parts"]["stand"]["plain"] = {"x": None}

    written = _written(edit)
    assert "d: null\n" in written and "added: null\n" in written and "x: null\n" in written


def test_the_document_holds_none_again_once_written():
    yaml = round_trip_yaml.editor()
    config = yaml.load(READ)
    yaml.dump(config, io.StringIO())
    fea = config["parts"]["stand"]["cae"]["fea"]
    assert fea["max_displacement"] is None and fea["a"] is None and fea["c"] is None
    assert config["parts"]["stand"]["list"][0] is None


def test_any_other_yaml_in_the_process_is_left_as_ruamel_writes_it():
    import ruamel.yaml

    round_trip_yaml.editor()
    plain = ruamel.yaml.YAML()
    out = io.StringIO()
    plain.dump(plain.load("a: ~\n"), out)
    assert out.getvalue() == "a:\n"


def test_a_stream_and_bytes_are_read_as_text():
    yaml = round_trip_yaml.editor()
    assert yaml.load(io.StringIO("a: ~\n")) == {"a": None}
    out = io.StringIO()
    yaml.dump(yaml.load(b"a: ~\n"), out)
    assert out.getvalue() == "a: ~\n"
