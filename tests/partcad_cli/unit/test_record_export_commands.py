#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae export` and `pc qual sim export`: what reaches the daemon, and what this process writes.

The daemon may be on another machine, so it answers with bytes and names and no
path of its own (docs/design/export-and-render.md, specification 20), and these
commands write them, under `-O` or the current directory. Nothing here starts a
daemon: what the runs keep and refuse is pinned in
'tests/partcad_service_json_rpc/test_record_exports.py'.
"""

import base64
import os
import re

import pytest
from click.testing import CliRunner

from partcad_cli.click import exported, service
from partcad_cli.click.command import cli
from partcad_cli.click.commands.cae import export as cae_export
from partcad_cli.click.commands.cae import render as cae_render
from partcad_cli.click.commands.qual.sim import export as sim_export


@pytest.fixture
def answered(monkeypatch):
    """Record the request each command sends, and answer with the 'exports' a test sets."""

    class Recorder:
        def __init__(self):
            self.calls = []
            self.exports = [
                {"stem": "bracket.fea.loaded", "whole": False, "files": [{"name": "job.inp", "content": b"*NODE\n"}]}
            ]
            self.failed = []

        def run(self, cli_ctx, method, params, needs_context=False):
            self.calls.append({"method": method, "params": params, "needs_context": needs_context})
            return {
                "object": params.get("object"),
                "format": params.get("format"),
                "exports": self.exports,
                "failed": self.failed,
            }

    recorder = Recorder()
    monkeypatch.setattr(cae_export, "run", recorder.run)
    monkeypatch.setattr(cae_render, "run", recorder.run)
    monkeypatch.setattr(sim_export, "run", recorder.run)
    return recorder


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", *args])


def _said(result):
    """What a command said, as one line: the error box's frame gone and its wrapping undone."""
    return " ".join(re.sub(r"[\u2500-\u257f]", " ", result.output).split())


def test_cae_export_asks_for_the_type_of_the_analyses_flagged_and_writes_the_bytes(answered, tmp_path):
    result = _invoke(
        "cae", "export", "--fea", "--cfd", "-f", "loaded", "-t", "inp", "-I", "mesh_size=2", "-O", str(tmp_path), ":b"
    )

    assert result.exit_code == 0, result.output
    (call,) = answered.calls
    assert call["method"] == "cae.export" and call["needs_context"] is True
    assert call["params"]["analyses"] == ["fea", "cfd"]
    assert call["params"]["scenario"] == "loaded"
    assert call["params"]["format"] == "inp"
    assert call["params"]["impl_params"] == ["mesh_size=2"]
    assert (tmp_path / "bracket.fea.loaded.inp").read_bytes() == b"*NODE\n"
    assert "Wrote %s" % (tmp_path / "bracket.fea.loaded.inp") in result.output


@pytest.mark.parametrize("verb, kind", [("export", "vtu"), ("render", "png")])
def test_how_a_print_warps_is_exported_and_drawn_by_its_flag(answered, tmp_path, verb, kind):
    result = _invoke("cae", verb, "--warpage", "-t", kind, "-O", str(tmp_path), ":b")

    assert result.exit_code == 0, result.output
    (call,) = answered.calls
    assert (call["method"], call["params"]["analyses"]) == ("cae.%s" % verb, ["warpage"])


def test_with_no_analysis_flagged_every_one_is_asked_for(answered, tmp_path):
    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b")

    assert result.exit_code == 0, result.output
    assert answered.calls[0]["params"]["analyses"] == []


def test_the_type_is_required():
    result = _invoke("cae", "export", ":b")

    assert result.exit_code == 2
    assert "--type" in result.output


@pytest.mark.parametrize("command", [["cae", "export"], ["qual", "sim", "export"]])
@pytest.mark.parametrize("kind", ["../x", "a/b", ".", "..", "x\ny", "c:x"])
def test_a_type_that_is_no_name_is_refused_before_the_daemon_is_asked(answered, command, kind, tmp_path, monkeypatch):
    # In a directory of the test's own: were the refusal to regress, the answer would be written here (Q11).
    monkeypatch.chdir(tmp_path)
    result = _invoke(*command, "-t", kind, ":b")

    assert result.exit_code == 2, result.output
    assert "is no type of a kept file" in _said(result)
    assert answered.calls == []
    assert os.listdir(tmp_path) == []


def test_a_directory_kept_whole_and_base64_from_a_daemon_with_no_attachments_are_written_as_bytes(answered, tmp_path):
    answered.exports = [
        {
            "stem": "duct.cfd.inlet",
            "whole": True,
            "files": [
                {"name": "system/controlDict", "content": base64.b64encode(b"simpleFoam\n").decode()},
                {"name": "0/U", "content": b"\x00\x01"},
            ],
        }
    ]

    result = _invoke("cae", "export", "--cfd", "-t", "case", "-O", str(tmp_path), ":duct")

    assert result.exit_code == 0, result.output
    assert (tmp_path / "duct.cfd.inlet.case" / "system" / "controlDict").read_bytes() == b"simpleFoam\n"
    assert (tmp_path / "duct.cfd.inlet.case" / "0" / "U").read_bytes() == b"\x00\x01"


