#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc adhoc ide open` -- open a file in a third-party application, and bring back what was done in it.

It waits. The application is an `open:` plugin that lists the formats it opens;
a file in one of them is handed over as it is, any other is converted to the
first of them PartCAD can write, and when the application closes an edit is
brought back -- converted back into the file's own format and written over it
where that is a format PartCAD can write, and otherwise kept and its path
printed. See `partcad_client.external`. `pc ide open` does the same for an
object named the way every command names one, and for a file it was handed it
does this.

Opening the file happens here, in the client process, and deliberately so.
Opening a file in FreeCAD is not work the daemon can do on anyone's behalf: a
daemon can be remote, where the window would appear on somebody else's screen
(or on a machine with no screen at all), and the path named on this command line
means nothing on the other side of the wire. It needs no package graph and no
context either -- the file is already on disk -- so there is no RPC method for
opening a file, and none should be added. Same reasoning as `pc lint --file` and
`pc upgrade`; see "Command boundary" in src/partcad_cli/AGENTS.md.

The VS Code extension's "Open in..." context menu runs this, with the source
file of the object the user clicked -- and no more than that: which file KiCad
is actually pointed at, given the STEP a `kicad` part is, is a fact about KiCad
and lives in the tool table.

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
export that does work, `pc design export -S -t <package>:mjcf` -- or `pc ide open
<scene>`, which asks the package for one. What a file is, is what `--type`
declares, and otherwise what its extension says -- the `open:` entry names the
extensions MJCF is stored in. PartCAD does not read the file to check, so an
SDFormat world saved as `.xml` and opened without `--type` reaches MuJoCo, which
says what is wrong with it; one declared `sim-gazebo:world`, or named `.world`,
is refused. `kind` on the conversion request is how a scene conversion would be
asked for, between formats PartCAD itself writes; there is none today.

The application is run from this machine when it is installed here, and
otherwise -- with `--use-docker` -- from a container PartCAD keeps for it. The
finding, the container, the X forwarding and the rule about which types are
meshes are `partcad_client.external` and `partcad_client.object_types`, so the
extension and the CLI cannot drift apart. How the open is shown while it runs,
and reported when it is over, is `partcad_cli.click.external_open`, which
`pc ide open` shares.

**Which applications exist is the one thing here that does need the package
graph**, and it is the second thing asked of the daemon. An application is
declared in an `open:` section -- PartCAD's own in `//builtin/open`, read
straight off disk out of this same wheel, and any others by the package that
knows the tool. Only the latter need the graph, so `open.tools` fetches them, a
daemon that is not running costs nothing but those, and outside a workspace
nothing is asked at all. The daemon says *which* applications there are, never
opens one.

