#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import os
import typing
from pathlib import Path
from typing import Any

import rich_click as click

import partcad_utils.logging as pc_logging
from partcad_client import object_types

from ...commands.convert.part import SUPPORTED_CONVERT_FORMATS
from ...replacing import replace_option
from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext

# part_type: [file_extensions], lowercased: the extension of the file given is
# compared lowercased. The native CAD formats come from the one table the
# client keeps of the part types PartCAD ships as declarations
# (`partcad_client.object_types`), each with its other spellings ('.igs').
SUPPORTED_IMPORT_FORMATS_WITH_EXT = {
    "step": ["step", "stp"],
    "brep": ["brep"],
    "stl": ["stl"],
    "3mf": ["3mf"],
    "threejs": ["json"],
    "obj": ["obj"],
    "gltf": ["gltf", "glb"],
    "scad": ["scad"],
    "cadquery": ["py"],
    "build123d": ["py"],
    "sdf": ["py"],
    "chili3d": ["chili"],
    **{
        part_type: list(object_types.part_type_extensions(part_type))
        for part_type in object_types.BUILTIN_PART_TYPE_EXTENSION
    },
    # An assembly no part type reads: imported as a part only with '--compound',
    # as its compound. The daemon says so to a request without it.
    "urdf": ["urdf"],
}


@click.command(help="Import an existing part and optionally convert its format.")
@click.argument("existing_part", type=str, required=True)
@click.option(
    "-t",
    "--target-format",
    type=click.Choice(SUPPORTED_CONVERT_FORMATS),
    help="Convert the imported part to the specified format.",
)
@click.option(
    "--desc",
    type=str,
    help="Optional description for the imported part.",
)
@click.option(
    "-P",
    "--package",
    help="Package to import the object to",
    type=str,
    default=".",
)
@click.option(
    "--compound",
    is_flag=True,
    help=(
        "Accept a file that holds an assembly - a STEP product structure, a glTF scene of several meshes, a URDF - "
        "and import the whole of it as one part, its compound. Without it such a file is refused."
    ),
)
@replace_option(
    "the part",
    help_text=(
        "Replace what the package declares under the names the import declares, and a different file at a path it "
        "copies to; without this, either is refused and nothing is imported"
    ),
)
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package: str,
    existing_part: str,
    target_format: str,
    desc: str,
    compound: bool,
    replace: bool,
):
    """
    CLI command to import a part by copying and adding it to the project, with optional format conversion.

    Served by the daemon: `--target-format` converts through sandboxed wrappers,
    whose Python runtimes belong to the daemon's environment.

    A file that holds an assembly is refused, because reading it as a part
    throws away what it is made of; `--compound` imports it as one part, its
    compound, and `pc import assembly` keeps its items and their placements.
    """
    file_path = Path(existing_part)
    if not file_path.exists():
        raise click.UsageError(f"File '{existing_part}' not found.")

    # Auto-detect the part type based on the file extension and content
    detected_ext = file_path.suffix.lstrip(".").lower()
    part_type = None
    for supported_type in SUPPORTED_IMPORT_FORMATS_WITH_EXT.keys():
        if detected_ext in SUPPORTED_IMPORT_FORMATS_WITH_EXT[supported_type]:
            part_type = supported_type if detected_ext != "py" else __detect_script_type(file_path)

    if not part_type:
        raise click.ClickException(
            f"Cannot determine file type for '{existing_part}'. "
            f"Supported part types: {', '.join(set(SUPPORTED_IMPORT_FORMATS_WITH_EXT.keys()))}. "
        )

    params: dict[str, Any] = {
        "obj_kind": "part",
        # Absolute: the daemon does not share the client's working directory.
        "source": os.path.abspath(existing_part),
        "part_type": part_type,
        "package": package,
    }
    if target_format:
        params["target_format"] = target_format
    if desc:
        params["desc"] = desc
    if compound:
        params["compound"] = True

    if replace:
        params["replace"] = True

    result = run(cli_ctx, "import.object", params, span_name="import part", needs_context=True)
    if result and result.get("name"):
        click.echo(f"Part '{result['name']}' imported successfully.")


def __detect_script_type(file_path: Path, lines_check_range: int = 50) -> str | None:
    """
    Detect if a Python script is a CadQuery, Build123d or SDF model based on its imports.

    Args:
        file_path (Path): Path to the Python script.

    Returns:
        str: "cadquery", "build123d", "sdf" or None if not detected.
    """

    try:
        with file_path.open("r", encoding="utf-8") as f:
            for _ in range(lines_check_range):
                line = f.readline()

                if "import cadquery" in line or "from cadquery" in line:
                    return "cadquery"
                if "import build123d" in line or "from build123d" in line:
                    return "build123d"
                if "import sdf" in line or "from sdf" in line:
                    return "sdf"

    except Exception as e:
        pc_logging.warning(f"Could not read script file {file_path}: {e}")

    return None
