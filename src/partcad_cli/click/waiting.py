#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Waiting, in the process of whoever typed the command, for a supplier that is to be asked again later.

Here and not on the daemon, which serves nobody else of the same package meanwhile, and only
where the command is told to ('--wait'): see 'partcad_utils.ask_again'.
"""

from typing import Any, Callable

import rich_click as click

from partcad_utils import ask_again


def wait_option(help: str) -> Callable[[Any], Any]:
    """The '--wait' of a command that can."""
    return click.option("--wait", "-w", "wait", help=help, is_flag=True, show_envvar=True)


def until_answered(ask: Callable[[], Any], say: Callable[[str], Any]) -> Any:
    """'ask_again.until_answered()', with a wait that Ctrl-C ends at once."""
    from partcad_client import wakeup

    bell = wakeup.Bell()
    try:
        return ask_again.until_answered(ask, say, sleep=bell.wait)
    finally:
        bell.close()
