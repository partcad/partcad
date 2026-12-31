#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the IDE's object header, its drawers and the top of its Requirements tab ask the daemon.

Which requirements each kind of object may state ('requirements.REQUIRED_OF'):
what 'requirements.check' offers, and what 'requirements.add' refuses. Software's
own requirements. 'info.object' answered as data. And 'describe.object' and
'describe.edit', an object's 'desc:' and 'images:'. Against a real context of a
package written to a temporary directory.
"""

import base64
import os

import pytest
import yaml

import partcad as pc
from partcad import description, requirements, requirements_edit
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_service_json_rpc.rpc.methods import build_registry
from partcad_service_json_rpc.rpc.turns import CONTEXTS
from partcad_utils import server_policy

PACKAGE = """\
name: //headerdemo
desc: A package to describe

sketches:
  # The outline the bracket is cut from.
  outline:
    type: basic
    circle: 5
    requirements:
      match:
        ":bracket": { volume: 10 }

parts:
  bracket:
    type: basic
    desc: Holds a shelf
    cuboid: [20, 10, 5]
    parameters:
      thickness:
        type: float
        default: 5.0
  copy:
    type: alias
    source: bracket

software:
  # The image the controller boots.
  firmware:
    desc: The firmware
    path: firmware.bin
  short: firmware.bin
