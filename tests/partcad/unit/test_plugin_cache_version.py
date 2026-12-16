#!/usr/bin/env python3
#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for the cache version a repository plugin states in its own code.

The number says when the plugin's answers stopped meaning what they used to
mean. It is read out of the script - parsed, never executed - because the answer
is needed before the plugin can be asked anything: it names both the cache the
answers are kept in and the directory the plugin's own files land in.
"""

import os

import pytest

from partcad import project_factory_external as pfe


class FakeProject:
    """Just enough of a Project to resolve a plugin reference to a file."""

    def __init__(self, name, config_dir, repositories):
        self.name = name
        self.config_dir = str(config_dir)
        self.config_obj = {"repositories": repositories}


class FakeContext:
    """Weak-referenceable, because the memo is keyed by context."""

    def __init__(self, projects=None):
        self._projects = projects or {}

    def get_project(self, name):
        return self._projects.get(name)


@pytest.fixture(autouse=True)
def _forget_previous_answers():
    """The answer is memoized per context; these tests reuse none of them."""
    pfe._declared_versions.clear()
    pfe._plugin_paths.clear()
    pfe._declarations.clear()
    yield
    pfe._declared_versions.clear()
    pfe._plugin_paths.clear()
    pfe._declarations.clear()


def _rewrite(path, body):
    """Rewrite a script, and move its modification time on as well.

    The guard is 'cache_hash.file_fingerprint', which sees the content of a
    script this small whatever its status says; the time is moved too so that
    these tests say nothing about which of the two it went by.
    """
    path.write_text(body)
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def _plugin(tmp_path, body, path="repo.py"):
    (tmp_path / path).write_text(body)
    parent = FakeProject("//pkg", tmp_path, {"repo": {"type": "basic", "path": path}})
    return FakeContext(), parent


def test_the_script_says_which_version_its_answers_are(tmp_path):
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 9\n\n\ndef get(key):\n    return None\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 9


def test_an_annotated_constant_says_it_just_as_well(tmp_path):
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION: int = 4\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 4


def test_a_script_that_says_nothing_is_unversioned(tmp_path):
    # The default, and what every plugin written before this said.
    ctx, parent = _plugin(tmp_path, "def get(key):\n    return None\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 0


def test_the_script_is_parsed_and_not_run(tmp_path):
    """A plugin is a subprocess elsewhere for a reason; this is not the place.

    Reading the number must not import the module, run its top level, or care
    that it would fail if it did.
    """
    ctx, parent = _plugin(
        tmp_path,
        "raise SystemExit('this top level must never run')\n\nCACHE_VERSION = 2\n",
    )
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 2


def test_a_version_that_is_not_a_number_is_refused_rather_than_guessed(tmp_path):
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 'nine'\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 0


def test_true_is_a_typo_and_not_version_one(tmp_path):
    # 'bool' is an 'int' in Python, so this would otherwise read as 1 and move
    # the whole repository to a namespace nobody meant.
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = True\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 0


def test_a_constant_set_inside_something_is_not_the_module_s(tmp_path):
    ctx, parent = _plugin(tmp_path, "def get(key):\n    CACHE_VERSION = 7\n    return CACHE_VERSION\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 0


def test_a_broken_script_costs_the_version_and_not_the_run(tmp_path):
    """A plugin that will not parse has worse problems, and they are not ours."""
    ctx, parent = _plugin(tmp_path, "def get(key)\n    return None\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 0


def test_a_missing_script_costs_the_version_and_not_the_run(tmp_path):
    parent = FakeProject("//pkg", tmp_path, {"repo": {"type": "basic", "path": "gone.py"}})
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:repo") == 0


def test_a_script_found_by_its_default_name_is_read_too(tmp_path):
    """A repository that names no 'path' runs '<name>.py', and that is the one read.

    The loader has always defaulted to it; only this lookup did not, so a
    plugin relying on the default - 'examples/plugin_repository_tree' does -
    could state any version it liked and still be served from version 0.
    """
    (tmp_path / "repo.py").write_text("CACHE_VERSION = 6\n")
    parent = FakeProject("//pkg", tmp_path, {"repo": {"type": "basic"}})
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:repo") == 6


def test_a_default_script_that_is_not_there_costs_the_version_and_not_the_run(tmp_path):
    parent = FakeProject("//pkg", tmp_path, {"repo": {"type": "basic"}})
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:repo") == 0


def test_an_enrich_of_nothing_there_has_no_code_to_version(tmp_path):
    # An 'enrich' repository has no 'path' of its own; one whose source is not
    # declared anywhere has no code at all.
    parent = FakeProject("//pkg", tmp_path, {"repo": {"type": "enrich", "source": "other"}})
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:repo") == 0


# --- an 'enrich' repository: the plugin it runs, and what it gives it ----------------


def test_an_enrich_is_the_version_of_the_plugin_it_runs(tmp_path):
    """It runs the other repository's script, so that script's version is its answers' version too."""
    (tmp_path / "base.py").write_text("CACHE_VERSION = 4\n")
    parent = FakeProject(
        "//pkg",
        tmp_path,
        {"base": {"type": "basic", "path": "base.py"}, "mine": {"type": "enrich", "source": "base", "with": {"a": 1}}},
    )
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:mine") == 4


