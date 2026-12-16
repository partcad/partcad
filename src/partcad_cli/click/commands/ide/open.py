#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc ide open` -- open a file in a third-party application, and bring back what was done in it.

It waits. The application is an `open:` plugin that lists the formats it opens;
an object in one of them is handed over as it is, any other is converted to the
first of them PartCAD can write, and when the application closes an edit is
brought back -- converted back into the object's own format and written over its
source where that source is a file PartCAD can write, and otherwise kept and its
path printed. See `partcad_client.external`.

Opening the file happens here, in the client process, and deliberately so.
Opening a file in FreeCAD is not work the daemon can do on anyone's behalf: a
daemon can be remote, where the window would appear on somebody else's screen
(or on a machine with no screen at all), and the path named on this command line
means nothing on the other side of the wire. It needs no package graph and no
context either -- the file is already on disk -- so there is no RPC method for
opening a file, and none should be added. Same reasoning as `pc lint --file` and
`pc upgrade`; see "Command boundary" in src/partcad_cli/AGENTS.md.

That is also why it takes a path rather than a `<package>:<part>` name:
resolving a name means loading the package graph, which is exactly the daemon
round trip this command does not make. The VS Code extension's "Open in..."
context menu passes the source file of the object the user clicked -- and no
more than that: which file KiCad is actually pointed at, given the STEP a
`kicad` part is, is a fact about KiCad and lives in the tool table.

**One thing here does cross the wire, and it is not the opening.** Blender
reads meshes and nothing else, so a part that is not already one has to be
converted before it is handed over -- and that conversion drives a CAD wrapper,
whose runtime lives in the daemon's environment and may not exist on this
machine at all. So the conversion is `adhoc.convert`, the same method
`pc adhoc convert` sends, on the same absolute paths; it carries no context (it
is file-in, file-out) and it leaves nothing on the daemon to go stale. The
window still opens here, from this process, on this machine's display.

MuJoCo reads one thing only as well, MJCF, and a scene is *not* converted for
it. MJCF is written by `partcad-sim-mujoco`'s exporter, and a file handed to
this command has no package around it to reach that exporter through. So MuJoCo
is handed a file that already is MJCF and anything else is refused, with the
export that does work, `pc export -S -t <package>:mjcf`. What a file is, is
what `--type` declares, and otherwise what its extension says -- the `open:`
entry names the extensions MJCF is stored in. PartCAD does not read the file to
check, so an SDFormat world saved as `.xml` and opened without `--type` reaches
MuJoCo, which says what is wrong with it; one declared `sim-gazebo:world`, or
named `.world`, is refused. `kind` on the conversion request is how a
scene conversion would be asked for, between formats PartCAD itself writes;
there is none today.

**Under `--json` it says what it is doing, on standard error.** Standard output
is one JSON object, printed when the application closes, and the editor reads
it; each progress line -- the conversion, which route was taken (the
application installed here, or a container, from which image), the command --
is written to standard error as it happens, as a JSON object of its own,
`{"step": "..."}`, so that the editor can say what PartCAD did while the
application is open, before there is any result. The download of a container's
image, which the first open of a containerised application waits minutes for,
is reported the same way as it goes, `{"download": {...}}` (a
`partcad_utils.containers.PullProgress`), so that the editor can draw a bar. Standard error, because an
editor from before this reads standard output as one document and would fail
on a second one, and appends standard error to its log, where a line more is
harmless. A failure reports the same trail in its JSON (`OpenAttempt`), beside
the error: the error says why, and the trail says what was being tried --
without which "the container could not start" and "FreeCAD would not start"
read alike to somebody deciding whether to look at Docker or at FreeCAD.

The application is run from this machine when it is installed here, and
otherwise -- with `--use-docker` -- from a container PartCAD keeps for it. The
finding, the container, the X forwarding and the rule about which types are
meshes are `partcad_client.external` and `partcad_client.object_types`, so the
extension and the CLI cannot drift apart.

