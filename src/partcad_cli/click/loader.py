#
# OpenVMP, 2025
#
# Licensed under Apache License, Version 2.0.
#

import dataclasses
import importlib
import os
import sys

import rich_click as click

from partcad_utils import ansi
from partcad_utils import logging as pc_logging
from partcad_utils import output_lost, stdio_encoding

NO_ANSI_OPTION = "--no-ansi"

# What rich-click renders help, usage errors and "Aborted." with when the
# output has to be plain: no colour system, and not a terminal whatever the
# stream is. 'force_terminal' is on in 'command.py' outside Windows, which is
# what put escape codes into a '--help' piped into a file.
PLAIN_HELP_CONFIG = {"color_system": None, "force_terminal": False}


def plain_output_requested(args) -> bool:
    """Whether this command line asks for output without ANSI escape codes.

    Asked before click parses anything, because a part of the output is written
    while it parses -- '--help' and usage errors are, and the '--no-ansi'
    callback has not run by then (an error may be *why* it never runs). So it
    reads the arguments as given: '--no-ansi' anywhere before a '--', or the
    environment ('NO_COLOR', 'PC_NO_ANSI').
    """
    for arg in args:
        if arg == "--":
            break
        if arg == NO_ANSI_OPTION:
            return True
    return ansi.plain_requested()


# The commands 'stdout_is_a_document' is about, and the options that ask each for one.
_DOCUMENT_OPTIONS = {
    "open": {"--json", "-j"},
    # 'pc manuf bvb', 'pc manuf shops list', 'pc manuf tools list' and 'pc manuf tools find'.
    "bvb": {"--json", "-j"},
    "shops": {"--json", "-j"},
    "tools": {"--json", "-j"},
}


def stdout_is_a_document(args) -> bool:
    """Whether this command line writes one document to standard output, which no log line may land in.

    ``pc ide open --json`` and ``pc adhoc ide open --json``, ``pc open --json``
    by its old name, ``pc supply open --json``, ``pc manuf bvb --json`` and the
    lists of ``pc manuf shops`` and ``pc manuf tools`` (any of them also as
    ``-j``): standard output is one JSON object. The ANSI renderer draws on
    standard output, and what the root callback says before the subcommand runs
    -- the warnings held until there is a renderer -- comes before the
    subcommand could say otherwise. So it is read off the arguments as given,
    like 'plain_output_requested', and the whole command logs plain lines on
    stderr.

    A ``--`` ends the options of the command it is given to and no other: one
    before ``open`` is the root's, and open's own options still follow it
    (``pc --threads-max 1 -- ide open --json``); only one after ``open`` makes
    a ``--json`` behind it an argument.
    """
    words = list(args)
    # Every place the name is at: the first may be the value of an option before it.
    for position, word in enumerate(words):
        after = words[position + 1 :]
        if "--" in after:
            after = after[: after.index("--")]
        if _DOCUMENT_OPTIONS.get(word, set()).intersection(after):
            return True
    return False


