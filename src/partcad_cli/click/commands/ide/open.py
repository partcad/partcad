#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc ide open` -- open an object in a third-party application, and bring back what was done in it.

The object is named the way every command names one: `bolt`, `-P <package>
bolt`, `//pub/std/metric/m:bolt`, with `-p <name>=<value>` for the values of
its parameters and `-s`, `-a` or `-S` to skip looking its kind up. It waits,
as `pc adhoc ide open` does for a file -- which is what it does for the
object's own file, when it has one this machine can hand over -- and when the
application closes an edit is brought back.

**Which object a name is, is a question for the package graph**, and so the
one thing asked of the daemon before anything else: `object.source` answers
with the package that owns the name, the object's kind, the type it is
declared with, and the file it is read from. It opens nothing; there is still
no method that does, and none may be added (see "Command boundary" in
src/partcad_cli/AGENTS.md). Then one of two things happens, here:

* **The object's own file**, when the application can take it and an edit can
  be brought back into it: it opens it as it is, or it is a file PartCAD
  converts into one it opens and back again (a STEP part for Blender, through
  `adhoc.convert`, as `pc adhoc ide open` does). Only a file of this
  workspace's own packages, and only with no values assigned: a file of an
  imported package is a copy PartCAD keeps of somebody else's, which the next
  update overwrites, and no file holds the values `-p` gives.
* **A copy, made by the package**, otherwise: a script, an alias, an
  assembly, a scene, an object of an imported package, or one with values.
  The daemon writes it in the first format on the application's list PartCAD
  writes such an object into -- `render.inline`, the bytes of the file rather
  than a path, so this works with a daemon on another machine -- and it is
  kept in a directory of its own under the workspace's state directory. A
  change to any file in it moves the whole directory aside under a name of
  its own -- the next open writes a fresh copy where it was -- and the path
  is printed: there is nothing of the object's own to write it back into. A scene for MuJoCo is written by the package that declares MuJoCo
  (`<package>:mjcf`), which is what a file on its own could not reach.

The window opens here, from this process, on this machine's display, as it
does for `pc adhoc ide open`; how it is shown while it runs, and reported, is
`partcad_cli.click.external_open`, which the two share.

