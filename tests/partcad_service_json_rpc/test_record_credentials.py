#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A credential an implementation is handed is in nothing a run keeps (review X1).

'partcad.implementation_parameters' keeps a credential out of what is logged and
remembered, and a record is remembered: cached whole, and handed out by an
export. A solver writes what it likes into its log and its deck - the files a
person attaches to a bug report - so before a record is stored or handed out,
each of its files is searched for each credential the run was handed, and one
that holds it is not kept. With a fixture implementation that writes the key
everywhere it can, and no solver.
"""

import json
import logging
import os
import sys
import types

import pytest

import partcad
from partcad import records
from partcad.cache import Cache
from partcad.shape import Shape
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
import handed_out  # noqa: E402 - a helper of these tests, on their path
import record  # noqa: E402

KEY = "SEKRET-0f-th3-us3r"

PACKAGE = """\
name: //
parts:
  bracket:
    type: step
    path: bracket.step
    fea:
      loaded:
        fix: [m3-screw]
        load: {hook: 5 kg}
cae:
  fea:
    path: solve.py
    extension: vtu
    keeps:
      inp: {}
      log: {}
      case: {directory: true}
    parameters:
      license_key: {type: string, default: ""}
"""


class Solver:
    """Keeps a deck that is clean, a log and a case that say the key, and writes it into its model where asked."""

    def __init__(self, work):
        # Where it writes before it keeps: the solver's own, outside everything PartCAD keeps.
        self.work = work
        self.runs = []
        self.model_says_key = False
        self.fails = False

    async def run(self, _ctx, _impl, _script, request, final_filepath):
        self.runs.append(request.get("license_key"))
        key = (request.get("license_key") or "").encode("utf-8")
        with open(final_filepath, "wb") as f:
            f.write(b"model, licensed to " + key if self.model_says_key else b"model")
        kept = record.Record(request)
        work = os.path.join(self.work, "run-%d" % len(self.runs))
        os.makedirs(os.path.join(work, "case", "system"), exist_ok=True)
        with open(os.path.join(work, "job.inp"), "wb") as f:
            f.write(b"*NODE\n")
        kept.keep("inp", os.path.join(work, "job.inp"))
        with open(os.path.join(work, "solver.log"), "wb") as f:
            # Past the first piece a file is read in, so that the key is found
            # wherever it falls.
            f.write(b"x" * (records.COPY_PIECE - 3) + b"licence key " + key + b" accepted\n")
        kept.keep("log", os.path.join(work, "solver.log"))
        with open(os.path.join(work, "case", "system", "controlDict"), "wb") as f:
            f.write(b"licenseKey " + key + b";\n")
        with open(os.path.join(work, "case", "boundary"), "wb") as f:
            f.write(b"walls\n")
        kept.keep("case", os.path.join(work, "case"))
        kept.write()
        if self.fails:
            return {"success": False, "exception": "the licence server is down"}
        return {"success": True, "findings": [{"message": "licensed to %s" % key.decode()}]}


@pytest.fixture
def solver(tmp_path, monkeypatch):
    root = tmp_path / "package"
    root.mkdir()
    (root / "partcad.yaml").write_text(PACKAGE)
    (root / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (root / "bracket.step").write_text("ISO-10303-21; bracket")
    monkeypatch.chdir(root)
    fake = Solver(str(tmp_path / "solver-own"))

    async def get_wrapped(shape, _ctx):
        return {"brep": b"geometry"}

    async def boundary(shape, _ctx, _config):
        return [{"interface": "m3-screw", "role": "fix", "location": [[0, 0, 0], [0, 0, 1], 0]}]

    monkeypatch.setattr(Shape, "get_wrapped", get_wrapped)
    monkeypatch.setattr(Shape, "_analysis_boundary_async", boundary)
    monkeypatch.setattr(Shape, "_run_implementation_async", fake.run)

    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    monkeypatch.setattr(session.partcad_ctx.user_config, "cae_fea_implementation", "//:fea")
    state = tmp_path / "state"
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(state))
    session.partcad_ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "cache"),
            cache_min_entry_size=1,
            cache_max_entry_size=64 * 1024 * 1024,
        ),
    )
    return types.SimpleNamespace(session=session, fake=fake, tmp_path=tmp_path)


def _export(solver, kind, key=KEY):
    params = {"object": "bracket", "format": kind, "scenario": "loaded"}
    if key is not None:
        params["impl_params"] = ["license_key=%s" % key]
    return handed_out.read(operations.cae_export(solver.session, params))


def _holding(tmp_path, needle=KEY.encode("utf-8")):
    """Every file under 'tmp_path' - the records, the cache entries, the model - whose bytes hold 'needle'.

    But for what the fixture solver wrote before it kept it, which is the solver's own.
    """
    found = []
    for root, dirs, names in os.walk(tmp_path):
        dirs[:] = [d for d in dirs if os.path.join(root, d) != os.path.join(str(tmp_path), "solver-own")]
        for name in names:
            path = os.path.join(root, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                if needle in f.read():
                    found.append(os.path.relpath(path, tmp_path))
    return found


def _bytes_of(answer):
    return b"".join(
        content if isinstance(content, bytes) else str(content).encode()
        for each in answer.get("exports") or ()
        for content in (file.get("content") for file in each.get("files") or ())
    )


def _said(caplog, text):
    return sum(text in record_.getMessage() for record_ in caplog.records)


def test_a_kept_file_or_directory_that_holds_a_credential_is_kept_nowhere(solver, caplog):
    caplog.set_level(logging.WARNING)
    answer = _export(solver, "inp")

    assert solver.fake.runs == [KEY]
    assert _bytes_of(answer) == b"*NODE\n"
    # Neither in the record, nor in the cache entry it was stored as, nor in what was handed out.
    assert _holding(solver.tmp_path) == []
    assert KEY not in json.dumps(answer, default=str)
    # Each said once, by its name and never by what it held.
    log_said = "the FEA run's 'solver.log' holds a credential it was handed, so it is not kept"
    case_said = "the FEA run's 'case' holds a credential it was handed, so it is not kept"
    assert _said(caplog, log_said) == 1
    assert _said(caplog, case_said) == 1
    assert KEY not in caplog.text

    # What is left out is a type this run did not write; the rest is as it was.
    for kind in ("log", "case"):
        caplog.clear()
        left_out = _export(solver, kind)
        assert left_out["exports"] == []
        assert left_out["failed"] == ["//:bracket: FEA 'loaded'"]
        assert "keeps '%s', and this run wrote none: it wrote 'inp'" % kind in caplog.text
    # Read back from the cache, never solved again, and said again from there.
    caplog.clear()
    again = _export(solver, "inp")
    assert solver.fake.runs == [KEY]
    assert _bytes_of(again) == b"*NODE\n"
    assert _said(caplog, log_said) == 1
    assert _holding(solver.tmp_path) == []


def test_a_model_that_holds_a_credential_is_not_handed_out(solver, caplog):
    caplog.set_level(logging.WARNING)
    solver.fake.model_says_key = True

    shape = solver.session.partcad_ctx.get_part("//:bracket")
    import asyncio

    answer = asyncio.run(
        shape.analyze_async(
            solver.session.partcad_ctx, "fea", scenario="loaded", impl_params={"license_key": KEY}, kept_files=True
        )
    )

    assert answer["filepath"] is None
    assert "the model it wrote holds a credential it was handed, so it is not kept or handed out" in caplog.text
    assert sorted(answer["kept"]) == ["inp"]
    assert _holding(solver.tmp_path) == []
    assert KEY not in caplog.text


def test_a_run_that_failed_leaves_no_credential_in_its_record(solver):
    solver.fake.fails = True

    answer = _export(solver, "inp")

    assert answer["failed"] == ["//:bracket: FEA 'loaded'"]
    assert solver.fake.runs == [KEY]
    assert _holding(solver.tmp_path) == []


def test_a_run_handed_no_credential_searches_nothing(solver, monkeypatch):
    """Nothing of a record is read here for this when there is nothing to look for: a result is the drawing process's to read."""

    def searched(*_args, **_kwargs):
        raise AssertionError("a record was searched with no credential to look for")

    monkeypatch.setattr(records, "holds_any", searched)

    answer = _export(solver, "log", key=None)

    assert b"licence key  accepted" in _bytes_of(answer)


