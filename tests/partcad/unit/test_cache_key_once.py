#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an object is keyed on is collected first, and its key is worked out of that once.

An object is asked for its key by whoever builds it and by everything made out
of it, on as many threads. 'CacheHash.get()' used to finish the key in place and
without a lock, so two that asked at the same moment each hashed the object's
files in: "Hash update after being used", and a key that was wrong for the rest
of the process, under which nothing was ever found again.

Collecting has the same rule to keep: what a preparation that failed had added
is not added again by the next one, and nothing is added by a build, nor once
others can have the object.
"""

import asyncio
import logging
import threading
import types

import pytest

import partcad as pc
from partcad import cache_hash as cache_hash_module
from partcad import object_hash
from partcad.assembly_factory_imported import AssemblyFactoryImported
from partcad.assembly_factory_step import AssemblyFactoryStep
from partcad.cache_hash import CacheHash, LateKeyInputError
from partcad.part_factory import SOLID_REQUIRED

# How long a thread here may take before it is taken to have hung, in seconds.
HANG = 20.0

LATE = "Hash update after being used"


def _at_once(count, ask):
    """What 'ask' answers on 'count' threads that all start it at the same moment."""
    barrier, answers = threading.Barrier(count), [None] * count

    def run(index):
        barrier.wait(HANG)
        answers[index] = ask()

    threads = [threading.Thread(target=run, args=(index,), daemon=True) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(HANG)
    assert not any(thread.is_alive() for thread in threads), "a reader of the key hung"
    return answers


def _collected(*files, data="declared"):
    key = CacheHash("pkg:part", cache=True)
    key.add_string(data)
    key.set_dependencies([str(path) for path in files])
    return key


#
# The key
#


def test_every_thread_that_asks_at_once_gets_the_one_key(tmp_path, monkeypatch):
    path = tmp_path / "part.step"
    path.write_text("one")
    expected = _collected(path).get()

    # Held open where the race was: every reader is in the middle of the file at
    # once, unless there is only ever one.
    digest, readers = cache_hash_module.file_digest, []

    def slow(filename):
        readers.append(filename)
        threading.Event().wait(0.1)
        return digest(filename)

    monkeypatch.setattr(cache_hash_module, "file_digest", slow)
    key = _collected(path)
    assert _at_once(8, key.get) == [expected] * 8
    assert key.get() == expected
    assert readers == [str(path)]


def test_an_error_reading_a_file_settles_nothing(tmp_path, monkeypatch):
    """The next caller works the key out, from what was collected and nothing of the attempt that failed."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_text("1")
    second.write_text("2")
    expected = _collected(first, second).get()
    digest, failing = cache_hash_module.file_digest, [True]

    def flaky(filename):
        if filename == str(second) and failing:
            failing.pop()
            raise PermissionError(filename)
        return digest(filename)

    monkeypatch.setattr(cache_hash_module, "file_digest", flaky)
    key = _collected(first, second)
    with pytest.raises(PermissionError):
        key.get()
    assert key.get() == expected


def test_an_input_after_the_key_is_out_is_an_error_in_the_tests():
    key = _collected()
    key.get()
    with pytest.raises(LateKeyInputError, match=LATE):
        key.add_string("late")


def test_and_leaves_the_object_uncached_everywhere_else(monkeypatch, caplog):
    """The key does not cover what came after it, so there is none - rather than another one."""
    monkeypatch.setattr(cache_hash_module, "RAISE_ON_LATE_INPUT", False)
    key = _collected()
    assert key.get() is not None
    with caplog.at_level(logging.WARNING):
        key.add_dict({"late": True})
    assert LATE in caplog.text
    assert key.get() is None
    assert key.continued("pkg:alias").get() is None


def test_a_continued_key_has_the_files_of_the_one_it_continues(tmp_path):
    path = tmp_path / "part.step"
    path.write_text("one")
    keys = set()
    for text in ("one", "two"):
        path.write_text(text)
        continued = _collected(path).continued("pkg:moved")
        continued.add_dict({"offset": [1, 2, 3]})
        keys.add(continued.get())
    assert len(keys) == 2 and None not in keys