"""

# The smallest PNG there is: one transparent pixel.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


@pytest.fixture
def package(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "firmware.bin").write_bytes(b"\x00\x01")
    return tmp_path


@pytest.fixture
def session(package):
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(package))
    return session


def _fresh(session):
    session.partcad_ctx = pc.Context(session.partcad_ctx.root_path)
    return session


def _config(package) -> dict:
    return yaml.safe_load((package / "partcad.yaml").read_text())


def _check(session, name, **params):
    return operations.requirements_check(session, {"package": "//headerdemo", "object": name, **params})


def _add(session, name, requirement, target, value, **params):
    request = {"package": "//headerdemo", "object": name, "requirement": requirement, "name": target, "value": value}
    return operations.requirements_add(_fresh(session), {**request, **params})


# ---------------------------------------------------------------------------
# Which requirements apply to which kind
# ---------------------------------------------------------------------------


def test_the_table_is_of_the_kinds_of_requirement_there_are():
    for kind, requires in requirements.REQUIRED_OF.items():
        assert set(requires.sections) <= set(requirements.CHECKED), kind
        assert set(requires.has) <= set(requirements_edit.has_names()), kind
        if requires.physics is not None:
            assert set(requires.physics) <= set(requirements_edit.physics_fields()), kind
    # What a part and an assembly may require is everything, as it was.
    for kind in ("part", "assembly"):
        assert requirements.REQUIRED_OF[kind].sections == requirements.CHECKED
        assert requirements.has_names_of(kind) == requirements_edit.has_names()
        assert requirements.physics_fields_of(kind) == requirements_edit.physics_fields()
    assert requirements.PACKAGE_SECTIONS == (requirements.FEATURES, requirements.HAS)


def test_a_part_is_offered_everything(session):
    answer = _check(session, "bracket")
    assert answer["kinds"] == list(requirements_edit.KINDS)
    assert answer["has_names"] == requirements_edit.has_names()
    assert answer["physics_fields"] == requirements_edit.physics_fields()
    assert answer["labels"] == {} and answer["vector_axes"] == {}


def test_a_sketch_is_offered_its_size_and_what_it_is_built_from(session):
    answer = _check(session, "outline")
    assert answer["kinds"] == ["feature", "param", "port", "interface", "physics", "has"]
    assert answer["physics_fields"] == {"dimensions": "vector"}
    assert answer["has_names"] == ["dependencies", "private_dependencies"]
    assert answer["labels"] == {"physics": "Size"}
    assert answer["vector_axes"] == {"dimensions": ["x", "y"]}


def test_a_package_is_offered_what_it_was(session):
    answer = operations.requirements_check(session, {"package": "//headerdemo", "kind": "package"})
    assert answer["kinds"] == ["feature", "has"]
    assert answer["has_names"] == requirements_edit.has_names()
    assert answer["physics_fields"] == {}


@pytest.mark.parametrize(
    "requirement, target, value, reason",
    [
        ("match", ":bracket", {"volume": 10}, "a sketch has no volume and no mass to match"),
        ("price", "USD", "<5", "a sketch is not bought"),
        ("has", "material", True, "a sketch is not made of anything, and has no mass"),
        ("physics", "mass", ">0", "a sketch has a size and no other physical property"),
    ],
)
def test_what_a_sketch_cannot_require_is_refused_with_the_reason(session, package, requirement, target, value, reason):
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError, match=reason):
        _add(session, "outline", requirement, target, value)
    assert (package / "partcad.yaml").read_text() == before


def test_a_sketch_requires_its_size(session, package):
    _add(session, "outline", "physics", "dimensions", ["<=10", "<=10", None])
    assert _config(package)["sketches"]["outline"]["requirements"]["physics"] == {"dimensions": ["<=10", "<=10", None]}


def test_what_is_written_already_goes_on_failing_rather_than_vanishing(session):
    # The sketch's 'match:' was written before the table: it is still read, and still fails with its reason.
    answer = _check(session, "outline", verify=True)
    matches = [check for check in answer["requirements"] if check["section"] == "match"]
    assert matches and all(check["passed"] is False for check in matches)
    assert "a sketch has no volume and no mass to match" in matches[0]["detail"]


# ---------------------------------------------------------------------------
# Software
# ---------------------------------------------------------------------------


def test_software_requires_features_and_nothing_else(session, package):
    answer = _check(session, "firmware")
    assert answer["kind"] == "software"
    assert answer["kinds"] == ["feature"]
    assert answer["has_names"] == [] and answer["physics_fields"] == {} and answer["condition_fields"] == {}
    assert answer["editable"] is None
    assert answer["defined"] is False

    _add(session, "firmware", "feature", "boots", "Boots in under a second")
    assert _config(package)["software"]["firmware"]["requirements"] == {
        "features": {"boots": "Boots in under a second"}
    }
    # The comment above the declaration is kept.
    assert "# The image the controller boots." in (package / "partcad.yaml").read_text()

    answer = _check(_fresh(session), "firmware", verify=True)
    assert [feature["name"] for feature in answer["features"]] == ["boots"]
    assert answer["verified"] is True and answer["requirements"] == []

    with pytest.raises(JsonRpcError, match="software is a file"):
        _add(session, "firmware", "has", "material", True)
    with pytest.raises(JsonRpcError, match="software is a file"):
        _add(session, "firmware", "physics", "mass", ">0")

    operations.requirements_remove(
        _fresh(session), {"package": "//headerdemo", "object": "firmware", "requirement": "feature", "name": "boots"}
    )
    assert "requirements" not in _config(package)["software"]["firmware"]


def test_software_in_the_short_form_says_why_it_is_not_written(session):
    assert "short form" in _check(session, "short")["editable"]


def test_what_software_cannot_hold_fails_when_it_is_read():
    declaration = requirements.parse_software({"features": {"a": "b"}, "physics": {"mass": ">0"}, "has_color": True})
    assert declaration is not None
    assert sorted(problem.section for problem in declaration.problems) == ["has", "physics"]
    assert not declaration.physics and not declaration.has


def test_the_schema_takes_softwares_requirements():
    from partcad_utils import assy_lint

    schema = assy_lint.get_schema(assy_lint.PARTCAD_SCHEMA)
    assert "software-requirements" in schema["definitions"]
    assert requirements_edit._schema_errors({"features": {"boots": "Boots"}}, "software") == []
    assert requirements_edit._schema_errors({"physics": {"mass": 1}}, "software")


# ---------------------------------------------------------------------------
# 'info.object' as data
# ---------------------------------------------------------------------------


def test_info_is_answered_as_data_only_when_asked(session):
    request = {"package": "//headerdemo", "object": "bracket"}
    assert operations.info_object(session, request) is None

    answer = operations.info_object(session, {**request, "params": {"thickness": 6.5}, "data": True})
    assert answer["command"] == "pc info -P //headerdemo -p thickness=6.5 bracket"
    assert answer["text"].startswith("CONFIGURATION: ")
    assert "INFO: " in answer["text"]
    assert answer["errors"] == []


def test_info_as_data_says_the_kind_and_what_went_wrong(session):
    answer = operations.info_object(
        session, {"package": "//headerdemo", "object": "firmware", "software": True, "data": True}
    )
    assert answer["command"] == "pc info -P //headerdemo -w firmware"
    assert "firmware.bin" in answer["text"]

    answer = operations.info_object(session, {"package": "//headerdemo", "object": "nothing", "data": True})
    assert answer["text"] == "" and answer["errors"]


# ---------------------------------------------------------------------------
# 'describe.object' and 'describe.edit'
# ---------------------------------------------------------------------------


def _describe(session, **params):
    return operations.describe_object(_fresh(session), {"package": "//headerdemo", **params})


def _edit(session, **params):
    return operations.describe_edit(_fresh(session), {"package": "//headerdemo", **params})


def test_both_are_daemon_methods_with_a_turn_and_a_role():
    registry = build_registry()
    for method in ("describe.object", "describe.edit"):
        assert method in registry
        assert method in CONTEXTS
    assert server_policy.required_role("describe.object") == server_policy.VIEWER
    assert server_policy.required_role("describe.edit") == server_policy.EDITOR


def test_which_kinds_have_images_is_the_schemas_to_say():
    assert [
        kind
        for kind in ("part", "assembly", "scene", "sketch", "software", "package")
        if description.takes_images(kind)
    ] == [
        "part",
        "assembly",
        "scene",
        "sketch",
    ]
    assert description.desc_limit("part") == 1000
    assert description.desc_limit("package") == 5000


def test_a_description_is_read_and_written_where_it_is_declared(session, package):
    answer = _describe(session, object="bracket")
    assert answer["object"] == "//headerdemo:bracket" and answer["kind"] == "part"
    assert answer["desc"] == "Holds a shelf" and answer["images"] == [] and answer["editable"] is None

    _edit(session, object="bracket", desc="Holds two shelves:\nthe upper and the lower")
    assert _config(package)["parts"]["bracket"]["desc"].strip() == "Holds two shelves:\nthe upper and the lower"
    assert "# The outline the bracket is cut from." in (package / "partcad.yaml").read_text()
    assert _describe(session, object="bracket")["desc"] == "Holds two shelves:\nthe upper and the lower"

    _edit(session, object="bracket", desc="")
    assert "desc" not in _config(package)["parts"]["bracket"]


def test_an_instance_is_described_by_its_declaration(session, package):
    _edit(session, object="bracket;thickness=6.5", desc="Thicker")
    assert _config(package)["parts"]["bracket"]["desc"] == "Thicker"


def test_a_package_and_software_have_a_description_and_no_images(session, package):
    assert _describe(session, kind="package")["desc"] == "A package to describe"
    assert _describe(session, kind="package")["images"] is None
    _edit(session, kind="package", desc="Described")
    assert _config(package)["desc"] == "Described"

    assert _describe(session, object="firmware")["images"] is None
    _edit(session, object="firmware", desc="Newer firmware")
    assert _config(package)["software"]["firmware"]["desc"] == "Newer firmware"
    with pytest.raises(JsonRpcError, match="no 'images:'"):
        _edit(session, object="firmware", images=["a.png"])


def test_an_alias_says_why_it_is_not_written(session, package):
    before = (package / "partcad.yaml").read_text()
    assert "alias" in _describe(session, object="copy")["editable"]
    with pytest.raises(JsonRpcError, match="cannot be changed"):
        _edit(session, object="copy", desc="No")
    assert (package / "partcad.yaml").read_text() == before


def test_an_image_is_attached_listed_and_removed(session, package):
    content = base64.b64encode(PNG).decode("ascii")
    answer = _edit(session, object="bracket", attach=[{"name": "/somewhere/else/photo.png", "content": content}])
    assert answer["attached"] == ["images/photo.png"]
    assert (package / "images" / "photo.png").read_bytes() == PNG
    assert _config(package)["parts"]["bracket"]["images"] == ["images/photo.png"]

    # The same bytes again are the same file; other bytes under that name are another.
    assert _edit(session, object="bracket", attach=[{"name": "photo.png", "content": content}])["attached"] == [
        "images/photo.png"
    ]
    other = base64.b64encode(PNG + b"\x00").decode("ascii")
    assert _edit(session, object="bracket", attach=[{"name": "photo.png", "content": other}])["attached"] == [
        "images/photo-1.png"
    ]

    # The header asks for the names alone; the Requirements tab for the files.
    assert _describe(session, object="bracket")["images"] == [
        {"path": "images/photo.png"},
        {"path": "images/photo-1.png"},
    ]
    images = _describe(session, object="bracket", images=True)["images"]
    assert [image["path"] for image in images] == ["images/photo.png", "images/photo-1.png"]
    assert images[0]["mime"] == "image/png" and base64.b64decode(images[0]["content"]) == PNG

    _edit(session, object="bracket", images=["images/photo.png", "https://example.com/drawing.png", "gone.png"])
    images = _describe(session, object="bracket", images=True)["images"]
    assert images[1] == {"path": "https://example.com/drawing.png", "url": "https://example.com/drawing.png"}
    assert "cannot be read" in images[2]["error"]

    _edit(session, object="bracket", images=[])
    assert "images" not in _config(package)["parts"]["bracket"]


def test_an_image_outside_the_package_is_refused(session, package):
    before = (package / "partcad.yaml").read_text()
    for image in ("../outside.png", "/etc/passwd"):
        with pytest.raises(JsonRpcError, match="not a file of the package"):
            _edit(session, object="bracket", images=[image])
    with pytest.raises(JsonRpcError, match="at most"):
        _edit(session, object="bracket", desc="x" * 1001)
    with pytest.raises(JsonRpcError, match="Jinja2"):
        _edit(session, object="bracket", desc="{{ no }}")
    assert (package / "partcad.yaml").read_text() == before


# ---------------------------------------------------------------------------
# What the object header is drawn from
# ---------------------------------------------------------------------------


def test_an_object_is_described_as_its_listing_describes_it(session, package):
    answer = _describe(session, object="bracket;thickness=6.5")
    assert answer["name"] == "bracket" and answer["package"] == "//headerdemo" and answer["type"] == "basic"
    assert answer["declared_in"] == str(package / "partcad.yaml")
    assert answer["config"]["item_path"] is None
    assert set(answer["config"]["parameters"]) == {"thickness"}

    answer = _describe(session, object="firmware")
    assert answer["kind"] == "software" and answer["type"] == "raw"
    assert answer["config"]["item_path"] == str(package / "firmware.bin")

    answer = _describe(session, object="copy")
    assert answer["type"] == "alias"


def test_a_package_is_described_without_what_it_declares(session):
    answer = _describe(session, kind="package")
    assert answer["kind"] == "package" and answer["name"] == "//headerdemo" and answer["package"] == "//"
    assert "parts" not in answer["config"] and answer["config"]["desc"] == "A package to describe"


def test_the_applied_parameters_are_answered_with_the_declarations(session):
    answer = operations.params_object(
        session, {"package": "//headerdemo", "object": "bracket", "params": {"thickness": 6.5}, "json": True}
    )
    assert answer["applied"] == {"thickness": 6.5}
    assert [row["name"] for row in answer["parameters"]] == ["thickness"]
    part = session.partcad_ctx.get_part("//headerdemo:bracket;thickness=6.5")
    assert part.applied_parameters() == {"thickness": 6.5}


def test_a_file_attached_to_a_change_that_is_refused_is_not_left_behind(session, package):
    content = base64.b64encode(PNG).decode("ascii")
    with pytest.raises(JsonRpcError, match="at most"):
        _edit(session, object="bracket", desc="x" * 1001, attach=[{"name": "photo.png", "content": content}])
    assert not (package / "images" / "photo.png").exists()
    assert "images" not in _config(package)["parts"]["bracket"]


def test_a_refused_attach_takes_its_file_back_under_the_package_edit_lock(session, package, monkeypatch):
    """Another context declaring that file waits for the lock, so it finds the file declared or gone, never in between."""
    from partcad import edit_lock

    held = []
    detach = operations._detach_image

    def detaching(path):
        held.append(os.path.realpath(str(package / "partcad.yaml")) in getattr(edit_lock._HELD, "files", set()))
        detach(path)

    monkeypatch.setattr(operations, "_detach_image", detaching)
    content = base64.b64encode(PNG).decode("ascii")
    with pytest.raises(JsonRpcError, match="at most"):
        _edit(session, object="bracket", desc="x" * 1001, attach=[{"name": "photo.png", "content": content}])
    assert held == [True]
    assert not (package / "images" / "photo.png").exists()
    assert not getattr(edit_lock._HELD, "files", set())


def test_a_file_is_not_attached_through_a_link(session, package, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    content = base64.b64encode(PNG).decode("ascii")
    # A name that is a link, dangling or not, is a name that is taken: nothing is written where it leads.
    (package / "images").mkdir()
    (package / "images" / "photo.png").symlink_to(outside / "written.png")
    answer = _edit(session, object="bracket", attach=[{"name": "photo.png", "content": content}])
    assert answer["attached"] == ["images/photo-1.png"]
    assert not (outside / "written.png").exists()
    assert (package / "images" / "photo-1.png").read_bytes() == PNG


def test_a_file_is_not_attached_into_a_directory_that_is_a_link(session, package, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere")
    (package / "images").symlink_to(outside, target_is_directory=True)
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError, match="not a directory of its own"):
        _edit(session, object="bracket", attach=[{"name": "photo.png", "content": base64.b64encode(PNG).decode()}])
    assert list(outside.iterdir()) == []
    assert (package / "partcad.yaml").read_text() == before


@pytest.mark.skipif(os.open not in os.supports_dir_fd, reason="no directory handles here")
def test_a_directory_swapped_for_a_link_after_it_was_looked_at_is_not_written_into(
    session, package, monkeypatch, tmp_path_factory
):
    outside = tmp_path_factory.mktemp("elsewhere")
    makedirs = os.makedirs

    def then_swapped(path, *args, **kwargs):
        makedirs(path, *args, **kwargs)
        if os.path.basename(path) == "images" and not os.path.islink(path):
            os.rmdir(path)
            os.symlink(outside, path, target_is_directory=True)

    monkeypatch.setattr(operations.os, "makedirs", then_swapped)
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError, match="not a directory of its own"):
        _edit(session, object="bracket", attach=[{"name": "photo.png", "content": base64.b64encode(PNG).decode()}])
    assert list(outside.iterdir()) == []
    assert (package / "partcad.yaml").read_text() == before


@pytest.mark.skipif(os.open not in os.supports_dir_fd, reason="no directory handles here")
def test_a_refused_attach_takes_nothing_back_through_a_directory_swapped_for_a_link(
    session, package, monkeypatch, tmp_path_factory
):
    """The copy is removed where it was made: a file of its name where a link now leads is somebody else's."""
    outside = tmp_path_factory.mktemp("elsewhere")
    (outside / "photo.png").write_bytes(b"not this request's")
    edit = description.edit

    def then_swapped(*args, **kwargs):
        # After the copy and before the refusal: 'images/' is moved aside and a link put in its place.
        os.rename(package / "images", package / "moved")
        os.symlink(outside, package / "images", target_is_directory=True)
        return edit(*args, **kwargs)

    monkeypatch.setattr(description, "edit", then_swapped)
    with pytest.raises(JsonRpcError, match="at most"):
        _edit(
            session,
            object="bracket",
            desc="x" * 1001,
            attach=[{"name": "photo.png", "content": base64.b64encode(PNG).decode()}],
        )
    assert (outside / "photo.png").read_bytes() == b"not this request's"


