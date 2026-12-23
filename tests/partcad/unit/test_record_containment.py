#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A record is written by code PartCAD does not trust, and read as if it were (the review of stage 3 part A, P1-P3, P6, P7, P11).

Whatever an implementation leaves in its record - a manifest naming '../..', a
link where the model goes, a named pipe, a link dangling inside a container that
is a path on this machine - is read by the daemon after it ran. Each attack the
review reproduced is rebuilt here, with the files it reached in place, so that a
test sees them reached.
"""

import json
import os
import sys
import threading

import pytest

import partcad as pc
from partcad import cache_artifacts, records
from partcad_utils import exported_names

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import record  # noqa: E402

needs_links = pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")
needs_fifos = pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="named pipes")


def _manifest(directory, kept):
    (directory / records.MANIFEST).write_text(json.dumps({"version": 1, "kept": kept}))


def _within_seconds(function, seconds=10.0):
    """'function()' in a thread, failing the test where it blocks - a named pipe opened to read does."""
    answer = {}
    worker = threading.Thread(target=lambda: answer.setdefault("value", function()), daemon=True)
    worker.start()
    worker.join(seconds)
    assert not worker.is_alive(), "it blocked"
    return answer.get("value")


# --- P7: the manifest is read strictly ---------------------------------------------


@pytest.mark.parametrize(
    "content, said",
    [
        ({"kept": {"x": None}}, "keeps 'x' as NoneType, not a list of names"),
        ({"kept": {"x": "inp"}}, "keeps 'x' as str, not a list of names"),
        ({"kept": {"x": ["."]}}, "it has a '.' part"),
        ({"kept": {"x": ["a\x00b"]}}, "control character U+0000"),
        ({"kept": {"x": ["../../etc/passwd"]}}, "it has a '..' part"),
        ({"kept": {"x": ["s/../../partcad.yaml"]}}, "it has a '..' part"),
        ({"kept": {"x": ["/etc/passwd"]}}, "it is absolute"),
        ({"kept": {"x": ["a//b"]}}, "it has an empty part"),
        ({"kept": {"x": ["a\\b"]}}, "it holds a '\\'"),
        ({"kept": {"x": [3]}}, "it is not text"),
        ({"kept": {"..": ["a"]}}, "keeps a type '..'"),
        ({"kept": {"a/b": ["a"]}}, "keeps a type 'a/b'"),
        ({"kept": ["x"]}, "says 'kept' is list"),
        (["x"], "is not a mapping"),
        ({"version": 2, "kept": {}}, "of layout 2"),
    ],
)
def test_a_manifest_that_is_not_one_keeps_nothing_and_says_why(tmp_path, content, said):
    (tmp_path / "job.inp").write_text("deck")
    (tmp_path / records.MANIFEST).write_text(json.dumps(content))

    read = records.read(str(tmp_path))

    assert read["kept"] == {}
    assert said in read["problem"]


def test_a_manifest_that_is_not_json_keeps_nothing(tmp_path):
    (tmp_path / records.MANIFEST).write_text("{")
    assert "cannot be read as a manifest" in records.read(str(tmp_path))["problem"]


def test_a_manifest_too_large_keeps_nothing(tmp_path):
    (tmp_path / records.MANIFEST).write_bytes(b" " * (records.MANIFEST_LIMIT + 1))
    assert "at most" in records.read(str(tmp_path))["problem"]


@needs_links
def test_a_manifest_that_is_a_link_is_not_followed(tmp_path):
    (tmp_path / "elsewhere.json").write_text(json.dumps({"kept": {"inp": ["job.inp"]}}))
    (tmp_path / "rec").mkdir()
    os.symlink(tmp_path / "elsewhere.json", tmp_path / "rec" / records.MANIFEST)

    read = records.read(str(tmp_path / "rec"))

    assert read["kept"] == {} and "not a regular file" in read["problem"]


@needs_fifos
def test_a_manifest_that_is_a_named_pipe_does_not_block(tmp_path):
    os.mkfifo(tmp_path / records.MANIFEST)

    read = _within_seconds(lambda: records.read(str(tmp_path)))

    assert read["kept"] == {} and "not a regular file" in read["problem"]


# --- P1 (a): no link is followed anywhere on the way -------------------------------


@needs_links
def test_a_link_on_the_way_to_a_kept_name_is_not_followed(tmp_path):
    """'s' -> 'a/b' and 's/../../partcad.yaml' reached the package; held to the record, a link is no way."""
    package = tmp_path / "package"
    rec = package / "state" / "rec"
    (rec / "a" / "b").mkdir(parents=True)
    (package / "partcad.yaml").write_text("name: //\n")
    os.symlink("a/b", rec / "s")
    (rec / "a" / "b" / "x.inp").write_text("via the link")
    _manifest(rec, {"inp": ["s/x.inp"]})

    kept, problems = records.files_of(str(rec), records.read(str(rec)), "inp")

    assert kept == [] and problems == ["'s/x.inp' is not in the record, or is reached through a link"]
    assert records.read_kept(str(rec), "s/x.inp") is None
    # And the review's own names are not names at all.
    assert "problem" in records.read(str(_write(rec, {"inp": ["s/../../partcad.yaml"]})))


def _write(rec, kept):
    _manifest(rec, kept)
    return rec


@needs_links
def test_a_kept_link_and_links_inside_a_kept_directory_are_passed_over(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("not the record's")
    rec = tmp_path / "rec"
    (rec / "case" / "sub").mkdir(parents=True)
    (rec / "case" / "p").write_text("p")
    os.symlink(outside / "secret", rec / "case" / "linked")
    os.symlink(outside, rec / "case" / "sub" / "out")
    os.symlink(outside / "secret", rec / "deck.inp")
    _manifest(rec, {"case": ["case"], "inp": ["deck.inp"]})
    manifest = records.read(str(rec))

    case, case_problems = records.files_of(str(rec), manifest, "case")
    inp, inp_problems = records.files_of(str(rec), manifest, "inp")

    assert case == [records.Kept("case", True, ["p"])]
    assert sorted(case_problems) == ["'case/linked' is a link", "'case/sub/out' is a link"]
    assert inp == [] and inp_problems == ["'deck.inp' is not in the record, or is reached through a link"]


@needs_fifos
def test_a_kept_named_pipe_does_not_block_the_daemon(tmp_path):
    """P3: 'pc version' and 'pc daemon status' hung behind a FIFO an export opened."""
    rec = tmp_path / "rec"
    (rec / "case").mkdir(parents=True)
    os.mkfifo(rec / "job.inp")
    os.mkfifo(rec / "case" / "pipe")
    (rec / "case" / "p").write_text("p")
    _manifest(rec, {"inp": ["job.inp"], "case": ["case"]})
    manifest = records.read(str(rec))

    inp, inp_problems = _within_seconds(lambda: records.files_of(str(rec), manifest, "inp"))
    case, case_problems = _within_seconds(lambda: records.files_of(str(rec), manifest, "case"))

    assert inp == [] and inp_problems == ["'job.inp' is not a regular file or a directory"]
    assert case == [records.Kept("case", True, ["p"])] and case_problems == ["'case/pipe' is not a regular file"]
    assert _within_seconds(lambda: records.read_kept(str(rec), "job.inp")) is None


@needs_links
def test_a_file_swapped_for_a_link_after_it_was_listed_is_not_read(tmp_path):
    rec = tmp_path / "rec"
    rec.mkdir()
    (tmp_path / "secret").write_text("secret")
    (rec / "job.inp").write_text("deck")
    assert records.read_kept(str(rec), "job.inp") == b"deck"
    os.unlink(rec / "job.inp")
    os.symlink(tmp_path / "secret", rec / "job.inp")

    assert records.read_kept(str(rec), "job.inp") is None
    assert not records.is_kept_file(str(rec), "job.inp")


def test_a_name_that_is_kept_twice_or_inside_a_kept_directory_is_handed_out_once(tmp_path):
    rec = tmp_path / "rec"
    (rec / "case").mkdir(parents=True)
    (rec / "case" / "p").write_text("p")
    (rec / "a.inp").write_text("a")
    _manifest(rec, {"x": ["case", "case/p", "a.inp", "a.inp"]})

    kept, _problems = records.files_of(str(rec), records.read(str(rec)), "x")

    assert [name for name, _held in records.exported("s", "x", kept)["files"]] == ["case/p", "a.inp"]


# --- P2: the model goes into the record through no link ----------------------------


@needs_links
def test_the_model_is_copied_into_the_record_over_a_link_and_not_through_it(tmp_path):
    """A link at 'partcad-model.glb' - dangling in a container, a host file here - had the model written onto its target."""
    rec = tmp_path / "rec"
    rec.mkdir()
    victim = tmp_path / "victim"
    victim.write_text("a host file")
    model = tmp_path / "model.glb"
    model.write_bytes(b"glTF")
    os.symlink(victim, rec / "partcad-model.glb")

    records.put(str(rec), "partcad-model.glb", str(model))

    assert victim.read_text() == "a host file"
    assert not os.path.islink(rec / "partcad-model.glb")
    assert records.read_kept(str(rec), "partcad-model.glb") == b"glTF"


def test_the_model_replaces_a_directory_of_its_name(tmp_path):
    rec = tmp_path / "rec"
    (rec / "partcad-model.glb" / "x").mkdir(parents=True)
    model = tmp_path / "model.glb"
    model.write_bytes(b"glTF")

    records.put(str(rec), "partcad-model.glb", str(model))

    assert records.read_kept(str(rec), "partcad-model.glb") == b"glTF"


@pytest.mark.parametrize("name", ["../x", "a/b", "", "."])
def test_the_model_s_name_is_one_part(tmp_path, name):
    with pytest.raises(ValueError):
        records.put(str(tmp_path), name, str(tmp_path))


@needs_links
def test_emptying_a_record_removes_a_link_and_not_what_it_points_at(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("x")
    rec = tmp_path / "rec"
    (rec / "d").mkdir(parents=True)
    os.symlink(outside, rec / "linked-dir")
    os.symlink(outside / "keep", rec / "linked-file")
    (rec / "f").write_text("x")

    records.empty(str(rec))

    assert os.listdir(rec) == []
    assert (outside / "keep").read_text() == "x"


def test_emptying_a_record_says_what_it_could_not_remove(tmp_path, monkeypatch):
    """A directory's content and a file alike: what is left would be the next run's (P15)."""
    rec = tmp_path / "rec"
    (rec / "d").mkdir(parents=True)
    (rec / "d" / "f").write_text("x")

    def refused(path, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(os, "unlink", refused)
    monkeypatch.setattr(os, "remove", refused)
    with pytest.raises(PermissionError):
        records.empty(str(rec))


# --- P6: one function names an object's files, and how an export is laid out ------


@pytest.mark.parametrize(
    "name, suffix, stem",
    [
        ("cube", ".fea.loaded", "cube.fea.loaded"),
        ("cube;width=33", ".fea.loaded", "cube_width_33.fea.loaded"),
        ("asm/link", ".fea", "asm/link.fea"),
    ],
)
def test_an_export_s_stem_is_what_names_the_model(name, suffix, stem):
    from partcad import output

    assert records.stem_of(name, suffix) == stem
    assert os.path.join(*stem.split("/")) == output.name_to_path(name, suffix)


def test_one_kept_directory_is_its_content_and_several_entries_are_each_under_its_own_name(tmp_path):
    rec = tmp_path / "rec"
    for case in ("caseA", "caseB"):
        (rec / case / "system").mkdir(parents=True)
        (rec / case / "system" / "controlDict").write_text(case)
    (rec / "one.x").write_text("1")
    _manifest(rec, {"one": ["caseA"], "both": ["caseA", "caseB", "one.x"]})
    manifest = records.read(str(rec))

    one = records.exported("s", "one", records.files_of(str(rec), manifest, "one")[0])
    both = records.exported("s", "both", records.files_of(str(rec), manifest, "both")[0])

    assert one["files"] == [("system/controlDict", "caseA/system/controlDict")]
    # caseA and caseB collapsed into one 'system/controlDict', which held B.
    assert both["files"] == [
        ("caseA/system/controlDict", "caseA/system/controlDict"),
        ("caseB/system/controlDict", "caseB/system/controlDict"),
        ("one.x", "one.x"),
    ]


@pytest.mark.parametrize(
    "kind, name, avoid, written",
    [
        ("inp", "job.inp", None, "s.inp"),
        ("x", "job.inp", None, "s.x.inp"),
        ("deck", "job", None, "s.deck"),
        ("glb", "m.glb", "s.glb", "s.glb.glb"),
        ("glb", "m.glb", None, "s.glb"),
        ("case", ".hidden", None, "s.case"),
    ],
)
def test_one_file_is_named_by_its_type_and_its_own_extension(kind, name, avoid, written):
    assert exported_names.single("s", kind, name, avoid=avoid) == written


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "a/..",
        "/a",
        "a//b",
        "a/",
        "a\\b",
        "c:x",
        "a\nb",
        "a\x00b",
        "a\x1bb",
        "a\u202eb",
        "a\u2028b",
        "a.",
        "a ",
        "nul",
        "CON.txt",
        "com1.inp",
        # Q12: what 'ntpath.isreserved' refuses, and Windows besides.
        "nul .txt",
        "CONIN$",
        "conout$.log",
        "COM\u00b9",
        "lpt\u00b3.x",
        "a<b",
        "a>b",
        'a"b',
        "a|b",
        "a?b",
        "a*b",
        # Q5 (f): a part longer than a file's name may be.
        "x" * 256,
        "\u0436" * 128,
        None,
        3,
    ],
)
def test_a_name_that_could_be_written_anywhere_else_or_forge_a_line_is_refused(name):
    assert exported_names.problem(name) is not None


@pytest.mark.parametrize(
    "name", ["job.inp", "case/system/controlDict", ".hidden", "a b.inp", "конструкция.step", "x" * 255, "com0", "nul_x"]
)
def test_an_ordinary_name_is_a_name(name):
    assert exported_names.problem(name) is None


# --- P5: a record too large for the cache keeps the analysis's answer in it --------


def test_a_record_too_large_for_the_cache_stores_the_essential_and_says_it_left_the_rest(tmp_path):
    import asyncio
    import types

    from partcad.cache import Cache
    from partcad.cache_hash import CacheHash

    cache = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "state"),
            cache_min_entry_size=1,
            cache_max_entry_size=64 * 1024,
        ),
    )
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "partcad-model.glb").write_bytes(b"glTF")
    (rec / records.MANIFEST).write_text(json.dumps({"kept": {"frd": ["big.frd"]}}))
    (rec / "big.frd").write_bytes(os.urandom(256 * 1024))
    key = CacheHash("analysis", cache=True)
    key.add_string("a run")

    stored = asyncio.run(
        cache_artifacts.store_async(
            cache, key, {"success": True}, directory=str(rec), essential=("partcad-model.glb", records.MANIFEST)
        )
    )
    assert stored == cache_artifacts.PARTIAL
    assert cache_artifacts.entry_limit(cache) == (64 * 1024, "cacheFilesMaxEntrySize")

    records.empty(str(rec))
    result = asyncio.run(cache_artifacts.restore_async(cache, key, directory=str(rec)))

    assert result[cache_artifacts.LEFT_OUT_KEY] is True
    assert sorted(os.listdir(rec)) == sorted(["partcad-model.glb", records.MANIFEST])


def test_without_essentials_a_record_too_large_is_not_cached_at_all(tmp_path):
    import asyncio
    import types

    from partcad.cache import Cache
    from partcad.cache_hash import CacheHash

    cache = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "state"),
            cache_min_entry_size=1,
            cache_max_entry_size=64 * 1024,
        ),
    )
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "big").write_bytes(os.urandom(256 * 1024))
    key = CacheHash("simulation", cache=True)
    key.add_string("a run")

    assert asyncio.run(cache_artifacts.store_async(cache, key, {"success": True}, directory=str(rec))) is False


# --- P6 (c), P11: the record writer -------------------------------------------------


def test_two_sources_are_not_kept_under_one_name(tmp_path):
    """keep('inp', a/job.inp) then keep('inp', b/job.inp) overwrote the first and listed one."""
    for where in ("a", "b"):
        (tmp_path / where).mkdir()
        (tmp_path / where / "job.inp").write_text(where)
    kept = record.Record(directory=str(tmp_path / "rec"))
    kept.keep("inp", str(tmp_path / "a" / "job.inp"))

    with pytest.raises(ValueError, match="is kept already"):
        kept.keep("inp", str(tmp_path / "b" / "job.inp"))
    assert kept.keep("inp", str(tmp_path / "b" / "job.inp"), name="b-job.inp") == "b-job.inp"
    # The same source again is the same file, kept again.
    assert kept.keep("inp", str(tmp_path / "a" / "job.inp")) == "job.inp"
    assert kept.manifest()["kept"] == {"inp": ["job.inp", "b-job.inp"]}
    assert (tmp_path / "rec" / "job.inp").read_text() == "a"


@needs_links
def test_a_kept_directory_is_copied_without_its_links_and_says_which(tmp_path, capsys):
    """P11: a link to a file became a copy, a dangling one raised, one to a parent recursed until the path was too long."""
    case = tmp_path / "case"
    (case / "sub").mkdir(parents=True)
    (case / "p").write_text("p")
    (tmp_path / "secret").write_text("not the case's")
    os.symlink(tmp_path / "secret", case / "to-a-file")
    os.symlink(tmp_path / "nowhere", case / "dangling")
    os.symlink(case, case / "sub" / "parent")

    kept = record.Record(directory=str(tmp_path / "rec"))
    kept.keep("case", str(case))

    copied = sorted(
        os.path.relpath(os.path.join(where, name), tmp_path / "rec" / "case")
        for where, dirs, names in os.walk(tmp_path / "rec" / "case")
        for name in dirs + names
    )
    assert copied == ["p", "sub"]
    said = capsys.readouterr().err
    assert said.count("record: not kept, a link") == 3 and str(case / "to-a-file") in said


@needs_fifos
def test_a_kept_directory_is_copied_without_a_named_pipe(tmp_path, capsys):
    case = tmp_path / "case"
    case.mkdir()
    (case / "p").write_text("p")
    os.mkfifo(case / "pipe")

    _within_seconds(lambda: record.Record(directory=str(tmp_path / "rec")).keep("case", str(case)))

    assert os.listdir(tmp_path / "rec" / "case") == ["p"]
    assert "record: not kept, not a regular file" in capsys.readouterr().err


@needs_links
def test_a_link_is_not_kept(tmp_path):
    (tmp_path / "job.inp").write_text("x")
    os.symlink(tmp_path / "job.inp", tmp_path / "link.inp")

    with pytest.raises(ValueError, match="A link is not kept"):
        record.Record(directory=str(tmp_path / "rec")).keep("inp", str(tmp_path / "link.inp"))


# "/etc/x" is no absolute path on Windows from Python 3.13, but it is still the
# drive's root, outside the record; nor is a name from a backslash inside it.
@pytest.mark.parametrize("name", ["../out.inp", "/etc/x", "\\etc\\x", "a/../../x", "."])
def test_a_kept_name_stays_in_the_record(tmp_path, name):
    (tmp_path / "job.inp").write_text("x")
    with pytest.raises(ValueError):
        record.Record(directory=str(tmp_path / "rec")).keep("inp", str(tmp_path / "job.inp"), name=name)


def test_a_source_on_another_drive_is_not_inside_the_record(monkeypatch):
    def across_drives(paths):
        raise ValueError("Paths don't have the same drive")

    monkeypatch.setattr(os.path, "commonpath", across_drives)
    assert record._inside("D:\\work\\job.inp", "C:\\state\\rec") is False


@pytest.mark.parametrize("name", ["../secret", "a/../../secret", "/etc/hostname", "", "a//b"])
def test_a_name_that_leads_out_of_the_record_opens_nothing(tmp_path, name):
    """R1: read by a name that climbs, a file beside the record - there, readable - came back as the record's."""
    (tmp_path / "secret").write_text("not the record's")
    rec = tmp_path / "rec"
    (rec / "a").mkdir(parents=True)

    assert records.read_kept(str(rec), name) is None
    assert records.open_kept(str(rec), name) is None
    assert not records.is_kept_file(str(rec), name)