def test_a_draft_has_no_key_until_it_is_published(tmp_path):
    path = tmp_path / "part.step"
    path.write_text("one")
    whole = _collected(path)
    declared = _collected(path)

    draft = declared.draft()
    assert draft.get() is None
    # Asked and answered None, it is still open: that settled nothing.
    draft.add_string("prepared")
    assert draft.snapshot().get() is not None
    assert draft.get() is None
    draft.publish()

    # What was collected, then the files: the order there has always been.
    expected = CacheHash("pkg:part", cache=True)
    expected.add_string("declared")
    expected.add_string("prepared")
    expected.set_dependencies([str(path)])
    assert draft.get() == expected.get()
    # And the hash it is a draft of has nothing of it.
    assert declared.get() == whole.get()


def test_adding_to_a_key_read_before_the_preparation_is_reported(monkeypatch, caplog):
    """The one who read it has a key that is short of something; everybody after them gets the whole one."""
    monkeypatch.setattr(cache_hash_module, "RAISE_ON_LATE_INPUT", False)
    declared = _collected()
    declared.get()
    draft = declared.draft()
    with caplog.at_level(logging.WARNING):
        draft.add_string("prepared")
        draft.add_string("and more")
    draft.publish()
    assert caplog.text.count(LATE) == 1

    expected = _collected()
    expected.add_string("prepared")
    expected.add_string("and more")
    assert draft.get() == expected.get()


#
# The objects
#


@pytest.fixture
def package(tmp_path):
    (tmp_path / "partcad.yaml").write_text(
        "parts:\n"
        "  first: {type: step, path: first.step}\n"
        "  second: {type: step, path: second.step}\n"
        "  moved: {type: alias, source: ':first', offset: [[1, 0, 0], [0, 0, 1], 0]}\n"
        "assemblies:\n"
        "  both: {type: assy}\n"
    )
    (tmp_path / "both.assy").write_text("links:\n  - part: first\n  - part: second\n")
    # Only the bytes matter here: nothing is built, only keyed.
    (tmp_path / "first.step").write_text("first")
    (tmp_path / "second.step").write_text("second")
    return tmp_path


def _key(shape):
    return asyncio.run(shape.get_cache_key_async())


def _shapes(ctx):
    return [ctx.get_part(":first"), ctx.get_part(":moved"), ctx._get_assembly(":both")]


def test_an_object_and_what_is_made_of_it_are_keyed_the_same_however_they_are_asked_for(package):
    """The part, an alias of it that moves it, and the assembly linking it, each asked for on threads of its own."""
    expected = [_key(shape) for shape in _shapes(pc.Context(str(package)))]
    assert None not in expected and len(set(expected)) == 3

    for _ in range(10):
        shapes = _shapes(pc.Context(str(package)))
        pending = [shape for shape in shapes for _ in range(2)]
        lock = threading.Lock()

        def ask():
            with lock:
                shape = pending.pop()
            return shape, _key(shape)

        for shape, key in _at_once(len(pending), ask):
            assert key == expected[shapes.index(shape)], shape.name
        assert [_key(shape) for shape in shapes] == expected


def test_a_preparation_that_failed_leaves_nothing_in_the_key(package):
    """What it had added by then used to be added again by the next one: another key, and nothing said about it."""
    expected = _key(pc.Context(str(package))._get_assembly(":both"))
    ctx = pc.Context(str(package))
    assembly, second = ctx._get_assembly(":both"), ctx.get_part(":second")
    add_cache_key_of, failing = assembly.add_cache_key_of, [True]

    async def flaky(source):
        if source is second and failing:
            failing.pop()
            assembly.cacheable = False
            assembly.key_on_required_solid()
            raise OSError("the network went away")
        return await add_cache_key_of(source)

    assembly.add_cache_key_of = flaky
    declared = assembly.hash
    with pytest.raises(OSError):
        _key(assembly)
    assert assembly.hash is declared
    assert assembly.made_from == []
    assert assembly.cacheable and not assembly._keyed_on_required_solid

    assert _key(assembly) == expected
    assert [source.name for source in assembly.made_from] == ["first", "second"]


def test_a_reference_has_no_key_until_all_it_says_of_its_source_is_in_it(tmp_path, monkeypatch):
    """An alias made another way than its source goes on from the source's key, and then resolves its stock."""
    (tmp_path / "partcad.yaml").write_text(
        "parts:\n"
        "  design: {type: step, path: design.step}\n"
        "  stock: {type: step, path: stock.step}\n"
        "  machined: {type: alias, source: ':design', manufacturing: {method: subtractive, source: ':stock'}}\n"
    )
    (tmp_path / "design.step").write_text("design")
    (tmp_path / "stock.step").write_text("stock")
    expected = _key(pc.Context(str(tmp_path)).get_part(":machined"))
    assert expected is not None

    machined, meanwhile = pc.Context(str(tmp_path)).get_part(":machined"), []
    made_of_async = object_hash._made_of_async

    async def asked(shape, found, reference):
        # What another thread reading the hash in the meantime would be given.
        meanwhile.append(shape.hash.get())
        return await made_of_async(shape, found, reference)

    monkeypatch.setattr(object_hash, "_made_of_async", asked)
    assert _key(machined) == expected
    assert meanwhile == [None]