class Loader(click.RichGroup):
    COMMANDS_FOLDER_PATH = "commands"
    COMMANDS_PACKAGE_NAME = "commands"

    # Whether the invocation 'main' is running asked for plain output. Read by
    # '_generate_rich_help_config', which rich-click calls for an error raised
    # where no context is current any more -- a usage error, "Aborted.".
    _plain = False
    # Whether that invocation writes a document to standard output (see
    # 'stdout_is_a_document'). Read by the root callback, which picks the log
    # renderer.
    document_on_stdout = False

    def main(self, args=None, prog_name=None, complete_var=None, standalone_mode=True, **extra):
        # Before anything is written, and '--help' is written while click parses:
        # a pipe on Windows is in the ANSI code page otherwise, which has no code
        # for the banner's block characters, nor for most of what a user's
        # package can be called (see 'partcad_utils.stdio_encoding').
        stdio_encoding.configure()
        # What an earlier command in this process lost is not this one's.
        output_lost.reset()
        plain = plain_output_requested(sys.argv[1:] if args is None else args)
        if plain:
            # 'color=False' makes every 'click.echo' of this command and of its
            # subcommands strip styles, terminal or not; 'rich_help_config' is
            # what the root context, and every context under it, renders with.
            extra.setdefault("color", False)
            extra.setdefault("rich_help_config", dict(PLAIN_HELP_CONFIG))
        before, self._plain = self._plain, plain
        document_before = self.document_on_stdout
        self.document_on_stdout = stdout_is_a_document(sys.argv[1:] if args is None else args)
        try:
            return super().main(args, prog_name, complete_var, standalone_mode, **extra)
        except SystemExit as e:
            # A command that could not write what it had to say did not succeed,
            # whatever its own work came to (see 'partcad_utils.output_lost').
            if e.code in (0, None) and output_lost.lost() is not None:
                raise SystemExit(1) from None
            raise
        except OSError as e:
            # click ends a write of its own into a closed pipe with a quiet exit 1,
            # but knows a closed pipe only as EPIPE, and Windows says EINVAL too.
            if not output_lost.is_broken_pipe(e):
                raise
            output_lost.pacify(sys.stdout)
            output_lost.pacify(sys.stderr)
            raise SystemExit(1) from None
        finally:
            self._plain = before
            self.document_on_stdout = document_before

    def _generate_rich_help_config(self):
        config = super()._generate_rich_help_config()
        if self._plain:
            config = dataclasses.replace(config, **PLAIN_HELP_CONFIG)
        return config

    def parse_args(self, ctx, args):
        # Click 8.2 turned "a group invoked with no subcommand" into a usage
        # error, so it prints the help and then exits 2 instead of 0. Bare
        # commands like `pc list` were long documented as the way to see what
        # is available, and the subcommands they print are an answer to that,
        # so keep the older, successful behaviour.
        if not args and self.no_args_is_help and not ctx.resilient_parsing:
            click.echo(ctx.get_help(), color=ctx.color)
            ctx.exit()
        return super().parse_args(ctx, args)

    def list_commands(self, ctx) -> list[str]:
        rv = []
        try:
            prefix = os.path.join(os.path.dirname(__file__), self.COMMANDS_FOLDER_PATH)
            for filename in os.listdir(prefix):
                if (
                    not filename.startswith(".")
                    and not filename.startswith("_")
                    and os.path.isdir(os.path.join(prefix, filename))
                ):
                    rv.append(filename.replace("_", "-"))
                elif filename.endswith(".py") and filename != "__init__.py":
                    # A command of two words is a module with an underscore:
                    # 'used_by.py' is 'pc ops used-by', which is how it is typed.
                    rv.append(filename[:-3].replace("_", "-"))
            rv.sort()
            return rv
        except OSError as e:
            pc_logging.error("Failed to list commands: %s", e)
            return []

    def get_command(self, _ctx, name: str) -> click.Command:
        if name not in self.list_commands(_ctx):
            raise click.ClickException(f"Unknown command: '{name}'. Try `--help`.")

        if not name.replace("-", "").isalnum():
            raise click.ClickException(f"Invalid command name: {name}")

        try:
            mod = importlib.import_module(
                "." + self.COMMANDS_PACKAGE_NAME + "." + name.replace("-", "_"), package="partcad_cli.click"
            )
            cmd_object = getattr(mod, "cli")
            # 'click.Command', not the deprecated 'click.BaseCommand', which
            # click 9 removes.
            if not isinstance(cmd_object, click.Command):
                raise ValueError(f"Lazy loading of {name} failed by returning " "a non-command object")
            # Every module names its command object 'cli', so that is the name
            # click derives, and help output listed each subcommand as "cli".
            # It used to be masked because the old formatter printed the key
            # from list_commands(); rich-click 1.9 prints 'cmd.name'. The name
            # is what the user types, so make the object agree with it.
            if cmd_object.name != name:
                cmd_object.name = name
            return cmd_object
        except ModuleNotFoundError as e:
            pc_logging.exception(e)
            raise click.ClickException(f"Failed to load command '{name}'") from e
        except SyntaxError as e:
            pc_logging.exception(e)
            raise click.ClickException(f"Command '{name}' contains invalid Python code") from e
