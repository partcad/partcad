#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The qualification receipt 'qual.run' -- 'pc qual test' -- and 'qual.report' -- the IDE's tabs -- leave.

Against a real context of a package written to a temporary directory. Only the
'cad' check is asked where that is enough, which is what keeps this quick: which
checks a receipt records is the run's business, and a partial run is the case
that has rules.
"""

import asyncio
import copy
import os

import handed_out  # a helper of these tests, on their path
import pytest
import yaml

import partcad as pc
import partcad.logging as pc_logging
from partcad.qual import receipt
from partcad.qual.basic.cad import CadTest
from partcad.qual.qualification import Qualification
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

PACKAGE = {
    "desc": "Two objects, one made from the other",
    "sketches": {"disc": {"type": "basic", "circle": 5}},
    "parts": {"puck": {"type": "extrude", "sketch": "disc", "depth": 2}},
}


@pytest.fixture(autouse=True)
def _no_errors_left_behind():
    pc_logging.reset_errors()
    yield
    pc_logging.reset_errors()


def _session(tmp_path, package):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(tmp_path))
    return session


def _read(path):
    return receipt.loads(path.read_text(encoding="utf-8"))


def _said(entry, section="tests"):
    """What each test of 'entry' came to; each is recorded with what it was."""
    for value in entry[section].values():
        assert len(value["hash"]) == 32 and ("version" in value) != ("plugin" in value)
    return {name: value["verdict"] for name, value in entry[section].items()}


def test_a_run_leaves_a_receipt_of_what_it_asked(tmp_path):
    answer = operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad"})

    path = tmp_path / receipt.DEFAULT_FILE
    assert answer["ok"] is True
    assert answer["receipts"] == [{"package": "//", "file": receipt.DEFAULT_FILE, "path": str(path), "changed": True}]
    written = _read(path)
    assert written["package"] == "//"
    assert written["verdict"] == "passed"
    assert sorted(written["objects"]) == ["disc", "puck"]
    disc, puck = written["objects"]["disc"], written["objects"]["puck"]
    assert disc["kind"] == "sketch" and puck["kind"] == "part"
    assert _said(disc) == {"cad": "passed"} and _said(puck) == {"cad": "passed"}
    assert puck["tests"]["cad"]["version"] == Qualification.VERSION
    # The hash of an object is the one it has everywhere (see 'partcad.object_hash').
    ctx = pc.Context(str(tmp_path))
    assert disc["hash"] == asyncio.run(ctx.get_sketch("//:disc").get_hash_async())
    assert puck["hash"] == asyncio.run(ctx.get_part("//:puck").get_hash_async())
    # What a part is made from is in its hash, and named with the hash it had.
    assert puck["dependencies"] == {"//:disc": disc["hash"]}
    assert "dependencies" not in disc
    assert path.read_text(encoding="utf-8").startswith(receipt.HEADER)


def test_a_run_that_finds_nothing_new_leaves_the_receipt_as_it_was(tmp_path):
    session = _session(tmp_path, PACKAGE)
    operations.qual_run(session, {"filter": "cad"})
    path = tmp_path / receipt.DEFAULT_FILE
    before = path.read_bytes()

    again = operations.qual_run(session, {"filter": "cad"})
    assert [entry["changed"] for entry in again["receipts"]] == [False]
    # And from nothing loaded, as a daemon started afresh would.
    fresh = operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad"})
    assert [entry["changed"] for entry in fresh["receipts"]] == [False]
    assert path.read_bytes() == before


def test_a_change_moves_the_hash_of_what_is_made_from_it_too(tmp_path):
    operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad"})
    before = _read(tmp_path / receipt.DEFAULT_FILE)["objects"]

    # What people say about a package is not what it is.
    described = dict(PACKAGE, desc="Said otherwise")
    operations.qual_run(_session(tmp_path, described), {"filter": "cad"})
    assert _read(tmp_path / receipt.DEFAULT_FILE)["objects"] == before

    wider = dict(described, sketches={"disc": {"type": "basic", "circle": 6}})
    answer = operations.qual_run(_session(tmp_path, wider), {"filter": "cad"})
    assert [entry["changed"] for entry in answer["receipts"]] == [True]
    after = _read(tmp_path / receipt.DEFAULT_FILE)["objects"]
    assert after["disc"]["hash"] != before["disc"]["hash"]
    assert after["puck"]["hash"] != before["puck"]["hash"]
    assert after["puck"]["dependencies"] == {"//:disc": after["disc"]["hash"]}


def test_a_run_of_one_object_rewrites_that_object_alone(tmp_path):
    operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad"})
    path = tmp_path / receipt.DEFAULT_FILE
    written = _read(path)
    written["objects"]["puck"]["tests"]["other-tool"] = "passed"
    path.write_text(receipt.dumps(written), encoding="utf-8")

    operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad", "object": "disc", "sketch": True})
    assert _read(path)["objects"]["puck"]["tests"] == written["objects"]["puck"]["tests"]
    assert "cad" in written["objects"]["puck"]["tests"]


def test_a_verdict_goes_with_the_version_of_the_check_that_reached_it(tmp_path, monkeypatch):
    """Nothing about the object moved, and the check is another: what the older one said is not kept beside the newer."""
    path = tmp_path / receipt.DEFAULT_FILE
    operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad"})
    operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cmf", "object": "puck"})
    before = _read(path)["objects"]["puck"]
    assert sorted(before["tests"]) == ["cad", "cmf"]

    monkeypatch.setattr(CadTest, "VERSION", CadTest.VERSION + 1)
    operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cmf", "object": "puck"})
    after = _read(path)["objects"]["puck"]
    assert after["hash"] == before["hash"]
    assert after["tests"] == {"cmf": before["tests"]["cmf"]}

    operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad", "object": "puck"})
    again = _read(path)["objects"]["puck"]["tests"]
    assert again["cad"]["version"] == CadTest.VERSION == before["tests"]["cad"]["version"] + 1
    assert again["cad"]["hash"] != before["tests"]["cad"]["hash"]


def test_a_package_names_its_receipt_or_writes_none(tmp_path):
    named = dict(PACKAGE, qual={"receipt": "qualification/receipt.yaml"})
    answer = operations.qual_run(_session(tmp_path, named), {"filter": "cad"})
    assert [entry["file"] for entry in answer["receipts"]] == ["qualification/receipt.yaml"]
    assert (tmp_path / "qualification" / "receipt.yaml").is_file()
    assert not (tmp_path / receipt.DEFAULT_FILE).exists()

    none = dict(PACKAGE, qual={"receipt": False})
    other = tmp_path / "other"
    other.mkdir()
    answer = operations.qual_run(_session(other, none), {"filter": "cad"})
    assert answer["receipts"] == []
    assert sorted(p.name for p in other.iterdir()) == ["partcad.yaml"]
    assert not pc_logging.had_errors


def test_a_file_that_is_not_a_receipt_is_left_alone_and_said_so(tmp_path):
    path = tmp_path / receipt.DEFAULT_FILE
    path.write_text("- somebody else's list\n", encoding="utf-8")

    answer = operations.qual_run(_session(tmp_path, PACKAGE), {"filter": "cad"})

    assert answer["receipts"][0]["changed"] is False
    assert "not a qualification receipt" in answer["receipts"][0]["error"]
    assert path.read_text(encoding="utf-8") == "- somebody else's list\n"
    # A run whose receipt could not be written is not one a commit can carry.
    assert pc_logging.had_errors


def test_a_package_s_own_configuration_is_not_taken_for_its_receipt(tmp_path):
    named = dict(PACKAGE, qual={"receipt": "partcad.yaml"})
    session = _session(tmp_path, named)
    before = (tmp_path / "partcad.yaml").read_bytes()

    answer = operations.qual_run(session, {"filter": "cad"})

    assert "not laid out as one" in answer["receipts"][0]["error"]
    assert (tmp_path / "partcad.yaml").read_bytes() == before
    assert pc_logging.had_errors


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need a privilege there")
def test_a_receipt_is_not_written_out_of_the_package_through_a_link(tmp_path):
    package, elsewhere = tmp_path / "package", tmp_path / "elsewhere"
    package.mkdir()
    elsewhere.mkdir()
    (package / "out").symlink_to(elsewhere, target_is_directory=True)
    named = dict(PACKAGE, qual={"receipt": "out/receipt.yaml"})

    answer = operations.qual_run(_session(package, named), {"filter": "cad"})

    assert "leads out of the package" in answer["receipts"][0]["error"]
    assert list(elsewhere.iterdir()) == []
    assert pc_logging.had_errors


def test_a_name_declared_twice_is_the_object_the_package_serves(tmp_path):
    twice = dict(PACKAGE, sketches=dict(PACKAGE["sketches"], puck={"type": "basic", "circle": 3}))
    answer = operations.qual_run(_session(tmp_path, twice), {"filter": "cad"})

    assert answer["ok"] is False
    written = _read(tmp_path / receipt.DEFAULT_FILE)
    assert written["verdict"] == "failed"
    assert written["problems"] == ["puck: declared again, as a sketch, and refused"]
    assert written["objects"]["puck"]["kind"] == "part"
    assert _said(written["objects"]["puck"]) == {"cad": "passed"}
    assert written["objects"]["puck"]["verdict"] == "passed"


def test_a_name_an_alias_has_is_not_taken_by_a_declaration_refused_for_it(tmp_path):
    aliased = dict(
        PACKAGE,
        parts={"puck": dict(PACKAGE["parts"]["puck"], aliases=["token"])},
        sketches=dict(PACKAGE["sketches"], token={"type": "basic", "circle": 3}),
    )
    answer = operations.qual_run(_session(tmp_path, aliased), {"filter": "cad"})

    assert answer["ok"] is False
    written = _read(tmp_path / receipt.DEFAULT_FILE)
    assert written["problems"] == ["token: declared again, as a sketch, and refused"]
    assert written["objects"].get("token", {}).get("verdict") != "not-made"


def test_an_object_that_cannot_be_made_is_in_the_receipt_as_such(tmp_path):
    broken = dict(PACKAGE, parts=dict(PACKAGE["parts"], missing={"type": "step", "path": "nowhere.step"}))
    answer = operations.qual_run(_session(tmp_path, broken), {"filter": "cad"})

    assert answer["ok"] is False
    written = _read(tmp_path / receipt.DEFAULT_FILE)
    assert written["verdict"] == "failed"
    assert written["objects"]["missing"]["kind"] == "part"
    assert written["objects"]["missing"]["verdict"] == "not-made"
    assert "tests" not in written["objects"]["missing"]
    assert _said(written["objects"]["puck"]) == {"cad": "passed"}


def _report(session, subtypes, verify=True):
    params = {"package": "//", "object": "puck", "kind": "part", "verify": verify, "subtypes": subtypes}
    return operations.qual_report(session, params)


def test_what_the_ide_s_tabs_find_is_in_the_receipt_too(tmp_path):
    session = _session(tmp_path, PACKAGE)
    path = tmp_path / receipt.DEFAULT_FILE

    # Drawing a tab before its checks have run asks nothing, so it records nothing.
    _report(session, ["basic"], verify=False)
    assert not path.exists()

    basic = _report(session, ["basic"])
    asked = {line["name"]: line["status"] for line in basic["tests"]}
    tests = _said(_read(path)["objects"]["puck"])
    assert tests == asked and tests["cad"] == "passed"
    # Only the object the tab is of, with what it is made from among its dependencies.
    assert sorted(_read(path)["objects"]) == ["puck"]
    assert sorted(_read(path)["objects"]["puck"]["dependencies"]) == ["//:disc"]

    # Each tab asks for its own subtypes, and the receipt gathers them.
    topology = _report(session, ["topology"])
    found = {line["name"]: line["status"] for line in topology["tests"]}
    assert found and not set(found) & set(asked)
    assert _said(_read(path)["objects"]["puck"]) == {**asked, **found}

    # And the command line agrees with it about what it found.
    before = path.read_bytes()
    answer = operations.qual_run(_session(tmp_path, PACKAGE), {"object": "puck", "filter": "cad"})
    assert [entry["changed"] for entry in answer["receipts"]] == [False]
    assert path.read_bytes() == before


# What the IDE's Requirements tab checks is the 'requirements' test's, and is recorded as it is.
UNCOLOURED = dict(PACKAGE, parts={"puck": dict(PACKAGE["parts"]["puck"], requirements={"has_color": True})})


def _requirements(session, **params):
    return operations.requirements_check(session, {"package": "//", "verify": True, **params})


def test_what_the_requirements_tab_finds_is_in_the_receipt(tmp_path):
    session = _session(tmp_path, UNCOLOURED)
    path = tmp_path / receipt.DEFAULT_FILE

    operations.requirements_check(session, {"package": "//", "object": "puck", "kind": "part"})
    assert not path.exists()

    _requirements(session, object="puck", kind="part")
    assert _said(_read(path)["objects"]["puck"]) == {"requirements": "failed"}
    assert _read(path)["verdict"] == "failed"

    # And the command line comes to the same.
    before = path.read_bytes()
    answer = operations.qual_run(_session(tmp_path, UNCOLOURED), {"object": "puck", "filter": "requirements"})
    assert answer["ok"] is False
    assert [entry["changed"] for entry in answer["receipts"]] == [False]
    assert path.read_bytes() == before


# A package's own 'requirements:', said of every part it declares.
REQUIRING = dict(PACKAGE, requirements={"has_color": True})


def test_a_package_s_own_requirements_are_its_own_check(tmp_path):
    session = _session(tmp_path, REQUIRING)
    path = tmp_path / receipt.DEFAULT_FILE

    _requirements(session, kind="package")
    written = _read(path)
    assert _said(written) == {"requirements": "failed"}
    assert written["verdict"] == "failed"
    assert written["objects"] == {}

    # A run over the whole package holds it to them too, and agrees.
    before = path.read_bytes()
    answer = operations.qual_run(_session(tmp_path, REQUIRING), {"filter": "requirements"})
    assert answer["ok"] is False
    assert answer["failed"] == ["//"]
    assert _said(_read(path)) == {"requirements": "failed"}

    # One that does not ask for the check leaves its verdict as it was.
    operations.qual_run(_session(tmp_path, REQUIRING), {"filter": "cad"})
    assert _said(_read(path)) == {"requirements": "failed"}
    assert path.read_bytes() != before  # the objects the 'cad' run added

    # And a package that requires nothing of itself has nothing of its own to record.
    plain = tmp_path / "plain"
    plain.mkdir()
    assert operations.qual_run(_session(plain, PACKAGE), {"filter": "requirements"})["ok"] is True
    assert "tests" not in _read(plain / receipt.DEFAULT_FILE)


# A claim of what the puck does once it is placed in a world: run by a plugin, faked here.
SIMULATED = dict(
    PACKAGE,
    parts={
        "puck": dict(
            PACKAGE["parts"]["puck"],
            qual={
                "sim": {
                    "stands": {"scene": "floor", "path": "//sim:engine", "validation": "after.z > 0"},
                    "slides": {"scene": "floor", "path": "//sim:engine", "validation": "after.x < 1"},
                }
            },
        )
    },
)


@pytest.fixture
def engine():
    """The simulator the puck names, by the hash it is told from another version of itself by."""
    return {"hash": "engine-1"}


@pytest.fixture
def simulated(monkeypatch, engine):
    """'partcad.simulation.run_async' answering each simulation's verdict from 'verdicts', and what it was asked."""
    from partcad import simulation as pc_simulation

    verdicts = {"stands": True, "slides": False}
    asked = []

    async def run_async(ctx, shape, kind, declaration, plugin=None, viewport=None, **_):
        asked.append((shape.name, declaration.name, plugin))
        result = pc_simulation.SimulationResult(declaration, "%s:%s" % (shape.project_name, shape.name))
        result.passed = verdicts[declaration.name]
        return result

    async def question_key_async(ctx, shape, kind, declaration):
        return "a run of %s" % declaration.name

    monkeypatch.setattr(pc_simulation, "run_async", run_async)
    monkeypatch.setattr(pc_simulation, "question_key_async", question_key_async)
    monkeypatch.setattr(pc_simulation, "plugin_key", lambda ctx, shape, declaration: engine["hash"])
    return asked


