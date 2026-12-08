#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Writing a declaration anew without losing how the rest of it was written ('partcad.yaml_edit').

First the edit itself, on documents read the way PartCAD reads one to write it
back; then 'Project.replace_object_declaration', which a conversion writes with,
and the conversions themselves: a part, a sketch, an alias that points at a part
of another kind of product.
"""

import io

import pytest
import ruamel.yaml

import partcad as pc
from partcad import yaml_edit

DOCUMENT = """# The package.
parts:
  # Before cube.
  cube:
    # A box.
    type: cadquery   # the script
    # The size.
    parameters:
      width:   # how wide
        type: int
        default: 10
      # Trailing in params.
    # Before source.
    source: x
    desc: 'A box'   # what it is
    # Before ball.

  # Before ball 2.
  ball:
    type: cadquery
"""


def _yaml():
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096
    return yaml


def _updated(new, document=DOCUMENT):
    yaml = _yaml()
    config = yaml.load(document)
    yaml_edit.update(config["parts"]["cube"], new)
    written = io.StringIO()
    yaml.dump(config, written)
    return written.getvalue()


# --- The edit ----------------------------------------------------------------


def test_what_says_the_same_stays_as_written():
    new = {
        "type": "cadquery",
        "parameters": {"width": {"type": "int", "default": 10}},
        "source": "x",
        "desc": "A box",
    }
    assert _updated(new) == DOCUMENT


def test_a_changed_value_keeps_the_comment_on_its_line_and_the_ones_before_it():
    written = _updated({"type": "step", "parameters": {"width": {"type": "int", "default": 10}}, "source": "x"})
    assert "    # A box.\n    type: step       # the script\n    # The size.\n" in written


def test_a_new_key_goes_after_the_others_and_the_comments_before_the_next_declaration_stay_before_it():
    written = _updated(
        {
            "type": "cadquery",
            "parameters": {"width": {"type": "int", "default": 10}},
            "source": "x",
            "desc": "A box",
            "path": "cube.step",
        }
    )
    assert (
        "    desc: 'A box'   # what it is\n    path: cube.step\n    # Before ball.\n\n  # Before ball 2.\n" in written
    )


def test_a_deleted_key_takes_its_own_comments_with_it_and_leaves_the_others():
    written = _updated({"type": "step", "desc": "A box"})
    # The comment before 'parameters', the one inside it, and the one before
    # 'source' were theirs; the ones before 'ball' are ball's.
    for gone in ("# The size.", "# how wide", "# Trailing in params.", "# Before source."):
        assert gone not in written, gone
    for kept in ("# The package.", "# Before cube.", "# A box.", "# the script", "# what it is", "# Before ball."):
        assert kept in written, kept
    assert written.endswith(
        "    desc: 'A box'   # what it is\n    # Before ball.\n\n  # Before ball 2.\n  ball:\n    type: cadquery\n"
    )


def test_the_last_key_deleted_hands_on_what_follows_it():
    written = _updated({"type": "cadquery", "parameters": {"width": {"type": "int", "default": 10}}})
    assert "      # Trailing in params.\n    # Before ball.\n\n  # Before ball 2.\n  ball:" in written


def test_a_nested_mapping_is_changed_key_by_key():
    written = _updated(
        {
            "type": "cadquery",
            "parameters": {"width": {"type": "int", "default": 40}},
            "source": "x",
            "desc": "A box",
        }
    )
    assert "      width:   # how wide\n        type: int\n        default: 40\n      # Trailing in params.\n" in written


def test_a_mapping_replaced_by_a_value_loses_what_was_inside_it_only():
    written = _updated({"type": "cadquery", "parameters": {"width": 40}, "source": "x", "desc": "A box"})
    assert "      width: 40 # how wide\n      # Trailing in params.\n    # Before source.\n    source: x\n" in written


QUALIFICATION = """qual:
  test:
    first:  # the first check
      # About the setting.
      x: 1
    # The second check.
    second:
      y: 2
    last:
      z: 3
  # After the checks.
  other: 1
