#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Waiting, in the process of whoever typed the command, for a supplier that is to be asked again later.

Here and not on the daemon, which serves nobody else of the same package meanwhile:
see 'partcad_utils.ask_again'.
"""

from typing import Any, Callable

import rich_click as click

from partcad_utils import ask_again

NO_WAIT_HELP = (
    "Do not wait for a supplier that limits how often it is asked: say when it can be asked again, and fail. "
    "Without it the command waits for as long as that takes, an hour for some, and Ctrl-C stops it"
)


def no_wait_option(command: Any) -> Any:
    """The '--no-wait' of a command that waits."""
    return click.option("--no-wait", "no_wait", help=NO_WAIT_HELP, is_flag=True, show_envvar=True)(command)


def until_answered(ask: Callable[[Any], Any], say: Callable[[str], Any]) -> Any:
    """'ask_again.until_answered()', with a wait that Ctrl-C ends at once."""
    from partcad_client import wakeup

    bell = wakeup.Bell()
    try:
        return ask_again.until_answered(ask, say, sleep=bell.wait)
    finally:
        bell.close()
