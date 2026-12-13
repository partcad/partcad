#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A parameter's 'default' is what its package declares; its 'value' is what the object is built with.

The value starts as the default, and whatever gives the parameter another one
-- a reference ('block;size=30'), an enrich's 'with:', the package's value of a
shared parameter, the user's configuration -- sets the value and leaves the
default alone. Each of those used to write over the default instead, so the
declaration an object was checked against, written back into its package or
copied from was whatever this process had last built it with.

None of this needs a CAD kernel: it is all decided before anything is built.
"""

import copy

import yaml

import partcad as pc
from partcad import config as pc_config
from partcad import serialize
from partcad_utils import parameters
from partcad_utils.user_config import UserConfig

PACKAGE = {
    "name": "//test",
    "parts": {
        "block": {
            "type": "basic",
            "parameters": {"size": {"type": "float", "default": 10.0}},
            "cylinder": {"radius": 1, "height": "%size%"},
        },
        # The same block, declared to be as tall as 'block;size=20' is.
        "block-20": {
            "type": "basic",
            "parameters": {"size": {"type": "float", "default": 20.0}},
            "cylinder": {"radius": 1, "height": "%size%"},
        },
    },
}


def _context(tmp_path, overrides=None):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(PACKAGE))
    caller = UserConfig()
    for name, values in (overrides or {}).items():
        caller.parameter_config[name] = values
    return pc.Context(str(tmp_path), search_root=False, user_config=caller)


def _size(shape):
    declared = shape.config["parameters"]["size"]
    return declared["default"], declared["value"]


# --- the declaration --------------------------------------------------------------------------------------------------


def test_a_declaration_starts_with_its_default_as_its_value():
    section = parameters.normalize_parameters(
        {"size": 3, "holes": [10, 20], "style": {"type": "string", "default": "oak"}, "material": {"type": "string"}}
    )

    assert section["size"] == {"type": "int", "default": 3, "value": 3}
    assert section["style"] == {"type": "string", "default": "oak", "value": "oak"}
    # Nothing to start from: an object-type parameter nobody gave a value.
    assert section["material"] == {"type": "string"}
    # A copy, so that a value changed in place is not the declaration changed too.
    section["holes"]["value"].append(30)
    assert section["holes"]["default"] == [10, 20]


def test_normalizing_again_keeps_the_value_given_since():
    section = parameters.normalize_parameters({"size": 3})
    section["size"]["value"] = 5

    parameters.normalize_parameters(section)

    assert section["size"] == {"type": "int", "default": 3, "value": 5}


def test_the_value_is_read_where_there_is_one_and_the_default_where_there_is_not():
    assert parameters.parameter_value({"default": 3, "value": 5}) == 5
    # A declaration made in code, never normalized.
    assert parameters.parameter_value({"type": "float", "default": 3.0}) == 3.0
    # A short form that never was expanded is its value.
    assert parameters.parameter_value(4) == 4
    assert parameters.parameter_value({"type": "string"}) is None
    assert not parameters.has_value({"type": "string"})
    assert pc_config.parameter_values({"a": {"default": 1, "value": 2}, "b": {"type": "string"}, "c": 3}) == {
        "a": 2,
        "c": 3,
    }


def test_what_is_written_back_is_the_declaration_and_what_is_keyed_on_is_the_value():
    section = {"size": {"type": "int", "default": 3, "value": 5}, "plain": 7, "unset": {"type": "string"}}
    before = copy.deepcopy(section)

    assert parameters.as_declared(section) == {
        "size": {"type": "int", "default": 3},
        "plain": 7,
        "unset": {"type": "string"},
    }
    assert parameters.as_built(section) == {
        "size": {"type": "int", "default": 5},
        "plain": 7,
        "unset": {"type": "string"},
    }
    assert section == before


# --- what sets the value -----------------------------------------------------------------------------------------------


def test_a_user_s_override_and_a_reference_set_the_value_and_leave_the_default(tmp_path):
    ctx = _context(tmp_path, {"//test:block": {"size": "20"}})

    block = ctx.get_part("//test:block")
    assert _size(block) == (10.0, 20.0)
    assert pc_config.parameter_values(block.config["parameters"]) == {"size": 20.0}
    assert _size(ctx.get_part("//test:block;size=30")) == (10.0, 30.0)


def test_an_instance_is_keyed_as_the_object_declared_with_its_value_is(tmp_path):
    """Built alike, cached alike: what an object declares it defaults to is not what it is made of."""
    ctx = _context(tmp_path)

    instance = ctx.get_part("//test:block;size=20")
    declared = ctx.get_part("//test:block-20")

    assert _size(instance) == (10.0, 20.0)
    assert instance.hash.get() is not None
    assert instance.hash.get() == declared.hash.get()
    assert ctx.get_part("//test:block;size=30").hash.get() != declared.hash.get()


def test_a_plugin_enrich_s_values_are_held_to_their_declarations(tmp_path):
    """A plugin enrich's 'with:' is checked as a part's is: its type, its range, its 'enum'.

    When it wrote over the default, normalizing the plugin again checked it; a
    value it sets is checked where it is set.
    """
    (tmp_path / "shop.py").write_text("output = {}\n")
    (tmp_path / "partcad.yaml").write_text(
        yaml.safe_dump(
            {
                "providers": {
                    "shop": {
                        "type": "store",
                        "path": "shop.py",
                        "parameters": {
                            "finish": {"type": "string", "default": "plain", "enum": ["plain", "zinc"]},
                            "size": {"type": "float", "default": 1.0},
                        },
                    },
                    "zinc_shop": {"type": "enrich", "source": "shop", "with": {"finish": "zinc", "size": "2"}},
                    "gold_shop": {"type": "enrich", "source": "shop", "with": {"finish": "gold"}},
                }
            }
        )
    )
    project = pc.Context(str(tmp_path), search_root=False).get_project("//")

    declared = project.get_provider("zinc_shop").config["parameters"]
    assert (declared["finish"]["default"], declared["finish"]["value"]) == ("plain", "zinc")
    assert (declared["size"]["default"], declared["size"]["value"]) == (1.0, 2.0)
    # Not in its 'enum': the provider is not made.
    assert project.get_provider("gold_shop") is None


# --- what is written ---------------------------------------------------------------------------------------------------


def test_an_override_is_never_written_into_the_package(tmp_path):
    """What 'pc convert' writes back is the declaration, not what this user builds the part with."""
    ctx = _context(tmp_path, {"//test:block": {"size": "20"}})
    project = ctx.get_project("//test")
    config = copy.deepcopy(project.get_part_config("block"))
    assert config["parameters"]["size"]["value"] == 20.0

    project.set_part_config("block", config)

    written = yaml.safe_load((tmp_path / "partcad.yaml").read_text())["parts"]["block"]["parameters"]["size"]
    assert written == {"type": "float", "default": 10.0}


def test_the_readme_lists_the_values_each_object_is_pictured_with(tmp_path):
    """An enrich's 'with:' and the values an alias is named with are what that object is.

    The README puts each object's parameters beside its picture, and the picture
    is built with the values: listing the defaults of the object an enrich points
    at instead is how 'examples/' READMEs came to say that 'cube_enrich' is 10 wide.
    """
    package = copy.deepcopy(PACKAGE)
    del package["parts"]["block-20"]
    package["parts"]["tall"] = {"type": "enrich", "source": "block", "with": {"size": 30.0}}
    package["parts"]["short"] = {"type": "alias", "source": ":block;size=5.0"}
    package["render"] = {"readme": None, "svg": {"prefix": "./"}}
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "partcad.yaml").write_text(yaml.safe_dump(package))
    out = tmp_path / "out"
    out.mkdir()
    for name in ("block", "tall", "short"):
        (out / ("%s.svg" % name)).write_text("<svg/>")
    project = pc.Context(str(tmp_path / "pkg"), search_root=False).get_project("//")
    # As 'pc render -r' has by the time it writes the README: an enrich and an
    # alias report what they point at once they are prepared.
    for name in ("block", "tall", "short"):
        project.get_part(name).prepare()

    project.render_readme_async(project.config_obj.get("render"), str(out))

    text = (out / "README.md").read_text()
    listed = {name: text.split("### %s" % name, 1)[1].split("###", 1)[0] for name in ("block", "tall", "short")}
    assert "<li>size: 10.0</li>" in listed["block"]
    assert "<li>size: 30.0</li>" in listed["tall"]
    assert "<li>size: 5.0</li>" in listed["short"]


def test_the_readme_marks_the_value_an_enum_lists_however_it_lists_it(tmp_path):
    """A float's 'enum' may list its values as text, and the README marks the one the picture is built with.

    It compared the listed '10.9' with the value 10.9 as Python does, and marked
    nothing for an 'enum' that quotes its numbers.
    """
    grades = ["8.8", "10.9", "12.9"]
    package = {
        "name": "//test",
        "parts": {
            "bolt": {
                "type": "basic",
                "parameters": {"grade": {"type": "float", "default": 8.8, "enum": grades}},
                "cylinder": {"radius": 1, "height": 1},
            },
            "strong": {"type": "enrich", "source": "bolt", "with": {"grade": 10.9}},
        },
        "render": {"readme": None, "svg": {"prefix": "./"}},
    }
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "partcad.yaml").write_text(yaml.safe_dump(package))
    out = tmp_path / "out"
    out.mkdir()
    for name in ("bolt", "strong"):
        (out / ("%s.svg" % name)).write_text("<svg/>")
    project = pc.Context(str(tmp_path / "pkg"), search_root=False).get_project("//")
    for name in ("bolt", "strong"):
        project.get_part(name).prepare()

    project.render_readme_async(project.config_obj.get("render"), str(out))

    text = (out / "README.md").read_text()
    listed = {name: text.split("### %s" % name, 1)[1].split("###", 1)[0] for name in ("bolt", "strong")}
    assert "<li><b>8.8</b></li>" in listed["bolt"] and "<b>10.9</b>" not in listed["bolt"]
    assert "<li><b>10.9</b></li>" in listed["strong"] and "<b>8.8</b>" not in listed["strong"]


def test_a_copy_declares_what_the_package_does_and_an_instance_s_values_as_its_defaults(tmp_path):
    ctx = _context(tmp_path, {"//test:block": {"size": "20"}})
    project = ctx.get_project("//test")

    # The shortest form of '{type: float, default: 10.0}' is '10.0'.
    assert serialize.declaration(project, "part", "block")["parameters"] == {"size": 10.0}
    assert serialize.declaration(project, "part", "block;size=30")["parameters"] == {"size": 30.0}