**Which applications exist is the one thing here that does need the package
graph**, and it is the second thing asked of the daemon. An application is
declared in an `open:` section -- PartCAD's own five in `//builtin/open`, read
straight off disk out of this same wheel, and any others by the package that
knows the tool. Only the latter need the graph, so `open.tools` fetches them and
a daemon that is not running costs nothing but those. The window still opens
here, from this process, on this machine's display: the daemon says *which*
applications there are, never opens one.
"""

import contextlib
import json
import os
import traceback

import rich_click as click

from partcad_utils import logging as pc_logging
from partcad_utils.workspace import determine_root_path

from ...service import run


@click.command(
    help="Open a file in a third-party application on this machine, wait for it to close, and bring "
    "back what was done in it: an object the application cannot open is converted to a format it can, "
    "and an edit to that copy is converted back over the object's source when that source is a file "
    "PartCAD can write."
)
@click.option(
    "--with",
    "tool",
    type=str,
    default="freecad",
    show_default=True,
    metavar="APPLICATION",
    help="Which application to open the file in: freecad, blender, gazebo (a scene's world file), "
    "mujoco (a scene that is already an MJCF model, as --type or else its extension says; any other is "
    "refused, with the export that writes one) "
    "or kicad (a board) -- plus "
    "whatever the workspace's packages declare in their 'open:' sections.",
)
@click.option(
    "--type",
    "object_type",
    type=str,
    default=None,
    metavar="TYPE",
    help="The PartCAD type the object was declared with ('step', 'cadquery', 'world', ...). Only "
    "needed when the file name does not say -- a '.py' is three different script types -- and only "
    "for an application that reads meshes or one that reads a scene description, which is what "
    "decides whether the file has to be converted first.",
)
@click.option(
    "--kind",
    "object_kind",
    type=click.Choice(["part", "sketch"]),
    default="part",
    show_default=True,
    help="What the file holds. A sketch is converted between sketch formats -- into a DXF, for an "
    "application that opens drawings, such as CADCraft -- rather than between part formats; the type "
    "alone does not say, since a 'cadquery' file can hold either. A scene is the application's to say.",
)
@click.option(
    "--origin",
    type=click.Choice(["page", "drawing"]),
    default=None,
    help="For an SVG sketch: where its (0, 0) is, as its declaration's 'origin:' says -- 'page', the lower "
    "left corner of its page, or 'drawing', the file's own coordinates. The application is handed the "
    "sketch at the coordinates it has in PartCAD, and an edit is converted back over the source there. "
    "Unsaid: as the file says, and from its page where it says nothing.",
)
@click.option(
    "--use-docker",
    is_flag=True,
    help="If the application is not installed here, run it in a container PartCAD keeps for it.",
)
@click.option(
    "--docker-image",
    type=str,
    default=None,
    metavar="IMAGE",
    help="Create that container from this image instead of the application's default one.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print what happened as JSON, including the reason on failure.",
)
@click.argument("path", type=str, required=True)
@click.pass_context
def cli(
    click_ctx,
    tool: str,
    object_type: str,
    object_kind: str,
    origin: str,
    use_docker: bool,
    docker_image: str,
    as_json: bool,
    path: str,
) -> None:
    # Deferred: `pc --help` imports every command module to print its short
    # help, and there is no reason for that to touch the tool tables.
    from partcad_client import external

    def transcode(source: str, source_type: str, target: str, target_type: str, kind: str = "part") -> None:
        """Make ``target`` out of ``source``, on the daemon: this is CAD work.

        The only round trip this command makes, and it is made only for an
        application that cannot read what the user asked to open. ``kind`` says
        which of the two conversions it is -- a part, for an application that
        reads meshes, a sketch, for one that opens drawings, or a scene, for one
        that reads only its own description of an arrangement -- and it
        defaults to the oldest of the three so that a
        caller written against the four-argument form still works. Paths are
        already absolute (`external` resolved them), which is what
        `adhoc.convert` expects.
        """
        run(
            click_ctx.obj,
            "adhoc.convert",
            {
                "kind": kind,
                "input_type": source_type,
                "output_type": target_type,
                "input_filename": source,
                "output_filename": target,
                # How the sketch is read, where it is the SVG the declaration
                # is about: the edit converted back is a DXF, which has none.
                **({"origin": origin} if origin and kind == "sketch" and source_type == "svg" else {}),
            },
            needs_context=False,
        )

    def step(message: str) -> None:
        """A progress line, under --json as one JSON object on stderr (see the module's docstring)."""
        click.echo(json.dumps({"step": message}), err=True)

    # What a converted copy is made with besides the types, so that one made
    # otherwise is not reused (see 'external._made_by').
    transcode.options = {"origin": origin} if origin else None

    def exporter():
        """Which exporter the daemon is, which converts: asked only when a conversion is considered.

        Not this client's installation, which may be another release than the
        daemon's - or another machine's (see 'partcad_utils.exporter_identity').
        A daemon from before it said so answers with its version alone; one that
        cannot be asked leaves it to the client's own.
        """
        try:
            answered = run(click_ctx.obj, "version", {"exporter": True}, needs_context=False) or {}
        except Exception:  # pylint: disable=broad-except
            return None
        if answered.get("exporter"):
            return answered["exporter"]
        return "partcad %s" % answered["partcad"] if answered.get("partcad") else None

    transcode.exporter = exporter

    def failed(message: str, **extra) -> None:
        # Machine-readable and self-contained, so a caller needs neither the log
        # stream nor the exit code to know what to show the user. The message is
        # the whole point of the failure -- it says which X server to install, or
        # how to let PartCAD use a container -- and what was being tried when it
        # came is the other half of it.
        report = {"ok": False, "tool": tool, "path": path, "error": message}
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
            running.enter_context(pc_logging.Process("Open", path, tool))
        # Ended before the process is, whatever stops it.
        running.callback(end_download)

        # Which applications exist is the one thing here that needs the package
        # graph, so it is the one thing asked of the daemon besides the conversion
        # below. PartCAD's own applications ship in this same wheel and are read
        # off disk, so only the ones a *package* declares are asked for.
        #
        # And only where there is a package to have declared one. Asking creates a
        # context on the daemon -- starting one if none is running -- and a
        # `pc ide open` outside any workspace has no packages to ask about, so it
        # would be paying for a service, a daemon and a persisted context to be
        # told nothing. That is the contract this command keeps: it is handed a
        # path, the file is already on disk, and opening it needs neither.
        # From the workspace `-p` selected, not from the current directory: the
        # daemon call below is made against `click_ctx.obj.path`, so asking a
        # different directory whether there is a package would answer about a
        # workspace nothing here is talking to.
        if os.path.isfile(os.path.join(determine_root_path(click_ctx.obj.path), "partcad.yaml")):
            try:
                declared = run(click_ctx.obj, "open.tools", {}, needs_context=True)
                external.use_tools((declared or {}).get("tools"))
            except Exception as e:  # pylint: disable=broad-except
                # Not a failure to open anything: the built-in table is still
                # there, and the name the user asked for is most likely in it.
                if not as_json:
                    pc_logging.warning("Could not ask the daemon which applications packages declare: %s" % e)

        spec = external.TOOLS.get(tool)
        if spec is not None and spec.deprecated and not as_json:
            pc_logging.warning(
                "The '%s' application is declared with %s; '%s' are what to declare now."
                % (tool, ", ".join(spec.deprecated), "formats")
            )

        try:
            result = external.open_file(
                path,
                tool=tool,
                use_docker=use_docker,
                image=docker_image,
                object_type=object_type,
                object_kind=object_kind,
                transcode=transcode,
                # Under --json the caller parses stdout, and progress lines would
                # be in the way of the one thing it is there to read -- so they go
                # to stderr instead, where an editor can follow them. Otherwise
                # they are log lines: nothing else may write to a terminal while
                # the footer is drawn on it.
                log=step if as_json else pc_logging.info,
                attempt=attempt,
                download=download,
            )
        except (external.ExternalToolError, click.ClickException) as e:
            # A failed conversion arrives as a ClickException from `run`, and it
            # is as much a reason the file could not be opened as a missing X
            # server is: it has to reach the caller the same way rather than as a
            # bare non-zero exit.
            message = e.format_message() if isinstance(e, click.ClickException) else str(e)
            if as_json:
                failed(message)
            raise click.ClickException(message)
        except (click.exceptions.Exit, click.Abort):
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
    if result.source is not None:
        # What was actually handed over, when it is not what was asked for: the
        # board beside a KiCad part's STEP, or the copy converted out of a solid.
        click.echo("Opened %s (from %s)." % (os.path.basename(result.path), os.path.basename(result.source)))
    click.echo(result.detail)
    if not result.changed:
        click.echo("No changes.")
    elif result.written_back is not None:
        click.echo("Saved your changes to %s." % result.written_back)
    elif result.edited is not None:
        click.echo(
            "Your changes are in %s. %s has no file they could be written back into -- it is not a format "
            "PartCAD can write -- so it was left as it was." % (result.edited, os.path.basename(path))
        )