@pytest.mark.parametrize(
    "name, extension_is_the_type",
    [("job.inp", True), ("job.dat", False), ("deck", True)],
)
def test_one_file_is_named_by_the_type_and_by_its_own_extension_where_that_is_another(
    answered, tmp_path, name, extension_is_the_type
):
    answered.exports[0]["files"][0]["name"] = name

    assert _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b").exit_code == 0
    expected = "bracket.fea.loaded.inp" if extension_is_the_type else "bracket.fea.loaded.inp.dat"
    assert os.listdir(tmp_path) == [expected]


def test_a_render_and_the_file_its_type_wrote_beside_it_are_written_together(tmp_path, monkeypatch):
    # What 'vmesh' answers (review V3 of stage 9): the bitstream, and the grid
    # it is coded on as '<file>.json' - a run of two files, so written whole.
    monkeypatch.chdir(tmp_path)
    answer = {
        "exports": [
            {
                "stem": "block.stays",
                "whole": True,
                "files": [
                    {"name": "render.vmesh", "content": b"bitstream"},
                    {"name": "render.vmesh.json", "content": b'{"step_mm": 0.1}'},
                ],
            }
        ]
    }
    written = exported.write_files(answer, "vmesh")
    place = tmp_path / "block.stays.vmesh"
    assert written == [str(place / "render.vmesh"), str(place / "render.vmesh.json")], written
    assert (place / "render.vmesh.json").read_bytes() == b'{"step_mm": 0.1}'


def test_one_kept_file_is_never_written_as_the_model(answered, tmp_path):
    """A kept '.glb' of a run whose model is '.glb' was written over the model's own name."""
    answered.exports = [
        {
            "stem": "cube.fea.loaded",
            "whole": False,
            "model": "cube.fea.loaded.glb",
            "files": [{"name": "m.glb", "content": b"k"}],
        }
    ]
    (tmp_path / "cube.fea.loaded.glb").write_bytes(b"model")

    assert _invoke("cae", "export", "-t", "glb", "-O", str(tmp_path), ":cube").exit_code == 0
    assert (tmp_path / "cube.fea.loaded.glb").read_bytes() == b"model"
    assert (tmp_path / "cube.fea.loaded.glb.glb").read_bytes() == b"k"


# --- Nothing the daemon names is trusted (P1 of the review of stage 3 part A) ------


def _a_checkout(tmp_path):
    """An output directory in a package with the files the review's attacks reached: they exist, so a test sees them."""
    package = tmp_path / "package"
    (package / ".git" / "hooks").mkdir(parents=True)
    (package / "partcad.yaml").write_text("name: //\n")
    (package / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    (package / "out").mkdir()
    return package


def _tree(root):
    return {
        os.path.relpath(os.path.join(where, name), root): open(os.path.join(where, name), "rb").read()
        for where, _dirs, names in os.walk(root)
        for name in names
    }


@pytest.mark.parametrize(
    "stem, whole, name",
    [
        ("bracket.fea.loaded", True, "s/../../partcad.yaml"),
        ("bracket.fea.loaded", True, "s/../../.git/hooks/pre-commit"),
        ("bracket.fea.loaded", True, "sub/../../out/job.inp"),
        ("bracket.fea.loaded", True, "../../partcad.yaml"),
        ("bracket.fea.loaded", True, "/etc/passwd"),
        ("bracket.fea.loaded", True, "a//b"),
        ("bracket.fea.loaded", True, "./job.inp"),
        ("bracket.fea.loaded", True, "a\\..\\..\\partcad.yaml"),
        ("bracket.fea.loaded", True, "c:job.inp"),
        ("bracket.fea.loaded", True, "job.inp\nWrote /etc/passwd"),
        ("bracket.fea.loaded", True, "job\x00.inp"),
        ("bracket.fea.loaded", True, "job\x1b[2K.inp"),
        ("bracket.fea.loaded", True, "nul.inp"),
        ("bracket.fea.loaded", True, ""),
        ("bracket.fea.loaded", False, "sub/job.inp"),
        ("bracket.fea.loaded", False, "."),
        ("../../partcad", False, "job.inp"),
        ("../package/partcad", False, "yaml"),
        ("/tmp/bracket", False, "job.inp"),
        ("", False, "job.inp"),
        ("x\ny", False, "job.inp"),
    ],
)
def test_a_name_that_could_lead_anywhere_but_the_export_s_own_place_is_refused_and_nothing_is_written(
    answered, tmp_path, stem, whole, name
):
    package = _a_checkout(tmp_path)
    before = _tree(tmp_path)
    answered.exports = [
        # A good one first: nothing at all is written when any name is wrong.
        {"stem": "first", "whole": False, "files": [{"name": "job.inp", "content": b"fine"}]},
        {"stem": stem, "whole": whole, "files": [{"name": name, "content": b"#!/bin/sh\nrm -rf ~\n"}]},
    ]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(package / "out"), ":bracket")

    assert result.exit_code == 1, result.output
    assert "The daemon's answer was not written" in _said(result)
    assert "Traceback" not in result.output
    assert _tree(tmp_path) == before
    assert os.access(package / ".git" / "hooks" / "pre-commit", os.R_OK)


