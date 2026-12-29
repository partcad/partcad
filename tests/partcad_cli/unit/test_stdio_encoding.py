#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc` on a pipe or a file writes and reads UTF-8, whatever the code page -- Windows included.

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

And what was piped in was read in the code page: UTF-8 text came in as
mojibake, and was passed on as that.

Each case runs the real `pc` in a subprocess whose standard streams are set up
as Windows sets up a pipe's -- cp1252, strict on standard input and output,
escaping on standard error -- by a launcher that does so before `pc` is imported. So the
cases fail without the fix on Linux and macOS too, rather than only where the
code page is the default; on Windows the launcher changes nothing. What comes
back is read as bytes, and has to be UTF-8. See `partcad_utils.stdio_encoding`.
"""

import json
import os
import subprocess
import sys

import pytest

from partcad_utils import ansi

# How standard input is set up as the interpreter starts: what Windows gives a
# pipe, and what UTF-8 mode and the C locale give it.
WINDOWS_PIPE = ("cp1252", "strict")
UTF8_MODE = ("utf-8", "surrogateescape")


def _launcher(stdin=WINDOWS_PIPE) -> str:
    """`pc`, with standard output and error set up as a Windows pipe's, and standard input as ``stdin``."""
    return (
        "import sys\n"
        "sys.stdin.reconfigure(encoding=%r, errors=%r)\n"
        "sys.stdout.reconfigure(encoding='cp1252', errors='strict')\n"
        "sys.stderr.reconfigure(encoding='cp1252', errors='backslashreplace')\n"
        "from partcad_cli.click.command import cli\n"
        "cli.main(prog_name='pc')\n"
    ) % stdin


LAUNCHER = _launcher()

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


def _run(args, cwd, env=None, argv=None, stdin: bytes = b"") -> subprocess.CompletedProcess:
    return subprocess.run(
        (argv or [sys.executable, "-c", LAUNCHER]) + list(args),
        input=stdin,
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


def test_what_is_piped_in_is_read_as_utf_8(tmp_path) -> None:
    """An agent pipes a traceback into `pc system issue draft`, in UTF-8: it is drafted as it was written.

    Read in the code page it was drafted as mojibake -- `\u2264` as three
    characters -- and filed on GitHub like that.
    """
    traceback = "tolerance \u2264 0.1 mm " + MARKER
    result = _run(
        ["--no-ansi", "system", "issue", "draft", "--error", "boom", "--traceback", "-"],
        tmp_path,
        stdin=(traceback + "\n").encode("utf-8"),
    )
    assert result.returncode == 0, _says(result)
    assert traceback in json.loads(result.stdout)["body"], _says(result)


@pytest.mark.parametrize("stdin", [WINDOWS_PIPE, UTF8_MODE], ids=["windows-pipe", "utf-8-mode"])
def test_what_is_piped_in_and_is_not_utf_8_is_refused_saying_so(tmp_path, stdin) -> None:
    """A byte a code page wrote (0xb1, cp1252's '\u00b1') is refused before anything is sent, not passed on.

    `pc req add --stdin` reads `sys.stdin` itself. In UTF-8 mode and the C locale
    that is UTF-8 already, but with 'surrogateescape', which let the byte in as a
    lone surrogate. (`click.get_text_stream`, which `pc system issue` reads with,
    wraps it strictly of its own accord.)
    """
    result = _run(
        ["--no-ansi", "req", "add", "param", "bracket", "length", "--stdin"],
        tmp_path,
        argv=[sys.executable, "-c", _launcher(stdin)],
        stdin=b"tolerance \xb1 0.1 mm\n",
    )
    assert result.returncode == 2, _says(result)
    said = _text(result.stderr)
    assert "standard input is not UTF-8 text" in said, _says(result)
    assert "Traceback" not in said, _says(result)