def test_several_kept_files_are_each_written_under_its_own_name(tmp_path):
    """R8: two files of one type were written as one, '<stem>.<type>', and the second was lost."""
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "a.inp").write_text("a")
    (rec / "b.inp").write_text("b")
    _manifest(rec, {"inp": ["a.inp", "b.inp"]})

    kept, _problems = records.files_of(str(rec), records.read(str(rec)), "inp")

    assert records.exported("s", "inp", kept) == {
        "stem": "s",
        "whole": True,
        "files": [("a.inp", "a.inp"), ("b.inp", "b.inp")],
    }


# --- Q1: the record's own place, and the directory of records, are never followed ---


def _victim(tmp_path):
    """A directory of this machine's, with a file in it, that a record must never reach."""
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious").write_text("the user's")
    (victim / records.MANIFEST).write_text(json.dumps({"version": 1, "kept": {"txt": ["precious"]}}))
    return victim


def _linked_record(tmp_path, linked):
    """'state/analyze/<hash>' with 'linked' ('record' or 'records') a link to a victim directory."""
    victim = _victim(tmp_path)
    analyze = tmp_path / "state" / "analyze"
    if linked == "records":
        analyze.parent.mkdir(parents=True)
        os.symlink(victim, analyze)
        os.makedirs(victim / "h", exist_ok=True)
        (victim / "h" / "precious").write_text("the user's")
        (victim / "h" / records.MANIFEST).write_text(json.dumps({"version": 1, "kept": {"txt": ["precious"]}}))
    else:
        analyze.mkdir(parents=True)
        os.symlink(victim, analyze / "h")
    return victim, analyze / "h"


