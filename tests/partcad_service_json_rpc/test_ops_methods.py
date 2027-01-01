#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Operations methods that write, and the views: 'ops.views', 'ops.rev.status|stage|new', 'ops.deps.*', 'ops.impact'.

Against a real context of a package in a repository written with pygit2 into a
temporary directory. What each answer says is pinned beside 'partcad.changes',
'partcad.working_copy', 'partcad.usage' and 'partcad.impact' in
'tests/partcad/unit'; what is pinned here is the methods -- what they take,
what they refuse and with which code, and that the checks before a new
revision run on what is staged.
"""

import asyncio
import types

import pygit2
import pytest
import yaml

import partcad as pc
from partcad import working_copy
from partcad_service_json_rpc.core import operations, ops
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.operations import USAGE_ERROR
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_service_json_rpc.rpc.methods import build_registry


def _write(path, config):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config, sort_keys=False))


def _commit(root, message) -> str:
    repo = pygit2.Repository(str(root))
    index = repo.index
    index.read(True)
    index.add_all()
    index.write()
    signature = pygit2.Signature("Test", "test@example.com", 1_700_000_000, 0)
    parents = [] if repo.head_is_unborn else [repo.head.target]
    return str(repo.create_commit("HEAD", signature, signature, message, index.write_tree(), parents))


def _stage(root, path):
    repo = pygit2.Repository(str(root))
    repo.index.read(True)
    repo.index.add(path)
    repo.index.write()


@pytest.fixture
def session(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    pygit2.init_repository(str(root))
    pygit2.Repository(str(root)).config["commit.gpgsign"] = False
    _write(root / "partcad.yaml", {"parts": {"cube": {"type": "basic", "cuboid": 1}}})
    _write(root / "lib" / "partcad.yaml", {"parts": {"peg": {"type": "basic", "cuboid": 2}}})
    first = _commit(root, "first")
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(root), search_root=False)
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    monkeypatch.setattr(working_copy, "_git_executable", lambda: None)
    session.root = root
    session.first = first
    return session


@pytest.mark.parametrize(
    "method, operation",
    [
        ("ops.views", ops.views),
        ("ops.rev.status", ops.rev_status),
        ("ops.rev.stage", ops.rev_stage),
        ("ops.rev.new", ops.rev_new),
        ("ops.deps.add", ops.deps_add),
        ("ops.deps.remove", ops.deps_remove),
        ("ops.deps.update", ops.deps_update),
        ("ops.impact", ops.impact),
        ("ops.hash", ops.object_hash),
    ],
)
def test_they_are_methods_of_the_daemon(method, operation):
    assert build_registry()[method].__wrapped__ is operation


def test_the_views_of_a_package_and_of_an_object(session):
    package = ops.views(session, {"package": "//", "summary": True})
    cube = ops.views(session, {"package": "//", "object": "cube"})

    assert [view["id"] for view in package["views"]] == ["revisions", "dependencies", "usedby", "impact"]
    assert package["summary"]["revisions"]["count"] == 1
    assert "pc ops deps add" in [command["command"] for view in package["views"] for command in view["commands"]]
    assert cube["subject"] == {"package": "//", "object": "//:cube", "kind": "part"}
    assert "pc ops deps add" not in [command["command"] for view in cube["views"] for command in view["commands"]]


def test_a_command_for_a_package_is_refused_for_an_object_in_words_that_say_so(session):
    with pytest.raises(JsonRpcError) as refused:
        ops.deps_add(session, {"package": "//", "object": "cube", "name": "std", "location": "../std"})

    assert str(refused.value) == "deps add applies to a package; //:cube is a part"


def test_status_stage_and_a_new_revision_of_an_object(session, monkeypatch):
    from partcad.qual import report

    tested = []

    async def run_async(ctx, shape, verify=False, subtypes=None):
        # What the tests would say, without building a sandbox to run them in.
        tested.append(shape.project_name)
        return []

    monkeypatch.setattr(report, "run_async", run_async)
    root = session.root
    _write(root / "partcad.yaml", {"parts": {"cube": {"type": "basic", "cuboid": 3}}})

    status = ops.rev_status(session, {"package": "//", "object": "cube"})
    assert [row["name"] for row in status["unstaged"]] == ["cube"] and status["advice"]

    staged = ops.rev_stage(session, {"package": "//", "object": "cube"})
    assert [row["name"] for row in staged["status"]["staged"]] == ["cube"]

    made = ops.rev_new(
        session,
        {
            "package": "//",
            "object": "cube",
            "message": "A bigger cube",
            "author": {"name": "Ann", "email": "ann@example.com"},
            "expect_index": staged["status"]["index"],
        },
    )

    head = pygit2.Repository(str(root)).head.peel(pygit2.Commit)
    assert made["sha"] == str(head.id) and head.author.name == "Ann"
    assert [entry["name"] for entry in made["checks"]] == ["lint", "qual test"]
    assert all(entry["passed"] for entry in made["checks"]), made["checks"]
    # The tests ran on what was staged, not on the files on disk.
    assert tested == ["//@STAGED"]


@pytest.mark.parametrize(
    "prepare, params, code",
    [
        (lambda root: None, {}, "nothing-staged"),
        (
            lambda root: (
                _write(root / "lib" / "partcad.yaml", {"parts": {"peg": {"type": "basic", "cuboid": 5}}}),
                _stage(root, "lib/partcad.yaml"),
                _write(root / "partcad.yaml", {"parts": {"cube": {"type": "basic", "cuboid": 3}}}),
                _stage(root, "partcad.yaml"),
            ),
            {"skip_checks": True},
            "others-staged",
        ),
        (
            lambda root: (
                _write(root / "partcad.yaml", {"parts": {"cube": {"type": "basic", "cuboid": 3}}}),
                _stage(root, "partcad.yaml"),
                (root / "notes.txt").write_text("not staged\n"),
            ),
            {"skip_checks": True},
            "warnings",
        ),
        (
            lambda root: (
                _write(root / "partcad.yaml", {"parts": {"cube": {"type": "basic", "cuboid": 3}}}),
                _stage(root, "partcad.yaml"),
            ),
            {"expect_index": "0" * 40, "skip_checks": True},
            "index-changed",
        ),
    ],
)
def test_a_new_revision_is_refused_with_a_code_and_the_status(session, prepare, params, code):
    prepare(session.root)

    with pytest.raises(JsonRpcError) as refused:
        ops.rev_new(session, {"package": "//", "message": "Change", **params})

    assert refused.value.data["code"] == code
    assert "staged" in refused.value.data["status"]


def test_a_new_revision_needs_a_message(session):
    with pytest.raises(JsonRpcError):
        ops.rev_new(session, {"package": "//", "message": " "})


def test_nothing_is_staged_or_committed_into_a_revision(session):
    for operation in (ops.rev_stage, ops.rev_new):
        with pytest.raises(JsonRpcError):
            operation(session, {"package": "//@%s" % session.first, "message": "x"})


def test_a_dependency_is_added_listed_and_removed_and_its_users_named(session):
    root = session.root
    added = ops.deps_add(session, {"package": "//", "name": "std", "location": "lib"})
    assert added["added"] is True
    session.partcad_ctx.reload_packages(["//"])
    listed = ops.deps_list(session, {"package": "//"})
    assert [row["name"] for row in listed["declared"]] == ["std"]

    config = yaml.safe_load((root / "partcad.yaml").read_text())
    config["parts"]["pin"] = {"type": "alias", "source": "//std:peg"}
    _write(root / "partcad.yaml", config)
    session.partcad_ctx.reload_packages(["//"])

    removed = ops.deps_remove(session, {"package": "//", "name": "std"})

    assert removed["users"] == ["//:pin"]
    assert "std" not in (yaml.safe_load((root / "partcad.yaml").read_text()).get("dependencies") or {})
    with pytest.raises(JsonRpcError):
        ops.deps_remove(session, {"package": "//", "name": "std"})


def test_updating_a_package_with_nothing_tracked_moves_nothing(session):
    answer = ops.deps_update(session, {"package": "//"})

    assert (answer["pinned"], answer["failed"]) == (0, 0) and answer["package"] == "//"


@pytest.mark.parametrize("method", [ops.deps_update, operations.update])
def test_an_update_reaches_the_workspace_s_other_warm_contexts(session, tmp_path, monkeypatch, method):
    """A followed branch moves with no 'partcad.yaml' to say so: a command run in a sub-folder went on with the old one."""
    monkeypatch.setattr(pc.Context, "is_connected", lambda self: True)
    upstream = tmp_path / "upstream"
    pygit2.init_repository(str(upstream), initial_head="main")
    _write(upstream / "partcad.yaml", {"desc": "before"})
    _commit(upstream, "before")
    config = yaml.safe_load((session.root / "partcad.yaml").read_text())
    config["dependencies"] = {"dep": {"type": "git", "url": upstream.as_posix(), "revision": "main"}}
    _write(session.root / "partcad.yaml", config)
    _write(tmp_path / "unrelated" / "partcad.yaml", {"desc": "another workspace"})

    def created(path):
        return operations.context_create(session, {"url": path.as_uri()})["context"]

    def described(context):
        return operations._ctx(session, {"context": context}).get_project("//dep").config_obj["desc"]

    unrelated = created(tmp_path / "unrelated")
    beside, own = created(session.root / "lib"), created(session.root)
    assert beside != own and described(beside) == described(own) == "before"
    kept = session.contexts[unrelated]
    _write(upstream / "partcad.yaml", {"desc": "after"})
    _commit(upstream, "after")

    method(session, {"context": own, "all": True})

    assert described(own) == described(beside) == "after"
    assert session.contexts[unrelated] is kept


def test_used_by_a_package_names_the_packages_that_depend_on_it(session):
    root = session.root
    config = yaml.safe_load((root / "partcad.yaml").read_text())
    config["dependencies"] = {"near": {"type": "local", "path": "lib"}}
    _write(root / "partcad.yaml", config)
    session.partcad_ctx.reload_packages(["//"])

    answer = ops.used_by(session, {"package": "//near", "load": True})

    assert [(row["package"], row["name"], row["type"]) for row in answer["packages"]] == [("//", "near", "local")]


def test_impact_of_what_is_staged_and_of_a_revision_nobody_has_is_refused(session):
    root = session.root
    _write(root / "lib" / "partcad.yaml", {"parts": {"peg": {"type": "basic", "cuboid": 4}}})
    _stage(root, "lib/partcad.yaml")

    staged = ops.impact(session, {"package": "//lib", "from": "HEAD", "to": "STAGED"})

    assert [row["object"] for row in staged["changed"]] == ["//lib:peg"]
    assert staged["affects"][0]["reached"] == "changed"
    with pytest.raises(JsonRpcError):
        ops.impact(session, {"package": "//lib", "from": "no-such-tag"})


def test_a_new_revision_is_refused_without_the_client_s_author_whole(session):
    _write(session.root / "partcad.yaml", {"parts": {"cube": {"type": "basic", "cuboid": 3}}})
    _stage(session.root, "partcad.yaml")

    with pytest.raises(JsonRpcError) as refused:
        ops.rev_new(session, {"package": "//", "message": "Change", "skip_checks": True, "author": {"name": "Ann"}})

    assert "author" in str(refused.value)
    assert str(pygit2.Repository(str(session.root)).head.target) == session.first


def test_the_pins_of_an_imported_package_are_not_moved_from_here(session, monkeypatch):
    import importlib

    update = importlib.import_module("partcad.actions.package.update")
    # As if '//lib' had come through a git import: not one of the workspace's own packages.
    monkeypatch.setattr(update, "workspace_packages", lambda ctx: [ctx.get_project("//")])

    with pytest.raises(JsonRpcError) as refused:
        ops.deps_update(session, {"package": "//lib"})

    assert "imported" in str(refused.value)


def test_a_first_commit_is_compared_with_the_nothing_before_it(session):
    answer = ops.rev_diff(session, {"package": "//", "from": session.first + "~1", "to": session.first})

    assert answer["left"]["missing"] is True and answer["same"] is False
    assert [row["object"] for row in answer["changes"]["objects"]] == ["//:cube"]


def test_a_page_of_revisions_after_a_commit_not_in_the_history_is_refused(session):
    with pytest.raises(JsonRpcError):
        ops.rev_list(session, {"package": "//", "after": "f" * 40})


def test_impact_measures_each_changed_shape_and_runs_the_tests_of_what_it_reaches(session, monkeypatch):
    from partcad import compare as pc_compare
    from partcad.qual import report

    compared = []

    async def compare_async(ctx, reference, current, limits=None, worst=0):
        # What 'pc compare' would say, without building either shape.
        compared.append((reference.project_name, current.project_name))
        return {"volume": 0.5, "mass": None, "passed": False, "worst": 1}

    async def run_async(ctx, shape, verify=False, subtypes=None):
        return [types.SimpleNamespace(name="Big enough", status=report.FAILED)]

    monkeypatch.setattr(pc_compare, "compare_async", compare_async)
    monkeypatch.setattr(report, "run_async", run_async)
    cube = {"type": "basic", "cuboid": 3, "requirements": [{"name": "Big enough"}]}
    _write(session.root / "partcad.yaml", {"parts": {"cube": cube}})
    session.partcad_ctx.reload_packages(["//"])

    found = ops.impact(session, {"package": "//", "measure": True, "test": True})

    (row,) = found["affects"]
    findings = {finding["analyzer"]: finding for finding in row["findings"]}
    # Only what a comparison says of how far it moved; the rest of its report stays in 'pc compare'.
    assert findings["geometry"]["measured"] == {"volume": 0.5, "mass": None, "passed": False}
    assert findings["requirements"]["tested"] == {"passed": False, "failed": ["Big enough"]}
    # HEAD is loaded under the commit it names.
    assert compared == [("//@" + session.first, "//")]


def test_what_cannot_be_measured_or_tested_says_why_rather_than_failing():
    class Nothing:
        """A context in which nothing loads."""

        def _get(self, path):
            return None

        get_part = get_assembly = get_scene = get_sketch = _get

    measure = ops._measure(Nothing(), "HEAD", "WORKTREE")
    test = ops._test(Nothing(), "WORKTREE")
    outside = {"package": "//elsewhere", "name": "bolt", "kind": "part"}
    outside["states"] = {"from": "WORKTREE", "to": "WORKTREE", "outside": True}
    gone = {"package": "//", "name": "cube", "kind": "assembly"}

    assert "not in the repository compared" in measure(outside)["skipped"]
    assert measure(gone) == {"error": "not there at HEAD"}
    assert test({"package": "//", "name": "port", "kind": "interface"}) == {"skipped": "not tested"}
    assert test(gone) == {"error": "could not be loaded"}


@pytest.mark.parametrize(
    "operation, params, said",
    [
        (ops.rev_list, {"limit": "many"}, "'limit' is a number, not 'many'"),
        (ops.rev_list, {"limit": 0}, "'limit' is at least 1"),
        (ops.rev_diff, {"from": 3}, "'from' is a revision, STAGED or WORKTREE, not 3"),
        (ops.rev_diff, {"to": "v1:2"}, "'v1:2' is not a revision: it contains ':'"),
        (ops.deps_add, {"location": "lib"}, "No dependency is named"),
        (ops.deps_add, {"name": "std"}, "No location is given for std"),
        (ops.deps_add, {"name": "std", "location": "lib", "relPath": 3}, "relPath is a directory, given as a string"),
        (ops.deps_add, {"name": "std", "location": "lib", "relPath": 0}, "relPath is a directory, given as a string"),
        (
            ops.deps_add,
            {"name": "std", "location": "lib", "relPath": False},
            "relPath is a directory, given as a string",
        ),
        (ops.deps_add, {"name": "std", "location": "lib", "relPath": []}, "relPath is a directory, given as a string"),
        (ops.deps_add, {"name": "std", "location": "lib", "relPath": {}}, "relPath is a directory, given as a string"),
        (ops.deps_update, {"names": "std"}, "'names' is a list of dependency names"),
        (ops.deps_update, {"recursive": "yes"}, "'recursive' is true or false"),
    ],
)
def test_a_parameter_that_cannot_be_what_it_names_is_refused_in_words_that_say_so(session, operation, params, said):
    with pytest.raises(JsonRpcError) as refused:
        operation(session, {"package": "//", **params})

    assert str(refused.value) == said


def test_a_local_dependency_that_is_no_package_is_not_added(session):
    with pytest.raises(JsonRpcError) as refused:
        ops.deps_add(session, {"package": "//", "name": "bad", "location": "../nothere"})

    assert str(refused.value) == "bad was not added to //"
    assert "bad" not in (yaml.safe_load((session.root / "partcad.yaml").read_text()).get("dependencies") or {})


def test_a_dependency_is_added_with_the_rel_path_it_is_given(session, monkeypatch):
    from partcad.project import Project

    seen = []
    monkeypatch.setattr(
        Project,
        "add_import",
        lambda self, name, location, track=None, rel_path=None, replace=False: seen.append(rel_path) or True,
    )
    ops.deps_add(session, {"package": "//", "name": "std", "location": "https://x/std.tgz", "relPath": "pkg"})
    assert seen == ["pkg"]


def test_a_dependency_the_package_did_not_take_or_give_up_is_refused(session, monkeypatch):
    from partcad.project import Project

    config = yaml.safe_load((session.root / "partcad.yaml").read_text())
    config["dependencies"] = {"near": {"type": "local", "path": "lib"}}
    _write(session.root / "partcad.yaml", config)
    session.partcad_ctx.reload_packages(["//"])
    monkeypatch.setattr(
        Project, "add_import", lambda self, name, location, track=None, rel_path=None, replace=False: False
    )
    monkeypatch.setattr(Project, "remove_import", lambda self, name: False)

    with pytest.raises(JsonRpcError) as added:
        ops.deps_add(session, {"package": "//", "name": "std", "location": "lib"})
    with pytest.raises(JsonRpcError) as removed:
        ops.deps_remove(session, {"package": "//", "name": "near"})

    assert str(added.value) == "std was not added to //"
    assert str(removed.value) == "near was not removed from //"


def test_an_update_that_failed_says_how_many_did(session, monkeypatch):
    stats = {"pinned": 1, "current": 0, "failed": 2}
    monkeypatch.setattr(
        session.partcad.actions.package, "update", lambda ctx, package=None, names=None, recursive=False: dict(stats)
    )

    answer = ops.deps_update(session, {"package": "//", "names": ["near"]})

    assert answer == {**stats, "package": "//"}


@pytest.mark.parametrize(
    "params, package, recursive",
    [
        ({}, "//", False),
        ({"recursive": True}, "//", True),
        ({"all": True}, None, False),
        # The suffix is the flag written on the name, as for every operation that takes a package.
        ({"package": "//..."}, "//", True),
        ({"package": "//lib..."}, "//lib", True),
        ({"package": "//lib/..."}, "//lib", True),
    ],
)
def test_an_update_fetches_below_the_dependencies_only_when_asked_to(session, monkeypatch, params, package, recursive):
    asked = []
    monkeypatch.setattr(
        session.partcad.actions.package,
        "update",
        lambda ctx, package=None, names=None, recursive=False: asked.append((package, recursive))
        or {"pinned": 0, "current": 0, "failed": 0},
    )

    ops.deps_update(session, {"package": "//", **params})

    assert asked == [(package, recursive)]


def test_the_summary_of_an_object_counts_its_own_revisions_dependencies_and_users(session):
    summary = ops.views(session, {"package": "//", "object": "cube", "summary": True})["summary"]

    assert summary["revisions"]["count"] == 1
    assert summary["dependencies"] == {"objects": 0}
    assert summary["usedBy"] == {"objects": 0}


def test_staging_what_has_not_changed_stages_nothing(session):
    staged = ops.rev_stage(session, {"package": "//"})

    assert staged["staged"] == [] and staged["status"]["staged"] == []


def test_the_checks_of_a_new_revision_test_what_was_added_and_not_what_was_removed(session, monkeypatch):
    from partcad.qual import report

    tested = []

    async def run_async(ctx, shape, verify=False, subtypes=None):
        tested.append(shape.name)
        return []

    monkeypatch.setattr(report, "run_async", run_async)
    _write(session.root / "partcad.yaml", {"parts": {"block": {"type": "basic", "cuboid": 2}}})
    _stage(session.root, "partcad.yaml")

    made = ops.rev_new(
        session,
        {"package": "//", "message": "Block", "author": {"name": "Ann", "email": "ann@example.com"}},
    )

    assert tested == ["block"]
    assert [check["name"] for check in made["checks"]] == ["lint", "qual test"]


def test_the_hash_of_an_object_is_the_one_its_cache_is_kept_under(session):
    _write(
        session.root / "partcad.yaml",
        {
            "parts": {
                "cube": {
                    "type": "basic",
                    "cuboid": 1,
                    "parameters": {"size": 1},
                    "manufacturing": {"method": "subtractive", "source": "billet"},
                },
                "billet": {"type": "basic", "cuboid": 2},
            }
        },
    )
    ctx = session.partcad_ctx = pc.Context(str(session.root), search_root=False)

    cube = ops.object_hash(session, {"package": "//", "object": "cube"})
    billet = ops.object_hash(session, {"package": "//", "object": "billet", "kind": "part"})

    assert cube == {
        "package": "//",
        "object": "//:cube",
        "kind": "part",
        "hash": asyncio.run(ctx.get_part("//:cube").get_cache_key_async()),
        "dependencies": {"//:billet": billet["hash"]},
    }
    assert billet["hash"] and billet["hash"] != cube["hash"]
    # An instance is an object of its own, named either way.
    longer = ops.object_hash(session, {"package": "//", "object": "cube", "params": ["size=2"]})
    assert longer["object"] == "//:cube;size=2" and longer["hash"] != cube["hash"]
    assert longer == ops.object_hash(session, {"package": "//", "object": "cube;size=2"})


@pytest.mark.parametrize(
    "params, message",
    [
        ({"package": "//"}, "no object is given"),
        ({"package": "//", "object": "ball"}, "// declares no 'ball'"),
        ({"package": "//", "object": "cube", "kind": "package"}, "a package is not one"),
    ],
)
def test_a_hash_is_refused_of_what_is_no_object(session, params, message):
    with pytest.raises(JsonRpcError) as refused:
        ops.object_hash(session, params)
    assert refused.value.code == USAGE_ERROR
    assert message in str(refused.value)
