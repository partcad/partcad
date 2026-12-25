#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What `pc ide open` and `pc adhoc ide open` share: the application, and how an open is reported.

Two commands open something in a third-party application on this machine and
wait for it to close. `pc adhoc ide open` is handed a file; `pc ide open` is
handed the name of an object, which the daemon resolves. Everything after that
is the same, and it is here, so that the two cannot come to say it differently:

* the options naming the application and how it may be run (`--with`,
  `--use-docker`, `--docker-image`), `--json`, and `--list-supported`;
* asking the daemon which applications the workspace's packages declare
  (`learn_tools`) -- through a callable the command passes, because a daemon
  call is named, as a literal, in the command that makes it (see
  `tests/partcad_cli/unit/test_command_boundary.py`);
* the process the open is shown as, the download of a container's image as its
  action, the progress lines (as JSON lines on standard error under `--json`),
  and the one JSON object on standard output, success or failure (`perform`).

**Under `--json` it says what it is doing, on standard error.** Standard output
is one JSON object, printed when the application closes, and the editor reads
it; each progress line -- the conversion, which route was taken (the
application installed here, or a container, from which image), the command --
is written to standard error as it happens, as a JSON object of its own,
`{"step": "..."}`, so that the editor can say what PartCAD did while the
application is open, before there is any result. The download of a container's
image, which the first open of a containerised application waits minutes for,
is reported the same way as it goes, `{"download": {...}}` (a
`partcad_utils.containers.PullProgress`), so that the editor can draw a bar.
Standard error, because an editor from before this reads standard output as one
document and would fail on a second one, and appends standard error to its log,
where a line more is harmless. A failure reports the same trail in its JSON
(`OpenAttempt`), beside the error: the error says why, and the trail says what
was being tried -- without which "the container could not start" and "FreeCAD
would not start" read alike to somebody deciding whether to look at Docker or at
FreeCAD.

