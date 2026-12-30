#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-01-06
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import typing

from partcad_utils.parameters import parameter_value

from . import logging as pc_logging
from . import records, sandbox_versions, shape_envelope, telemetry, wrapper
from .healthcheck.openscad import find_executable as find_openscad_executable
from .part_factory_file import PartFactoryFile
from .part_factory_homogen import PartFactoryHomogen
from .process_crash import command_failure
from .process_output import decode as decode_output

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


def _scad_literal(value):
    """Render a Python value as an OpenSCAD literal.

    Shared by the '-D name=value' overrides and the arguments of an injected
    module call, so numbers, booleans, strings and vectors all reach OpenSCAD
    with the right syntax.
    """
    if isinstance(value, bool):
        # bool is a subclass of int, so it has to be handled first
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )
        return '"%s"' % escaped
    if isinstance(value, (list, tuple)):
        return "[%s]" % ", ".join(_scad_literal(item) for item in value)
    if value is None:
        return "undef"
    raise ValueError("Unsupported OpenSCAD parameter value: %r" % (value,))


def _parameter_values(config):
    """Collect the declared parameters as a {name: value} mapping.

    A parameter is either a bare value or an object carrying a 'default' (see
    the 'shape-parameter' schema), matching how the CadQuery and build123d
    factories read 'parameters': each is the value it is built with, which is
    the default unless something set another (e.g. 'pc ide view -p name=value';
    see 'partcad_utils.parameters.parameter_value').
    """
    return {name: parameter_value(param) for name, param in (config.get("parameters") or {}).items()}


def _build_define_args(values):
    """Turn parameters into OpenSCAD '-D name=value' command-line args."""
    args = []
    for name, value in values.items():
        args += ["-D", "%s=%s" % (name, _scad_literal(value))]
    return args


def _build_method_call(method, values):
    """Build a call to 'method' passing the parameters as named args."""
    call_args = ", ".join("%s=%s" % (name, _scad_literal(value)) for name, value in values.items())
    return "%s(%s);" % (method, call_args)