def _untouched(victim):
    assert (victim / "precious").read_text() == "the user's"
    assert (victim / records.MANIFEST).exists()
    if (victim / "h").exists():
        assert (victim / "h" / "precious").read_text() == "the user's"


@needs_links
@pytest.mark.parametrize("linked", ["record", "records"])
def test_a_record_replaced_by_a_link_is_read_as_no_record(tmp_path, linked):
    """Q1: 'rmtree(rec); symlink(victim, rec)' - the manifest handed out the victim's files."""
    victim, rec = _linked_record(tmp_path, linked)

    manifest = records.read(str(rec))

    assert manifest["kept"] == {}
    assert records.files_of(str(rec), {"kept": {"txt": ["precious"]}}, "txt")[0] == []
    assert records.open_kept(str(rec), "precious") is None
    assert records.read_kept(str(rec), "precious") is None
    assert records.regular_files(str(rec)) == []
    _untouched(victim)


@needs_links
@pytest.mark.parametrize("linked", ["record", "records"])
def test_emptying_a_record_replaced_by_a_link_removes_the_link_and_empties_nothing_else(tmp_path, linked):
    """Q1: the next run emptied the victim, as the record it was linked in place of."""
    victim, rec = _linked_record(tmp_path, linked)

    assert records.empty(str(rec)) is True

    _untouched(victim)
    assert not os.path.islink(rec) and not os.path.islink(rec.parent)
    assert os.listdir(rec) == []
    # A real record, emptied, is not a replaced one.
    (rec / "x").write_text("x")
    assert records.empty(str(rec)) is False
    assert os.listdir(rec) == []