def test_an_enrich_of_another_package_s_plugin_is_that_plugin_s_version(tmp_path):
    """The catalogue in one package, the plugin it enriches in another - and raising that one moves both."""
    host_dir, mine_dir = tmp_path / "host", tmp_path / "mine"
    host_dir.mkdir()
    mine_dir.mkdir()
    (host_dir / "plugin.py").write_text("CACHE_VERSION = 2\n")
    host = FakeProject("//host", host_dir, {"plugin": {"type": "basic"}})
    mine = FakeProject("//mine", mine_dir, {"catalogue": {"type": "enrich", "source": "//host:plugin"}})
    ctx = FakeContext({"//host": host, "//mine": mine})
    assert pfe.declared_cache_version(ctx, mine, "//mine:catalogue") == 2

    _rewrite(host_dir / "plugin.py", "CACHE_VERSION = 3\n")
    assert pfe.declared_cache_version(ctx, mine, "//mine:catalogue") == 3


def test_an_enrich_of_an_enrich_is_followed_to_the_code(tmp_path):
    (tmp_path / "base.py").write_text("CACHE_VERSION = 5\n")
    parent = FakeProject(
        "//pkg",
        tmp_path,
        {
            "base": {"type": "basic", "path": "base.py"},
            "middle": {"type": "enrich", "source": "base"},
            "top": {"type": "enrich", "project": "this", "source": "middle"},
        },
    )
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:top") == 5


def test_enriches_that_go_round_in_a_circle_end(tmp_path):
    parent = FakeProject(
        "//pkg",
        tmp_path,
        {"one": {"type": "enrich", "source": "two"}, "two": {"type": "enrich", "source": "one"}},
    )
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:one") == 0
    assert pfe.declared_enrich(FakeContext(), parent, "//pkg:one").startswith("[")


def test_an_enrich_that_names_its_package_apart_is_followed_there(tmp_path):
    """'project' and 'source' given separately, as 'PluginFactoryEnrich' takes them."""
    host_dir, mine_dir = tmp_path / "host", tmp_path / "mine"
    host_dir.mkdir()
    mine_dir.mkdir()
    (host_dir / "plugin.py").write_text("CACHE_VERSION = 6\n")
    host = FakeProject("//host", host_dir, {"plugin": {"type": "basic"}})
    mine = FakeProject("//mine", mine_dir, {"catalogue": {"type": "enrich", "project": "//host", "source": "plugin"}})
    ctx = FakeContext({"//host": host, "//mine": mine})
    assert pfe.declared_cache_version(ctx, mine, "//mine:catalogue") == 6
    assert '"source": "//host:plugin"' in pfe.declared_enrich(ctx, mine, "//mine:catalogue")


def _chain(tmp_path, hops, last_with):
    """'hops' enriches, each of the next, the last of a plugin with code."""
    (tmp_path / "base.py").write_text("CACHE_VERSION = 7\n")
    repositories = {"base": {"type": "basic", "path": "base.py"}}
    for i in range(hops):
        source = "hop%d" % (i + 1) if i + 1 < hops else "base"
        repositories["hop%d" % i] = {"type": "enrich", "source": source, "with": {"n": i}}
    repositories["hop%d" % (hops - 1)]["with"] = last_with
    return FakeContext(), FakeProject("//pkg", tmp_path, repositories)