def test_a_simulation_s_verdict_goes_with_the_simulator_that_reached_it(tmp_path, simulated, engine):
    path = tmp_path / receipt.DEFAULT_FILE
    request = {"package": "//", "object": "puck"}
    operations.qual_simulate(_session(tmp_path, SIMULATED), request)
    before = _read(path)["objects"]["puck"]["simulations"]
    assert [value["plugin"] for value in before.values()] == ["engine-1"] * 2

    engine["hash"] = "engine-2"
    operations.qual_simulate(_session(tmp_path, SIMULATED), {**request, "filter": "stands"})
    after = _read(path)["objects"]["puck"]["simulations"]
    assert list(after) == ["stands"]
    assert after["stands"]["plugin"] == "engine-2"
    assert after["stands"]["hash"] != before["stands"]["hash"]


def test_each_simulation_run_is_in_the_receipt(tmp_path, simulated):
    session = _session(tmp_path, SIMULATED)
    path = tmp_path / receipt.DEFAULT_FILE

    answer = handed_out.read(operations.qual_simulate(session, {"package": "//", "object": "puck", "filter": "stands"}))
    assert simulated == [("puck", "stands", None)]
    assert answer["ok"] is True
    assert [entry["file"] for entry in answer["receipts"]] == [receipt.DEFAULT_FILE]
    assert _said(_read(path)["objects"]["puck"], "simulations") == {"stands": "passed"}

    handed_out.read(operations.qual_simulate(session, {"package": "//", "object": "puck"}))
    puck = _read(path)["objects"]["puck"]
    assert _said(puck, "simulations") == {"slides": "failed", "stands": "passed"}
    assert puck["verdict"] == "failed"
    assert sorted(puck["dependencies"]) == ["//:disc"]

    # Run with another simulator than the puck names, it says nothing about the puck's claim.
    before = path.read_bytes()
    simulated.clear()
    answer = handed_out.read(
        operations.qual_simulate(session, {"package": "//", "object": "puck", "plugin": "//other:engine"})
    )
    assert [plugin for _, _, plugin in simulated] == ["//other:engine"] * 2
    assert answer["receipts"] == []
    assert path.read_bytes() == before

    # Named all the same, the simulator the puck names runs the puck's claim.
    simulated.clear()
    answer = handed_out.read(
        operations.qual_simulate(
            session, {"package": "//", "object": "puck", "filter": "stands", "plugin": "//sim:engine"}
        )
    )
    assert simulated == [("puck", "stands", "//sim:engine")]
    assert [(entry["file"], entry["changed"]) for entry in answer["receipts"]] == [(receipt.DEFAULT_FILE, False)]