def _reader(factory_class, ctx, **attributes):
    """As much of an assembly's factory as 'part_for' needs, and the assembly it makes parts for."""
    assembly = types.SimpleNamespace(cache_dependencies=["assembly.file"])
    factory = types.SimpleNamespace(
        _parts={},
        name="assembly",
        ctx=ctx,
        project=ctx.get_project(ctx.get_current_project_path()),
        assembly=assembly,
        config={},
        part_name=lambda name: "assembly/element",
        **attributes,
    )
    for name in ("_part_config", "declared_part", "with_components", "implicit_part_prefix"):
        setattr(factory, name, types.MethodType(getattr(factory_class, name), factory))
    return factory, assembly, lambda node: factory_class.part_for(factory, node)


def test_a_part_an_imported_assembly_registers_is_held_to_being_a_solid_before_anybody_can_have_it(package):
    """'requireSolid' used to be added to its key once it was registered, after whoever had read it in between."""
    ctx = pc.Context(str(package))
    impl = types.SimpleNamespace(format_name="ifc")
    factory, _assembly, part_for = _reader(
        AssemblyFactoryImported, ctx, impl=impl, OBJECT_KIND="assembly", solid_required=True
    )
    register_object, keys = factory.project.register_object, []

    def registered(kind, name, obj):
        register_object(kind, name, obj)
        # The first moment another thread can ask the package for it.
        keys.append(_key(factory.project.objects(kind)[name]))

    factory.project.register_object = registered
    node = {"name": "element", "part_file": str(package / "first.step"), "part_type": "step"}
    part = part_for(node)

    assert part.solid_required
    assert keys == [_key(part)] and keys[0] is not None
    assert SOLID_REQUIRED not in part.config

    # And it is a key of its own: the same part of a reader that asks for no solid has another.
    ctx = pc.Context(str(package))
    _factory, _assembly, part_for = _reader(
        AssemblyFactoryImported, ctx, impl=impl, OBJECT_KIND="assembly", solid_required=False
    )
    other = part_for(node)
    assert not other.solid_required
    assert _key(other) not in (None, keys[0])


def test_a_part_the_package_declares_keeps_its_key_when_an_imported_assembly_places_it(package):
    """It can be had without the assembly, so the reader's 'requireSolid' came after whoever had its key by then."""
    text = (package / "partcad.yaml").read_text()
    (package / "partcad.yaml").write_text(
        text.replace("parts:\n", "parts:\n  assembly/element: {type: step, path: second.step}\n", 1)
    )
    ctx = pc.Context(str(package))
    impl = types.SimpleNamespace(format_name="ifc")
    factory, _assembly, part_for = _reader(
        AssemblyFactoryImported, ctx, impl=impl, OBJECT_KIND="assembly", solid_required=True
    )
    declared = factory.project.get_part("assembly/element")
    key = _key(declared)
    assert key is not None

    node = {"name": "element", "part_file": str(package / "first.step"), "part_type": "step"}
    assert part_for(node) is declared
    assert _key(declared) == key
    assert not declared.solid_required


@pytest.mark.parametrize("factory_class", [AssemblyFactoryStep, AssemblyFactoryImported])
def test_a_build_adds_nothing_to_the_files_an_assembly_is_keyed_on(package, factory_class):
    """An assembly is built before its key is asked for as well as after, and used to have a key for each."""
    ctx = pc.Context(str(package))
    impl = types.SimpleNamespace(format_name="ifc")
    _factory, assembly, part_for = _reader(factory_class, ctx, impl=impl, OBJECT_KIND="assembly", solid_required=False)
    keyed_on = assembly.cache_dependencies
    path = str(package / "first.step")
    assert part_for({"name": "element", "part_file": path, "part_type": "step"}) is not None

    assert keyed_on == ["assembly.file"]
    # Said of the assembly all the same ('pc info').
    assert assembly.cache_dependencies == ["assembly.file", path]