def test_an_enrich_that_runs_another_plugin_now_is_that_plugin_s_version(tmp_path):
    """A daemon holds the context; the enrich's declaration names another plugin, which raises its version later."""
    (tmp_path / "a.py").write_text("CACHE_VERSION = 3\n")
    (tmp_path / "b.py").write_text("CACHE_VERSION = 7\n")
    repositories = {
        "a": {"type": "basic", "path": "a.py"},
        "b": {"type": "basic", "path": "b.py"},
        "mine": {"type": "enrich", "source": "a"},
    }
    ctx, parent = FakeContext(), FakeProject("//pkg", tmp_path, repositories)
    assert pfe.declared_cache_version(ctx, parent, "//pkg:mine") == 3
    repositories["mine"]["source"] = "b"
    assert pfe.declared_cache_version(ctx, parent, "//pkg:mine") == 7
    _rewrite(tmp_path / "b.py", "CACHE_VERSION = 8\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:mine") == 8
    # A child that cannot follow the enrich goes on reading what the root found.
    child = FakeProject("//pkg/mine/sub", tmp_path / "elsewhere", {})
    assert pfe.declared_cache_version(ctx, child, "//pkg:mine") == 8


def test_however_many_enriches_deep_every_one_is_in_the_cache_s_name(tmp_path):
    """As deep as the loader follows them: a hop left out would be one whose changes moved no cache."""
    ctx, parent = _chain(tmp_path, 12, {"index": "a"})
    assert pfe.declared_cache_version(ctx, parent, "//pkg:hop0") == 7
    before = pfe.declared_enrich(ctx, parent, "//pkg:hop0")
    assert '"index": "a"' in before

    ctx, parent = _chain(tmp_path, 12, {"index": "b"})
    assert pfe.declared_enrich(ctx, parent, "//pkg:hop0") != before


def test_a_chain_that_breaks_further_on_does_not_replace_the_whole_one(tmp_path):
    """What was found of it is the answer only where the whole of it never was - and it still names an enrich."""
    ctx, parent = _chain(tmp_path, 3, {"index": "a"})
    whole = pfe.declared_enrich(ctx, parent, "//pkg:hop0")
    del parent.config_obj["repositories"]["hop2"]  # a later package that no longer loads, say
    assert pfe.declared_enrich(ctx, parent, "//pkg:hop0") == whole

    pfe._declarations.clear()
    broken = pfe.declared_enrich(ctx, parent, "//pkg:hop0")
    assert broken.startswith("[") and broken != whole
    assert pfe.repository_hash("/pkg:hop0", 0, broken) != pfe.repository_hash("/pkg:hop0", 0)


def test_a_repository_that_is_no_enrich_declares_nothing_of_another(tmp_path):
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 1\n")
    assert pfe.declared_enrich(ctx, parent, "//pkg:repo") == ""
    # ...so its cache is named as it always was.
    assert pfe.repository_hash("//pkg:repo", 1, "") == pfe.repository_hash("//pkg:repo", 1)


def _catalogue(tmp_path, index):
    host_dir, mine_dir = tmp_path / "host", tmp_path / "mine"
    host_dir.mkdir(exist_ok=True)
    mine_dir.mkdir(exist_ok=True)
    (host_dir / "plugin.py").write_text("CACHE_VERSION = 1\n")
    host = FakeProject("//host", host_dir, {"plugin": {"type": "basic"}})
    mine = FakeProject(
        "//mine",
        mine_dir,
        {"catalogue": {"type": "enrich", "source": "//host:plugin", "with": {"index": index, "site": "a"}}},
    )
    return FakeContext({"//host": host, "//mine": mine}), mine


def test_what_an_enrich_gives_the_plugin_names_its_cache(tmp_path):
    """A catalogue has no version of its own to raise: what it declares is what moves its cache.

    The index it is read from named by the commit that holds it, a new commit
    is a new declaration - and a fresh cache, rather than the answers kept for
    the index it named before.
    """
    ctx, mine = _catalogue(tmp_path, "https://example.com/abc123/index.json")
    before = pfe.declared_enrich(ctx, mine, "//mine:catalogue")
    assert '"index": "https://example.com/abc123/index.json"' in before and "//host:plugin" in before
    first = pfe.repository_hash("/mine:catalogue", 1, before)
    assert first != pfe.repository_hash("/mine:catalogue", 1)

    ctx, mine = _catalogue(tmp_path, "https://example.com/def456/index.json")
    after = pfe.declared_enrich(ctx, mine, "//mine:catalogue")
    assert after != before
    assert pfe.repository_hash("/mine:catalogue", 1, after) != first
    # The same declaration, the same cache, whatever order it is written in.
    assert pfe.repository_hash("/mine:catalogue", 1, after) == pfe.repository_hash("/mine:catalogue", 1, after)