"""


@pytest.mark.parametrize("name", ["first", "last"])
def test_a_mapping_left_empty_is_written_on_its_key_line_and_what_followed_it_follows_it(name):
    """'pc add qual' replacing a check's settings with none: '{}', and the comment before the next item kept."""
    yaml = _yaml()
    config = yaml.load(QUALIFICATION)
    yaml_edit.replace_entry(config["qual"]["test"], name, {})
    written = io.StringIO()
    yaml.dump(config, written)
    written = written.getvalue()
    assert yaml.load(written)["qual"]["test"][name] == {}
    assert "    # The second check.\n    second:\n" in written
    assert "  # After the checks.\n  other: 1\n" in written
    if name == "first":
        # The comment before its setting went with the setting.
        assert "# About the setting." not in written
        assert "    first: {} # the first check\n    # The second check.\n" in written
    else:
        assert "    last: {}\n  # After the checks.\n" in written


def _replaced(document, name, entry):
    yaml = _yaml()
    config = yaml.load(document)
    yaml_edit.replace_entry(config["parts"], name, entry)
    written = io.StringIO()
    yaml.dump(config, written)
    return yaml.load(written.getvalue())["parts"], written.getvalue()


def test_a_declaration_an_alias_shares_is_written_anew_and_the_alias_keeps_what_it_said():
    parts, _ = _replaced(
        "parts:\n  a: &shared\n    type: step\n    path: a.step\n  b: *shared\n",
        "a",
        {"type": "stl", "path": "a.stl"},
    )
    assert dict(parts["a"]) == {"type": "stl", "path": "a.stl"}
    assert dict(parts["b"]) == {"type": "step", "path": "a.step"}


def test_a_value_an_alias_shares_is_written_anew_at_any_depth():
    parts, _ = _replaced(
        "parts:\n  a:\n    type: cadquery\n    parameters: &sizes\n      width: 10\n"
        "  b:\n    type: cadquery\n    parameters: *sizes\n",
        "a",
        {"type": "cadquery", "parameters": {"width": 20}},
    )
    assert dict(parts["a"]["parameters"]) == {"width": 20}
    assert dict(parts["b"]["parameters"]) == {"width": 10}


def test_a_key_a_merge_gives_is_gone_once_the_declaration_no_longer_says_it():
    """A DXF sketch '<<: {scale: 2}' converted to an SVG drawn at that scale: 'scale' is not applied twice."""
    parts, written = _replaced(
        "parts:\n  s:\n    <<: {scale: 2}\n    type: dxf\n    path: s.dxf\n",
        "s",
        {"type": "svg", "path": "s.svg"},
    )
    assert dict(parts["s"]) == {"type": "svg", "path": "s.svg"}
    assert "<<" not in written


def test_a_key_a_merge_gives_is_overridden_in_place():
    parts, written = _replaced(
        "parts:\n  base: &base\n    type: step\n    desc: a part\n  s:\n    <<: *base\n    path: s.step  # here\n",
        "s",
        {"type": "stl", "desc": "a part", "path": "s.stl"},
    )
    assert dict(parts["s"]) == {"type": "stl", "desc": "a part", "path": "s.stl"}
    assert dict(parts["base"]) == {"type": "step", "desc": "a part"}
    assert "<<: *base" in written and "# here" in written


def test_an_update_in_place_refuses_to_pretend_it_took_a_merged_key_away():
    config = _yaml().load("s:\n  <<: {scale: 2}\n  type: dxf\n")
    with pytest.raises(ValueError, match="scale"):
        yaml_edit.update(config["s"], {"type": "svg"})


def test_a_boolean_is_not_the_number_it_compares_equal_to():
    assert not yaml_edit.equal(True, 1)
    assert not yaml_edit.equal({"a": [1, False]}, {"a": [1, 0]})
    assert yaml_edit.equal({"a": [1, False]}, {"a": [1.0, False]})