@needs_links
@pytest.mark.parametrize("linked", ["record", "records"])
def test_the_model_is_not_written_through_a_record_replaced_by_a_link(tmp_path, linked):
    """Q1: the model went into the victim through the linked record."""
    victim, rec = _linked_record(tmp_path, linked)
    model = tmp_path / "model.glb"
    model.write_bytes(b"glTF")

    with pytest.raises(OSError):
        records.put(str(rec), "partcad-model.glb", str(model))
    _untouched(victim)
    assert not (victim / "partcad-model.glb").exists()

    # Made a record again - the link removed - it is written into the record.
    assert records.make_record(str(rec)) is True
    records.put(str(rec), "partcad-model.glb", str(model))
    assert (rec / "partcad-model.glb").read_bytes() == b"glTF"
    _untouched(victim)
    assert not (victim / "partcad-model.glb").exists()


@needs_links
def test_a_file_in_the_place_of_a_record_is_replaced_by_one(tmp_path):
    analyze = tmp_path / "state" / "analyze"
    analyze.mkdir(parents=True)
    (analyze / "h").write_text("not a directory")

    assert records.make_record(str(analyze / "h")) is True
    assert os.path.isdir(analyze / "h") and os.listdir(analyze / "h") == []
    assert records.make_record(str(analyze / "h")) is False