def test_a_child_that_cannot_resolve_the_enrich_gets_the_root_s_declaration(tmp_path):
    """As with the version: only the root resolves it, and the whole hierarchy shares one cache."""
    ctx, mine = _catalogue(tmp_path, "https://example.com/abc123/index.json")
    declared = pfe.declared_enrich(ctx, mine, "//mine:catalogue")
    child_parent = FakeProject("//mine/catalogue/sub", tmp_path / "elsewhere", {})
    lonely = FakeContext()
    pfe._declarations[lonely] = {}
    assert pfe.declared_enrich(lonely, child_parent, "//mine:catalogue") == ""
    assert pfe.declared_enrich(ctx, child_parent, "//mine:catalogue") == declared


def test_the_declaration_is_read_again_once_the_package_changes(tmp_path):
    """A warm daemon re-creates a changed package's hierarchy, whose root resolves it again."""
    ctx, mine = _catalogue(tmp_path, "https://example.com/abc123/index.json")
    before = pfe.declared_enrich(ctx, mine, "//mine:catalogue")
    mine.config_obj["repositories"]["catalogue"]["with"]["index"] = "https://example.com/def456/index.json"
    assert pfe.declared_enrich(ctx, mine, "//mine:catalogue") != before


def test_a_plugin_in_another_package_is_looked_up_there(tmp_path):
    """'plugin:' may name another package; the script is still that package's."""
    (tmp_path / "repo.py").write_text("CACHE_VERSION = 5\n")
    host = FakeProject("//host", tmp_path, {"repo": {"type": "basic", "path": "repo.py"}})
    importer = FakeProject("//other", tmp_path, {})
    ctx = FakeContext({"//host": host})
    assert pfe.declared_cache_version(ctx, importer, "//host:repo") == 5


def test_the_whole_hierarchy_gets_one_answer(tmp_path):
    """Read once per plugin reference, so a child cannot land somewhere else.

    The root resolves it first; a child asks with its own parent, which is the
    plugin-backed package rather than the one that hosts the script, and could
    not resolve the script by itself. It must still get the root's answer, or it
    would compute a different cache namespace and stop sharing the root's.
    """
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 3\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 3

    stranger = FakeProject("//ext", tmp_path, {})
    assert pfe.declared_cache_version(ctx, stranger, "//pkg:repo") == 3
    # ...and on its own it could not have: nothing resolves '//pkg' for it.
    assert pfe.declared_cache_version(FakeContext(), stranger, "//pkg:repo") == 0


def test_another_context_reads_the_script_again(tmp_path):
    """The memo is what keeps one hierarchy consistent, not a cache of its own."""
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 3\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 3

    _rewrite(tmp_path / "repo.py", "CACHE_VERSION = 8\n")
    assert pfe.declared_cache_version(FakeContext(), parent, "//pkg:repo") == 8