def test_an_attached_file_is_added_to_the_list_the_file_has_now(session, package, monkeypatch):
    # Written by another request after this one read the package -- after its
    # context was brought up to date, so the list the context holds is stale.
    content = base64.b64encode(PNG).decode("ascii")
    stale = _fresh(session)
    current = operations._ctx

    def then_changed(*args, **kwargs):
        ctx = current(*args, **kwargs)
        text = (package / "partcad.yaml").read_text()
        if "other.png" not in text:
            text = text.replace("    desc: Holds a shelf\n", "    desc: Holds a shelf\n    images: [other.png]\n")
            (package / "partcad.yaml").write_text(text)
        return ctx

    monkeypatch.setattr(operations, "_ctx", then_changed)
    operations.describe_edit(
        stale, {"package": "//headerdemo", "object": "bracket", "attach": [{"name": "photo.png", "content": content}]}
    )
    assert _config(package)["parts"]["bracket"]["images"] == ["other.png", "images/photo.png"]


def test_a_file_that_could_not_be_written_whole_is_not_left_behind(session, package, monkeypatch):
    fdopen = os.fdopen

    class Full:
        """The file, opened, that takes nothing: the disk filled up as it was written."""

        def __init__(self, fp):
            self.fp = fp

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fp.close()

        def write(self, data):
            self.fp.write(data[:4])
            raise OSError(28, "No space left on device")

    def opened(descriptor, mode="r", *args, **kwargs):
        fp = fdopen(descriptor, mode, *args, **kwargs)
        return Full(fp) if "w" in mode else fp

    monkeypatch.setattr(operations.os, "fdopen", opened)
    content = base64.b64encode(PNG).decode("ascii")
    with pytest.raises(JsonRpcError, match="could not be written"):
        _edit(session, object="bracket", attach=[{"name": "photo.png", "content": content}])
    assert not (package / "images" / "photo.png").exists()
    assert "images" not in _config(package)["parts"]["bracket"]


