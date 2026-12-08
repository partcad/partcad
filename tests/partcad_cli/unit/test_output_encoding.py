#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc` redirected to a pipe or a file writes UTF-8, whatever the code page -- Windows included.

Python writes a standard stream that is not a console in the locale's encoding,
and on Windows that is the ANSI code page (cp1252 on GitHub's runners), which
has no code for most of what `pc` can have to say. Redirected there, `pc` used
to fail in three ways, one per way it writes:

* `pc --help` died with `UnicodeEncodeError` before printing a line: its banner
  is block and box-drawing characters. So did any command printing a user's
  data itself, such as `pc comment list`;
* the ANSI log renderer, which writes standard output from a thread of its own,
  died on the first log line with such a character in it -- a path, a part's
  description -- and every line after it was lost, while the command exited 0;
* standard error, which escapes what it cannot encode, wrote `\\u2192` for an
  arrow: every `--no-ansi` log line and every usage error.

Each case runs the real `pc` in a subprocess whose standard streams are set up
as Windows sets up a pipe's -- cp1252, strict on standard output, escaping on
standard error -- by a launcher that does so before `pc` is imported. So the
cases fail without the fix on Linux and macOS too, rather than only where the
code page is the default; on Windows the launcher changes nothing. What comes
back is read as bytes, and has to be UTF-8. See `partcad_utils.output_encoding`.
"""

import os
import subprocess
import sys

import pytest

from partcad_utils import ansi

# What a Windows pipe is, as the interpreter starts.
LAUNCHER = (
    "import sys\n"
    "sys.stdout.reconfigure(encoding='cp1252', errors='strict')\n"
    "sys.stderr.reconfigure(encoding='cp1252', errors='backslashreplace')\n"
    "from partcad_cli.click.command import cli\n"
    "cli.main(prog_name='pc')\n"
)

BANNER = "██████╗  █████╗"

# Cyrillic, an arrow, a check mark and a block: none of them is in cp1252, and
# all of them can be in a path, a description or a name in somebody's package.
# Nothing wider than one column, so that no renderer wraps it differently.
MARKER = "Иван→✓█"

MODES = {"ansi": [], "no-ansi": ["--no-ansi"]}


def _environment(**extra) -> dict:
    # The child chooses its own encoding, as it does for a user: none pinned.
    removed = ("PYTHONIOENCODING", "PYTHONUTF8", "NO_COLOR", "PC_NO_ANSI", "FORCE_COLOR")
    env = {name: value for name, value in os.environ.items() if name not in removed}
    env.update(extra)
    return env


def _run(args, cwd, env=None, argv=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        (argv or [sys.executable, "-c", LAUNCHER]) + list(args),
        capture_output=True,
        env=env or _environment(),
        cwd=cwd,
        timeout=300,
    )


def _text(data: bytes) -> str:
    """Strictly UTF-8, and without escape codes: what is checked is the text, not the colours around it."""
    return ansi.strip(data.decode("utf-8"))


def _says(result: subprocess.CompletedProcess) -> str:
    return "exit %d\n--- stdout\n%s\n--- stderr\n%s" % (
        result.returncode,
        result.stdout.decode("utf-8", "replace"),
        result.stderr.decode("utf-8", "replace"),
    )


@pytest.mark.parametrize("mode", MODES)
def test_root_help(mode, tmp_path) -> None:
    result = _run([*MODES[mode], "--help"], tmp_path)
    assert result.returncode == 0, _says(result)
    assert BANNER in _text(result.stdout), _says(result)
    assert "Usage:" in _text(result.stdout)


@pytest.mark.parametrize("mode", MODES)
def test_a_log_line(mode, tmp_path) -> None:
    """`pc lint --file` reports through the log, in this process: the ANSI renderer, or plain lines on stderr.

    The finding names the file, which is in a folder named with characters no
    code page has all of. Logs forwarded from the daemon are rendered by these
    same handlers (`logging_remote_client`); `test_what_the_daemon_says` runs one.
    """
    folder = tmp_path / ("package-" + MARKER)
    folder.mkdir()
    configuration = folder / "partcad.yaml"
    configuration.write_text("parts:\n  bracket:\n    type: no-such-type\n", encoding="utf-8")

    result = _run([*MODES[mode], "lint", "--file", str(configuration)], tmp_path)

    assert result.returncode == 1, _says(result)  # The finding is an error.
    said = _text(result.stdout) + _text(result.stderr)
    assert folder.name in said, _says(result)  # However the path is spelled, the folder is in it.
    assert "Traceback" not in said, _says(result)


@pytest.mark.parametrize("mode", MODES)
def test_a_usage_error(mode, tmp_path) -> None:
    """rich-click's error panel, on standard error, quoting what was typed."""
    result = _run([*MODES[mode], "list", "--no-such-" + MARKER], tmp_path)
    assert result.returncode == 2, _says(result)
    assert MARKER in _text(result.stderr), _says(result)


def test_an_encoding_pythonioencoding_names_is_kept_without_failing(tmp_path) -> None:
    """`PYTHONIOENCODING` says what the reader decodes with, so `pc` writes that, with `?` for what it lacks."""
    result = _run(
        ["--no-ansi", "--help"],
        tmp_path,
        env=_environment(PYTHONIOENCODING="cp1252"),
        argv=[sys.executable, "-m", "partcad_cli.click.command"],
    )
    assert result.returncode == 0, _says(result)
    text = result.stdout.decode("cp1252")
    assert "Usage:" in text
    assert BANNER.replace("█", "?").replace("╗", "?") in text


PACKAGE = """\
parts:
  bracket:
    type: step
    path: bracket.step
    desc: "Bracket %(marker)s"
    comments:
      - - name: "Zoë %(marker)s"
          date: 2026-11-19 14:31:01 UTC
          text: "Too thin %(marker)s"
""" % {"marker": MARKER}


def test_what_the_daemon_says(tmp_path) -> None:
    """The daemon sends UTF-8 in any case; what `pc` makes of it is the question.

    `pc list parts` is log lines the daemon forwards and the client renders,
    `pc comment list` a command writing a user's data to standard output itself.
    The daemon is this test's own, serving this test's own folder, and is
    stopped however the test ends.
    """
    (tmp_path / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    (tmp_path / "bracket.step").write_bytes(b"")
    try:
        for mode in MODES:
            listed = _run([*MODES[mode], "--offline", "list", "parts"], tmp_path)
            assert listed.returncode == 0, _says(listed)
            assert "Bracket " + MARKER in _text(listed.stdout) + _text(listed.stderr), _says(listed)

            commented = _run([*MODES[mode], "--offline", "comment", "list", "bracket"], tmp_path)
            assert commented.returncode == 0, _says(commented)
            assert "Zoë " + MARKER in _text(commented.stdout), _says(commented)
            assert "Too thin " + MARKER in _text(commented.stdout), _says(commented)
    finally:
        _run(["--no-ansi", "daemon", "stop"], tmp_path)
