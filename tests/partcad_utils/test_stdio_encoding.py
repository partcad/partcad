#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`partcad_utils.stdio_encoding`: which standard stream is switched to UTF-8, and which keeps its encoding.

The streams here are real `TextIOWrapper`s over a buffer that says whether it
is a terminal, set up the way Python sets up a standard stream on Windows: a
pipe in the ANSI code page, a console in UTF-8. `sys.stdout` and `sys.stderr`
themselves are only ever replaced through `monkeypatch`, so nothing here
outlives its test. `tests/partcad_cli/unit/test_stdio_encoding.py` runs the
real `pc` the same way.
"""

import io
import types

import pytest

from partcad_utils import stdio_encoding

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


@pytest.mark.parametrize("name, errors", sorted(stdio_encoding.UTF8_ERRORS.items()))
def test_a_pipe_in_a_code_page_is_written_as_utf_8(name, errors):
    """What Windows gives a pipe: stdout strict, stderr escaping, both in the ANSI code page."""
    stream = _stream(errors={"stdout": "strict", "stderr": "backslashreplace"}[name])
    stdio_encoding.configure_stream(stream, errors, environ={})
    assert (stream.encoding, stream.errors) == ("utf-8", errors)
    assert _written(stream, BLOCK + ARROW) == (BLOCK + ARROW).encode("utf-8")


@pytest.mark.parametrize("tty", [False, True], ids=["pipe", "terminal"])
@pytest.mark.parametrize("encoding", ["utf-8", "UTF8", "utf-8-sig"])
def test_a_utf_8_stream_is_not_touched(encoding, tty):
    """A Windows console is UTF-8, and so is every terminal on Linux and macOS: nothing there changes."""
    stream = _stream(encoding=encoding, tty=tty)
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp1252"})
    assert (stream.encoding, stream.errors) == (encoding, "strict")


def test_a_terminal_keeps_its_encoding_and_says_what_it_cannot_hold_with_a_question_mark():
    """A terminal decodes with its encoding, so that is what it is written in -- but a character it lacks no longer raises."""
    stream = _stream(tty=True)
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={})
    assert (stream.encoding, stream.errors) == ("cp1252", "replace")
    assert _written(stream, "é" + BLOCK) == b"\xe9?"


def test_a_handler_other_than_strict_is_kept():
    """Standard error already escapes rather than raises; that stays as it was."""
    stream = _stream(errors="backslashreplace", tty=True)
    stdio_encoding.configure_stream(stream, "backslashreplace", environ={})
    assert (stream.encoding, stream.errors) == ("cp1252", "backslashreplace")


def test_an_encoding_pythonioencoding_names_is_kept_and_does_not_raise():
    """The user said what their reader decodes with: cp437 is what a 'cmd' pipe reads, and it has the banner's characters."""
    stream = _stream(encoding="cp437")
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp437"})
    assert (stream.encoding, stream.errors) == ("cp437", "replace")
    assert _written(stream, BLOCK + ARROW) == b"\xdb?"


def test_an_error_handler_pythonioencoding_names_is_kept():
    stream = _stream()
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp1252:strict"})
    assert (stream.encoding, stream.errors) == ("cp1252", "strict")


def test_a_handler_named_without_an_encoding_is_used_with_utf_8():
    stream = _stream()
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": ":backslashreplace"})
    assert (stream.encoding, stream.errors) == ("utf-8", "backslashreplace")


def test_pythonioencoding_is_not_read_where_python_did_not_read_it(monkeypatch):
    """Under '-E' or '-I' the variable did not choose the encoding, so it does not keep it either."""
    flags = types.SimpleNamespace(ignore_environment=1)
    monkeypatch.setattr(stdio_encoding, "sys", types.SimpleNamespace(flags=flags))
    stream = _stream()
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "cp1252"})
    assert stream.encoding == "utf-8"


@pytest.mark.parametrize("stream", [None, io.StringIO(), object()], ids=["none", "string-io", "object"])
def test_what_is_not_a_text_wrapper_is_left_alone(stream):
    """'None' under 'pythonw', a test's capture, an embedding's own object: theirs to set up."""
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={})