def test_a_mapping_inside_an_array_is_carried_as_a_mapping():
    from partcad_utils import parameters

    declared = {"items": {"type": "array", "default": [{"x": 1, "on": None}]}}
    assert parameters.applied_values(declared) == {"items": [{"x": 1, "on": None}]}


def test_a_drive_letter_is_a_path_and_no_address(session, package):
    assert not description.is_address("C:/pics/a.png")
    assert description.is_address("https://example.com/a.png")
    for image in ("C:/pics/a.png", "C:\\pics\\a.png", "\\server\\a.png"):
        with pytest.raises(JsonRpcError, match="not a file of the package"):
            _edit(session, object="bracket", images=[image])


def test_a_value_json_cannot_spell_is_carried_as_its_text():
    import datetime
    import json

    from partcad_utils import parameters

    applied = parameters.applied_values(
        {
            "made": {"type": "string", "default": datetime.date(2024, 1, 1)},
            "limit": {"type": "float", "default": float("inf")},
            "holes": {"type": "array", "default": [1, float("nan")]},
            "width": {"type": "float", "default": 5.0, "value": 6.5},
        }
    )
    assert applied == {"made": "2024-01-01", "limit": "inf", "holes": [1, "nan"], "width": 6.5}
    json.loads(json.dumps(applied, allow_nan=False))


