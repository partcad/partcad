#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The qualification receipt 'pc qual test' leaves in a package ('partcad.qual.receipt'), piece by piece.

What a run of it writes into a real package is in
'tests/partcad_service_json_rpc/test_qual_receipt_run.py'; this is the rules:
which file, what a partial run keeps, and that a verdict read back from the
cache is recorded as the one the check gave.
"""

import asyncio
import types

import pytest

from partcad import object_hash
from partcad.qual import receipt
from partcad.qual.qualification import Qualification


def _project(qual=None, name="//pkg"):
    config = {} if qual is None else {"qual": qual}
    return types.SimpleNamespace(name=name, config_obj=config)


@pytest.mark.parametrize(
    "qual, expected",
    [
        (None, receipt.DEFAULT_FILE),
        ({}, receipt.DEFAULT_FILE),
        ({"receipt": True}, receipt.DEFAULT_FILE),
        ({"receipt": None}, receipt.DEFAULT_FILE),
        ({"receipt": False}, None),
        ({"receipt": "qualification.yaml"}, "qualification.yaml"),
        ({"receipt": "qual\\receipt.yaml"}, "qual/receipt.yaml"),
        ({"receipt": "./qual/../receipt.yaml"}, "receipt.yaml"),
        # The rest of the section is plugins, which say nothing about the receipt.
        ({"my-plugin": {"type": "python"}}, receipt.DEFAULT_FILE),
    ],
)
def test_the_file_a_package_names(qual, expected):
    assert receipt.file_of(_project(qual)) == expected


@pytest.mark.parametrize(
    "value",
    [
        "../elsewhere.yaml",
        "/etc/receipt.yaml",
        "\\etc\\receipt.yaml",
        "C:/receipt.yaml",
        "C:\\receipt.yaml",
        "C:receipt.yaml",
        "./C:/receipt.yaml",
        "qual/C:/receipt.yaml",
        "receipt.yaml:stream",
        "//server/share/receipt.yaml",
        "..",
        "",
        3,
        ["a"],
    ],
)
def test_a_file_outside_the_package_is_not_written(value, caplog):
    assert receipt.file_of(_project({"receipt": value})) is None
    assert "is not a file inside the package" in caplog.text


def _verdict(verdict, digest="t1"):
    """One verdict as the receipt holds it: with the version of the check and the hash of the test."""
    return {"verdict": verdict, "version": 1, "hash": digest}


def _said(entry, section="tests"):
    """What each test of 'entry' came to, without what it was."""
    return {name: receipt.verdict_in(value) for name, value in entry[section].items()}


# The hash each test has now, as a run asks for it of those it did not run.
_NOW = {name: "t1" for name in ("cad", "cam", "stands", "slides")}


def _found(digest="h1", tests=None, kind="sketch", dependencies=None, made=True, now=None):
    tests = {"cad": receipt.PASSED} if tests is None else tests
    return {
        "kind": kind,
        "hash": digest,
        "dependencies": dict(dependencies or {}),
        "tests": {name: _verdict(verdict) for name, verdict in tests.items()},
        "made": made,
        "current": {"tests": dict(now or _NOW), "simulations": dict(now or _NOW)},
    }


def test_a_first_run_writes_what_it_found():
    written = receipt.merge(
        None,
        "//pkg",
        "p1",
        {
            "b": _found("hb", {"cad": "passed", "defects": "warned"}, dependencies={"//pkg:a": "ha"}),
            "a": _found("ha", {"cad": "failed"}),
        },
    )
    assert written == {
        "package": "//pkg",
        "hash": "p1",
        "verdict": "failed",
        "objects": {
            "a": {"kind": "sketch", "hash": "ha", "verdict": "failed", "tests": {"cad": _verdict("failed")}},
            "b": {
                "kind": "sketch",
                "hash": "hb",
                "dependencies": {"//pkg:a": "ha"},
                "verdict": "passed",
                "tests": {"cad": _verdict("passed"), "defects": _verdict("warned")},
            },
        },
    }
    assert list(written) == ["package", "hash", "verdict", "objects"]
    assert list(written["objects"]["b"]) == ["kind", "hash", "dependencies", "verdict", "tests"]


def test_a_partial_run_keeps_what_it_did_not_run():
    before = receipt.merge(
        None, "//pkg", "p1", {"a": _found("ha", {"cad": "passed", "cam": "failed"}), "b": _found("hb")}
    )
    after = receipt.merge(before, "//pkg", "p1", {"a": _found("ha", {"cam": "passed"})})
    assert _said(after["objects"]["a"]) == {"cad": "passed", "cam": "passed"}
    assert after["objects"]["b"] == before["objects"]["b"]
    assert after["verdict"] == "passed"


def test_a_verdict_of_a_test_that_is_another_now_is_dropped():
    """The object is as it was and the check is not: a newer version of it, a plugin edited, another load declared."""
    before = receipt.merge(None, "//pkg", "p1", {"a": _found("ha", {"cad": "passed", "cam": "passed"})})
    after = receipt.merge(before, "//pkg", "p1", {"a": _found("ha", {"cad": "passed"}, now={"cam": "t2"})})
    assert _said(after["objects"]["a"]) == {"cad": "passed"}
    # And one nobody can tell any more: the check is gone, or its plugin is.
    for now in ({"cad": "t1"}, {"cam": None}):
        after = receipt.merge(before, "//pkg", "p1", {"a": _found("ha", {"cad": "passed"}, now=now)})
        assert _said(after["objects"]["a"]) == {"cad": "passed"}


def test_a_verdict_with_no_hash_of_its_test_stands_for_its_own_run_alone():
    """What a test with no hash found cannot be compared with anything, and neither can what an older PartCAD wrote."""
    before = receipt.merge(None, "//pkg", "p1", {"a": _found("ha", {"cad": "passed", "cam": "passed"})})
    del before["objects"]["a"]["tests"]["cad"]["hash"]
    before["objects"]["a"]["tests"]["cam"] = "passed"
    after = receipt.merge(before, "//pkg", "p1", {"a": _found("ha", {"slides": "passed"})})
    assert _said(after["objects"]["a"]) == {"slides": "passed"}


def test_an_object_with_no_hash_keeps_nothing():
    before = receipt.merge(None, "//pkg", "p1", {"a": _found(None, {"cad": "passed", "cam": "passed"})})
    after = receipt.merge(before, "//pkg", "p1", {"a": _found(None, {"cad": "passed"})})
    assert _said(after["objects"]["a"]) == {"cad": "passed"}


def test_an_older_receipt_still_says_what_failed():
    """A verdict was the word alone before it was recorded with what it is about."""
    failed = {"kind": "part", "hash": "hb", "verdict": "failed", "tests": {"cad": "failed"}}
    older = {"package": "//pkg", "hash": "p1", "verdict": "failed", "objects": {"b": failed}}
    after = receipt.merge(older, "//pkg", "p1", {"a": _found("ha")})
    assert after["objects"]["b"] == failed
    assert after["verdict"] == "failed"


def test_a_changed_object_drops_the_verdicts_on_what_it_was():
    before = receipt.merge(None, "//pkg", "p1", {"a": _found("ha", {"cad": "passed", "cam": "failed"})})
    after = receipt.merge(before, "//pkg", "p1", {"a": _found("ha2", {"cad": "passed"})})
    assert _said(after["objects"]["a"]) == {"cad": "passed"}
    assert after["objects"]["a"]["hash"] == "ha2"


def test_an_object_that_could_not_be_made_has_no_verdicts():
    before = receipt.merge(None, "//pkg", "p1", {"a": _found("ha")})
    after = receipt.merge(before, "//pkg", "p1", {"a": _found("ha", {}, made=False)})
    assert after["objects"]["a"] == {"kind": "sketch", "hash": "ha", "verdict": receipt.NOT_MADE}
    assert after["verdict"] == "failed"


def test_a_whole_package_run_drops_what_the_package_no_longer_declares():
    before = receipt.merge(None, "//pkg", "p1", {"a": _found("ha"), "gone": _found("hg"), "b;size=2": _found("hp")})
    after = receipt.merge(before, "//pkg", "p1", {"a": _found("ha")}, declared={"a", "b"}, problems=[])
    # A parametrized object's entry is that object's.
    assert sorted(after["objects"]) == ["a", "b;size=2"]
    # And one of an object alone touches nothing else.
    alone = receipt.merge(before, "//pkg", "p1", {"a": _found("ha")})
    assert sorted(alone["objects"]) == ["a", "b;size=2", "gone"]


def test_what_was_wrong_with_the_package_as_a_whole_fails_it():
    failed = receipt.merge(None, "//pkg", "p1", {"a": _found("ha")}, declared={"a"}, problems=["mates: a and b"])
    assert failed["verdict"] == "failed"
    assert failed["problems"] == ["mates: a and b"]
    # Kept by a run of one object, which does not know, and dropped by the next whole run.
    assert receipt.merge(failed, "//pkg", "p1", {"a": _found("ha")})["problems"] == ["mates: a and b"]
    cleared = receipt.merge(failed, "//pkg", "p1", {"a": _found("ha")}, declared={"a"}, problems=[])
    assert "problems" not in cleared
    assert cleared["verdict"] == "passed"


def test_what_is_not_partcad_s_stays():
    before = receipt.merge(None, "//pkg", "p1", {"a": _found("ha")})
    before["reviewed-by"] = "someone"
    before["objects"]["a"]["note"] = "checked by hand"
    after = receipt.merge(before, "//pkg", "p2", {"a": _found("ha2")})
    assert after["reviewed-by"] == "someone"
    assert after["objects"]["a"]["note"] == "checked by hand"
    assert list(after["objects"]["a"])[-1] == "note"


def test_the_file_reads_back_as_it_was_written():
    written = receipt.merge(
        None, "//pkg", "p1", {"a": _found("ha", {"cad": "passed"}, dependencies={"//pub/std:nut": "hn"})}
    )
    text = receipt.dumps(written)
    assert text.startswith(receipt.HEADER)
    assert receipt.loads(text) == written
    assert receipt.dumps(receipt.loads(text)) == text
    assert "  a:\n    kind: sketch\n" in text
    # A verdict is a line of its own, whole, so that one that changed is one line of a diff.
    assert "      cad: {verdict: passed, version: 1, hash: t1}\n" in text


def test_a_verdict_is_one_line_however_long_it_is():
    long = {"verdict": "passed", "plugin": "p" * 32, "hash": "h" * 32}
    found = _found("ha", {"cad": "passed"})
    found["tests"] = {"x" * 100: long}
    written = receipt.merge(None, "//pkg", "p1", {"a": found})
    text = receipt.dumps(written)
    assert "x: {verdict: passed, plugin: %s, hash: %s}\n" % ("p" * 32, "h" * 32) in text
    assert receipt.loads(text) == written


@pytest.mark.parametrize(
    "text", ["- a\n- b\n", "[unclosed\n", "name: //pkg\nparts: {}\n", "package: my-app\ntests:\n  unit: pytest\n"]
)
def test_a_file_that_is_not_a_receipt_is_said_so(text):
    with pytest.raises(receipt.ReceiptError):
        receipt.loads(text)


def test_a_file_that_is_not_a_receipt_is_left_as_it_was(tmp_path):
    path = tmp_path / "partcad-qual.yaml"
    path.write_text("package: my-app\ntests:\n  unit: pytest\n", encoding="utf-8")
    with pytest.raises(receipt.ReceiptError):
        receipt._rewrite(str(path), "//pkg", "p1", {"a": _found("ha", {"cad": "passed"})})
    assert path.read_text(encoding="utf-8") == "package: my-app\ntests:\n  unit: pytest\n"


def test_the_receipt_of_a_package_that_moved_is_its_receipt_still(tmp_path):
    path = tmp_path / "partcad-qual.yaml"
    path.write_text(receipt.dumps(receipt.merge(None, "//old", "p1", {"a": _found("ha", {"cad": "passed"})})))
    assert receipt._rewrite(str(path), "//new", "p1", {"b": _found("hb", {"cad": "passed"})})
    written = receipt.loads(path.read_text(encoding="utf-8"))
    assert written["package"] == "//new"
    assert sorted(written["objects"]) == ["a", "b"]


def test_an_empty_file_is_an_empty_receipt():
    assert receipt.loads("") == {}
    assert receipt.loads("{}\n") == {}


def test_object_verdicts():
    assert receipt.object_verdict({"tests": {"a": "passed", "b": "warned", "c": "not-applicable"}}) == "passed"
    assert receipt.object_verdict({"tests": {"a": "passed", "b": "failed"}}) == "failed"
    assert receipt.object_verdict({"verdict": receipt.NOT_MADE}) == receipt.NOT_MADE
    assert receipt.object_verdict({"tests": {"a": "passed"}, "simulations": {"stands": "failed"}}) == "failed"
    assert receipt.object_verdict({"tests": {"a": _verdict("passed"), "b": _verdict("failed")}}) == "failed"
    assert receipt.object_verdict({"tests": {"a": _verdict("passed")}}) == "passed"


def _simulated(digest="ha", tests=None, simulations=None, made=True):
    found = _found(digest, tests if tests is not None else {}, kind="part", made=made)
    found["simulations"] = {name: _verdict(verdict) for name, verdict in (simulations or {}).items()}
    return found


def test_each_simulation_run_is_recorded_beside_the_checks():
    before = receipt.merge(None, "//pkg", "p1", {"a": _simulated(tests={"cad": "passed"})})
    ran = receipt.merge(before, "//pkg", "p1", {"a": _simulated(simulations={"stands": "passed", "slides": "skipped"})})
    assert list(ran["objects"]["a"]) == ["kind", "hash", "verdict", "tests", "simulations"]
    assert _said(ran["objects"]["a"]) == {"cad": "passed"}
    assert _said(ran["objects"]["a"], "simulations") == {"slides": "skipped", "stands": "passed"}

    # One simulation run again, alone, is that one rewritten; and a failure fails the object.
    again = receipt.merge(ran, "//pkg", "p1", {"a": _simulated(simulations={"stands": "failed"})})
    assert _said(again["objects"]["a"], "simulations") == {"slides": "skipped", "stands": "failed"}
    assert again["objects"]["a"]["verdict"] == again["verdict"] == "failed"

    # Another object is another thing to have run them on.
    moved = receipt.merge(again, "//pkg", "p1", {"a": _simulated("ha2", tests={"cad": "passed"})})
    assert "simulations" not in moved["objects"]["a"]
    unmade = receipt.merge(again, "//pkg", "p1", {"a": _simulated(made=False)})
    assert unmade["objects"]["a"] == {"kind": "part", "hash": "ha", "verdict": receipt.NOT_MADE}


@pytest.mark.parametrize(
    "error, passed, expected",
    [(None, True, "passed"), (None, False, "failed"), ("no simulator", None, "failed"), (None, None, "skipped")],
)
def test_a_simulation_run_as_recorded(error, passed, expected):
    assert receipt.simulation_verdict(types.SimpleNamespace(error=error, passed=passed)) == expected


def test_what_is_checked_of_the_package_as_a_whole_is_the_package_s():
    failed = receipt.merge(None, "//pkg", "p1", {"a": _found("ha")}, package_tests={"requirements": _verdict("failed")})
    assert list(failed) == ["package", "hash", "verdict", "tests", "objects"]
    assert failed["tests"] == {"requirements": _verdict("failed")}
    assert failed["verdict"] == "failed"
    # Kept by a run that did not ask, and replaced by one that did.
    asked = {"requirements": "t1"}
    kept = receipt.merge(failed, "//pkg", "p1", {"a": _found("ha")}, package_current=asked)
    assert kept["tests"] == {"requirements": _verdict("failed")}
    met = receipt.merge(failed, "//pkg", "p1", {}, package_tests={"requirements": _verdict("passed")})
    assert met["tests"] == {"requirements": _verdict("passed")}
    assert met["verdict"] == "passed"
    # A verdict on the package as it was is not one on the package as it is.
    assert "tests" not in receipt.merge(failed, "//pkg", "p2", {"a": _found("ha")}, package_current=asked)
    # Nor is one of the check as it was.
    now = {"requirements": "t2"}
    assert "tests" not in receipt.merge(failed, "//pkg", "p1", {"a": _found("ha")}, package_current=now)


def test_what_the_package_s_checks_said_goes_when_what_it_declares_moves():
    """'requirements:' are said of every part a package declares: a part that changed was not what they were said of."""
    passed = receipt.merge(None, "//pkg", "p1", {"a": _found("ha")}, package_tests={"requirements": _verdict("passed")})
    # Kept while what a run finds is what the receipt says.
    asked = {"requirements": "t1"}
    kept = receipt.merge(passed, "//pkg", "p1", {"a": _found("ha")}, package_current=asked)
    assert kept["tests"] == {"requirements": _verdict("passed")}
    # Dropped by any run that finds an object moved, a part of the package alone included...
    assert "tests" not in receipt.merge(passed, "//pkg", "p1", {"a": _found("ha2")}, package_current=asked)
    assert "tests" not in receipt.merge(passed, "//pkg", "p1", {"b": _found("hb")}, package_current=asked)
    # ...or the package declaring one less.
    assert "tests" not in receipt.merge(passed, "//pkg", "p1", {}, declared=set(), package_current=asked)
    # Unless the run asked them again.
    again = receipt.merge(
        passed, "//pkg", "p1", {"a": _found("ha2")}, package_tests={"requirements": _verdict("failed")}
    )
    assert again["tests"] == {"requirements": _verdict("failed")}


def test_a_package_checked_as_a_whole_is_written_with_nothing_else_recorded():
    recorder = receipt.Recorder()
    project = types.SimpleNamespace(name="//pkg")
    recorder.record_package(project, "requirements", "passed")
    assert recorder.packages() == ["//pkg"]
    assert recorder.package_tests("//pkg") == {"requirements": "passed"}
    assert recorder.project("//pkg") is project
    assert recorder.objects("//pkg") == {}


# --------------------------------------------------------------------------- #
# A verdict read back from the cache is recorded as the check gave it         #
# --------------------------------------------------------------------------- #


class _MemoryCache:
    def __init__(self):
        self.entries = {}

    async def read_data_async(self, shape_hash, keys):
        return {k: self.entries.get((shape_hash, k), []) for k in keys}

    async def write_data_async(self, shape_hash, data):
        for key, value in data.items():
            self.entries[(shape_hash, key)] = value


class _Shape:
    kind = "part"

    config = {}

    def __init__(self):
        self.hash = "geometry"
        self.is_manufacturable = True
        self.name = "bracket"
        self.project_name = "//pkg"

    async def prepare_async(self, wait=False):
        pass

    def get_cacheable(self):
        return True


class _NothingToAsk(Qualification):
    """Works out as it runs that it has nothing to ask, as 'tolerance' does of a part with no GD&T."""

    def __init__(self):
        super().__init__("tolerance")
        self.runs = 0

    async def test(self, tests_to_run, ctx, shape, test_ctx={}):
        self.runs += 1
        return self.not_applicable(shape, "no tolerances declared")


class _Warns(Qualification):
    def __init__(self):
        super().__init__("defects")

    async def test(self, tests_to_run, ctx, shape, test_ctx={}):
        return self.warned(shape, "a sliver")


@pytest.mark.parametrize("check, expected", [(_NothingToAsk, "not-applicable"), (_Warns, "warned")])
def test_a_remembered_verdict_is_recorded_as_the_one_worked_out(check, expected, monkeypatch):
    """Recorded as 'passed' on every run after the first, a receipt changed when nothing had."""
    monkeypatch.setattr(Qualification, "MAX_CONCURRENT_TESTS", 8)
    test = check()
    ctx = types.SimpleNamespace(cache_tests=_MemoryCache())
    shape = _Shape()
    verdicts = []
    for _ in range(2):
        recorder = receipt.Recorder()
        assert asyncio.run(receipt.recorded_async(recorder, test, shape, test.test_cached([], ctx, shape)))
        verdicts.append(recorder.objects("//pkg")["bracket"]["tests"])
    assert verdicts == [{test.name: expected}] * 2
    if isinstance(test, _NothingToAsk):
        assert test.runs == 1


@pytest.mark.parametrize("kind", ["part", None])
def test_a_package_that_declares_none_of_a_kind_is_asked_after_its_objects_all_the_same(kind):
    """A repository plugin's package has 'None' for the parts it serves rather than declares (the examples' trees)."""

    def object_config(kind, name):
        raise KeyError(name)

    project = types.SimpleNamespace(
        name="//pub/collection/trees",
        _object_configs={"part": None},
        broken_objects={"part": None},
        object_config=object_config,
    )
    assert asyncio.run(object_hash.uses_async(types.SimpleNamespace(), project, kind, "oak", None)) == {}
    assert object_hash.of_declaration(project, kind, "oak") is None


def test_an_interface_is_recorded_as_built_or_not():
    recorder = receipt.Recorder()
    interface = types.SimpleNamespace(name="mount", project=types.SimpleNamespace(name="//pkg"))

    async def verdict(value):
        return value

    assert asyncio.run(receipt.recorded_interface_async(recorder, interface, verdict(True)))
    assert recorder.objects("//pkg")["mount"]["kind"] == "interface"
    assert recorder.objects("//pkg")["mount"]["tests"] == {"cad": "passed"}
    assert not asyncio.run(receipt.recorded_interface_async(recorder, interface, verdict(False)))
    assert recorder.objects("//pkg")["mount"]["tests"] == {"cad": "failed"}


def test_what_the_ide_s_tabs_found_is_recorded_as_the_command_line_records_it():
    """'qual.report' with 'verify': a line per check, and a check not run has no verdict to record."""
    lines = [
        types.SimpleNamespace(name="cad", status="passed"),
        types.SimpleNamespace(name="defects", status="warned"),
        types.SimpleNamespace(name="tolerance", status=None),
    ]
    recorder = receipt.Recorder()
    receipt.record_results(recorder, _Shape(), lines)
    assert recorder.objects("//pkg")["bracket"]["tests"] == {"cad": "passed", "defects": "warned"}

    # An interface is built or not, which is 'cad': its other lines are about the parts that use it.
    recorder = receipt.Recorder()
    interface = types.SimpleNamespace(name="mount", project=types.SimpleNamespace(name="//pkg"))
    receipt.record_results(recorder, interface, lines)
    assert recorder.objects("//pkg")["mount"]["tests"] == {"cad": "passed"}
