#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import signal

import pytest

from partcad import process_crash, process_output
from partcad_utils import framing


def test_killed_by_signal_only_for_a_signal():
    assert process_crash.killed_by_signal(-int(signal.SIGSEGV))
    assert process_crash.killed_by_signal(3221225477)
    assert not process_crash.killed_by_signal(0)
    assert not process_crash.killed_by_signal(1)
    assert not process_crash.killed_by_signal(None)


def test_command_failure_names_the_signal_rather_than_the_number():
    message = process_crash.command_failure(["/sandbox/python", "wrapper_export.py"], -int(signal.SIGSEGV))
    assert "wrapper_export.py" in message
    # The whole point: a negative exit code is a death by signal, and it says so
    assert "killed by signal 11 (SIGSEGV)" in message
    assert "-11" not in message


def test_command_failure_leaves_an_ordinary_failure_alone():
    # Its exit code and nothing more - and, since review N3, the program it ran by name, not its path.
    assert (
        process_crash.command_failure(["/sandbox/python"], 2)
        == "The process running 'python' ended without an answer: exit code 2"
    )


def test_describe_termination_is_only_for_a_crash():
    # An interpreter that exited with a traceback is not a native crash, and
    # there is nothing here to add to what it already said
    assert process_crash.describe_termination(["/sandbox/python"], 1) is None
    assert process_crash.describe_termination(["/sandbox/python"], 0) is None


def test_describe_termination_names_the_signal_and_the_sandbox():
    message = process_crash.describe_termination(
        ["/sandbox/python", "wrapper_export.py"],
        -int(signal.SIGSEGV),
        where="/sandbox",
    )
    assert "killed by signal 11 (SIGSEGV)" in message
    assert "wrapper_export.py" in message
    assert "/sandbox" in message


def test_describe_termination_guesses_nothing_when_the_wrapper_spoke():
    # A wrapper that printed a traceback has already said more than a guess
    # would; all that is missing is that it was killed rather than that it failed
    message = process_crash.describe_termination(
        ["/sandbox/python"], -int(signal.SIGSEGV), where="/sandbox", silent=False
    )
    assert "killed by signal 11 (SIGSEGV)" in message
    assert "cadquery-ocp" not in message


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="Windows has no SIGKILL")
def test_describe_termination_does_not_blame_the_sandbox_for_a_kill():
    # An out-of-memory kill is not a crash: there is nothing about the
    # sandbox's own build to suspect
    message = process_crash.describe_termination(["/sandbox/python"], -int(signal.SIGKILL), where="/sandbox")
    assert "killed by signal 9 (SIGKILL)" in message
    assert "cadquery-ocp" not in message
    assert "out-of-memory" in message


def test_describe_termination_says_only_what_it_knows_about_sigterm():
    monkeypatch_free = process_crash.describe_termination(["/sandbox/python"], -int(signal.SIGTERM))
    assert monkeypatch_free == "The process running 'python' was killed by signal 15 (SIGTERM)."


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="Windows has no SIGKILL")
def test_describe_termination_names_the_script_and_not_its_command_line():
    """Review R1 of the N re-check: a drawing process killed was said as its whole command line - the interpreter,
    its flags and every path the request names - which made the line a screenful."""
    argv = [
        "/state/sandbox/bin/python",
        "-sOOu",
        "/src/partcad/wrappers/wrapper_export.py",
        "/tmp/partcad-result-9vbdsqac/model.glb",
        "/src/partcad/builtin/render/result_prepare.py",
        "--request-paths",
        "result",
    ]
    message = process_crash.describe_termination(argv, -int(signal.SIGKILL))
    assert message.startswith("The process running 'wrapper_export.py' was killed by signal 9 (SIGKILL).")
    assert "/tmp" not in message and "-sOOu" not in message and "/state" not in message
    # A command given as one string is named the same way.
    assert "'wrapper_export.py'" in process_crash.describe_termination(" ".join(argv), -int(signal.SIGKILL))


def test_a_failure_keeps_both_what_it_said_and_how_it_ended():
    """A process that spoke and was then killed has told you two things"""
    detail = process_crash.failure_detail("ERROR: could not build wheel\n", -int(signal.SIGSEGV))
    assert "could not build wheel" in detail
    assert "killed by signal 11 (SIGSEGV)" in detail


def test_a_failure_that_said_nothing_still_says_how_it_ended():
    assert process_crash.failure_detail("", -int(signal.SIGSEGV)) == "killed by signal 11 (SIGSEGV)"
    assert process_crash.failure_detail(None, 2) == "exit code 2"