`pc ide open` used to take a file, and an editor older than `pc adhoc ide open`
still hands it one: a file that is there is opened as `pc adhoc ide open` opens
it, with `--type` and `--kind` as that takes them, and a line on standard error
saying what to run instead. A name spelled like a file that is not there
(`external.file_or_object`) may be an object all the same -- an object's name
can hold a `/` (`structure/u_channel_2`) or a dot -- so in a workspace, or with
an option only an object takes, it is looked up as one, and a miss says that
there is no such file either. Outside a workspace there is nothing to look it
up in, and it is the missing file it always was.
"""

import rich_click as click

from ... import object_kind
from ...external_open import (
    application_options,
    in_a_workspace,
    learn_tools,
    perform,
    print_applications,
    warn_deprecated,
    workspace_root,
)
from ...parameters import param_option, param_params
from ...service import run
from ..adhoc.ide.open import KIND_HELP, TYPE_HELP, open_path


@click.command(
    help="Open a part, an assembly, a scene or a sketch in a third-party application on this machine, wait for it "
    "to close, and bring back what was done in it: the object's own file when the application can take it, and "
    "otherwise a copy the package writes in a format the application opens. " + object_kind.LOOKED_UP + ". "
    "'pc adhoc ide open' opens a file."
)
@application_options
@click.option(
    "-P",
    "--package",
    "package",
    type=str,
    default=None,
    help="Package to retrieve the object from",
    show_envvar=True,
)
@click.option("-s", "--sketch", is_flag=True, help=object_kind.flag_help("a sketch"), show_envvar=True)
@click.option("-a", "--assembly", is_flag=True, help=object_kind.flag_help("an assembly"), show_envvar=True)
@click.option("-S", "--scene", is_flag=True, help=object_kind.flag_help("a scene"), show_envvar=True)
@param_option
# For a file, as `pc adhoc ide open` takes them: what an editor from before that
# command passes with the file it opens.
@click.option("--type", "object_type", type=str, default=None, metavar="TYPE", hidden=True, help=TYPE_HELP)
@click.option("--kind", "file_kind", type=click.Choice(["part", "sketch"]), default=None, hidden=True, help=KIND_HELP)
@click.argument("object", type=str, required=False)
@click.pass_context
def cli(
    click_ctx,
    tool: str,
    use_docker: bool,
    docker_image: str,
    as_json: bool,
    list_supported: bool,
    package: str,
    sketch: bool,
    assembly: bool,
    scene: bool,
    params,
    object_type: str,
    file_kind: str,
    object: str,
) -> None:
    from partcad_client import external

    if list_supported:
        learn_tools(click_ctx, lambda: run(click_ctx.obj, "open.tools", {}, needs_context=True), as_json)
        print_applications(as_json)
        return
    if not object:
        raise click.UsageError("Name the object to open, or pass --list-supported.")

    for_an_object = bool(package or sketch or assembly or scene or params)
    route = external.file_or_object(object)
    if route == external.EITHER and not for_an_object and (object_type or file_kind or not in_a_workspace(click_ctx)):
        # Said to be a file's, by '--type' or '--kind', which only a file takes --
        # what an editor from before 'pc adhoc ide open' passes -- or with nothing
        # to look an object up in: a file that is not there.
        route = external.FILE
    if route == external.FILE:
        if for_an_object:
            raise click.UsageError(
                "%s is a file, and -P, -s, -a, -S and -p are about an object of a package: "
                "open a file with 'pc adhoc ide open'." % object
            )
        # On standard error, where an editor reading the JSON on standard
        # output leaves it alone.
        click.echo(
            "'pc ide open <file>' is deprecated; run %s instead. 'pc ide open' takes the name of an object."
            % external.shell_command(["pc", "adhoc", "ide", "open", object]),
            err=True,
        )
        open_path(click_ctx, tool, object, object_type, file_kind or "part", use_docker, docker_image, as_json)
        return
    if object_type or file_kind:
        raise click.UsageError(
            "--type and --kind say what a file holds; the package says what %s is. Open a file with "
            "'pc adhoc ide open'." % object
        )

    request = {"object": object, "sketch": sketch, "assembly": assembly, "scene": scene, **param_params(params)}
    if package is not None:
        request["package"] = package

    def transcode(source: str, source_type: str, target: str, target_type: str, kind: str = "part") -> None:
        """Convert the object's own file for the application, and an edit back into it: CAD work, file to file."""
        run(
            click_ctx.obj,
            "adhoc.convert",
            {
                "kind": kind,
                "input_type": source_type,
                "output_type": target_type,
                "input_filename": source,
                "output_filename": target,
            },
            needs_context=False,
        )

    def opening(log, attempt, download):
        from partcad_utils import framing

        def say(message: str) -> None:
            # A step of the open like those `external` takes, in the same trail.
            attempt.steps.append(message)
            log(message)

        learn_tools(click_ctx, lambda: run(click_ctx.obj, "open.tools", {}, needs_context=True), as_json)
        warn_deprecated(tool, as_json)
        spec = external.TOOLS.get(tool)
        if spec is None:
            # Before the package graph is asked anything: the answer is the same
            # whatever the object is.
            raise external.ExternalToolError(
                "Unknown application '%s'. PartCAD can open objects in: %s." % (tool, ", ".join(external.tool_names()))
            )
        try:
            found = run(click_ctx.obj, "object.source", request, needs_context=True)
        except click.ClickException as e:
            if route != external.EITHER:
                raise
            found, missing = None, e.format_message()
        else:
            # The daemon has said why, in the log this command streams.
            missing = "it is not found"
        if not found:
            if route == external.EITHER:
                # Spelled like a file, and neither a file here nor an object.
                raise external.ExternalToolError(
                    "%s is no file here, and no object of this workspace either (%s). 'pc adhoc ide open' opens "
                    "a file." % (object, missing)
                )
            raise external.ExternalToolError("%s is not found." % object)
        name, kind, declared, path = found["object"], found["kind"], found.get("type"), found.get("path")
        root = workspace_root(click_ctx)
        common = dict(tool=tool, use_docker=use_docker, image=docker_image, log=log, attempt=attempt)

        if (
            path
            and not found.get("parameters")
            and external.own_file(path, root)
            and external.opens_in_place(spec, path, declared, kind)
        ):
            say("%s is read from %s, which %s is handed." % (name, path, spec.display_name))
            return external.open_file(
                path,
                object_type=declared,
                object_kind="sketch" if kind == "sketch" else "part",
                transcode=transcode,
                download=download,
                **common,
            )

        fmt, extension = external.copy_format(spec, kind)
        if not fmt:
            raise external.ExternalToolError(
                "%s opens %s, and PartCAD writes %s %s into none of them."
                % (
                    spec.display_name,
                    ", ".join(f.upper() for f in spec.formats) or "nothing PartCAD names",
                    "an" if kind[0] in "aeiou" else "a",
                    kind,
                )
            )
        say("Writing %s as %s for %s..." % (name, fmt.upper(), spec.display_name))
        produced = run(
            click_ctx.obj,
            "render.inline",
            {"object": name, "kind": kind, "format": fmt},
            needs_context=True,
        )
        produced = produced or {}
        if not framing.as_bytes(produced.get("content")) and not produced.get("files"):
            raise external.ExternalToolError("No %s file was written for %s; the log says why." % (fmt, name))
        # Every file the package wrote, when it wrote several -- an MJCF model
        # and its meshes -- into a directory of this object's own.
        copy = external.write_object_copy(root, name, produced, extension)
        return external.open_file(
            copy,
            object_type=fmt,
            object_kind="sketch" if kind == "sketch" else "part",
            download=download,
            copy_of=name,
            workspace=root,
            **common,
        )

    perform(click_ctx, tool, {"object": object}, as_json, object, opening)