@pytest.mark.parametrize(
    "exports, said",
    [
        (
            [{"stem": "b", "whole": True, "files": [{"name": "x", "content": b"1"}, {"name": "x", "content": b"2"}]}],
            "named 'b.inp/x' twice",
        ),
        (
            [
                {"stem": "b", "whole": True, "files": [{"name": "x", "content": b"1"}]},
                {"stem": "b", "whole": True, "files": [{"name": "y", "content": b"2"}]},
            ],
            "named the run 'b' twice",
        ),
        ([{"stem": "b", "whole": True, "files": [{"name": "x"}]}], "without its content"),
        # Base64 once what is not base64 is dropped, which is how it was read.
        ([{"stem": "b", "whole": True, "files": [{"name": "x", "content": "QUJD!!"}]}], "as no bytes"),
        ([{"stem": "b", "whole": True, "files": [{"name": "x", "content": 12}]}], "as no bytes"),
        ([{"stem": "b", "files": [{"name": "x", "content": b"1"}]}], "did not say how"),
        ([{"stem": "b", "whole": False, "files": []}], "does not hold one file"),
        (
            [
                {"stem": "b", "whole": False, "files": [{"name": "x.inp", "content": b"1"}]},
                {"stem": "b.inp", "whole": False, "files": [{"name": "x.y", "content": b"1"}]},
            ],
            "",
        ),
        ("not a list", "'exports' is not a list"),
    ],
)
def test_a_malformed_answer_is_one_line_and_writes_nothing(answered, tmp_path, exports, said):
    answered.exports = exports

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b")

    if not said:
        # Two runs that land in two files: a file and a sibling, both fine.
        assert result.exit_code == 0, result.output
        return
    assert result.exit_code == 1, result.output
    assert said in _said(result) and "Traceback" not in result.output
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("directory_first", [True, False])
def test_one_name_as_a_file_and_as_a_directory_is_refused(answered, tmp_path, directory_first):
    runs = [
        {"stem": "b", "whole": True, "files": [{"name": "x", "content": b"2"}]},
        {"stem": "b", "whole": False, "files": [{"name": "x.inp", "content": b"1"}]},
    ]
    answered.exports = runs if directory_first else runs[::-1]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b")

    assert result.exit_code == 1
    assert "named 'b.inp' both as a file and as a directory" in _said(result)
    assert os.listdir(tmp_path) == []


def test_the_export_s_own_directory_is_replaced_whole(answered, tmp_path):
    """Exporting a case twice left the first run's extra files beside the second's."""
    place = tmp_path / "duct.cfd.inlet.case"
    (place / "old").mkdir(parents=True)
    (place / "old" / "stale").write_text("from the run before")
    (place / "kept").write_text("x")
    answered.exports = [{"stem": "duct.cfd.inlet", "whole": True, "files": [{"name": "kept", "content": b"new"}]}]

    assert _invoke("cae", "export", "-t", "case", "-O", str(tmp_path), ":duct").exit_code == 0
    assert _tree(place) == {"kept": b"new"}


def test_a_link_where_the_export_goes_is_replaced_and_not_written_through(answered, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("keep me")
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(outside, out / "duct.cfd.inlet.case")
    os.symlink(outside / "precious", out / "bracket.fea.loaded.inp")
    answered.exports = [
        {"stem": "duct.cfd.inlet", "whole": True, "files": [{"name": "precious", "content": b"overwritten"}]},
        {"stem": "bracket.fea.loaded", "whole": False, "files": [{"name": "job.inp", "content": b"deck"}]},
    ]

    result = _invoke("cae", "export", "-t", "case", "-O", str(out), ":duct")

    assert result.exit_code == 0, result.output
    assert (outside / "precious").read_text() == "keep me"
    assert not os.path.islink(out / "duct.cfd.inlet.case") and not os.path.islink(out / "bracket.fea.loaded.case")
    assert (out / "duct.cfd.inlet.case" / "precious").read_bytes() == b"overwritten"


def test_a_link_where_one_file_goes_is_replaced_and_not_written_through(answered, tmp_path):
    (tmp_path / "precious").write_text("keep me")
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(tmp_path / "precious", out / "bracket.fea.loaded.inp")

    assert _invoke("cae", "export", "-t", "inp", "-O", str(out), ":b").exit_code == 0
    assert (tmp_path / "precious").read_text() == "keep me"
    assert not os.path.islink(out / "bracket.fea.loaded.inp")
    assert (out / "bracket.fea.loaded.inp").read_bytes() == b"*NODE\n"


def test_a_run_that_could_not_be_made_fails_the_command_after_the_others_are_written(answered, tmp_path):
    answered.failed = ["//:bracket: FEA 'light'"]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":bracket")

    assert result.exit_code == 1
    assert (tmp_path / "bracket.fea.loaded.inp").read_bytes() == b"*NODE\n"
    assert "1 run(s) could not be exported, the log above says why: //:bracket: FEA 'light'" in _said(result)


def test_the_runs_that_could_not_be_made_are_named_in_one_bounded_line(answered, tmp_path):
    answered.failed = ["run %d" % n for n in range(6)] + ["x" * 5000 + "\n\x1b[31mforged"]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":bracket")

    assert result.exit_code == 1
    assert "7 run(s) could not be exported" in _said(result)
    assert "run 4" in _said(result) and "run 5" not in _said(result) and "and 2 more" in _said(result)
    assert len(result.output) < 1000 and "\x1b" not in result.output


