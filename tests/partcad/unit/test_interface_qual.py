#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Qualifying an interface: building it, with a verdict like any other object's.

An interface has no geometry, so no check of 'partcad.qual' applies to it; what
'pc qual test' asks of one is that it can be built -- its ports, and everything
it inherits. That used to answer None, which 'Project.test()' read as a failure
of every package declaring an interface; a declaration that could not be built
raised out of the whole run instead of failing as one object; and the half-built
interface was kept, so it passed the second time it was asked.
"""

import asyncio

import pytest
import yaml

import partcad as pc
import partcad.logging as pc_logging

GOOD = {"interfaces": {"mount": {"ports": {"top": {"location": [[0, 0, 10], [0, 0, 1], 0]}}}}}

# Inherits an interface nobody declares: refused as it is built, by raising.
MISSING_PARENT = {"interfaces": {"mount": {"inherits": {"nowhere": ""}}}}

# A 'ports:' section that is neither a list, a name nor a mapping.
INVALID_PORTS = {"interfaces": {"mount": {"ports": 5}}}


@pytest.fixture(autouse=True)
def _no_errors_left_behind():
    pc_logging.reset_errors()
    yield
    pc_logging.reset_errors()


def _project(tmp_path, package):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    ctx = pc.Context(str(tmp_path))
    return ctx, ctx.get_project("//")


def test_a_package_with_an_interface_that_builds_qualifies(tmp_path):
    ctx, project = _project(tmp_path, GOOD)
    assert project.test(ctx) is True
    assert project.test_log_wrapper(ctx) is True
    assert asyncio.run(project.test_async(ctx)) is True
    assert not pc_logging.had_errors


def test_an_interface_that_builds_qualifies_on_its_own(tmp_path):
    ctx, project = _project(tmp_path, GOOD)
    interface = project.get_interface("mount")
    assert interface.test() is True
    # What the 'test' method of the service, and so the editor, asks of it.
    assert interface.test_log_wrapper(ctx) is True
    assert not pc_logging.had_errors


@pytest.mark.parametrize(
    "package, reason",
    [(MISSING_PARENT, "Failed to find the interface to inherit: nowhere"), (INVALID_PORTS, "Invalid 'ports'")],
    ids=["missing-parent", "invalid-ports"],
)
def test_an_interface_that_does_not_build_fails_the_package_saying_why(tmp_path, monkeypatch, package, reason):
    logged = []
    error = pc_logging.error
    monkeypatch.setattr(pc_logging, "error", lambda *args, **kwargs: (logged.append(args), error(*args, **kwargs)))
    ctx, project = _project(tmp_path, package)
    # A verdict, not an exception out of the whole run.
    assert project.test(ctx) is False
    assert pc_logging.had_errors
    assert any("Qualification failed: //:mount" in str(args[0]) and reason in str(args[0]) for args in logged), logged


@pytest.mark.parametrize("package", [MISSING_PARENT, INVALID_PORTS], ids=["missing-parent", "invalid-ports"])
def test_an_interface_that_does_not_build_fails_every_time_it_is_asked(tmp_path, package):
    """Not half built and kept: a warm daemon asks the same object again on the next run."""
    ctx, project = _project(tmp_path, package)
    interface = project.get_interface("mount")
    assert interface.test() is False
    pc_logging.reset_errors()
    assert interface.test() is False
    assert pc_logging.had_errors
    with pytest.raises(Exception):
        interface.get_ports()


@pytest.mark.parametrize("package", [MISSING_PARENT, INVALID_PORTS], ids=["missing-parent", "invalid-ports"])
@pytest.mark.parametrize("first", ["get_parents", "compatible_with"])
def test_a_failed_build_is_forgotten_whichever_question_started_it(tmp_path, package, first):
    """Asked for its parents first: that builds it too, and a failure there is not kept either."""
    ctx, project = _project(tmp_path, package)
    interface = project.get_interface("mount")
    with pytest.raises(Exception):
        getattr(interface, first)() if first == "get_parents" else interface.compatible_with
    assert interface.ports is None and interface.inherits is None
    assert interface.test() is False


# Mates with an interface nobody declares: logged, and passed over by the build.
MISSING_MATE = {"interfaces": {"mount": {"ports": ["top"], "mates": {"nowhere": {}}}}}


def test_what_the_build_passes_over_fails_it_every_time_it_is_asked(tmp_path, monkeypatch):
    logged = []
    error = pc_logging.error
    monkeypatch.setattr(pc_logging, "error", lambda *args, **kwargs: (logged.append(args), error(*args, **kwargs)))
    ctx, project = _project(tmp_path, MISSING_MATE)
    assert project.test(ctx) is False
    assert any("Failed to find the target interface: //:nowhere" in str(args[0]) for args in logged), logged
    # Built now, so nothing logs the missing mate again but the verdict.
    logged.clear()
    pc_logging.reset_errors()
    assert project.get_interface("mount").test() is False
    assert pc_logging.had_errors
    assert any("Qualification failed: //:mount: Failed to find the target interface" in str(a[0]) for a in logged)


def test_an_alias_fails_with_what_the_interface_it_names_passed_over(tmp_path):
    """An alias is that interface under another name, and is not qualified where that one is not."""
    package = {
        "interfaces": {
            **MISSING_MATE["interfaces"],
            "mount-alias": {"alias": "mount"},
            # An alias of an alias, asked about before either of the others is built.
            "mount-alias-2": {"alias": "mount-alias"},
        }
    }
    ctx, project = _project(tmp_path, package)
    assert project.get_interface("mount-alias-2").test() is False
    assert project.get_interface("mount-alias").test() is False
    assert project.get_interface("mount").test() is False


# What a run asks is what '-f' and the subtype flags select, and of an interface
# only one question can be asked: whether it builds, which is the 'cad' check.


@pytest.mark.parametrize(
    "selection",
    [{"prefix": "requirements"}, {"prefix": "interference"}, {"subtypes": ["topology"]}, {"subtypes": ["other"]}],
    ids=["filter-requirements", "filter-interference", "topology", "other"],
)
def test_a_run_that_does_not_ask_whether_things_build_asks_nothing_of_an_interface(tmp_path, selection):
    """'pc req test' is '--basic -f requirements': it failed every package with an interface that does not build."""
    ctx, project = _project(tmp_path, MISSING_PARENT)
    assert project.test(ctx, **selection) is True
    assert project.test_log_wrapper(ctx, **selection) is True
    assert not pc_logging.had_errors
    # Not built either: the interface was not asked anything.
    assert project.get_interface("mount").ports is None


@pytest.mark.parametrize(
    "selection",
    [{}, {"prefix": "cad"}, {"prefix": "c"}, {"subtypes": ["basic"]}, {"subtypes": ["basic"], "prefix": "cad"}],
    ids=["everything", "filter-cad", "filter-c", "basic", "basic-cad"],
)
def test_a_run_that_asks_whether_things_build_asks_it_of_an_interface(tmp_path, selection):
    ctx, project = _project(tmp_path, MISSING_PARENT)
    assert project.test(ctx, **selection) is False
    assert pc_logging.had_errors


def test_an_interface_answers_the_cad_check_in_its_report(tmp_path):
    """The IDE's Qualification tab: of the checks, 'cad' is the one asked of an interface, and says why it failed."""
    from partcad.qual import report

    ctx, project = _project(
        tmp_path, {"interfaces": {**GOOD["interfaces"], **{"broken": MISSING_PARENT["interfaces"]["mount"]}}}
    )

    listed = {
        result.name: result
        for result in asyncio.run(report.run_async(ctx, project.get_interface("mount"), verify=False))
    }
    assert listed["cad"].status is None
    assert {result.status for name, result in listed.items() if name != "cad"} == {report.NOT_APPLICABLE}

    good = {r.name: r for r in asyncio.run(report.run_async(ctx, project.get_interface("mount")))}
    assert good["cad"].status == report.PASSED

    broken = {r.name: r for r in asyncio.run(report.run_async(ctx, project.get_interface("broken")))}
    assert broken["cad"].status == report.FAILED
    assert any("Failed to find the interface to inherit: nowhere" in f["text"] for f in broken["cad"].findings)
    assert broken["interference"].status == report.NOT_APPLICABLE
