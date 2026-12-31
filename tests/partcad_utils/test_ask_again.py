#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a supplier's script answers, how long is waited for one that has no answer yet, and what is said meanwhile."""

import pytest

from partcad_utils import ask_again


class Clock:
    """A clock that moves by what is slept, and by an hour for a computer that was."""

    def __init__(self, asleep_at=None):
        self.now, self.slept, self.asleep_at = 1000.0, [], asleep_at

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += 3600.0 if len(self.slept) == self.asleep_at else seconds


@pytest.mark.parametrize(
    "answer, seconds",
    [
        ({"retryAfter": 740}, 740.0),
        ({"retryAfter": 0}, 0.0),
        ({"retryAfter": -3}, 0.0),
        ({"retryAfter": "740"}, None),
        ({"retryAfter": True}, None),
        ({"retryAfter": float("inf")}, None),
        ({"retryAfter": float("nan")}, None),
        ({"price": 3.0}, None),
        (None, None),
        ("later", None),
    ],
)
def test_an_answer_that_is_not_one_yet(answer, seconds):
    assert ask_again.seconds(answer) == seconds


@pytest.mark.parametrize(
    "seconds, words",
    [(0.2, "1 second"), (40, "40 seconds"), (89, "89 seconds"), (90, "2 minutes"), (721, "13 minutes")],
)
def test_a_wait_in_words(seconds, words):
    assert ask_again.duration(seconds) == words


def _outcome(answer, error=""):
    """An outcome with only what it says."""
    return {
        key: value for key, value in ask_again.outcome(answer, error, now=1000.0).items() if value not in (None, "")
    }


@pytest.mark.parametrize(
    "answer, found",
    [
        # From before there were statuses, and since.
        ({"price": 3.0}, {"status": "completed", "answer": {"price": 3.0}}),
        ({"status": "completed", "price": 3.0, "state": 1}, {"status": "completed", "answer": {"price": 3.0}}),
        ({"retryAfter": 5, "state": 1}, {"status": "pending", "retryAfter": 5.0, "state": 1}),
        (
            {"status": "pending", "message": " 30 of\n45 ", "state": {"a": 1}},
            {"status": "pending", "retryAfter": 60.0, "message": "30 of 45", "state": {"a": 1}},
        ),
        ({"status": "connecting", "retryAfter": 0}, {"status": "connecting", "retryAfter": 0.0}),
        ({"status": "failed", "error": "no key"}, {"status": "failed", "error": "no key"}),
        (
            {"status": "failed", "message": "no key", "state": 1},
            {"status": "failed", "error": "no key", "message": "no key", "state": 1},
        ),
        ({"status": "failed"}, {"status": "failed", "error": "it did not say why"}),
        # Until when it holds, whichever way it says so, and which is not for the past.
        (
            {"price": 1, "expire": 1060},
            {"status": "completed", "expiresIn": 60.0, "answer": {"price": 1, "expire": 1060}},
        ),
        ({"price": 1, "expiresIn": 60}, {"status": "completed", "expiresIn": 60.0, "answer": {"price": 1}}),
        ({"price": 1, "expire": 900}, {"status": "completed", "expiresIn": 0.0, "answer": {"price": 1, "expire": 900}}),
        ({"price": 1, "expire": "soon"}, {"status": "completed", "answer": {"price": 1, "expire": "soon"}}),
        # And what is no answer.
        (None, {"status": "failed", "error": "it did not answer"}),
        (
            {"status": "pending", "state": b"1"},
            {"status": "failed", "error": "its state is not something JSON can hold"},
        ),
    ],
)
def test_what_an_answer_says(answer, found):
    assert _outcome(answer) == found


def test_what_a_script_raised_is_why_there_is_no_answer():
    assert _outcome(None, "no such colour") == {"status": "failed", "error": "no such colour"}
    assert "'maybe', which is none of completed, pending" in _outcome({"status": "maybe"})["error"]


@pytest.mark.parametrize(
    "found, words",
    [
        ({"status": "pending", "message": "30 of 45.", "retryAfter": 700}, "30 of 45: ask again in 12 minutes"),
        ({"status": "pending", "retryAfter": 0}, "expecting a result: ask again now"),
        ({"status": "connecting", "retryAfter": 40}, "not reached yet: ask again in 40 seconds"),
        ({"status": "failed", "error": "no key", "message": "x"}, "no key"),
        ({"status": "failed"}, "it did not say why"),
    ],
)
def test_how_far_it_is_in_words(found, words):
    assert ask_again.in_words(found) == words


def test_it_is_asked_for_as_long_as_it_says_when():
    clock, said = Clock(), []
    answers = [
        {"retryAfter": 700, "message": "30 of 45 are priced.", "progress": 30},
        {"retryAfter": 2, "progress": 44},
        {"price": 3.0},
    ]
    assert ask_again.until_answered(lambda: answers.pop(0), said.append, clock.sleep, clock) == {"price": 3.0}
    # What was asked for and a little more, and not a word of a wait of seconds.
    assert 703 <= clock.now - 1000 <= 712 and max(clock.slept) <= ask_again.AT_ONCE
    (one,) = said
    assert one.startswith("30 of 45 are priced. Asking again in 12 minutes, at ")


def test_who_brings_nothing_new_is_asked_less_and_less_often():
    patience = ask_again.Patience()

    def wait(asked_for, known):
        return int(patience.wait(asked_for, known) // 10 * 10)

    waits = [wait(1, "a") for _time in range(8)]
    assert waits == [0, 30, 60, 120, 240, 480, 900, 900]
    # Something came of it: back to what is asked for.
    assert wait(1, "b") == 0 and wait(1, "b") == 30
    # And never less than that.
    assert wait(3000, "b") == 3000


def test_that_nothing_more_is_known_is_told_by_its_mark():
    clock, answers = Clock(), [{"retryAfter": 1, "progress": "same"} for _turn in range(3)] + [None]
    assert ask_again.until_answered(lambda: answers.pop(0), str, clock.sleep, clock) is None
    assert 1 + 30 + 60 <= clock.now - 1000 <= 1 + 30 + 60 + 15


def test_a_computer_that_slept_through_the_wait_has_waited():
    clock = Clock(asleep_at=2)
    ask_again.pause(1200, clock.sleep, clock)
    assert len(clock.slept) == 2
