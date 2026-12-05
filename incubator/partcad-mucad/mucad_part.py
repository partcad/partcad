#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The part type this package declares: a part written in µcad.

A part of this type is a µcad source file ('<name>.mu' by default). It is
compiled by µcad's own command line tool, 'mucad export' (see 'mucad_tool.py'
for where that comes from), into a binary glTF file, and the parts the file's
start code makes are read back as the part's solids, in their colours (see
'mucad_mesh.py').

**Parameters.** Every parameter the part declares sets the top-level
assignment or constant of the same name in the file, spelled in µcad by what it
replaces -- 'size: 60' over 'size = 50mm;' is '60mm' (see 'mucad_source.py').
The file is then compiled from a copy beside a link to the directory its file
modules are in, and the original is never written to. A parameter naming no
such value fails the part, saying which values the file sets. PartCAD's own
parameters ('material', 'color', 'finish', 'sourceCmf', 'cmfConvention') are
PartCAD's, and are not looked for in the file.

**The part's keys.** 'resolution' is how finely µcad meshes curved surfaces:
a length ('0.1mm'), a number of millimetres (0.1), or a percentage of µcad's
default of 0.25 mm ('200%' is twice as fine). Unset, the file's own
'#[resolution]' or µcad's default decides.

**Files.** The file modules the source loads ('mod gears;' reads
'<name>/gears.mu') are reported to PartCAD as the part's dependencies, so that
editing one builds the part again.

Run by PartCAD's partType wrapper with 'request["path"]' set to the part's
file and 'request["cache_dir"]' to where 'mucad' is built if it has to be.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

# Siblings are imported by bare name, and the sandbox sets PYTHONSAFEPATH.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Raise with any change to what this produces -- here or in 'mucad_mesh.py' or
# 'mucad_source.py' -- and with every move of the release 'mucad_tool.py' pins
# (see PartCAD's 'code_version').
CACHE_VERSION = 1

# What µcad says on its way that is no news about the model.
_CHATTER = ("Installing µcad standard library", "Successfully installed µcad standard library", "Exported '")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def overrides(request):
    """The values the part's parameters set in its source: every declared one but PartCAD's own."""
    import mucad_source

    return {
        name: value
        for name, value in (request.get("parameters") or {}).items()
        if name not in mucad_source.PARTCAD_PARAMETERS and value is not None
    }


def resolution(config):
    """The '--resolution' the part's 'resolution' key asks for, or None."""
    value = (config or {}).get("resolution")
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value <= 0:
            raise ValueError("'resolution' is %r, and a resolution is more than nothing" % (value,))
        return "%smm" % format(value, "g")
    text = str(value).strip()
    if not text:
        return None
    return text


def _link(source, target):
    """Make 'target' name 'source': a link where the machine allows one, else a copy."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        os.symlink(source, target, target_is_directory=os.path.isdir(source))
    except (OSError, NotImplementedError):
        if os.path.isdir(source):
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)


def staged(path, values, scratch):
    """The file to compile: 'path' itself when nothing is set in it, else a copy in 'scratch' with 'values' set.

    The copy has the original's name, so that µcad looks for its file modules
    where it would for the original, relative to the copy, and each module the
    original declares is linked there.
    """
    import mucad_source

    if not values:
        return path
    text = mucad_source.read(path)
    copy = os.path.join(scratch, os.path.basename(path))
    mucad_source.write(copy, mucad_source.with_values(text, values, label="'%s'" % os.path.basename(path)))
    modules = mucad_source.module_directory(path)
    copied = mucad_source.module_directory(copy)
    for name in mucad_source.file_modules(text):
        # The module's file ('name.mu') and the directory its own modules, or
        # its 'mod.mu', are in ('name/'), whichever of them there are.
        for entry in [name] + ["%s.%s" % (name, extension) for extension in mucad_source.EXTENSIONS]:
            if os.path.exists(os.path.join(modules, entry)) and not os.path.exists(os.path.join(copied, entry)):
                _link(os.path.join(modules, entry), os.path.join(copied, entry))
    return copy


def said(text, replacements=()):
    """What 'mucad' said, without terminal colours, its own progress, or the paths of a copy."""
    text = _ANSI.sub("", text or "")
    for scratch, original in replacements:
        text = text.replace(scratch, original)
    lines = [line.rstrip() for line in text.splitlines() if not line.strip().startswith(_CHATTER)]
    return "\n".join(lines).strip()


def export(cli, source, target, asked_resolution=None, replacements=()):
    """Compile 'source' into the GLB file 'target'; return what µcad warned of, and raise with what it said if it failed."""
    import mucad_tool

    command = [cli, "export", source, target]
    if asked_resolution:
        command += ["--resolution", asked_resolution]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=mucad_tool.environment(),
    )
    message = said((result.stderr or "") + "\n" + (result.stdout or ""), replacements)
    if result.returncode != 0 or not os.path.isfile(target):
        if "Cannot export a 2D model" in message:
            raise RuntimeError(
                "µcad made a 2D model (a sketch) of %s, and a part is 3D: extrude it, e.g. with '.extrude(10mm)'"
                % os.path.basename(source)
            )
        raise RuntimeError(
            "µcad could not compile %s:\n%s" % (os.path.basename(source), message or "(it said nothing)")
        )
    return message


def build(request):
    """The part 'request' asks for: '(shape, cmf, dependencies, warnings)'."""
    import mucad_mesh
    import mucad_source
    import mucad_tool

    path = os.path.abspath(request["path"])
    config = request.get("config") or {}
    values = overrides(request)
    asked_resolution = resolution(config)
    cli = mucad_tool.executable(request.get("cache_dir"))
    with tempfile.TemporaryDirectory(prefix="partcad-mucad-") as scratch:
        source = staged(path, values, scratch)
        target = os.path.join(scratch, "part.glb")
        replacements = [(source, path)] if source != path else []
        warnings = export(cli, source, target, asked_resolution, replacements)
        with open(target, "rb") as f:
            meshes = mucad_mesh.read_glb(f.read())
    if not meshes:
        raise RuntimeError("µcad made no 3D geometry of %s: its start code makes no part" % os.path.basename(path))
    shape, cmf = mucad_mesh.part_of(meshes)
    return shape, cmf, mucad_source.dependencies(path), warnings


if __name__ == "__partcad_part__":
    try:
        shape, cmf, dependencies, warnings = build(request)  # noqa: F821 - injected by the partType wrapper
        if warnings:
            sys.stderr.write(warnings + "\n")
        output = {"shape": shape, "dependencies": dependencies}
        if cmf:
            output["cmf"] = cmf
    except Exception as e:
        output = {"exception": str(e)}
