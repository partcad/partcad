#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`partcad_utils.output_encoding`: which standard stream is switched to UTF-8, and which keeps its encoding.

The streams here are real `TextIOWrapper`s over a buffer that says whether it
is a terminal, set up the way Python sets up a standard stream on Windows: a
pipe in the ANSI code page, a console in UTF-8. `sys.stdout` and `sys.stderr`
themselves are only ever replaced through `monkeypatch`, so nothing here
outlives its test. `tests/partcad_cli/unit/test_output_encoding.py` runs the
real `pc` the same way.
"""

import io
import types

import pytest

from partcad_utils import output_encoding

BLOCK = "█"  # The banner's full block: cp437 has it, cp1252 does not.
ARROW = "→"  # In neither.


class _Buffer(io.BytesIO):
    def __init__(self, tty: bool):
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def _stream(encoding="cp1252", errors="strict", tty=False) -> io.TextIOWrapper:
    return io.TextIOWrapper(_Buffer(tty), encoding=encoding, errors=errors, write_through=True)


def _written(stream: io.TextIOWrapper, text: str) -> bytes:
    stream.write(text)
    stream.flush()
    return stream.buffer.getvalue()


@pytest.mark.parametrize("name, errors", sorted(output_encoding.UTF8_ERRORS.items()))
def test_a_pipe_in_a_code_page_is_written_as_utf_8(name, errors):
    """What Windows gives a pipe: stdout strict, stderr escaping, both in the ANSI code page."""
    stream = _stream(errors={"stdout": "strict", "stderr": "backslashreplace"}[name])
    output_encoding.configure_stream(stream, errors, environ={})
    assert (stream.encoding, stream.errors) == ("utf-8", errors)
    assert _written(stream, BLOCK + ARROW) == (BLOCK + ARROW).encode("utf-8")


@pytest.mark.parametrize("tty", [False, True], ids=["pipe", "terminal"])
@pytest.mark.parametrize("encoding", ["utf-8", "UTF8", "utf-8-sig"])
def test_a_utf_8_stream_is_not_touched(encoding, tty):
    """A Windows console is UTF-8, and so is every terminal on Linux and macOS: nothing there changes."""
    stream = _stream(encoding=encoding, tty=tty)
    output_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp1252"})
    assert (stream.encoding, stream.errors) == (encoding, "strict")


def test_a_terminal_keeps_its_encoding_and_says_what_it_cannot_hold_with_a_question_mark():
    """A terminal decodes with its encoding, so that is what it is written in -- but a character it lacks no longer raises."""
    stream = _stream(tty=True)
    output_encoding.configure_stream(stream, "surrogateescape", environ={})
    assert (stream.encoding, stream.errors) == ("cp1252", "replace")
    assert _written(stream, "é" + BLOCK) == b"\xe9?"


def test_a_handler_other_than_strict_is_kept():
    """Standard error already escapes rather than raises; that stays as it was."""
    stream = _stream(errors="backslashreplace", tty=True)
    output_encoding.configure_stream(stream, "backslashreplace", environ={})
    assert (stream.encoding, stream.errors) == ("cp1252", "backslashreplace")


def test_an_encoding_pythonioencoding_names_is_kept_and_does_not_raise():
    """The user said what their reader decodes with: cp437 is what a 'cmd' pipe reads, and it has the banner's characters."""
    stream = _stream(encoding="cp437")
    output_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp437"})
    assert (stream.encoding, stream.errors) == ("cp437", "replace")
    assert _written(stream, BLOCK + ARROW) == b"\xdb?"


def test_an_error_handler_pythonioencoding_names_is_kept():
    stream = _stream()
    output_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp1252:strict"})
    assert (stream.encoding, stream.errors) == ("cp1252", "strict")


def test_a_handler_named_without_an_encoding_is_used_with_utf_8():
    stream = _stream()
    output_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": ":backslashreplace"})
    assert (stream.encoding, stream.errors) == ("utf-8", "backslashreplace")


def test_pythonioencoding_is_not_read_where_python_did_not_read_it(monkeypatch):
    """Under '-E' or '-I' the variable did not choose the encoding, so it does not keep it either."""
    flags = types.SimpleNamespace(ignore_environment=1)
    monkeypatch.setattr(output_encoding, "sys", types.SimpleNamespace(flags=flags))
    stream = _stream()
    output_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp1252"})
    assert stream.encoding == "utf-8"


@pytest.mark.parametrize("stream", [None, io.StringIO(), object()], ids=["none", "string-io", "object"])
def test_what_is_not_a_text_wrapper_is_left_alone(stream):
    """'None' under 'pythonw', a test's capture, an embedding's own object: theirs to set up."""
    output_encoding.configure_stream(stream, "surrogateescape", environ={})


def test_a_stream_that_cannot_be_reconfigured_is_written_as_it_was():
    class Stuck(io.TextIOWrapper):
        def reconfigure(self, **kwargs):
            raise io.UnsupportedOperation("not here")

    stream = Stuck(_Buffer(False), encoding="cp1252")
    output_encoding.configure_stream(stream, "surrogateescape", environ={})
    assert stream.encoding == "cp1252"


def test_configure_sets_up_both_standard_streams_and_can_run_twice(monkeypatch):
    stdout, stderr = _stream(), _stream(errors="backslashreplace")
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.stderr", stderr)
    for _ in range(2):
        output_encoding.configure(environ={})
        assert (stdout.encoding, stdout.errors) == ("utf-8", "surrogateescape")
        assert (stderr.encoding, stderr.errors) == ("utf-8", "backslashreplace")