def test_a_failure_that_spoke_and_exited_plainly_reads_as_it_did():
    assert process_crash.failure_detail("  boom  ", 1) == "boom (exit code 1)"


@pytest.mark.parametrize("code", sorted(process_crash.WINDOWS_FAULTS))
def test_a_windows_fault_is_forgiven_only_once_the_process_has_answered(code):
    # Text, or the bytes of a frame (see 'process_output.answer').
    assert process_crash.faulted_after_answering(code, "answer")
    assert process_crash.faulted_after_answering(code, b"answer")
    for nothing in ("", b"", None):
        assert not process_crash.faulted_after_answering(code, nothing)


def _frame(answer) -> bytes:
    """An answer of PartCAD's own Python wrappers, framed as they write it."""
    return b"".join(framing.encode_message(answer))


@pytest.mark.parametrize("code", sorted(process_crash.WINDOWS_FAULTS))
def test_a_windows_fault_is_forgiven_after_a_whole_frame_and_not_one_cut_off(code):
    """A process that died part way through writing its answer did not answer: the fault is what says how it ended."""
    whole = _frame({"result": "the drawing"})
    # As the runtimes hand it on: a whole frame as its bytes, and anything else as text.
    assert process_crash.faulted_after_answering(code, process_output.answer(whole))
    # Part way through the payload, the body, the length, and the first header itself.
    for cut in (len(whole) - 1, len(whole) // 2, len(b"Content-Length: 1"), len(b"Content"), 1):
        answer = process_output.answer(whole[:cut])
        assert isinstance(answer, str)
        assert not process_crash.faulted_after_answering(code, answer)
        assert not process_crash.faulted_after_answering(code, whole[:cut])
    # Several answers written one after another, the last of them cut off: the
    # call answered for what it finished, and what it did not is asked again.
    assert process_crash.faulted_after_answering(code, process_output.answer(whole + whole[:-1]))


def test_no_other_ending_is_forgiven_for_having_answered():
    for code in (0, 1, -signal.SIGSEGV, 128 + signal.SIGSEGV):
        assert not process_crash.faulted_after_answering(code, "answer")


def test_a_failed_command_is_said_in_a_sentence_without_its_command_line():
    """Review N3: the script a process ran and how it ended - not the paths of a sandbox and of PartCAD."""
    from partcad.process_crash import command_failure

    command = [
        "/opt/conda/envs/x/bin/python",
        "-s",
        "/home/u/.partcad/wrappers/wrapper_export.py",
        "--request-paths",
        "/tmp/a",
    ]
    said = command_failure(command, -9)
    # Named as this platform's 'signal' names it: Windows has no SIGKILL.
    named = "SIGKILL" if hasattr(signal, "SIGKILL") else "unknown signal"
    assert said == "The process running 'wrapper_export.py' ended without an answer: killed by signal 9 (%s)" % named
    assert "/opt/conda" not in said and "--request-paths" not in said
    assert command_failure(["openscad", "-o", "/tmp/x.stl"], 1) == (
        "The process running 'openscad' ended without an answer: exit code 1"
    )


def test_what_a_command_wrote_to_standard_error_is_said_in_a_sentence(caplog):
    """Review P10, by N3's rule: a sandbox's script by name, never the interpreter and PartCAD's paths it ran under -
    whether it succeeded and wrote to standard error, or failed; any other command as the words it was."""
    import logging

    from partcad import runtime

    command = ["/root/.partcad/sandbox/v-env/bin/python", "-sOOu", "/src/partcad/wrappers/wrapper_export.py", "/tmp/x"]
    assert (
        process_crash.stderr_said(command, "a warning\n")
        == "'wrapper_export.py' wrote to its standard error: a warning"
    )
    assert process_crash.failure_said(command, "Traceback") == "'wrapper_export.py' failed: Traceback"
    assert process_crash.failure_said(["pip", "install", "build123d==0.11.1"], "no network") == (
        "'pip install build123d==0.11.1' failed: no network"
    )
    with caplog.at_level(logging.WARNING):
        runtime.log_failure_output(command, "Traceback", 1)
    assert [record.getMessage() for record in caplog.records] == ["'wrapper_export.py' failed: Traceback"]


def test_what_a_process_wrote_is_quoted_without_its_terminal_escapes():
    """A sandbox's tool colours its output; a log line under '--no-ansi', and the Digital Thread, carry none of it."""
    coloured = "\x1b[32;1m****** Statistics ******\x1b[0m\n\x1b]0;title\x07Write Done\x1b[0m"
    said = process_crash.stderr_said(["python", "wrapper_export.py"], coloured)
    assert "\x1b" not in said and "\x07" not in said
    assert said == "'wrapper_export.py' wrote to its standard error: ****** Statistics ******\nWrite Done"
    assert "\x1b" not in process_crash.failure_said(["ccx"], coloured)
    assert "\x1b" not in process_crash.failure_detail(coloured, 1)
    assert process_crash.without_escapes("plain [32m text") == "plain [32m text"


@pytest.mark.parametrize(
    "written, said",
    [
        # Review T9 of stage 8 B1: ECMA-48 whole, not the two forms most seen.
        ("a\x1b\nb", "a\nb"),  # a lone ESC, before what is no final of a sequence
        ("a\x1bb", "a"),  # where 'ESC b' is one: EMI, an independent control function
        ("end\x1b", "end"),  # and at the end
        ("\x1bcreset", "reset"),  # RIS
        ("\x1b(Bplain", "plain"),  # what 'tput sgr0' writes: G0 to ASCII
        ("\x1b7saved\x1b8", "saved"),  # DECSC, DECRC
        ("\x1b=keypad", "keypad"),  # DECKPAM
        ("cut \x1b[32", "cut "),  # a CSI that never got to its final
        (b"\x9b31mred\x9b0m", "red"),  # CSI as its C1 control, in bytes that are no UTF-8
        (b"\x9d0;title\x07after", "after"),  # OSC as its C1 control, through its terminator
        ("\x1bPpayload\x1b\\after", "after"),  # DCS through ST
        ("\x1bPq#0;2;0;0;0", ""),  # DCS (a sixel) never terminated: to the end
        ("\x1b]8;;https://example.invalid", ""),  # an OSC never terminated
        ("\x1b_apc\x9cafter", "after"),  # APC through the C1 ST
        ("\x1bXsos\x1b\\ \x1b^pm\x07x", " x"),  # SOS and PM
        ("\x85next", "next"),  # NEL, a C1 control
        (b"\x1b[1mbold\x1b[0m \xff", "bold \ufffd"),  # bytes: read as UTF-8, never as their repr
        (b"\x9b1mloud", "loud"),  # a C1 byte that is no UTF-8
        ("caf\u00e9 \u2192 ok", "caf\u00e9 \u2192 ok"),  # text is left as it is
        # The review of T, U4: a C1 code point in text is one character, and starts nothing.
        ("\x9b31mred", "31mred"),
        ("\x9d0;title b", "0;title b"),
        ("line1\x85line2", "line1line2"),
        # A string with no terminator ends with its line.
        ("a\x1b]0;title b\nERROR: real error on next line", "a\nERROR: real error on next line"),
        ("a\x1bPq#0;2\nnext", "a\nnext"),
        # A code page's letters, which are C1 bytes, are not controls unless they are whole ones.
        (
            "Syst\u00e9m nem\u016f\u017ee nal\u00e9zt uveden\u00fd soubor: part.step".encode("cp1250"),
            "Syst\ufffdm nem\ufffde nal\ufffdzt uveden\ufffd soubor: part.step",
        ),
        ("\u0178es \u017e > done; then the real error".encode("cp1252"), "es  > done; then the real error"),
        (b"\x9fes \x9e > done\nnext", "es  > done\nnext"),
    ],
)
def test_every_control_function_is_taken_out_whole(written, said):
    assert process_crash.without_escapes(written) == said


def test_a_surrogate_is_said_as_the_replacement_character_and_never_raised():
    """A surrogate is no text - a lone one in a JSON string, a byte that was not UTF-8 handed on as one."""
    assert process_crash.without_escapes("a\udc41b") == "a\ufffdb"
    assert process_crash.without_escapes("\ud83d") == "\ufffd"
    assert process_crash.without_escapes("\ud83d\x1b[1mbold") == "\ufffdbold"
    # A byte that was not UTF-8 handed on as text ('surrogateescape') is one still: an 8-bit control where whole.
    assert process_crash.without_escapes("\udc9b1mloud \udcff") == "loud \ufffd"


def test_a_failure_is_worded_whatever_its_process_wrote():
    """Wording a failure never fails: any text, any bytes."""
    import random

    generator = random.Random(4)
    for _ in range(2000):
        written = bytes(generator.randrange(256) for _ in range(generator.randrange(40)))
        assert isinstance(process_crash.failure_said(["ccx"], written), str)
        text = "".join(chr(generator.randrange(0x110000)) for _ in range(generator.randrange(20)))
        said = process_crash.without_escapes(text)
        said.encode("utf-8")