def _write_render_script(source_path, call_line):
    """Copy the script to a throwaway file with 'call_line' appended.

    The source is never modified: a library-style SCAD file that only defines a
    module renders nothing on its own, so a call to that module is appended to a
    temporary copy that is rendered and then deleted.

    The copy is created in the source's own directory so that any relative
    'include'/'use'/'import' paths in the script still resolve -- OpenSCAD
    resolves those relative to the file that contains them, so a copy placed in
    the system temp directory would break them.
    """
    # Copied byte for byte, whatever the source's encoding: OpenSCAD reads
    # UTF-8, but a file saved in a Windows code page (old Notepad's "ANSI")
    # still renders when its other bytes are only in comments, and the copy must
    # not be what fails. "surrogateescape" carries a byte UTF-8 cannot decode
    # through to the copy unchanged, and newline="" its line endings.
    with open(source_path, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
        source = f.read()
    fd, tmp_path = tempfile.mkstemp(suffix=".scad", dir=os.path.dirname(source_path) or None)
    with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(source)
        if source and not source.endswith("\n"):
            f.write("\n")
        f.write(call_line + "\n")
    return tmp_path


# Which OpenSCAD releases write a model's 'color()' into a 3MF: the 2021.01
# release exports 3MF without colours, the development snapshots since 2024 with
# them (their Manifold backend). Asked once per executable (see
# '_writes_colors'), and only a release that writes them is asked for a 3MF: the
# STL a part was always read from stays what every other release produces.
FIRST_YEAR_WITH_COLORS = 2024
_COLORS_BY_EXECUTABLE = {}


def _version_year(text: str):
    """The year of an OpenSCAD version string ('OpenSCAD version 2021.01'), or None."""
    match = re.search(r"version\s+(\d{4})\.", text or "")
    return int(match.group(1)) if match else None


async def _writes_colors(scad_executable) -> bool:
    """Whether the OpenSCAD at 'scad_executable' writes colours into the 3MF it exports."""
    if scad_executable in _COLORS_BY_EXECUTABLE:
        return _COLORS_BY_EXECUTABLE[scad_executable]
    answer = False
    try:
        process = await asyncio.create_subprocess_exec(
            scad_executable,
            "--version",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(process.communicate(), timeout=60)
        year = _version_year(decode_output(out) + decode_output(err))
        answer = year is not None and year >= FIRST_YEAR_WITH_COLORS
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("Could not ask '%s' its version: %s" % (scad_executable, e))
    _COLORS_BY_EXECUTABLE[scad_executable] = answer
    return answer


def _build_render_args(scad_executable, stl_path, source_path, config, export_format="binstl"):
    """Assemble the OpenSCAD command line for a part.

    Returns ``(args, tmp_scad_path)``. When the config names a ``method``, the
    parameters become a call appended to a throwaway copy of the source, whose
    path is returned so the caller can delete it after the render. Otherwise the
    parameters become ``-D name=value`` variable overrides and the source is
    rendered directly. ``tmp_scad_path`` is ``None`` when no copy was made.
    """
    values = _parameter_values(config)
    method = config.get("method")

    tmp_scad_path = None
    define_args = []
    if method:
        tmp_scad_path = _write_render_script(source_path, _build_method_call(method, values))
        render_path = tmp_scad_path
    else:
        render_path = source_path
        if values:
            define_args = _build_define_args(values)

    args = [
        scad_executable,
        "--export-format",
        export_format,
        "-o",
        stl_path,
        *define_args,
        render_path,
    ]
    return args, tmp_scad_path


@telemetry.instrument()
class PartFactoryScad(PartFactoryHomogen, PartFactoryFile):
    WRAPPERS = ("import_mesh.py",)

    # The sandboxed runtime used to keep build123d out of the main process
    PYTHON_SANDBOX_VERSION = sandbox_versions.DEFAULT_PYTHON_VERSION

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config, can_create=False):
        with pc_logging.Action("InitOpenSCAD", target_project.name, config["name"]):
            super().__init__(
                ctx,
                source_project,
                target_project,
                config,
                extension=".scad",
                can_create=can_create,
            )
            # Complement the config object here if necessary
            self._create(config)

            for dep in self.config.get("dependencies", []):
                self.part.cache_dependencies.append(os.path.join(self.project.config_dir, dep))

            self.project_dir = source_project.config_dir

            self.runtime = None  # Lazy initialization for subprocess runtime

    def _keep_generated(self, part, produced_path: str, extension: str = ".stl") -> str:
        """Move what OpenSCAD produced into the package, and remember where.

        Returns the path to hand a wrapper. It is inside the package rather
        than in the system temporary directory for one reason that matters:
        every container sandbox mounts the context root, and '/tmp' it does not
        -- so a temporary path is one this process can open and the interpreter
        that reads the mesh cannot.

        Recorded on the context under the object's name, so the file a wrapper
        is given is one the context knows the provenance of.

        The name is the part's, with the separators a hierarchical name can
        carry flattened: 'package-a/cube' is a legal part name and not a legal
        file name. Flattening alone would not be enough to name a file by,
        though -- 'a/b' and 'a_b' are two parts and would be one mesh, and the
        one that rendered second would answer for both. So the qualified name
        is hashed and a prefix of that goes on the end, which distinguishes
        every pair the substitution merged while staying the same string from
        one run to the next (hence 'sha256' and not 'hash()', whose seed is per
        process).
        """
        generated_dir = os.path.join(os.path.abspath(self.project.config_dir), ".partcad")
        os.makedirs(generated_dir, exist_ok=True)

        qualified_name = "%s:%s" % (part.project_name, part.name)
        safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", part.name)
        digest = hashlib.sha256(qualified_name.encode("utf-8")).hexdigest()[:8]
        generated_path = os.path.join(generated_dir, "%s-%s%s" % (safe_name, digest, extension))

        # Copied from the file as it is opened - a regular file reached through
        # no link ('records.open_written'), since it was made in a temporary
        # directory others write to - into a name of its own beside the
        # generated one and renamed onto it, so there is never a moment where a
        # reader finds half a mesh. Then the temporary file goes.
        handle = records.open_written(produced_path)
        if handle is None:
            raise RuntimeError("%s is not a regular file reached through no link" % produced_path)
        partial = "%s.%d.partial" % (generated_path, os.getpid())
        with handle, open(partial, "wb") as out:
            shutil.copyfileobj(handle, out)
        os.replace(partial, generated_path)
        try:
            os.unlink(produced_path)
        except OSError:
            pass

        self.ctx.generated_files[qualified_name] = generated_path
        return generated_path

    async def instantiate(self, part):
        """Render the script with OpenSCAD and read the mesh back as a shape.

        Two processes, and neither of them this one: OpenSCAD produces an STL,
        and a wrapper in a sandboxed Python turns that into a shape, so that
        build123d is not a dependency of the process the user is running.
        """
        await super().instantiate(part)

        with pc_logging.Action("OpenSCAD", part.project_name, part.name):
            if not os.path.exists(part.path) or os.path.getsize(part.path) == 0:
                pc_logging.error("OpenSCAD script is empty or does not exist: %s" % part.path)
                return None

            # The bundled OpenSCAD first, the host's second -- unless the user
            # opted out of the bundled one. See `partcad.healthcheck.openscad`.
            scad_path = find_openscad_executable(ignore_bundled=self.ctx.user_config.ignore_bundled_openscad)
            if scad_path is None:
                raise Exception("OpenSCAD executable is not found. Please, install OpenSCAD first.")

            # Where OpenSCAD writes, and nowhere else. This file is short-lived
            # and belongs to this call: it exists because '-o' needs a path, and
            # it is gone before this method returns. What outlives it is the copy
            # made below, once there is something worth keeping.
            # A 3MF where the OpenSCAD in use writes the model's colours into
            # one, and the binary STL a part was always read from otherwise.
            export_format = "3mf" if await _writes_colors(scad_path) else "binstl"
            extension = ".3mf" if export_format == "3mf" else ".stl"
            fd, stl_path = tempfile.mkstemp(suffix=extension)
            os.close(fd)  # OpenSCAD writes to the path itself via '-o'
            try:
                with telemetry.start_as_current_span(
                    "PartFactoryScad.instantiate.*{asyncio.create_subprocess_exec}"
                ) as span:
                    # Parameters either override the script's top-level variables
                    # ('-D name=value') or, when a module is named via 'method', are
                    # passed to a call to that module appended to a throwaway copy of
                    # the script (the source file is never modified).
                    args, tmp_scad_path = _build_render_args(scad_path, stl_path, part.path, self.config, export_format)
                    span.set_attribute("cmd", " ".join(args))
                    try:
                        p = await asyncio.create_subprocess_exec(
                            *args,
                            stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            shell=False,
                        )
                        _, errors = await p.communicate()
                    finally:
                        if tmp_scad_path is not None and os.path.exists(tmp_scad_path):
                            os.unlink(tmp_scad_path)

                errors = decode_output(errors)
                if p.returncode != 0 and len(errors) == 0:
                    errors = "%s: %s: Failed to instantiate" % (part.project_name, part.name)
                    pc_logging.debug(
                        "%s: %s: Failed to execute command: '%s' with exitcode %s"
                        % (part.project_name, part.name, " ".join(args), p.returncode)
                    )

                if len(errors) > 0:
                    error_lines = errors.split("\n")
                    for error_line in error_lines:
                        pc_logging.debug("%s: %s" % (part.name, error_line))

                # A regular file reached through no link: a link left in its
                # place in the shared temporary directory is no mesh of ours.
                written = records.open_written(stl_path)
                if written is not None:
                    with written:
                        empty = records.size_of(written) == 0
                if written is None or empty:
                    part.error("OpenSCAD failed to generate the STL file. Please, check the script.")
                    return None

                # The run worked, so the mesh becomes a file of the package
                # rather than a temporary one.
                #
                # It has to be somewhere the sandbox can open, and the package's
                # own directory is: it is under the context root, which every
                # container sandbox mounts. The system temporary directory is
                # not, which is what a '.scad' part rendered in a container used
                # to die of -- the output file simply never appeared.
                #
                # '.partcad/' inside the package, because this is PartCAD's
                # working file and not one the author wrote: it sits beside
                # their sources without being mistaken for one, and the name is
                # already in this repository's '.gitignore', so a generated mesh
                # cannot turn up as a change somebody has to explain.
                generated_path = self._keep_generated(part, stl_path, extension)

                # The mesh is imported by a wrapper script executed in a sandboxed
                # python runtime, so that build123d is not needed in this process.
                # The wrapper falls back onto 'import_stl' if 'Mesher' fails,
                # to work around the known problem in Mesher.
                if self.runtime is None:
                    self.runtime = self.ctx.get_python_runtime(self.PYTHON_SANDBOX_VERSION)

                wrapper_path = wrapper.get("import_mesh.py")

                request = {"fallback_import_stl": True, "cmfConvention": "openscad"}
                request["name"] = "%s:%s" % (part.project_name, part.name)
                request["label"] = part.name
                # Validated and moved by the wrapper, while the shape is live (see 'Shape.finish_request').
                request[shape_envelope.KEY_FINISH] = part.finish_request()
                request_serialized = shape_envelope.serialize(request)

                await self.runtime.ensure_async(sandbox_versions.OCP_TESSELLATE)
                await self.runtime.ensure_async(sandbox_versions.TYPING_EXTENSIONS)
                await self.runtime.ensure_async(sandbox_versions.OCPSVG)
                await self.runtime.ensure_async(sandbox_versions.BUILD123D)
                # The OCP build the sandbox's own environment holds: what
                # build123d depends on, and all this wrapper needs.
                await self.runtime.ensure_async(sandbox_versions.OCP)

                command = [
                    wrapper_path,
                    generated_path,
                    os.path.abspath(self.project.config_dir),
                ]
                with telemetry.start_as_current_span("*PartFactoryScad.instantiate.{runtime.run_async}"):
                    exitcode, response_serialized, errors = await self.runtime.run_async(
                        command,
                        request_serialized,
                    )
                if exitcode != 0 and len(errors) == 0:
                    errors = command_failure(command, exitcode)

                if errors:
                    part.error("%s: %s" % (part.name, errors))
                    return None

                try:
                    result = shape_envelope.deserialize(response_serialized)
                except Exception as e:
                    part.error("%s: %s" % (part.name, e))
                    return None

                if not result["success"]:
                    part.error("%s: %s" % (part.name, result["exception"]))
                    return None

                shape = result["shape"]

                self.ctx.stats_parts_instantiated += 1

                return shape
            finally:
                # Only when the run failed, or failed before '_keep_generated'
                # moved it into the package -- which is why the check is for
                # existence rather than for success. What was kept is a file of
                # the package now and is not cleaned up here.
                if os.path.exists(stl_path):
                    os.unlink(stl_path)