`partcad_client.external` is imported inside each function rather than at the
top: `pc --help` imports every command module to print its short help, and
there is no reason for that to read the tool tables.
"""

import contextlib
import json
import os
import traceback
from typing import TYPE_CHECKING, Callable, Optional

import rich_click as click
from click.exceptions import Exit

from partcad_utils import logging as pc_logging
from partcad_utils.workspace import determine_root_path

if TYPE_CHECKING:
    from partcad_client import external

_APPLICATION_HELP = (
    "Which application to open it in: freecad, blender, gazebo (a scene's world file), mujoco (a scene that is "
    "already an MJCF model), kicad (a board) -- plus whatever the workspace's packages declare in their 'open:' "
    "sections. --list-supported lists them."
)


def application_options(command):
    """Add what both commands take: the application, how it may be run, --json and --list-supported."""
    options = [
        click.option(
            "--with",
            "tool",
            type=str,
            default="freecad",
            show_default=True,
            metavar="APPLICATION",
            help=_APPLICATION_HELP,
        ),
        click.option(
            "--use-docker",
            is_flag=True,
            help="If the application is not installed here, run it in a container PartCAD keeps for it.",
        ),
        click.option(
            "--docker-image",
            type=str,
            default=None,
            metavar="IMAGE",
            help="Create that container from this image instead of the application's default one.",
        ),
        click.option(
            "--json",
            "as_json",
            is_flag=True,
            help="Print what happened as JSON, including the reason on failure.",
        ),
        click.option(
            "--list-supported",
            is_flag=True,
            help="List the applications that can be named with --with here -- PartCAD's own and those the "
            "workspace's packages declare -- what each opens, and whether it is installed on this machine; "
            "open nothing.",
        ),
    ]
    for option in reversed(options):
        command = option(command)
    return command


def in_a_workspace(click_ctx) -> bool:
    """Whether the workspace the daemon would be asked about has a package in it.

    From the workspace `-p` selected, not from the current directory: a daemon
    call is made against `click_ctx.obj.path`, so asking a different directory
    whether there is a package would answer about a workspace nothing here is
    talking to.
    """
    return os.path.isfile(os.path.join(determine_root_path(click_ctx.obj.path), "partcad.yaml"))


def in_a_remote(click_ctx) -> bool:
    """Whether that workspace is served by a PartCAD server on another machine ('pc remote')."""
    from partcad_client import client

    return client.selected_remote(click_ctx.obj.path) is not None


def workspace_root(click_ctx) -> str:
    """The workspace the daemon serves this command: where a copy made for it is kept."""
    return determine_root_path(click_ctx.obj.path)


def learn_tools(click_ctx, ask: Callable[[], Optional[dict]], quiet: bool) -> None:
    """Add the applications the workspace's packages declare, by asking the daemon through ``ask``.

    Which applications exist is the one thing an open of a file needs the package
    graph for. PartCAD's own applications ship in this same wheel and are read
    off disk, so only the ones a *package* declares are asked for -- and only
    where there is a package to have declared one: asking creates a context on
    the daemon, starting one if none is running, and an open outside any
    workspace would be paying for a service, a daemon and a persisted context to
    be told nothing.

    A daemon that cannot be asked is not a failure to open anything: the
    built-in table is still there, and the name the user asked for is most
    likely in it.
    """
    from partcad_client import external

    if not in_a_workspace(click_ctx):
        return
    try:
        declared = ask() or {}
        external.use_tools(declared.get("tools"), declared.get("packages"))
    except Exception as e:  # pylint: disable=broad-except
        if not quiet:
            pc_logging.warning("Could not ask the daemon which applications packages declare: %s" % e)


def warn_deprecated(tool: str, quiet: bool) -> None:
    """Say once that an application is declared with the older format fields."""
    from partcad_client import external

    spec = external.TOOLS.get(tool)
    if spec is not None and spec.deprecated and not quiet:
        pc_logging.warning(
            "The '%s' application is declared with %s; '%s' are what to declare now."
            % (tool, ", ".join(spec.deprecated), "formats")
        )


def print_applications(as_json: bool) -> None:
    """Print the applications that can be named here (`external.describe_tools`), as a table or as JSON."""
    from partcad_client import external

    described = external.describe_tools()
    if as_json:
        click.echo(json.dumps({"ok": True, "applications": described}))
        return
    for entry in described:
        if entry["installed"]:
            how = "installed here: %s" % entry["installed"]
        elif entry["image"]:
            how = "not installed here; --use-docker runs it from %s" % entry["image"]
        else:
            how = "not installed here"
        opens = ", ".join(entry["formats"]) if entry["formats"] else "whatever it is handed"
        click.echo("%s (%s)" % (entry["name"], entry["displayName"]))
        click.echo("    opens: %s" % opens)
        if entry["package"]:
            click.echo("    declared by: %s" % entry["package"])
        click.echo("    %s" % how)


def perform(
    click_ctx,
    tool: str,
    subject: dict,
    as_json: bool,
    label: str,
    call: Callable[..., "external.OpenResult"],
) -> None:
    """Run one open, show it while it runs, and report what came of it.

    ``call(log, attempt, download)`` does the opening and returns the
    `external.OpenResult`: ``log`` is told each step, ``attempt`` is the
    `external.OpenAttempt` it fills in, and ``download`` is told how far the
    download of a container's image has got. ``subject`` is what the command was
    asked to open, as the JSON of a failure names it (``{"path": ...}`` or
    ``{"object": ...}``), and ``label`` how the process names it.
    """
    from partcad_client import external

    def step(message: str) -> None:
        """A progress line, under --json as one JSON object on stderr (see the module's docstring)."""
        click.echo(json.dumps({"step": message}), err=True)

    def failed(message: str, **extra) -> None:
        # Machine-readable and self-contained, so a caller needs neither the log
        # stream nor the exit code to know what to show the user. The message is
        # the whole point of the failure -- it says which X server to install, or
        # how to let PartCAD use a container -- and what was being tried when it
        # came is the other half of it.
        report = {"ok": False, "tool": tool, "path": None, **subject, "error": message}
        report.update(attempt.to_dict())
        report.update(extra)
        click.echo(json.dumps(report))
        click_ctx.exit(1)

    # The image's download, as an action of the process below, while it runs.
    downloading = []

    def end_download() -> None:
        if downloading:
            downloading.pop().__exit__(None, None, None)

    def download(status) -> None:
        """How far the image's download has got: every report under --json, as an action otherwise."""
        if as_json:
            click.echo(json.dumps({"download": status.to_dict()}), err=True)
            return
        if downloading and downloading[0].package != status.image:
            # The name tried before failed part of the way; this one is another download.
            end_download()
        if not downloading:
            if status.finished or status.failed:
                return
            action = pc_logging.Action("Download", status.image)
            action.__enter__()
            downloading.append(action)
        if not status.failed:
            downloading[0].progress(1.0 if status.finished else status.fraction)
        if status.finished or status.failed:
            end_download()

    attempt = external.OpenAttempt()
    # How it shows itself while it runs. Under --json, as JSON lines on stderr,
    # for an editor to follow. Otherwise as every command shows itself: an "Open"
    # process for as long as it runs -- which is until the application has
    # exited and what was done in it has been brought back -- with the download
    # of a container's image as its "Download" action, saying how far it has
    # got, and each step as a log line. In a terminal that is the footer
    # (`[Download] [42%] linuxserver/freecad:latest`); under --no-ansi, plain
    # lines, and a PROGRESS line every tenth of the download. A process the
    # daemon opens for this command's own requests -- a conversion, a context
    # -- is a line of the footer like an action (see
    # `partcad_utils.logging_ansi_terminal`). Under --json there is no process
    # and no footer: standard output is the one JSON object, so `pc` logs plain
    # lines on stderr for the whole command, --no-ansi or not -- decided before
    # it starts, since what the root callback says comes first
    # (`partcad_cli.click.loader.stdout_is_a_document`).
    with contextlib.ExitStack() as running:
        if not as_json:
            running.enter_context(pc_logging.Process("Open", label, tool))
        # Ended before the process is, whatever stops it.
        running.callback(end_download)
        try:
            # Under --json the caller parses stdout, and progress lines would be
            # in the way of the one thing it is there to read -- so they go to
            # stderr instead, where an editor can follow them. Otherwise they are
            # log lines: nothing else may write to a terminal while the footer
            # is drawn on it.
            result = call(step if as_json else pc_logging.info, attempt, download)
        except (external.ExternalToolError, click.ClickException) as e:
            # A failed conversion arrives as a ClickException from `run`, and it
            # is as much a reason the file could not be opened as a missing X
            # server is: it has to reach the caller the same way rather than as a
            # bare non-zero exit.
            message = e.format_message() if isinstance(e, click.ClickException) else str(e)
            if as_json:
                failed(message)
            raise click.ClickException(message)
        except (Exit, click.Abort):
            # How click itself stops a command, not a failure to report.
            raise
        except Exception as e:  # pylint: disable=broad-except
            if not as_json:
                raise
            # A bug, or a library failing in a way nothing here anticipated. Left
            # to itself it would print a traceback on stderr and nothing on
            # stdout, and the editor would have no reason to show -- so the
            # traceback still goes to stderr, for the log, and the reason goes
            # where it is read.
            click.echo(traceback.format_exc(), err=True, nl=False)
            failed("PartCAD failed unexpectedly: %s: %s" % (type(e).__name__, e), unexpected=True)

    if as_json:
        click.echo(json.dumps({**result.to_dict(), "steps": list(attempt.steps)}))
        return
    _say(result)


def _say(result) -> None:
    """What came of an open, for a person to read."""
    if result.object is not None:
        click.echo("Opened %s (a copy of %s)." % (os.path.basename(result.path), result.object))
    elif result.source is not None:
        # What was actually handed over, when it is not what was asked for: the
        # board beside a KiCad part's STEP, or the copy converted out of a solid.
        click.echo("Opened %s (from %s)." % (os.path.basename(result.path), os.path.basename(result.source)))
    click.echo(result.detail)
    if not result.changed:
        click.echo("No changes.")
    elif result.written_back is not None:
        click.echo("Saved your changes to %s." % result.written_back)
    elif result.edited is not None and result.object is not None and result.edited == result.path:
        # The edited copy could not be moved aside (`external._keep_edited`, which
        # said why): it is where the next open of the object writes a fresh one.
        click.echo(
            "Your changes are in %s, the copy of %s that was opened -- which the next open of it writes over. "
            "Move them somewhere else first." % (result.edited, result.object)
        )
    elif result.edited is not None and result.object is not None:
        click.echo(
            "Your changes are in %s. %s has no file of its own the application could open, so a copy was opened, "
            "and the changes are kept there, where no later open writes over them." % (result.edited, result.object)
        )
    elif result.edited is not None:
        click.echo(
            "Your changes are in %s. %s has no file they could be written back into -- it is not a format "
            "PartCAD can write -- so it was left as it was."
            % (result.edited, os.path.basename(result.source or result.path))
        )
