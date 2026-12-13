#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'qual.run' -- 'pc qual test' -- as the daemon serves it: its verdict, and what it asks of an interface.

Against a real context of a package written to a temporary directory, asked the
way a warm daemon is: twice, the second time without loading anything again.
The verdict used to be whether an error had been logged, which is not the same
thing: a check that failed without a word passed, and so did a package whose
failure had been said once, as it loaded, by an earlier command.
"""

import pytest
import yaml

import partcad as pc
import partcad.logging as pc_logging
from partcad.qual import registry as qual_registry
from partcad.qual.qualification import BasicQualification
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session

SKETCH = {"type": "basic", "circle": 5}

# An interface that does not build: it inherits one nobody declares.
BROKEN_INTERFACE = {"sketches": {"disc": SKETCH}, "interfaces": {"mount": {"inherits": {"nowhere": ""}}}}

# A sketch refused as the package loads: an interface has its name.
DUPLICATE = {"sketches": {"a": SKETCH, "disc": SKETCH}, "interfaces": {"a": {"ports": ["top"]}}}


@pytest.fixture(autouse=True)
def _no_errors_left_behind():
    pc_logging.reset_errors()
    yield
    pc_logging.reset_errors()


def _verdict(answer):
    """The verdict of an answer, without the receipts the run left (see 'test_qual_receipt_run.py')."""
    return {key: answer[key] for key in ("ok", "failed")}


def _session(tmp_path, package):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(tmp_path))
    return session


class _Silent(BasicQualification):
    """A check that fails every sketch and says nothing about it."""

    def __init__(self):
        super().__init__("silent")

    async def test(self, tests_to_run, ctx, shape, test_ctx={}):
        test_ctx[self.NOT_CACHEABLE] = True
        return self.TEST_FAILED


def test_a_check_that_fails_without_a_word_fails_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(qual_registry, "builtin", lambda concurrency_cap=None: [_Silent()])
    session = _session(tmp_path, {"sketches": {"disc": SKETCH}})

    assert _verdict(operations.qual_run(session, {})) == {"ok": False, "failed": ["//"]}
    assert _verdict(operations.qual_run(session, {"object": "disc"})) == {"ok": False, "failed": ["//:disc: silent"]}
    assert not pc_logging.had_errors


def test_a_run_that_passes_says_so(tmp_path):
    session = _session(tmp_path, {"sketches": {"disc": SKETCH}, "interfaces": {"mount": {"ports": ["top"]}}})
    assert _verdict(operations.qual_run(session, {"filter": "cad"})) == {"ok": True, "failed": []}
    assert _verdict(operations.qual_run(session, {"object": "mount", "interface": True})) == {"ok": True, "failed": []}
    assert not pc_logging.had_errors


def test_what_was_asked_for_and_not_found_fails_the_run(tmp_path):
    session = _session(tmp_path, {"sketches": {"disc": SKETCH}})
    assert _verdict(operations.qual_run(session, {"object": "nosuch", "sketch": True})) == {
        "ok": False,
        "failed": ["//:nosuch"],
    }


def test_a_package_refused_a_declaration_of_fails_on_a_warm_daemon_too(tmp_path):
    session = _session(tmp_path, DUPLICATE)
    first = _verdict(operations.qual_run(session, {"filter": "cad"}))
    assert first == {"ok": False, "failed": ["//"]}

    # The next command, on the context the first one loaded: nothing loads
    # again, so nothing but the run can say it.
    pc_logging.reset_errors()
    assert _verdict(operations.qual_run(session, {"filter": "cad"})) == first
    assert pc_logging.had_errors


@pytest.mark.parametrize(
    "params",
    [
        {"filter": "requirements", "subtypes": ["basic"]},
        {"subtypes": ["topology"]},
        {"filter": "requirements", "object": "mount", "interface": True},
        {"subtypes": ["topology"], "object": "mount", "interface": True},
    ],
    ids=["package-req-test", "package-topology", "named-req-test", "named-topology"],
)
def test_a_run_that_does_not_ask_whether_things_build_asks_nothing_of_an_interface(tmp_path, params):
    """'pc req test' and 'pc qual test --topology' failed on an interface that does not build."""
    session = _session(tmp_path, BROKEN_INTERFACE)
    assert _verdict(operations.qual_run(session, params)) == {"ok": True, "failed": []}
    assert not pc_logging.had_errors


@pytest.mark.parametrize(
    "params, failed",
    [({"filter": "cad"}, ["//"]), ({"filter": "cad", "object": "mount", "interface": True}, ["//:mount"])],
    ids=["package", "named"],
)
def test_a_run_that_asks_whether_things_build_asks_it_of_an_interface(tmp_path, params, failed):
    session = _session(tmp_path, BROKEN_INTERFACE)
    assert _verdict(operations.qual_run(session, params)) == {"ok": False, "failed": failed}
    assert pc_logging.had_errors