def test_a_short_form_declaration_is_replaced_and_a_new_one_added():
    yaml = _yaml()
    config = yaml.load("parts:\n  # Short.\n  a: //other:a\n  b:\n    type: step\n")
    yaml_edit.replace_entry(config["parts"], "a", {"type": "step"})
    yaml_edit.replace_entry(config["parts"], "c", {"type": "stl"})
    written = io.StringIO()
    yaml.dump(config, written)
    assert written.getvalue() == "parts:\n  # Short.\n  a:\n    type: step\n  b:\n    type: step\n  c:\n    type: stl\n"


# --- Through a package ---------------------------------------------------------


def _package(tmp_path, text):
    (tmp_path / "partcad.yaml").write_text(text)
    return pc.Context(str(tmp_path)).get_project("//")


def test_a_declaration_written_from_a_normalized_one_says_only_what_it_said(tmp_path):
    text = "parts:\n  cube:\n    type: cadquery  # the script\n    parameters:\n      width: 10  # mm\n"
    project = _package(tmp_path, text)
    normalized = project.get_part_config("cube")
    assert normalized["manufacturable"] is True and normalized["parameters"]["width"]["type"] == "int"

    project.replace_object_declaration("part", "cube", {**normalized, "type": "step", "path": "cube.step"})

    assert (tmp_path / "partcad.yaml").read_text() == (
        "parts:\n  cube:\n    type: step      # the script\n    parameters:\n      width: 10  # mm\n"
        "    path: cube.step\n"
    )


def test_what_the_package_does_not_default_to_is_written(tmp_path):
    project = _package(tmp_path, "manufacturable: false\nparts:\n  cube:\n    type: cadquery\n")
    project.replace_object_declaration("part", "cube", {"type": "step", "manufacturable": True})
    assert "    manufacturable: true\n" in (tmp_path / "partcad.yaml").read_text()