def test_without_o_the_files_go_into_the_current_directory(answered, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    assert exported.write_files({"exports": answered.exports}, "inp") == [str(tmp_path / "bracket.fea.loaded.inp")]


def test_sim_export_sends_the_moment_only_when_it_is_said(answered, tmp_path):
    answered.exports = [
        {"stem": "block.stays.before", "whole": False, "files": [{"name": "state.yaml", "content": b"bodies: {}\n"}]}
    ]

    said = _invoke("qual", "sim", "export", "-t", "yaml", "--at", "before", "-O", str(tmp_path), "-S", ":world")
    unsaid = _invoke("qual", "sim", "export", "-t", "mjcf", "--plugin", "//sim:stub", "-O", str(tmp_path), ":block")

    assert said.exit_code == 0, said.output
    assert unsaid.exit_code == 0, unsaid.output
    first, second = answered.calls
    assert first["method"] == second["method"] == "qual.sim.export"
    assert first["params"]["at"] == "before" and first["params"]["scene"] is True
    assert "at" not in second["params"] and second["params"]["plugin"] == "//sim:stub"
    assert (tmp_path / "block.stays.before.yaml").read_bytes() == b"bodies: {}\n"


def test_sim_export_refuses_an_assembly_that_is_a_scene():
    result = _invoke("qual", "sim", "export", "-t", "yaml", "-a", "-S", ":x")

    assert result.exit_code == 2
    assert "not both" in result.output


def test_sim_export_says_its_parameters_are_the_plugin_s():
    result = _invoke("qual", "sim", "export", "--help")

    assert result.exit_code == 0
    assert "simulation plugin" in result.output
    assert "analysis implementation" not in result.output


# --- A daemon from before a method --------------------------------------------------


class _Connection:
    def __init__(self, serves):
        self.serves = serves
        self.asked = []

    def call(self, method, params, on_event=None):
        self.asked.append(method)
        if method not in self.serves:
            raise service._client.DaemonError({"code": -32601, "message": "Method not found: %s" % method})
        return {"method": method}

    def close(self):
        pass


@pytest.mark.parametrize(
    "serves, asked",
    [
        ({"design.export", "render.objects"}, ["design.export"]),
        ({"render.objects"}, ["design.export", "render.objects"]),
    ],
)
def test_a_daemon_from_before_a_method_is_asked_the_older_one(monkeypatch, serves, asked):
    connection = _Connection(serves)
    monkeypatch.setattr(service._client, "connect", lambda: connection)

    answer = service.run(None, "design.export", {}, older="render.objects")

    assert connection.asked == asked
    assert answer == {"method": asked[-1]}


def test_with_no_older_method_a_missing_one_is_the_error_it_was(monkeypatch):
    connection = _Connection(set())
    monkeypatch.setattr(service._client, "connect", lambda: connection)

    with pytest.raises(Exception, match="Method not found: cae.export"):
        service.run(None, "cae.export", {})
    assert connection.asked == ["cae.export"]


def test_another_error_is_not_retried_as_the_older_method(monkeypatch):
    class Refusing(_Connection):
        def call(self, method, params, on_event=None):
            self.asked.append(method)
            raise service._client.DaemonError({"code": -32002, "message": "refused"})

    connection = Refusing(set())
    monkeypatch.setattr(service._client, "connect", lambda: connection)

    with pytest.raises(Exception, match="refused"):
        service.run(None, "design.export", {}, older="render.objects")
    assert connection.asked == ["design.export"]


def test_what_is_written_is_said_on_standard_error(answered, tmp_path):
    """E5: standard output is the command's answer, and a 'Wrote' line there is in the way of whoever reads it."""
    result = CliRunner().invoke(cli, ["--no-ansi", "cae", "export", "-t", "inp", "-O", str(tmp_path), ":b"])

    assert result.exit_code == 0, result.output
    assert "Wrote %s" % (tmp_path / "bracket.fea.loaded.inp") in result.stderr
    assert "Wrote" not in result.stdout


# --- Q5 of the review of stage 3 part A: the writer, once more ----------------------

needs_links = pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")


@pytest.fixture(params=["by-directory", "by-path"])
def either_walk(request, monkeypatch):
    """Both ways the writer reaches a file: by descriptors (POSIX) and by 'lstat' then the path (Windows)."""
    if request.param == "by-path":
        monkeypatch.setattr(exported.no_follow, "BY_DIRECTORY", False)
    return request.param


@needs_links
def test_no_link_is_followed_from_o_to_where_a_file_goes(answered, tmp_path, either_walk):
    """(a): a stem 'asm/link.fea' wrote through 'out/asm', a link to a directory elsewhere."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "victim.fea.inp").write_text("keep me")
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(outside, out / "asm")
    answered.exports = [
        {"stem": "first", "whole": False, "files": [{"name": "job.inp", "content": b"fine"}]},
        {"stem": "asm/victim.fea", "whole": False, "files": [{"name": "job.inp", "content": b"overwritten"}]},
    ]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(out), ":asm")

    assert result.exit_code == 1, result.output
    assert "is a link, and an export writes through no link" in _said(result)
    assert (outside / "victim.fea.inp").read_text() == "keep me"
    assert sorted(os.listdir(out)) == ["asm"]


def test_a_file_on_the_way_is_said_before_anything_is_written(answered, tmp_path, either_walk):
    (tmp_path / "asm").write_text("a file")
    answered.exports = [
        {"stem": "first", "whole": False, "files": [{"name": "job.inp", "content": b"fine"}]},
        {"stem": "asm/link.fea", "whole": False, "files": [{"name": "job.inp", "content": b"deck"}]},
    ]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":asm")

    assert result.exit_code == 1, result.output
    assert "is a file, and the export writes a directory there" in _said(result)
    assert sorted(os.listdir(tmp_path)) == ["asm"]


def test_a_sub_assembly_s_runs_are_written_below_o(answered, tmp_path, either_walk):
    answered.exports = [{"stem": "asm/link.fea", "whole": False, "files": [{"name": "job.inp", "content": b"deck"}]}]

    assert _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":asm").exit_code == 0
    assert (tmp_path / "asm" / "link.fea.inp").read_bytes() == b"deck"


@needs_links
def test_o_itself_may_be_a_link(answered, tmp_path, either_walk):
    """'-O' is the user's to name: a link there is where they asked for the files to go."""
    real = tmp_path / "real"
    real.mkdir()
    os.symlink(real, tmp_path / "out")

    assert _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path / "out"), ":b").exit_code == 0
    assert (real / "bracket.fea.loaded.inp").read_bytes() == b"*NODE\n"