@needs_links
@pytest.mark.parametrize("linked", ["record", "records"])
def test_a_record_replaced_by_a_link_is_not_cached(tmp_path, linked):
    """Q1: the cache packed what the link pointed at, and handed it back as the run's."""
    import asyncio
    import types

    from partcad.cache import Cache
    from partcad.cache_hash import CacheHash

    victim, rec = _linked_record(tmp_path, linked)
    cache = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "cache-state"),
            cache_min_entry_size=1,
            cache_max_entry_size=64 * 1024 * 1024,
        ),
    )
    key = CacheHash("analysis", cache=True)
    key.add_string("a run")

    asyncio.run(cache_artifacts.store_async(cache, key, {"success": True}, directory=str(rec)))
    os.unlink(rec if linked == "record" else rec.parent)
    os.makedirs(rec)
    restored = asyncio.run(cache_artifacts.restore_async(cache, key, directory=str(rec)))

    assert "precious" not in os.listdir(rec)
    assert restored is None or "precious" not in str(restored)
    _untouched(victim)


# --- Q4: whatever reading the manifest raises, the record keeps nothing -------------


def test_a_manifest_nested_past_what_json_reads_keeps_nothing_and_says_why(tmp_path):
    """Q4: '[' * 200000 raised RecursionError out of 'records.read', and failed the analysis."""
    (tmp_path / records.MANIFEST).write_text("[" * 200000)

    read = records.read(str(tmp_path))

    assert read["kept"] == {}
    assert "cannot be read as a manifest" in read["problem"]