def test_what_the_declaration_stated_stays_stated(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n    manufacturable: true\n")
    project.replace_object_declaration("part", "cube", {"type": "step", "manufacturable": True})
    assert (tmp_path / "partcad.yaml").read_text() == "parts:\n  cube:\n    type: step\n    manufacturable: true\n"


def test_a_template_is_not_written_into(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n    desc: '{{ 1 }}'\n")
    with pytest.raises(ValueError, match="Jinja2 template"):
        project.replace_object_declaration("part", "cube", {"type": "step"})


def test_a_declaration_shared_through_an_anchor_is_not_written(tmp_path):
    text = "parts:\n  cube: &shared\n    type: cadquery\n  copy: *shared\n"
    project = _package(tmp_path, text)
    with pytest.raises(ValueError, match="anchor"):
        project.replace_object_declaration("part", "cube", {"type": "step"})
    assert (tmp_path / "partcad.yaml").read_text() == text


def test_a_failure_puts_the_file_back(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            project.replace_object_declaration("part", "cube", {"type": "step"})
            raise RuntimeError("the render failed")
    assert (tmp_path / "partcad.yaml").read_text() == "parts:\n  cube:\n    type: cadquery\n"


def test_a_failure_before_anything_is_written_leaves_a_change_saved_meanwhile(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    saved = "parts:\n  cube:\n    type: cadquery\n  ball:\n    type: cadquery\n"
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            # Saved from an editor while the conversion rendered.
            (tmp_path / "partcad.yaml").write_text(saved)
            raise RuntimeError("the render failed")
    assert (tmp_path / "partcad.yaml").read_text() == saved


def test_a_failure_after_a_change_saved_over_what_it_wrote_leaves_the_change(tmp_path, caplog):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    saved = "parts:\n  cube:\n    type: step\n  ball:\n    type: cadquery\n"
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            project.replace_object_declaration("part", "cube", {"type": "step"})
            (tmp_path / "partcad.yaml").write_text(saved)
            raise RuntimeError("the render failed")
    assert (tmp_path / "partcad.yaml").read_text() == saved
    assert "is left as it is" in caplog.text


def test_a_failure_after_a_change_saved_before_it_first_wrote_leaves_the_change(tmp_path, caplog):
    """Saved before the conversion's first write, the change is in what it wrote.

    So the file is the conversion's last write, and putting back the file as
    it was before the conversion would lose the change with it.
    """
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            (tmp_path / "partcad.yaml").write_text("parts:\n  cube:\n    type: cadquery\n  ball:\n    type: cadquery\n")
            project.replace_object_declaration("part", "cube", {"type": "step"})
            raise RuntimeError("the render failed")
    assert (tmp_path / "partcad.yaml").read_text() == "parts:\n  cube:\n    type: step\n  ball:\n    type: cadquery\n"
    assert "is left as it is" in caplog.text


def test_a_failure_after_a_change_saved_between_its_writes_leaves_the_change(tmp_path, caplog):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            project.replace_object_declaration("part", "cube", {"type": "stl"})
            (tmp_path / "partcad.yaml").write_text("parts:\n  cube:\n    type: stl\n  ball:\n    type: cadquery\n")
            project.replace_object_declaration("part", "cube", {"type": "step"})
            raise RuntimeError("the render failed")
    assert (tmp_path / "partcad.yaml").read_text() == "parts:\n  cube:\n    type: step\n  ball:\n    type: cadquery\n"
    assert "is left as it is" in caplog.text


def test_a_change_saved_as_the_file_is_put_back_is_left(tmp_path, monkeypatch, caplog):
    """Saved after the restore looked at the file and before it replaced it: the file is read once more first."""
    import shutil

    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    saved = "parts:\n  cube:\n    type: step\n  ball:\n    type: cadquery\n"
    copymode = shutil.copymode

    def saving_meanwhile(source, destination, **kwargs):
        # The restore writes the file it puts back beside it, then replaces:
        # an editor saving in between is a save the restore must not replace.
        if failed:
            (tmp_path / "partcad.yaml").write_text(saved)
        return copymode(source, destination, **kwargs)

    failed = False
    monkeypatch.setattr(shutil, "copymode", saving_meanwhile)
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            project.replace_object_declaration("part", "cube", {"type": "step"})
            failed = True
            raise RuntimeError("the render failed")
    assert (tmp_path / "partcad.yaml").read_text() == saved
    assert "is left as it is" in caplog.text
    assert not list(tmp_path.glob("partcad.yaml.*.tmp"))


def test_a_failure_after_several_writes_of_its_own_puts_the_file_back(tmp_path):
    """An alias is made a copy first, then converted: two writes, each over the one before, and both taken back."""
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            project.replace_object_declaration("part", "cube", {"type": "stl"})
            project.replace_object_declaration("part", "cube", {"type": "step"})
            raise RuntimeError("the render failed")
    assert (tmp_path / "partcad.yaml").read_text() == "parts:\n  cube:\n    type: cadquery\n"


def test_a_failure_with_the_file_gone_meanwhile_leaves_it_gone(tmp_path, caplog):
    """Deleted while the conversion ran: nothing is put back in its place, and the warning says why."""
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            project.replace_object_declaration("part", "cube", {"type": "step"})
            (tmp_path / "partcad.yaml").unlink()
            raise RuntimeError("the render failed")
    assert not (tmp_path / "partcad.yaml").exists()
    assert "is left as it is" in caplog.text


def test_a_failure_where_there_was_no_file_to_begin_with_puts_nothing_back(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    (tmp_path / "partcad.yaml").unlink()
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            raise RuntimeError("the render failed")
    assert not (tmp_path / "partcad.yaml").exists()


def test_a_write_under_the_guard_over_a_file_gone_meanwhile_overtakes_it(tmp_path):
    """What a write replaced, which the guard has to have known: no file at all is not what it knew."""
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    with pytest.raises(RuntimeError):
        with project.restored_on_failure():
            config, yaml = project._load_to_edit("the part 'cube'")
            (tmp_path / "partcad.yaml").unlink()
            project._write_edited(config, yaml)
            raise RuntimeError("the render failed")
    # Written by the conversion over nothing: left, rather than put back as it was.
    assert (tmp_path / "partcad.yaml").read_text() == "parts:\n  cube:\n    type: cadquery\n"


def test_a_restore_over_a_file_gone_meanwhile_writes_nothing(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    (tmp_path / "partcad.yaml").unlink()
    assert not project._write_edited(None, None, "parts: {}\n", "parts:\n  cube:\n    type: cadquery\n")
    assert not (tmp_path / "partcad.yaml").exists()
    assert not list(tmp_path.glob("partcad.yaml.*.tmp"))


def test_updating_a_part_that_is_not_declared_writes_nothing(tmp_path):
    text = "parts:\n  cube:\n    type: cadquery  # the script\n"
    project = _package(tmp_path, text)
    project.update_part_config("ball", {"type": "step"})
    assert (tmp_path / "partcad.yaml").read_text() == text


def test_updating_a_part_with_none_deletes_the_key_and_keeps_the_rest(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery  # the script\n    desc: a cube\n")
    project.update_part_config("cube", {"desc": None, "absent": None})
    assert (tmp_path / "partcad.yaml").read_text() == "parts:\n  cube:\n    type: cadquery  # the script\n"


def test_only_manufacturable_has_a_declared_default(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    assert project.declared_default("part", "desc") is None
    assert project.declared_default("scene", "manufacturable") is False


def test_an_offset_is_written_on_one_line(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    project.replace_object_declaration("part", "cube", {"type": "step", "offset": [1, 2, 3]})
    assert "offset: [1, 2, 3]" in (tmp_path / "partcad.yaml").read_text()


def test_a_kind_with_no_section_has_no_declaration_to_write(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery\n")
    with pytest.raises(ValueError, match="no declaration of its own"):
        project.replace_object_declaration("package", "cube", {"type": "step"})


def test_a_declaration_of_a_kind_the_package_has_none_of_yet_adds_its_section(tmp_path):
    project = _package(tmp_path, "parts:\n  cube:\n    type: cadquery  # the script\n")
    project.replace_object_declaration("sketch", "outline", {"type": "dxf"})
    text = (tmp_path / "partcad.yaml").read_text()
    assert text.startswith("parts:\n  cube:\n    type: cadquery  # the script\n")
    assert "sketches:\n  outline:\n    type: dxf\n" in text


# --- Conversions keep whether the object is a product -----------------------------


STL = """solid cube
facet normal 0 0 -1
outer loop
vertex 0 0 0
vertex 0 1 0
vertex 1 0 0
endloop
endfacet
endsolid cube
"""


def test_an_alias_converted_stays_as_manufacturable_as_it_was(tmp_path):
    """It used to become what the part it points at is: 'manufacturable: true' from the base's package."""
    from partcad.actions.part.convert import convert_part_action

    (tmp_path / "cube.stl").write_text(STL)
    text = (
        "parts:\n"
        "  cube:\n    type: stl\n"
        "  # Not a product.\n"
        "  copy:\n    type: alias  # for now\n    source: :cube\n    manufacturable: false\n"
    )
    project = _package(tmp_path, text)
    convert_part_action(project, "copy")
    written = (tmp_path / "partcad.yaml").read_text()
    assert "  # Not a product.\n  copy:\n    type: stl    # for now\n    manufacturable: false\n" in written
    assert "source" not in written


def test_a_sketch_converted_keeps_what_it_says_of_itself(tmp_path):
    """It used to be written as 'type', 'path' and 'manufacturable: true', whatever it was."""
    from partcad.actions.sketch.convert import converted_declaration

    own = {"type": "dxf", "units": "mm", "desc": "An outline", "manufacturable": False, "name": "outline"}
    assert converted_declaration(own, "svg", "outline.svg", False) == {
        "type": "svg",
        "path": "outline.svg",
        "desc": "An outline",
        "manufacturable": False,
    }