A file name is one argument from here to the application, spaces and all:
nothing on the way is a shell (see `external.Tool.command_line`).
"""

from typing import Optional

import rich_click as click

from ....external_open import application_options, learn_tools, perform, print_applications, warn_deprecated
from ....service import run

# The help of '--type' and '--kind', which `pc ide open` repeats for a file it
# is handed.
TYPE_HELP = (
    "The PartCAD type the object was declared with ('step', 'cadquery', 'world', ...). Only needed when the file "
    "name does not say -- a '.py' is three different script types -- and only for an application that reads "
    "meshes or one that reads a scene description, which is what decides whether the file has to be converted "
    "first."
)
KIND_HELP = (
    "What the file holds. A sketch is converted between sketch formats -- into a DXF, for an application that "
    "opens drawings, such as CADCraft -- rather than between part formats; the type alone does not say, since a "
    "'cadquery' file can hold either. A scene is the application's to say."
)


ORIGIN_HELP = (
    "For an SVG sketch: where its (0, 0) is, as its declaration's 'origin:' says -- 'page', the lower left corner "
    "of its page, or 'drawing', the file's own coordinates. The application is handed the sketch at the "
    "coordinates it has in PartCAD, and an edit is converted back over the source there. Unsaid: as the file says, "
    "and from its page where it says nothing."
)


def converter(click_ctx, origin: Optional[str] = None):
    """How a file is converted for an application and an edit back into it: the ``transcode`` `external` is handed.

    It converts on the daemon, because that is CAD work. It is the only round
    trip this command makes besides `open.tools`, and it is made only for an
    application that cannot read what the user asked to open. ``origin`` is
    where an SVG sketch's (0, 0) is, as its declaration says, and reaches the
    conversion of that SVG alone: the edit converted back is a DXF, which has
    no origin. ``pc ide open`` takes it from the sketch's declaration.
    """

    def transcode(source: str, source_type: str, target: str, target_type: str, kind: str = "part") -> None:
        """Make ``target`` out of ``source``, on the daemon.

        ``kind`` says which of the conversions it is -- a part, for an
        application that reads meshes, a sketch, for one that opens drawings,
        or a scene, for one that reads only its own description of an
        arrangement -- and it defaults to the oldest of them so that a caller
        written against the four-argument form still works. Paths are already
        absolute (`external` resolved them), which is what `adhoc.convert`
        expects.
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
                **({"origin": origin} if origin and kind == "sketch" and source_type == "svg" else {}),
            },
            needs_context=False,
        )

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
    return transcode


def open_path(
    click_ctx,
    tool: str,
    path: str,
    object_type: Optional[str] = None,
    object_kind: str = "part",
    use_docker: bool = False,
    docker_image: Optional[str] = None,
    as_json: bool = False,
    origin: Optional[str] = None,
) -> None:
    """Open the file ``path`` in ``tool`` and report what came of it: the whole of `pc adhoc ide open`."""
    # Deferred: `pc --help` imports every command module to print its short
    # help, and there is no reason for that to touch the tool tables.
    from partcad_client import external

    transcode = converter(click_ctx, origin)

    def opening(log, attempt, download):
        learn_tools(click_ctx, lambda: run(click_ctx.obj, "open.tools", {}, needs_context=True), as_json)
        warn_deprecated(tool, as_json)
        return external.open_file(
            path,
            tool=tool,
            use_docker=use_docker,
            image=docker_image,
            object_type=object_type,
            object_kind=object_kind,
            transcode=transcode,
            log=log,
            attempt=attempt,
            download=download,
        )

    perform(click_ctx, tool, {"path": path}, as_json, path, opening)


def list_applications(click_ctx, as_json: bool) -> None:
    """`--list-supported`: the applications that can be named here, the workspace's included."""
    learn_tools(click_ctx, lambda: run(click_ctx.obj, "open.tools", {}, needs_context=True), as_json)
    print_applications(as_json)


@click.command(
    help="Open a file in a third-party application on this machine, wait for it to close, and bring back what "
    "was done in it: a file the application cannot open is converted to a format it can, and an edit to that copy "
    "is converted back over the file when it is a format PartCAD can write. 'pc ide open' does the same for an "
    "object of a package."
)
@application_options
@click.option("--type", "object_type", type=str, default=None, metavar="TYPE", help=TYPE_HELP)
@click.option(
    "--kind",
    "object_kind",
    type=click.Choice(["part", "sketch"]),
    default="part",
    show_default=True,
    help=KIND_HELP,
)
@click.option("--origin", type=click.Choice(["page", "drawing"]), default=None, help=ORIGIN_HELP)
@click.argument("path", type=str, required=False)
@click.pass_context
def cli(
    click_ctx,
    tool: str,
    use_docker: bool,
    docker_image: str,
    as_json: bool,
    list_supported: bool,
    object_type: str,
    object_kind: str,
    origin: str,
    path: str,
) -> None:
    if list_supported:
        list_applications(click_ctx, as_json)
        return
    if not path:
        raise click.UsageError("Name the file to open, or pass --list-supported.")
    open_path(click_ctx, tool, path, object_type, object_kind, use_docker, docker_image, as_json, origin)
