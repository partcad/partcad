#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A context kept warm reloads the packages whose 'partcad.yaml', or whose objects' files, changed - and only those.

The daemon keeps a context for as long as it runs, and a context reads each
package's configuration once, and works out each object once. So an edited
'partcad.yaml' went unseen until the daemon was stopped, and so did an edited
part: `pc export` wrote it as it was before the edit (#1019). Reloading the
whole context would see either, and throw away every other package and every
sandbox with it; reloading the package, and the packages underneath it, sees it
and keeps the rest.
"""

import asyncio
import os
import shutil
import types

import pytest

import partcad as pc


def _declare(path, parts):
    lines = ["parts:"]
    for name in parts:
        lines += ["  %s:" % name, "    type: step", "    path: %s.step" % name]
        (path / ("%s.step" % name)).write_text(name)
    (path / "partcad.yaml").write_text("\n".join(lines) + "\n")


@pytest.fixture
def workspace(tmp_path):
    """A root, a package under it, one under that, and a sibling."""
    _declare(tmp_path, ["top"])
    for sub, parts in (("left", ["a"]), (os.path.join("left", "deep"), ["d"]), ("right", ["r"])):
        (tmp_path / sub).mkdir()
        _declare(tmp_path / sub, parts)
    return tmp_path


def _part(ctx, spec):
    return asyncio.run(ctx._get_part_async(spec))


def _touch(path, text="\n# edited\n"):
    with open(path, "a") as f:
        f.write(text)


@pytest.fixture
def ctx(workspace):
    ctx = pc.Context(str(workspace))
    for spec in ("//:top", "//left:a", "//left/deep:d", "//right:r"):
        assert _part(ctx, spec) is not None, spec
    return ctx


def test_nothing_is_reloaded_when_nothing_changed(ctx):
    assert ctx.reload_changed_packages() == []


def test_a_changed_package_is_reloaded_with_its_children_and_nothing_else(ctx, workspace):
    top, a, d, r = (_part(ctx, s) for s in ("//:top", "//left:a", "//left/deep:d", "//right:r"))

    _touch(workspace / "left" / "partcad.yaml")

    assert sorted(ctx.reload_changed_packages()) == ["//left", "//left/deep"]
    # Reloaded: new objects, read from disk again.
    assert _part(ctx, "//left:a") is not a
    assert _part(ctx, "//left/deep:d") is not d
    # Not reloaded: the very same objects, with whatever they had built.
    assert _part(ctx, "//:top") is top
    assert _part(ctx, "//right:r") is r
    # And once is enough.
    assert ctx.reload_changed_packages() == []


def test_a_reloaded_package_declares_what_its_file_now_says(ctx, workspace):
    _declare(workspace / "left", ["a", "b"])

    ctx.reload_changed_packages()

    assert _part(ctx, "//left:b") is not None


def test_a_changed_root_reloads_every_package_in_the_same_context(ctx, workspace):
    r = _part(ctx, "//right:r")

    _declare(workspace, ["top", "added"])

    dropped = ctx.reload_changed_packages()
    assert {"//", "//left", "//left/deep", "//right"} <= set(dropped)
    assert _part(ctx, "//:added") is not None
    assert _part(ctx, "//right:r") is not r


def test_an_edit_to_a_file_nothing_was_made_of_reloads_nothing(ctx, workspace):
    """A part created but never keyed, built or read holds nothing that could be stale."""
    _touch(workspace / "left" / "a.step")

    assert ctx.reload_changed_packages() == []


#
# What the objects of a package were made of
#


def _key(shape):
    return asyncio.run(shape.get_cache_key_async())


def _rewrite_in_one_tick(path, old: str, new: str):
    """Replace 'old' with 'new' of the same length, and put the modification time back as it was.

    What two writes inside one tick of the file system's clock look like from
    outside - about 16 ms on Windows, two seconds on FAT - made certain rather
    than raced for.
    """
    assert len(old) == len(new)
    before = os.stat(path)
    text = path.read_text()
    assert old in text
    with open(path, "r+") as f:
        f.write(text.replace(old, new))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def test_an_edit_to_a_file_a_part_was_keyed_on_reloads_its_package(ctx, workspace):
    a, r = _part(ctx, "//left:a"), _part(ctx, "//right:r")
    key = _key(a)

    _rewrite_in_one_tick(workspace / "left" / "a.step", "a", "b")

    assert sorted(ctx.reload_changed_packages()) == ["//left", "//left/deep"]
    again = _part(ctx, "//left:a")
    assert again is not a
    assert _key(again) != key
    assert _part(ctx, "//right:r") is r
    # And once is enough: what is loaded now was read from the file as it is.
    assert ctx.reload_changed_packages() == []


def test_the_package_a_command_is_about_is_reloaded_for_an_edited_part(ctx, workspace):
    _key(_part(ctx, "//left:a"))

    _rewrite_in_one_tick(workspace / "left" / "a.step", "a", "b")

    assert ctx.reload_changed_packages(["//right"]) == []
    assert sorted(ctx.reload_changed_packages(["//left"])) == ["//left", "//left/deep"]


def test_a_file_saved_unchanged_reloads_nothing(ctx, workspace):
    """Saved again as it was, or touched: the content is what is compared, not when it was written."""
    _key(_part(ctx, "//left:a"))

    for name in ("a.step", "partcad.yaml"):
        path = workspace / "left" / name
        path.write_bytes(path.read_bytes())
        stat = os.stat(path)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))

    assert ctx.reload_changed_packages() == []


def test_a_sample_size_moved_between_commands_reloads_nothing(ctx, workspace, monkeypatch):
    """A daemon follows each request's 'fileFingerprintSampleSize', and two clients may set it differently.

    What was fingerprinted under one size is compared under that size, or every
    file bigger than twice the smaller one would look edited - here every
    'partcad.yaml' - and be reloaded on every command that alternated.
    """
    from partcad import cache_hash

    monkeypatch.setattr(cache_hash, "_sample_size", cache_hash.fingerprint_sample_size())
    _key(_part(ctx, "//left:a"))

    cache_hash.follow(types.SimpleNamespace(file_fingerprint_sample_size=1))

    assert ctx.reload_changed_packages(["//left"]) == []
    _rewrite_in_one_tick(workspace / "left" / "a.step", "a", "b")
    assert sorted(ctx.reload_changed_packages(["//left"])) == ["//left", "//left/deep"]


def test_a_configuration_rewritten_to_the_same_size_in_one_tick_is_seen(ctx, workspace):
    """Compared by its modification time and size, this edit went unseen until the daemon was stopped."""
    _rewrite_in_one_tick(workspace / "left" / "partcad.yaml", "path: a.step", "path: x.step")

    assert sorted(ctx.reload_changed_packages()) == ["//left", "//left/deep"]


@pytest.fixture
def assembled(workspace):
    """The workspace, with an assembly in the root placing '//left:a', which the root does not declare."""
    with open(workspace / "partcad.yaml", "a") as f:
        f.write("assemblies:\n  holder:\n    type: assy\n")
    (workspace / "holder.assy").write_text("links:\n  - package: //left\n    part: a\n")
    ctx = pc.Context(str(workspace))
    holder = _assembly(ctx, "//:holder")
    _key(holder)
    return ctx, holder


def _assembly(ctx, spec):
    return asyncio.run(ctx.get_assembly_async(spec))


def test_an_assembly_is_reloaded_when_a_part_it_places_from_another_package_is_edited(assembled, workspace):
    """The command is about the root, which does not even declare '//left': what the assembly is made of is followed."""
    ctx, holder = assembled

    _rewrite_in_one_tick(workspace / "left" / "a.step", "a", "b")

    dropped = ctx.reload_changed_packages(["//"])
    assert {"//", "//left"} <= set(dropped)
    assert _assembly(ctx, "//:holder") is not holder


def test_an_assembly_is_reloaded_with_the_package_of_a_part_it_places(assembled, workspace):
    """The part's declaration changed, not its file: the part the assembly holds is not the one declared any more."""
    ctx, holder = assembled

    _touch(workspace / "left" / "partcad.yaml")

    assert "//" in ctx.reload_changed_packages()
    assert _assembly(ctx, "//:holder") is not holder


def test_an_assembly_made_of_a_part_reloaded_by_an_earlier_command_is_reloaded(assembled, workspace):
    """A command about '//left' reloads it alone; the next command about the root finds its assembly stale."""
    ctx, holder = assembled

    _touch(workspace / "left" / "partcad.yaml")
    assert ctx.reload_changed_packages(["//left"]) == ["//left"]
    assert _assembly(ctx, "//:holder") is holder

    assert "//" in ctx.reload_changed_packages(["//"])
    assert _assembly(ctx, "//:holder") is not holder


def test_an_assembly_nothing_was_made_of_is_not_reloaded(workspace):
    with open(workspace / "partcad.yaml", "a") as f:
        f.write("assemblies:\n  holder:\n    type: assy\n")
    (workspace / "holder.assy").write_text("links:\n  - package: //left\n    part: a\n")
    ctx = pc.Context(str(workspace))
    holder = _assembly(ctx, "//:holder")

    _rewrite_in_one_tick(workspace / "left" / "a.step", "a", "b")

    assert ctx.reload_changed_packages(["//"]) == []
    assert _assembly(ctx, "//:holder") is holder


#
# What a command's packages reach
#


@pytest.fixture
def linked(tmp_path):
    """'//app' declares 'lib', which declares 'base'; '//other' is unrelated.

    'lib' and 'base' live beside 'app' rather than under it, which is what makes
    them dependencies rather than sub-packages: they are loaded under the name
    of the package that declares them.
    """
    for name in ("app", "lib", "base", "other"):
        (tmp_path / name).mkdir()
        _declare(tmp_path / name, [name])
    (tmp_path / "partcad.yaml").write_text("dependencies:\n  app:\n    type: local\n    path: app\n")
    with open(tmp_path / "app" / "partcad.yaml", "a") as f:
        f.write("dependencies:\n  lib:\n    type: local\n    path: ../lib\n")
    with open(tmp_path / "lib" / "partcad.yaml", "a") as f:
        f.write("dependencies:\n  base:\n    type: local\n    path: ../base\n")
    ctx = pc.Context(str(tmp_path))
    for spec in ("//app:app", "//app/lib:lib", "//app/lib/base:base", "//other:other"):
        assert _part(ctx, spec) is not None, spec
    return tmp_path, ctx


def test_a_transitive_dependency_of_the_target_is_checked(linked):
    workspace, ctx = linked

    _touch(workspace / "base" / "partcad.yaml")

    assert ctx.reload_changed_packages(["//app"]) == ["//app/lib/base"]


def test_a_package_the_target_does_not_declare_is_not_checked(linked):
    workspace, ctx = linked
    other = _part(ctx, "//other:other")

    _touch(workspace / "other" / "partcad.yaml")

    assert ctx.reload_changed_packages(["//app"]) == []
    assert _part(ctx, "//other:other") is other
    # ...until a command is about it.
    assert ctx.reload_changed_packages(["//other"]) == ["//other"]


def test_a_recursive_command_checks_every_package_underneath(ctx, workspace):
    _touch(workspace / "left" / "deep" / "partcad.yaml")

    assert ctx.reload_changed_packages(["//left"]) == []
    assert ctx.reload_changed_packages(["//left"], recursive=True) == ["//left/deep"]


def _frozen_clock(monkeypatch):
    """A monotonic clock the test moves by hand, and the interval it is measured against."""
    import partcad.context as context_module

    now = [1000.0]
    monkeypatch.setattr(context_module.time, "monotonic", lambda: now[0])
    return now, context_module.CONFIG_CHECK_INTERVAL


def test_the_package_a_command_is_about_is_checked_every_time(ctx, workspace, monkeypatch):
    # An editor or an agent saves a 'partcad.yaml' and runs the next command
    # within a second: that command has to see the edit, however recently the
    # package was checked. It once waited out the interval and answered from
    # the configuration as it was.
    _frozen_clock(monkeypatch)

    assert ctx.reload_changed_packages(["//right"]) == []
    _touch(workspace / "right" / "partcad.yaml")

    assert ctx.reload_changed_packages(["//right"]) == ["//right"]


def test_a_dependency_is_checked_at_most_once_per_interval(linked, monkeypatch):
    workspace, ctx = linked
    now, interval = _frozen_clock(monkeypatch)

    assert ctx.reload_changed_packages(["//app"]) == []
    _touch(workspace / "base" / "partcad.yaml")

    now[0] += interval - 1
    assert ctx.reload_changed_packages(["//app"]) == []

    now[0] += 2
    assert ctx.reload_changed_packages(["//app"]) == ["//app/lib/base"]


def test_a_package_underneath_a_recursive_command_is_checked_at_most_once_per_interval(ctx, workspace, monkeypatch):
    now, interval = _frozen_clock(monkeypatch)

    assert ctx.reload_changed_packages(["//left"], recursive=True) == []
    _touch(workspace / "left" / "deep" / "partcad.yaml")

    now[0] += interval - 1
    assert ctx.reload_changed_packages(["//left"], recursive=True) == []

    now[0] += 2
    assert ctx.reload_changed_packages(["//left"], recursive=True) == ["//left/deep"]
    # ...and, loaded again, a command about that package itself sees an edit at once.
    assert _part(ctx, "//left/deep:d") is not None
    _touch(workspace / "left" / "deep" / "partcad.yaml")
    assert ctx.reload_changed_packages(["//left/deep"]) == ["//left/deep"]


def test_a_root_that_failed_to_reload_is_loaded_again_once_it_is_fixed(ctx, workspace):
    """The failed reload dropped every package and left nothing to compare.

    Kept that way, the context would answer with nothing until the daemon was
    restarted, however the file was fixed.
    """
    config = workspace / "partcad.yaml"
    body = config.read_text()

    config.write_text("parts: [\n")
    with pytest.raises(Exception):
        ctx.reload_changed_packages()
    assert ctx.root is None

    config.write_text(body)
    ctx.reload_changed_packages()
    assert ctx.root is not None
    assert _part(ctx, "//:top") is not None
    assert _part(ctx, "//right:r") is not None


#
# Built for real
#


def _width(ctx, part) -> float:
    box = asyncio.run(part.get_bounding_box_async(ctx))
    return box[3] - box[0]


def test_a_part_edited_after_it_was_built_is_built_again(tmp_path):
    """#1019: 'pc export' wrote the cube as it was before 'cube.py' was edited, until the daemon was stopped.

    The context kept the part it had built, and the key it had worked out from
    the script before the edit, which found the old geometry in the cache even
    once the part was let go of.
    """
    example = os.path.join(os.path.dirname(__file__), "..", "..", "..", "examples", "produce_part_build123d_primitive")
    for name in ("partcad.yaml", "cube.py"):
        shutil.copy(os.path.join(example, name), tmp_path / name)
    ctx = pc.Context(str(tmp_path))
    assert _width(ctx, _part(ctx, "//:cube")) == pytest.approx(5)

    script = tmp_path / "cube.py"
    script.write_text(script.read_text().replace("bd.Box(5, 5, 5)", "bd.Box(9, 5, 5)"))

    # What the daemon does as the next command comes in.
    ctx.reload_changed_packages(["//"])
    assert _width(ctx, _part(ctx, "//:cube")) == pytest.approx(9)