def test_a_manifest_that_is_not_utf8_keeps_nothing(tmp_path):
    (tmp_path / records.MANIFEST).write_bytes(b'{"kept": {"x": ["\xff"]}}')

    read = records.read(str(tmp_path))

    assert read["kept"] == {}
    assert "cannot be read as a manifest" in read["problem"]


# --- Q6: a record a run holds is left by a prune ------------------------------------


def _a_record(tmp_path, name="h"):
    record = tmp_path / "state" / "analyze" / name
    records.empty(str(record))
    (record / "deck.inp").write_text("deck")
    return record


def test_a_record_held_is_not_removed_and_one_let_go_is(tmp_path):
    record = _a_record(tmp_path)

    with records.hold(str(record)):
        assert records.removed_unless_in_use(str(record)) is False
        assert (record / "deck.inp").read_text() == "deck"

    assert records.removed_unless_in_use(str(record)) is True
    assert not record.exists()
    assert os.listdir(record.parent) == []


def test_holding_keeps_a_record_held_after_the_run_that_took_it_returns(tmp_path):
    """An export reads its record after the run returned: the run's hold lasts until the export's scope ends."""
    record = _a_record(tmp_path)

    with records.holding():
        with records.hold(str(record)):
            pass
        assert records.removed_unless_in_use(str(record)) is False

    assert records.removed_unless_in_use(str(record)) is True


