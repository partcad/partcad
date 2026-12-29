#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""This machine's garages, as the commands read and change them.

A garage is the client's own: what is built and what is bought, and the tools it
is built with (`partcad_utils.garage`). The daemon keeps neither, so a command
whose answer depends on how something is made sends both with its request
('params'), and `pc manuf` changes them here.
"""

import contextlib

import rich_click as click

from partcad_utils import garage

garage_option = click.option(
    "--garage",
    "garage_name",
    type=str,
    metavar="GARAGE",
    help="The garage to use, of 'pc manuf garage list'. The one the 'garage' user configuration option names "
    "otherwise, which is 'default' unless it was changed",
)


@contextlib.contextmanager
def refusals(where=None):
    """What cannot be done with a garage, as the error a command ends with.

    'where' says the file a change goes to, for one that cannot be written.
    """
    try:
        yield
    except garage.GarageError as e:
        raise click.ClickException(str(e)) from e
    except TimeoutError as e:
        raise click.ClickException("The garage is being changed by another command: try again") from e
    except OSError as e:
        path = where() if where is not None else garage.garage_root()
        raise click.ClickException("The garage cannot be kept in '%s': %s" % (path, e.strerror or e)) from e


def named(garage_name) -> str:
    """The garage a command is about: the one it was given, or the current one. It is there, or the command ends."""
    with refusals():
        return garage.require_garage(garage_name or garage.current())


def params(garage_name=None) -> dict:
    """What a request about how something is made is sent of a garage: its choices ('bvb') and its default tools."""
    with refusals():
        return garage.workshop(garage_name)