# --- The record itself ------------------------------------------------------


def _record(tmp_path, kept, files):
    directory = tmp_path / "state" / "analyze" / "run"
    directory.mkdir(parents=True)
    for name, content in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    (directory / records.MANIFEST).write_text(json.dumps({"version": 1, "result": records.RESULT, "kept": kept}))
    return str(directory)


@pytest.mark.parametrize("piece", [4, 7, 1 << 20])
def test_a_credential_split_across_two_pieces_is_found(tmp_path, monkeypatch, piece):
    monkeypatch.setattr(records, "COPY_PIECE", piece)
    directory = _record(tmp_path, {}, {"a.log": b"...." + KEY.encode() + b"...", "b.log": b"nothing here"})

    assert records.holds_any(directory, "a.log", [KEY.encode()])
    assert not records.holds_any(directory, "b.log", [KEY.encode()])
    assert not records.holds_any(directory, "missing.log", [KEY.encode()])
    assert not records.holds_any(directory, "a.log", [b""])


def test_what_holds_a_credential_is_taken_out_of_the_record_and_its_manifest(tmp_path):
    directory = _record(
        tmp_path,
        {"log": ["solver.log", "clean.log"], "case": ["case"], "inp": ["job.inp"]},
        {
            "solver.log": b"key " + KEY.encode(),
            "clean.log": b"fine",
            "case/system/controlDict": KEY.encode(),
            "case/boundary": b"walls",
            "job.inp": b"*NODE",
            records.RESULT: b"glTF " + KEY.encode(),
            "partcad-model.vtu": b"model",
        },
    )

    with records.opened(directory) as held:
        taken = records.withhold(held, [KEY, None, ""])
        assert taken == ["case", records.RESULT, "solver.log"]
        assert records.withhold(held, [KEY]) == []
        manifest = records.read(held)

    assert manifest["kept"] == {"log": ["clean.log"], "inp": ["job.inp"]}
    # A result left out is a result the manifest no longer names.
    assert records.RESULT_KEY not in manifest
    assert sorted(records.regular_files(directory)) == ["clean.log", "job.inp", "partcad-model.vtu", records.MANIFEST]
    assert records.withhold(directory, []) == []


def test_a_manifest_that_holds_a_credential_leaves_the_record_keeping_nothing(tmp_path):
    directory = _record(tmp_path, {"log": [KEY + ".log"]}, {KEY + ".log": b"fine"})

    with records.opened(directory) as held:
        assert records.withhold(held, [KEY]) == [records.MANIFEST]
        assert records.read(held) == {"kept": {}}