def test_one_process_holds_a_record_once_however_many_of_its_runs_do(tmp_path):
    record = _a_record(tmp_path)

    with records.hold(str(record)):
        with records.hold(str(record)):
            pass
        assert records.removed_unless_in_use(str(record)) is False

    assert records.removed_unless_in_use(str(record)) is True


@pytest.mark.skipif(os.name == "nt", reason="a lock file removed while held is POSIX's")
def test_a_run_that_waited_on_a_lock_file_a_prune_removed_asks_again_of_the_new_one(tmp_path, monkeypatch):
    """Without asking again, it would hold a lock on a file nothing names, and the next prune would not see it."""
    record = _a_record(tmp_path)
    real = records._try_lock
    removed = []

    def prune_first(handle, exclusive, wait):
        if not exclusive and not removed:
            removed.append(True)
            assert records.removed_unless_in_use(str(record)) is True
        return real(handle, exclusive, wait)

    monkeypatch.setattr(records, "_try_lock", prune_first)
    with records.hold(str(record)):
        monkeypatch.setattr(records, "_try_lock", real)
        assert records.removed_unless_in_use(str(record)) is False


# --- R6: what is at a lock's name is PartCAD's to replace, never to follow --------


def _blocked_lock(record, what, target):
    lock = record.parent / (record.name + records.LOCK_SUFFIX)
    if what == "link":
        os.symlink(target, lock)
    elif what == "dangling link":
        os.symlink(target / "nothing-here", lock)
    else:
        lock.mkdir()
        (lock / "inside").write_text("left by somebody")
    return lock


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")
@pytest.mark.parametrize("what", ["link", "dangling link", "directory"])
def test_a_lock_that_is_not_a_regular_file_is_replaced_and_not_followed(tmp_path, what):
    """A link or a directory at '<id>.lock' made every later run of the record and every prune of it fail."""
    record = _a_record(tmp_path)
    target = tmp_path / "victim"
    target.mkdir()
    (target / "precious").write_text("the user's")
    lock = _blocked_lock(record, what, target)

    with records.hold(str(record)):
        assert lock.is_file() and not lock.is_symlink()
        assert records.removed_unless_in_use(str(record)) is False

    assert sorted(os.listdir(target)) == ["precious"] and (target / "precious").read_text() == "the user's"


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")
@pytest.mark.parametrize("what", ["link", "directory"])
def test_a_record_whose_lock_is_not_a_regular_file_can_be_pruned(tmp_path, what):
    record = _a_record(tmp_path)
    target = tmp_path / "victim"
    target.mkdir()
    (target / "precious").write_text("the user's")
    _blocked_lock(record, what, target)

    assert records.removed_unless_in_use(str(record)) is True
    assert not record.exists()
    assert os.listdir(record.parent) == []
    assert sorted(os.listdir(target)) == ["precious"]