@pytest.mark.parametrize("verdict", ["passed", "failed"])
def test_a_receipt_written_when_the_check_was_sim_keeps_its_verdict_and_is_written_as_it_was(
    tmp_path, simulated, verdict
):
    """'multibody' is what the check is called; 'sim' is what it is where a verdict is kept, for every release to read."""
    path = tmp_path / receipt.DEFAULT_FILE

    stated = copy.deepcopy(SIMULATED)
    if verdict == "passed":
        del stated["parts"]["puck"]["qual"]["sim"]["slides"]

    operations.qual_run(_session(tmp_path, stated), {"object": "puck", "filter": "sim"})
    first = _read(path)["objects"]["puck"]
    assert _said(first) == {"sim": verdict} and first["verdict"] == verdict

    # A run that does not ask it: the verdict stands, and the object's with it.
    operations.qual_run(_session(tmp_path, stated), {"object": "puck", "filter": "cad"})
    kept = _read(path)["objects"]["puck"]
    assert kept["tests"]["sim"] == first["tests"]["sim"]
    assert _said(kept) == {"cad": "passed", "sim": verdict} and kept["verdict"] == verdict
    # Asked again by its new name, and by a tab, nothing in the file moves.
    before = path.read_bytes()
    operations.qual_run(_session(tmp_path, stated), {"object": "puck", "filter": "multibody"})
    assert path.read_bytes() == before
    operations.qual_report(
        _session(tmp_path, stated), {"object": "puck", "kind": "part", "subtypes": ["sim"], "verify": True}
    )
    assert path.read_bytes() == before


def test_a_run_given_parameters_of_its_own_is_in_no_receipt(tmp_path, simulated):
    """'pc qual test --multibody -I duration=20' asks another question than the puck claims an answer to."""
    session = _session(tmp_path, SIMULATED)
    asked = {"package": "//", "object": "puck", "filter": "stands"}
    for given in (["duration=20"], ["multibody.duration=20"], {"duration": 20}):
        answer = handed_out.read(operations.qual_simulate(session, {**asked, "impl_params": given}))
        assert answer["ok"] is True and answer["receipts"] == []
    assert not (tmp_path / receipt.DEFAULT_FILE).exists()
    with pytest.raises(JsonRpcError, match="is for the 'fea' analysis, and this runs 'multibody'"):
        operations.qual_simulate(session, {**asked, "impl_params": ["fea.mesh_size=1"]})