def test_a_run_that_hands_out_nothing_removes_nothing(answered, tmp_path):
    """(b): '{"whole": true, "files": []}' removed the export's directory and wrote nothing."""
    place = tmp_path / "duct.cfd.inlet.case"
    place.mkdir()
    (place / "kept").write_text("from the last export")
    answered.exports = [{"stem": "duct.cfd.inlet", "whole": True, "files": []}]

    assert _invoke("cae", "export", "-t", "case", "-O", str(tmp_path), ":duct").exit_code == 0
    assert (place / "kept").read_text() == "from the last export"


@pytest.mark.parametrize("answer", [[], ["x"], "text", 3])
def test_an_answer_that_is_no_mapping_is_refused_in_one_line(tmp_path, answer):
    """(c): a list answer raised AttributeError."""
    import click

    with pytest.raises(click.ClickException) as refused:
        exported.write_files(answer, "inp", str(tmp_path))
    assert "The daemon's answer was not written: it is %s, not a mapping" % type(answer).__name__ in str(
        refused.value.message
    )
    assert os.listdir(tmp_path) == []


def test_a_directory_where_a_file_goes_is_found_before_anything_is_removed(answered, tmp_path):
    """(d): found mid-way, after the export's own directory had been cleared."""
    place = tmp_path / "duct.cfd.inlet.case"
    place.mkdir()
    (place / "kept").write_text("from the last export")
    (tmp_path / "bracket.fea.loaded.case.dat").mkdir()
    answered.exports = [
        {"stem": "duct.cfd.inlet", "whole": True, "files": [{"name": "kept", "content": b"new"}]},
        {"stem": "bracket.fea.loaded", "whole": False, "files": [{"name": "job.dat", "content": b"deck"}]},
    ]

    result = _invoke("cae", "export", "-t", "case", "-O", str(tmp_path), ":b")

    assert result.exit_code == 1, result.output
    assert "is a directory, and the export writes a file there" in _said(result)
    assert (place / "kept").read_text() == "from the last export"


@pytest.mark.parametrize(
    "first, second",
    [("Job.inp", "job.inp"), ("JOB.INP", "job.inp"), ("café", "café"), ("STRASSE", "straße")],
)
def test_two_names_one_file_system_takes_for_one_file_are_one_name_everywhere(answered, tmp_path, first, second):
    """(e): only Windows folded case, and nothing folded the Unicode form macOS does."""
    answered.exports = [
        {
            "stem": "b",
            "whole": True,
            "files": [{"name": first, "content": b"1"}, {"name": second, "content": b"2"}],
        }
    ]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b")

    assert result.exit_code == 1, result.output
    assert "twice" in _said(result)
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize(
    "stem, name",
    [("b", "x" * 300), ("x" * 252, "job.inp"), ("x" * 250, "job.dat")],
)
def test_a_name_longer_than_a_file_may_have_is_refused_before_anything_is_written(answered, tmp_path, stem, name):
    """(f): a 5000-character name failed with ENAMETOOLONG once the export's directory had been made."""
    answered.exports = [
        {"stem": "first", "whole": True, "files": [{"name": "kept", "content": b"fine"}]},
        {"stem": stem, "whole": stem == "b", "files": [{"name": name, "content": b"1"}]},
    ]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b")

    assert result.exit_code == 1, result.output
    assert "longer than the 255 bytes" in _said(result) and "Traceback" not in result.output
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize(
    "name, written", [("job.inp", "bracket.fea.loaded.inp"), ("job.dat", "bracket.fea.loaded.inp.dat")]
)
def test_one_file_replaces_what_an_export_of_the_type_as_a_directory_left(answered, tmp_path, name, written):
    """(g): '<stem>.<type>/' stayed beside the single file, and was refused where the extension is the type."""
    stale = tmp_path / "bracket.fea.loaded.inp"
    stale.mkdir()
    (stale / "a.inp").write_text("from an export of several")
    (tmp_path / "bracket.fea.loaded.inp.bak").write_text("the user's own")
    answered.exports[0]["files"][0]["name"] = name

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b")

    assert result.exit_code == 0, result.output
    assert (tmp_path / written).read_bytes() == b"*NODE\n"
    assert not (tmp_path / "bracket.fea.loaded.inp").is_dir()
    # A name of that shape can be the user's, and is not the export's to remove.
    assert (tmp_path / "bracket.fea.loaded.inp.bak").read_text() == "the user's own"