def test_a_stream_that_cannot_be_reconfigured_is_written_as_it_was():
    class Stuck(io.TextIOWrapper):
        def reconfigure(self, **kwargs):
            raise io.UnsupportedOperation("not here")

    stream = Stuck(_Buffer(False), encoding="cp1252")
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={})
    assert stream.encoding == "cp1252"


def test_configure_sets_up_all_three_standard_streams_and_can_run_twice(monkeypatch):
    stdin, stdout, stderr = _stream(), _stream(), _stream(errors="backslashreplace")
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.stderr", stderr)
    for _ in range(2):
        stdio_encoding.configure(environ={})
        assert (stdin.encoding, stdin.errors) == ("utf-8", "strict")
        assert (stdout.encoding, stdout.errors) == ("utf-8", "surrogateescape")
        assert (stderr.encoding, stderr.errors) == ("utf-8", "backslashreplace")


def _input(data: bytes, encoding="cp1252", tty=False, errors="strict") -> io.TextIOWrapper:
    buffer = _Buffer(tty)
    buffer.write(data)
    buffer.seek(0)
    return io.TextIOWrapper(buffer, encoding=encoding, errors=errors)


def test_a_pipe_in_that_is_utf_8_already_is_still_read_strictly():
    """UTF-8 mode and the C locale give standard input 'surrogateescape', which let a stray byte in as a surrogate."""
    stream = _input(b"\xb1 0.1 mm", encoding="utf-8", errors="surrogateescape")
    stdio_encoding.configure_input(stream, environ={})
    assert (stream.encoding, stream.errors) == ("utf-8", "strict")
    with pytest.raises(UnicodeDecodeError):
        stream.read()


def test_a_terminal_in_utf_8_mode_is_read_as_it_was():
    stream = _input("\u2264".encode("utf-8"), encoding="utf-8", errors="surrogateescape", tty=True)
    stdio_encoding.configure_input(stream, environ={})
    assert (stream.encoding, stream.errors) == ("utf-8", "surrogateescape")


def test_a_pipe_in_is_read_as_utf_8_and_strictly():
    """What another program wrote: UTF-8. A byte that is not is refused where it is read, not replaced and stored."""
    piped = _input("\u2264 0.1 mm \u0418\u0432\u0430\u043d".encode("utf-8"))
    stdio_encoding.configure_input(piped, environ={})
    assert piped.read() == "\u2264 0.1 mm \u0418\u0432\u0430\u043d"

    legacy = _input(b"\xb1 0.1 mm")
    stdio_encoding.configure_input(legacy, environ={})
    with pytest.raises(UnicodeDecodeError):
        legacy.read()


@pytest.mark.parametrize(
    "tty, environ",
    [(True, {}), (False, {"PYTHONIOENCODING": "cp1252"})],
    ids=["terminal", "pythonioencoding"],
)
def test_input_from_a_terminal_or_in_a_named_encoding_is_read_as_it_was(tty, environ):
    """What is typed is decoded in the terminal's encoding; a variable naming the writer's is the user's word."""
    stream = _input(b"\xb1 0.1 mm", tty=tty)
    stdio_encoding.configure_input(stream, environ=environ)
    assert (stream.encoding, stream.errors) == ("cp1252", "strict")
    assert stream.read() == "\u00b1 0.1 mm"


def test_input_that_has_been_read_from_already_is_read_on_as_it_was():
    stream = _input(b"a\nb\n")
    stream.readline()
    stdio_encoding.configure_input(stream, environ={})
    assert stream.encoding == "cp1252"


def test_pythonioencoding_set_after_the_stream_was_made_did_not_choose_it():
    """`import partcad` sets it to UTF-8 for the processes PartCAD starts, and a stream in a code page is not that."""
    stream = _stream()
    stdio_encoding.configure_stream(stream, "surrogateescape", environ={"PYTHONIOENCODING": "utf-8"})
    assert (stream.encoding, stream.errors) == ("utf-8", "surrogateescape")
