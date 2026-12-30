#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "where to" options: which file types a command writes, from which package, and into which directory.

`-t` is the file type, `-e` a further package to read file types from - the
way a drawing by `//pub/feature/render/draftwright` is asked for against an
object of somebody else's - and `-O` the directory the files go into. One group
for every command of the vocabulary (`docs/design/export-and-render.md`, 7.2),
so that `-t` reads the same in `pc design export` and `pc design render`.

What `-t` lists differs by verb, and only in `--help`: each command accepts its
own verb's file types and names the other command for the rest. Which types
those are is the daemon's to say - a package may declare a type of its own in
either section - so nothing is refused here.
"""

import os

import rich_click as click

PANEL = "Where to"

# What '-t' offers in '--help', by verb. Inlined rather than read from
# '//builtin/export' and '//builtin/render', for the reason 'viewport.py' gives:
# the client does not load the package that writes them.
FORMAT_HELP = {
    "export": (
        "The type of file to export: step, brep, stl, 3mf, threejs, obj, gltf, iges, urdf, or any type a package "
        "declares under 'export:' ('<package>:<type>' for one of a package this one does not import). "
        "Unset, every type the object declares under 'export:'"
    ),
    "render": (
        "The type of file to render: svg, png, jpeg, dxf, a video (mp4, m4v, mov, qt, mkv, webm, avi, wmv, asf, "
        "ogv), a document (readme, pdf, html), or any type a package declares under 'render:' ('<package>:<type>' "
        "for one of a package this one does not import). Unset, every type the object declares under 'render:', "
        "and the documents"
    ),
    # 'pc export' and 'pc render', which write any type of either section.
    None: (
        "The type of file to write: step, brep, stl, 3mf, threejs, obj, gltf, iges, urdf, readme, pdf, html, svg, "
        "png, jpeg, dxf, a video (mp4, m4v, mov, qt, mkv, webm, avi, wmv, asf, ogv), or any type a package "
        "implements itself"
    ),
}


# Of the two 'pc design' commands: 'pc export' and 'pc render' are kept as they were.
_BUILD_ONLY = click.option(
    "--build-only",
    help="Build everything the files are made from, and write none of them: what was built is in the cache",
    is_flag=True,
    show_envvar=True,
)


def where_to_options(verb=None):
    """Add '-t', '-O' and '-e' to a command; 'verb' is what '-t' lists ('export', 'render', or None for either)."""
    decorators = (
        click.option("-t", "--format", help=FORMAT_HELP[verb], type=str, show_envvar=True),
        click.option(
            "-O",
            "--output-dir",
            help="Create artifacts in the given output directory",
            type=click.Path(exists=True, file_okay=False, dir_okay=True),
            show_envvar=True,
        ),
        click.option(
            "-e",
            "--options-package",
            help="Package to read the export/render options from, in addition to the object's own package",
            type=str,
            show_envvar=True,
        ),
        *(() if verb is None else (_BUILD_ONLY,)),
        click.option_panel(
            PANEL,
            options=["--format", "--output-dir", "--options-package", *(() if verb is None else ("--build-only",))],
        ),
    )

    def decorate(command):
        for decorator in reversed(decorators):
            command = decorator(command)
        return command

    return decorate


def where_to_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments.

    The directory goes absolute, so that the files land in the user's working
    directory rather than the daemon's, which is somewhere else.
    """
    output_dir = kwargs.pop("output_dir")
    return {
        "output_dir": os.path.abspath(output_dir) if output_dir else None,
        "format": kwargs.pop("format"),
        "options_package": kwargs.pop("options_package"),
        # Said only where it is asked for.
        **({"discard": True} if kwargs.pop("build_only", False) else {}),
    }
