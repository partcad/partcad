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

import pytest
import yaml

import partcad as pc
import partcad.logging as pc_logging
from partcad.qual import receipt
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session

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
    assert disc["tests"] == {"cad": "passed"} and puck["tests"] == {"cad": "passed"}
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
    assert _read(path)["objects"]["puck"]["tests"] == {"cad": "passed", "other-tool": "passed"}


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


def test_an_object_that_cannot_be_made_is_in_the_receipt_as_such(tmp_path):
    broken = dict(PACKAGE, parts=dict(PACKAGE["parts"], missing={"type": "step", "path": "nowhere.step"}))
    answer = operations.qual_run(_session(tmp_path, broken), {"filter": "cad"})

    assert answer["ok"] is False
    written = _read(tmp_path / receipt.DEFAULT_FILE)
    assert written["verdict"] == "failed"
    assert written["objects"]["missing"]["kind"] == "part"
    assert written["objects"]["missing"]["verdict"] == "not-made"
    assert "tests" not in written["objects"]["missing"]
    assert written["objects"]["puck"]["tests"] == {"cad": "passed"}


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
    tests = _read(path)["objects"]["puck"]["tests"]
    assert tests == asked and tests["cad"] == "passed"
    # Only the object the tab is of, with what it is made from among its dependencies.
    assert sorted(_read(path)["objects"]) == ["puck"]
    assert sorted(_read(path)["objects"]["puck"]["dependencies"]) == ["//:disc"]

    # Each tab asks for its own subtypes, and the receipt gathers them.
    topology = _report(session, ["topology"])
    found = {line["name"]: line["status"] for line in topology["tests"]}
    assert found and not set(found) & set(asked)
    assert _read(path)["objects"]["puck"]["tests"] == {**asked, **found}

    # And the command line agrees with it about what it found.
    before = path.read_bytes()
    answer = operations.qual_run(_session(tmp_path, PACKAGE), {"object": "puck", "filter": "cad"})
    assert [entry["changed"] for entry in answer["receipts"]] == [False]
    assert path.read_bytes() == before