def test_the_same_context_reads_it_again_once_the_script_changes(tmp_path):
    """A warm daemon must not go on reporting a version the script withdrew.

    'Context.reload_changed_packages()' drops the packages whose configuration
    changed and keeps the context, so an answer held for the life of a context
    outlives the file it came from. A plugin-backed package is not one of the
    packages that reload looks at either - it has no configuration file to stat.
    The script does, and this is what stats it.
    """
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 3\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 3

    _rewrite(tmp_path / "repo.py", "CACHE_VERSION = 8\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 8

    # ...including a plugin that stops stating one at all.
    _rewrite(tmp_path / "repo.py", "def get(key):\n    return None\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 0


def test_an_unchanged_script_is_not_parsed_twice(tmp_path):
    """The memo still earns its keep: a stat, not a parse, on the way back."""
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 3\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 3

    reads = []
    real = pfe._read_declared_cache_version
    pfe._read_declared_cache_version = lambda *a: (reads.append(a), real(*a))[1]
    try:
        assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 3
        # ...and a child of the hierarchy, which cannot resolve the package.
        assert pfe.declared_cache_version(ctx, FakeProject("//ext", tmp_path, {}), "//pkg:repo") == 3
    finally:
        pfe._read_declared_cache_version = real
    assert reads == []


def test_the_old_place_to_say_it_is_named_when_it_is_still_used(caplog):
    """Says which key it was and what replaced it - and only warns about it.

    The package carrying one is somebody else's, published before this changed.
    Raising it to an error would end every command that reaches an unmigrated
    dependency, which is how this was first noticed: the examples suite aborted
    on a library three packages away.
    """

    class Importer(pfe.ExternalImportConfiguration):
        def __init__(self, config_obj):
            self.config_obj = config_obj
            super().__init__()

    Importer({"plugin": ":repo", "cacheVersion": 3})
    assert "cacheVersion" in caplog.text and pfe.CACHE_VERSION_NAME in caplog.text
    assert [r.levelname for r in caplog.records] == ["WARNING"]

    caplog.clear()
    Importer({"plugin": ":repo"})
    assert "cacheVersion" not in caplog.text


def test_a_child_that_cannot_resolve_the_script_does_not_lose_its_version(tmp_path):
    """A stale memo must be refreshed from the script, not from whoever asked.

    The root is the only caller that can resolve the script; a child of the
    hierarchy asks with its own parent and cannot. So when the script changes,
    the child must re-read the path the root found rather than resolving one of
    its own - otherwise it gets 0, and writing that back leaves every later
    lookup, the root's included, reading 0 from a plugin that says 9.
    """
    ctx, parent = _plugin(tmp_path, "CACHE_VERSION = 3\n")
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 3

    _rewrite(tmp_path / "repo.py", "CACHE_VERSION = 9\n")
    stranger = FakeProject("//ext", tmp_path, {})
    assert pfe.declared_cache_version(ctx, stranger, "//pkg:repo") == 9
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 9


def test_the_version_is_found_among_the_plugin_s_other_constants(tmp_path):
    """Every real plugin states other things at module level, and states them first.

    'ldraw_repo.py' sets some forty constants before anything else; the walk has
    to pass over them rather than stop at the first assignment it sees.
    """
    ctx, parent = _plugin(
        tmp_path,
        "_LDU_MM = 0.4\n" "_STUD_MM = 8\n" "NAMES = {'brick': 1}\n" "CACHE_VERSION = 9\n" "_AFTERWARDS = None\n",
    )
    assert pfe.declared_cache_version(ctx, parent, "//pkg:repo") == 9


# --- where a plugin's answers are kept ---------------------------------------------


def test_two_projects_plugins_of_one_name_are_two_plugins(tmp_path):
    """Every project's root is '//': the reference alone did not tell them apart."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    one = FakeProject("//", first, {"repo": {"type": "basic"}})
    other = FakeProject("//", second, {"repo": {"type": "basic"}})
    path_one = pfe.plugin_object_path(FakeContext(), one, "//:repo")
    path_other = pfe.plugin_object_path(FakeContext(), other, "//:repo")
    assert path_one != path_other
    assert path_one.endswith(":repo") and os.path.normcase(os.path.realpath(first)) in path_one


def test_the_whole_hierarchy_keeps_its_answers_in_one_place(tmp_path):
    """A child asks with the plugin-backed package as its parent, and gets the root's path."""
    root = FakeProject("//pkg", tmp_path, {"repo": {"type": "basic"}})
    ctx = FakeContext()
    path = pfe.plugin_object_path(ctx, root, "//pkg:repo")
    child_parent = FakeProject("//pkg/models", tmp_path / "elsewhere", {})
    assert pfe.plugin_object_path(ctx, child_parent, "//pkg:repo") == path


def test_a_plugin_in_another_package_is_placed_where_that_package_is(tmp_path):
    host_dir = tmp_path / "host"
    host_dir.mkdir()
    host = FakeProject("//host", host_dir, {"repo": {"type": "basic"}})
    importer = FakeProject("//other", tmp_path, {})
    path = pfe.plugin_object_path(FakeContext({"//host": host}), importer, "//host:repo")
    assert path == "%s:repo" % os.path.normcase(os.path.realpath(host_dir))


def test_a_plugin_that_cannot_be_placed_is_its_reference_and_is_not_remembered(tmp_path):
    importer = FakeProject("//other", tmp_path, {})
    ctx = FakeContext()
    assert pfe.plugin_object_path(ctx, importer, "//host:repo") == "//host:repo"
    # Once the package can be loaded, its place is found after all.
    ctx._projects["//host"] = FakeProject("//host", tmp_path, {"repo": {"type": "basic"}})
    assert pfe.plugin_object_path(ctx, importer, "//host:repo").endswith(":repo")
    assert pfe.plugin_object_path(ctx, importer, "//host:repo") != "//host:repo"


def test_a_repository_s_cache_moves_with_the_plugin_s_version_and_partcad_s(monkeypatch):
    from partcad import code_version

    first = pfe.repository_hash("//pkg:repo", 2)
    assert first == pfe.repository_hash("//pkg:repo", 2)
    assert first != pfe.repository_hash("//pkg:repo", 3)
    assert first != pfe.repository_hash("//other:repo", 2)
    # PartCAD's number for what it gives such code moves it too, as it moves the key of every object it serves.
    monkeypatch.setattr(code_version, "PACKAGE_CODE_VERSION", code_version.PACKAGE_CODE_VERSION + 1)
    assert pfe.repository_hash("//pkg:repo", 2) != first