def test_an_image_that_cannot_be_drawn_says_why_and_is_still_listed(package, monkeypatch):
    (package / "photo.png").write_bytes(PNG)
    (package / "notes.txt").write_text("not a picture")
    directory = str(package)
    assert description.image_data(directory, "../photo.png")["error"] == "it is outside the package"
    assert description.image_data(None, "photo.png")["error"] == "it is outside the package"
    assert description.image_data(directory, "notes.txt")["error"] == "it is not a picture this can draw"
    assert "content" in description.image_data(directory, "photo.png")
    monkeypatch.setattr(description, "MAX_IMAGE_BYTES", 1)
    assert "too large" in description.image_data(directory, "photo.png")["error"]


def test_a_change_that_is_not_one_is_refused_before_anything_is_written():
    with pytest.raises(description.DescribeError, match="'images' is a list"):
        description.edit({}, "part", {"images": "photo.png"})
    with pytest.raises(description.DescribeError, match="'images' is a list"):
        description.edit({}, "part", {"images": ["photo.png", " "]})
    with pytest.raises(description.DescribeError, match="'desc' is text"):
        description.edit({}, "part", {"desc": 5})
    with pytest.raises(description.DescribeError, match="Nothing to change"):
        description.edit({}, "part", {})
    # Taking out what is not there changes nothing either.
    with pytest.raises(description.DescribeError, match="Nothing to change"):
        description.edit({}, "part", {"desc": None, "images": []})