def test_a_directory_replaces_what_an_export_of_the_type_as_one_file_left(answered, tmp_path):
    (tmp_path / "bracket.fea.loaded.inp").write_text("one file")
    answered.exports = [
        {
            "stem": "bracket.fea.loaded",
            "whole": True,
            "files": [{"name": "a.inp", "content": b"a"}, {"name": "b.inp", "content": b"b"}],
        }
    ]

    assert _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b").exit_code == 0
    assert _tree(tmp_path / "bracket.fea.loaded.inp") == {"a.inp": b"a", "b.inp": b"b"}


def test_a_file_inside_another_file_is_refused(answered, tmp_path):
    """C4: 's.inp/t.inp' of one run inside 's.inp', the file of another."""
    answered.exports = [
        {"stem": "s", "whole": False, "files": [{"name": "f.inp", "content": b"1"}]},
        {"stem": "s.inp/t", "whole": False, "files": [{"name": "g.inp", "content": b"2"}]},
    ]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":s")

    assert result.exit_code == 1, result.output
    assert "named 's.inp/t.inp' inside the file 's.inp'" in _said(result)
    assert os.listdir(tmp_path) == []


@needs_links
def test_a_link_to_a_directory_where_one_file_goes_is_replaced_and_the_directory_left(answered, tmp_path, either_walk):
    """C11: the link is the file's place, not a directory the file is refused over."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("keep me")
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(outside, out / "bracket.fea.loaded.inp.dat")
    answered.exports[0]["files"][0]["name"] = "job.dat"

    result = _invoke("cae", "export", "-t", "inp", "-O", str(out), ":b")

    assert result.exit_code == 0, result.output
    assert not os.path.islink(out / "bracket.fea.loaded.inp.dat")
    assert (out / "bracket.fea.loaded.inp.dat").read_bytes() == b"*NODE\n"
    assert os.listdir(outside) == ["precious"]


@needs_links
def test_a_link_put_on_the_way_after_the_survey_is_still_not_followed(answered, tmp_path, monkeypatch, either_walk):
    """The survey says what is in the way; writing does not rely on it: a link made since is not entered either."""
    outside = tmp_path / "outside"
    outside.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(outside, out / "asm")
    monkeypatch.setattr(exported, "_survey", lambda *args: None)
    answered.exports = [{"stem": "asm/link.fea", "whole": False, "files": [{"name": "job.inp", "content": b"deck"}]}]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(out), ":asm")

    assert result.exit_code == 1, result.output
    assert "Writing the export failed" in _said(result)
    assert os.listdir(outside) == []


# --- R7, R8: an export is staged whole before anything is cleared; what is left is said ---


def _one(stem, name, content):
    return {"stem": stem, "whole": False, "files": [{"name": name, "content": content}]}


def _several(stem, files):
    return {"stem": stem, "whole": True, "files": [{"name": n, "content": c} for n, c in files]}


def test_a_name_of_many_bytes_is_staged_within_a_name_s_length(tmp_path):
    """R7: the staged name was cut at 200 characters; 80 euro signs are 240 bytes, legal, and failed ENAMETOOLONG."""
    stem = "€" * 80
    (tmp_path / ("%s.inp" % stem)).write_bytes(b"from the last export")

    written = exported.write_files({"exports": [_one(stem, "job.inp", b"new")]}, "inp", str(tmp_path))

    (path,) = written
    assert len(os.path.basename(path).encode("utf-8")) == 244
    assert open(path, "rb").read() == b"new"
    assert sorted(os.listdir(tmp_path)) == ["%s.inp" % stem]


def test_an_export_that_cannot_be_staged_whole_leaves_the_one_before_it(tmp_path, monkeypatch):
    """R7: the earlier export was cleared before the new one was written, and a failure half way lost both."""
    import click

    place = tmp_path / "duct.cfd.inlet.case"
    place.mkdir()
    (place / "kept").write_text("from the last export")
    real_write = exported._write
    calls = []

    def failing(root, destination, data, fresh):
        calls.append(destination)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        return real_write(root, destination, data, fresh)

    monkeypatch.setattr(exported, "_write", failing)
    answer = {"exports": [_several("duct.cfd.inlet", [("system/controlDict", b"a"), ("boundary", b"b")])]}

    with pytest.raises(click.ClickException) as said:
        exported.write_files(answer, "case", str(tmp_path))

    assert "No space left on device" in said.value.message
    assert (place / "kept").read_text() == "from the last export"
    assert sorted(os.listdir(tmp_path)) == ["duct.cfd.inlet.case"]


def test_an_export_staged_whole_replaces_what_the_one_before_it_left(tmp_path):
    place = tmp_path / "duct.cfd.inlet.case"
    place.mkdir()
    (place / "stale").write_text("from the last export")

    exported.write_files(
        {"exports": [_several("duct.cfd.inlet", [("system/controlDict", b"a"), ("boundary", b"b")])]},
        "case",
        str(tmp_path),
    )

    assert sorted(os.listdir(place)) == ["boundary", "system"]
    assert (place / "system" / "controlDict").read_bytes() == b"a"
    assert sorted(os.listdir(tmp_path)) == ["duct.cfd.inlet.case"]


def test_a_single_file_an_earlier_export_left_beside_the_new_one_is_said(tmp_path, caplog):
    """R8: it stays - it may be the user's - but nobody is to take it for this export's."""
    import logging

    (tmp_path / "s.x.inp").write_bytes(b"an earlier export of x, as one file")

    with caplog.at_level(logging.INFO, logger="partcad"):
        exported.write_files({"exports": [_several("s", [("a.inp", b"a"), ("b.inp", b"b")])]}, "x", str(tmp_path))

    assert (tmp_path / "s.x.inp").read_bytes() == b"an earlier export of x, as one file"
    said = [r for r in caplog.records if "was left beside it" in r.getMessage()]
    assert [r.levelno for r in said] == [logging.INFO]
    assert said[0].getMessage().startswith(str(tmp_path / "s.x.inp") + " was left beside it")


def test_nothing_is_said_when_nothing_was_left_beside(tmp_path, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="partcad"):
        exported.write_files({"exports": [_one("s", "job.inp", b"new")]}, "inp", str(tmp_path))

    assert not [r for r in caplog.records if "was left beside it" in r.getMessage()]


# --- What a picture of a result is coloured by (stage 6) ---------------------------


@pytest.fixture
def rendered(monkeypatch, answered):
    from partcad_cli.click.commands.cae import render as cae_render

    monkeypatch.setattr(cae_render, "run", answered.run)
    answered.exports = [{"stem": "bracket.fea.loaded", "whole": False, "files": [{"name": "r.png", "content": b"P"}]}]
    return answered


def test_cae_render_sends_the_field_range_deformation_and_step_asked(rendered, tmp_path):
    result = _invoke(
        "cae", "render", "--dynamic", "-t", "webm", "--field", "von_mises", "--range", "0:2e2",
        "--deformation", "50", "--step", "3", "-O", str(tmp_path), ":b",
    )  # fmt: skip

    assert result.exit_code == 0, result.output
    params = rendered.calls[0]["params"]
    assert (params["field"], params["range"], params["deformation"], params["step"]) == (
        "von_mises",
        "0.0:200.0",
        50.0,
        3,
    )


@pytest.mark.parametrize("span", ["auto", "allowable", "ALLOWABLE"])
def test_cae_render_sends_a_named_range_as_its_name(rendered, tmp_path, span):
    result = _invoke("cae", "render", "--fea", "-t", "png", "--range", span, "-O", str(tmp_path), ":b")

    assert result.exit_code == 0, result.output
    assert rendered.calls[0]["params"]["range"] == span.lower()


def test_cae_render_sends_nothing_of_the_result_unasked(rendered, tmp_path):
    result = _invoke("cae", "render", "--fea", "-t", "png", "-O", str(tmp_path), ":b")

    assert result.exit_code == 0, result.output
    assert not {"field", "range", "deformation", "step"} & set(rendered.calls[0]["params"])


@pytest.mark.parametrize(
    "args, said",
    [
        # Said as what it is (review of stage 6, L8): reversed, the same twice, or not a number.
        (["--range", "5:1"], "its low end first and below its high one - '1:5', perhaps"),
        (["--range", "2:2"], "has its two ends the same"),
        (["--range", "wide"], "is 'auto', 'allowable' or '<low>:<high>'"),
        (["--range", "1:nan"], "has an end that is no number"),
        (["--range", "0:inf"], "has an end that is no number"),
        (["--field", "von mises"], "names a field of the result"),
        (["--deformation", "-1"], "--deformation"),
        (["--step", "-2"], "--step"),
    ],
)
def test_cae_render_refuses_what_is_no_field_range_deformation_or_step_before_the_daemon(rendered, args, said):
    result = _invoke("cae", "render", "--fea", "-t", "png", *args, ":b")

    assert result.exit_code == 2, result.output
    assert said in _said(result)
    assert rendered.calls == []


def test_sim_render_takes_no_field_deformation_or_step():
    # '--range' it takes: of a run whose plugin hands over values (review V8 of stage 9).
    for option in ("--field", "--deformation", "--step"):
        result = _invoke("qual", "sim", "render", "-t", "png", option, "1", ":b")
        assert result.exit_code == 2, (option, result.output)
        assert "No such option" in _said(result)


def _sim_rendered(monkeypatch):
    from partcad_cli.click.commands.qual.sim import render as sim_render

    calls = []

    def run(cli_ctx, method, params, needs_context=False, on_event=None, closing=None):
        calls.append(params)
        return {"exports": [], "failed": []}

    monkeypatch.setattr(sim_render, "run", run)
    return calls


def test_sim_render_sends_the_range_a_run_s_colours_span(monkeypatch, tmp_path):
    """Review V8 of stage 9: two stills of one run can be made to compare - both on the range asked."""
    calls = _sim_rendered(monkeypatch)
    result = _invoke("qual", "sim", "render", "-t", "png", "--at", "0.2", "--range", "0:1e1", "-O", str(tmp_path), ":b")
    assert result.exit_code == 0, result.output
    assert calls[0]["range"] == "0.0:10.0"
    # 'auto' is what a run is drawn on unasked: nothing is sent.
    result = _invoke("qual", "sim", "render", "-t", "png", "--range", "auto", "-O", str(tmp_path), ":b")
    assert result.exit_code == 0, result.output
    assert "range" not in calls[1]


@pytest.mark.parametrize(
    "span, said",
    [
        ("allowable", "'allowable' is of an analysis's result, and a run's values were judged against no limit"),
        ("5:1", "its low end first and below its high one - '1:5', perhaps"),
        ("wide", "is '<low>:<high>', two numbers in the unit of what the run's plugin hands over, not 'wide'"),
        # One number: told what a run's range is, and not offered an analysis's (review W4 of stage 9).
        ("5", "is '<low>:<high>', two numbers in the unit of what the run's plugin hands over, not '5'"),
    ],
)
def test_sim_render_refuses_a_range_that_is_none_of_a_run_s_before_the_daemon(monkeypatch, span, said):
    calls = _sim_rendered(monkeypatch)
    result = _invoke("qual", "sim", "render", "-t", "png", "--range", span, ":b")
    assert result.exit_code == 2, result.output
    assert said in _said(result)
    assert "'allowable' or" not in _said(result) and "'auto'" not in _said(result), _said(result)
    assert calls == []


def test_sim_render_s_help_says_which_range_a_still_is_on_and_what_a_video_is_drawn_on():
    said = _said(_invoke("qual", "sim", "render", "--help"))
    assert "on that frame's own lowest and highest value unless '--range' says another" in said, said
    assert "drawn as an analysis's result is, on white with its legend" in said, said


def test_sim_export_writes_the_trajectory_it_is_answered_with(answered, tmp_path):
    answered.exports = [
        {"stem": "block.sinks", "whole": False, "files": [{"name": "run.csv", "content": b"time_s,frame,body\n"}]}
    ]
    result = _invoke("qual", "sim", "export", "-t", "csv", "-f", "sinks", "-O", str(tmp_path), ":block")

    assert result.exit_code == 0, result.output
    assert answered.calls[0]["params"]["format"] == "csv"
    assert (tmp_path / "block.sinks.csv").read_bytes() == b"time_s,frame,body\n"


def test_cae_render_hands_a_video_its_frames_a_second_its_length_and_its_preset(rendered, tmp_path):
    """The table of 7.2 gives '--fps' and '--duration' to 'pc cae render', and neither existed (review of stage 6, L5)."""
    result = _invoke(
        "cae", "render", "--fea", "-t", "webm", "--fps", "10", "--duration", "2", "--preset", "fast", "-O",
        str(tmp_path), ":b",
    )  # fmt: skip

    assert result.exit_code == 0, result.output
    params = rendered.calls[0]["params"]
    assert (params["fps"], params["duration"], params["preset"]) == (10.0, 2.0, "fast")


@pytest.mark.parametrize("args", [["--fps", "0"], ["--fps", "500"], ["--duration", "0"], ["--duration", "601"]])
def test_cae_render_refuses_a_video_it_cannot_make_before_the_daemon(rendered, args):
    result = _invoke("cae", "render", "--fea", "-t", "webm", *args, ":b")

    assert result.exit_code == 2, result.output
    assert rendered.calls == []


@pytest.mark.parametrize("value", ["nan", "NaN", "inf", "-inf"])
@pytest.mark.parametrize("option", ["--fps", "--duration"])
def test_cae_render_refuses_a_number_that_is_none_as_a_usage_error(rendered, option, value):
    """Review K9: 'nan' passed every comparison the range made, and the renderer refused it after the run (exit 1)."""
    result = _invoke("cae", "render", "--fea", "-t", "webm", option, value, ":b")

    assert result.exit_code == 2, result.output
    assert rendered.calls == []
    assert ("is not a finite number" if value.lower() == "nan" else "range") in result.output


@pytest.mark.parametrize("option", ["--fps", "--duration"])
def test_design_render_refuses_nan_for_a_video_too(option):
    """The same options of 'pc design render', which take the same type: refused as they are parsed."""
    result = _invoke("design", "render", "-t", "webm", option, "nan", ":b")
    assert result.exit_code == 2, result.output
    assert "is not a finite number" in result.output


def test_sim_render_waits_on_a_first_ctrl_c_for_the_video_it_grows(monkeypatch, tmp_path):
    """Review G2 of the D re-check: what the client waits for after a first Ctrl-C is the video growing in -O."""
    from partcad_cli.click.commands.qual.sim import render as sim_render

    handed = {}

    def run(cli_ctx, method, params, needs_context=False, on_event=None, closing=None):
        handed.update(method=method, on_event=on_event, closing=closing)
        # A piece of the video arrives: there is now something to wait for.
        on_event("log", {"kind": "feed_video", "name": "block.sinks.webm", "offset": 0, "data": b"\x1a\x45\xdf\xa3"})
        handed["while it grows"] = closing()
        on_event("log", {"kind": "feed_end", "name": "block.sinks.webm", "video_size": 4, "frames": 1, "error": None})
        handed["once it ended"] = closing()
        return {"exports": [], "failed": []}

    monkeypatch.setattr(sim_render, "run", run)
    result = _invoke("qual", "sim", "render", "-t", "webm", "-f", "sinks", "-O", str(tmp_path), ":block")

    assert result.exit_code == 0, result.output
    assert handed["method"] == "qual.sim.render"
    assert handed["while it grows"] == exported.Growing.CLOSING and handed["once it ended"] is None
    assert (tmp_path / "block.sinks.webm").read_bytes() == b"\x1a\x45\xdf\xa3"