def test_what_is_about_to_be_written_has_to_read_back_as_it_was_asked():
    check = description.read_back({"desc": "Holds a shelf", "images": ["a.png"]})
    check(None, None, {"desc": "Holds a shelf", "images": ["a.png"]})
    with pytest.raises(description.DescribeError, match="description would not read back"):
        check(None, None, {"desc": "Holds", "images": ["a.png"]})
    with pytest.raises(description.DescribeError, match="images would not read back"):
        check(None, None, {"desc": "Holds a shelf", "images": ["b.png"]})


def test_a_package_is_told_what_to_require_instead():
    assert "of the objects that do" in requirements.not_required("package", requirements.PARAMETERS)
    assert "of the objects it declares" in requirements.not_required("package", requirements.MATCH)
    # A kind that requires nothing is not refused here: it has no requirements at all.
    assert requirements.not_required("interface", requirements.FEATURES) is None


def test_an_attachment_that_is_not_a_file_is_refused(session, package):
    content = base64.b64encode(PNG).decode("ascii")
    with pytest.raises(JsonRpcError, match="'attach' is a list of files"):
        _edit(session, object="bracket", attach={"name": "photo.png", "content": content})
    with pytest.raises(JsonRpcError, match="'attach' is a list of files"):
        _edit(session, object="bracket", attach=[{"name": "photo.png"}])
    with pytest.raises(JsonRpcError, match="is not the name of a file"):
        _edit(session, object="bracket", attach=[{"name": "..", "content": content}])
    with pytest.raises(JsonRpcError, match="did not arrive whole"):
        _edit(session, object="bracket", attach=[{"name": "photo.png", "content": "not base64!"}])
    assert not (package / "images").exists() or list((package / "images").iterdir()) == []
    assert "images" not in _config(package)["parts"]["bracket"]


def test_what_is_not_declared_is_not_described(session):
    with pytest.raises(JsonRpcError, match="is not found"):
        _describe(session, object="nothing", part=True)


def test_a_file_is_not_attached_to_software_which_has_no_images(session, package):
    content = base64.b64encode(PNG).decode("ascii")
    with pytest.raises(JsonRpcError, match="has no 'images:' to attach a file to"):
        _edit(session, object="firmware", software=True, attach=[{"name": "photo.png", "content": content}])
    assert not (package / "images").exists()
