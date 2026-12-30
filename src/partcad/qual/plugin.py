#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A qualification check that a package supplies: the 'qual' plugin type.

A package declares the checks it supplies in a 'qual:' section of its own
'partcad.yaml', one entry per check, exactly as a simulation plugin is declared
in 'simulation:' (see 'partcad.output'):

    qual:
      lockwire:
        desc: Lockwire's power, mass, bus and torque budgets, from a lockfile
        path: lockwire_qual.py         # the script ('wrappers/wrapper_qual.py')
        subtype: other                 # basic | topology | other
        kinds: [assembly, part]        # what it can be asked of (all, if absent)
        pythonRequirements: [lockwire]
        lockfile: lockwire.yaml        # a parameter, with its default

and an object asks for it by naming it, under the subtype it declares:

    assemblies:
      rover:
        qual:
          other:
            budgets:
              path: //pub/qual/lockwire:lockwire
              lockfile: rover.lockwire.yaml

A check a plugin supplies is not built in, so it is never applied to an object
that does not declare it -- unlike the built-in checks, which are always applied.
What the object declares is its parameters, over the plugin's defaults. The
check runs in a sandbox with what the plugin says it needs, is handed the object
-- by name, with its package's directory, and as a file in the plugin's
'format:' when it declares one -- and answers a verdict and what it found (see
'wrappers/wrapper_qual.py'), which is reported the way its subtype's checks are:
a 'topology' one's geometry is left behind to be looked at ('partcad.qual.
highlight'), an 'other' one's report is handed on as it wrote it.

Its verdict is remembered, as a built-in check's is, only when its declaration
says 'cache: true': a plugin reads what it likes -- a lockfile beside the
package, a server -- and only it can say that its answer is a property of the
object and its parameters alone.
"""

import asyncio
import hashlib
import json
import os
import typing

from partcad_utils.utils import resolve_resource_path

from .. import logging as pc_logging
from .. import output, records, request_paths, shape_envelope, wrapper
from ..process_crash import describe_exit_code
from . import config as qual_config
from . import highlight
from .qualification import Qualification
from .receipt import KEY as RECEIPT_KEY

if typing.TYPE_CHECKING:
    from ..context import Context
    from ..output import Implementation
    from ..shape import Shape

# How long a run may take, in seconds, when the plugin's declaration does not say.
DEFAULT_TIMEOUT = 600.0


class QualPluginError(Exception):
    """What an object declares cannot be found or does not fit: wrong wherever the package is opened."""


def resolve_plugin(ctx: "Context", package_name: str, spec: typing.Optional[str]) -> output.Implementation:
    """The 'output.Implementation' of the qualification plugin 'spec' names, from 'package_name'."""
    if not spec or not isinstance(spec, str):
        raise QualPluginError("names no plugin: 'path:' is the plugin, as '<package>:<name>'")
    plugin_package, plugin_name = resolve_resource_path(package_name, spec)
    project = ctx.get_project(plugin_package)
    if project is None:
        raise QualPluginError(
            "the package of the plugin '%s' is not found: %s. Add it to this package's 'dependencies:'"
            % (spec, plugin_package)
        )
    if getattr(project, "broken", False):
        raise QualPluginError(
            "the package of the plugin '%s' did not load: %s. The reason is reported above" % (spec, project.name)
        )
    section = project.config_obj.get(output.QUAL) or {}
    # 'receipt' is where the package's qualification receipt goes, not a plugin
    # (see 'partcad.qual.receipt'), whatever it is set to.
    if not isinstance(section, dict) or plugin_name == RECEIPT_KEY or not isinstance(section.get(plugin_name), dict):
        names = sorted(name for name in section if name != RECEIPT_KEY) if isinstance(section, dict) else []
        raise QualPluginError(
            "the package '%s' declares no qualification plugin '%s' in its '%s:' section. It declares: %s"
            % (plugin_package, plugin_name, output.QUAL, ", ".join(names) or "none")
        )
    config = output.stamp(output.normalize(section[plugin_name]), plugin_package)
    return output.Implementation(output.QUAL, plugin_name, config, project)


def _kind_of(shape: "Shape") -> str:
    from ..assembly import Assembly
    from ..scene import Scene
    from ..sketch import Sketch

    if isinstance(shape, Scene):
        return "scene"
    if isinstance(shape, Assembly):
        return "assembly"
    if isinstance(shape, Sketch):
        return "sketch"
    return "part"


def run_directory(ctx: "Context", shape: "Shape", name: str) -> str:
    """Where one run of a plugin's check on 'shape' may write: emptied before every run.

    A run made while another still has it is given one beside it ('records.own').
    """
    digest = hashlib.sha256(("%s:%s/%s" % (shape.project_name, shape.name, name)).encode()).hexdigest()[:16]
    return os.path.join(ctx.user_config.internal_state_dir, "qual-runs", digest)


class PluginQualification(Qualification):
    """One check a plugin supplies, as one object declares it."""

    WRAPPERS = ("qual.py",)

    def __init__(self, declaration: qual_config.Declaration):
        super().__init__(declaration.name)
        self.declaration = declaration
        # Of the subtype it is declared under: an instance's, not the class's.
        self.SUBTYPE = declaration.subtype
        self.owner = None

    def params(self, shape: "Shape") -> dict:
        return dict(self.declaration.params)

    def doc(self) -> typing.Optional[dict]:
        desc = self.declaration.desc or "A check supplied by the plugin '%s'." % self.declaration.path
        return {
            "title": desc.split(".")[0][:120] if self.declaration.desc else "Supplied by %s" % self.declaration.path,
            "applies": "the object that declares it, under 'qual: %s: %s:'" % (self.SUBTYPE, self.name),
            "blocks": [
                {"type": "paragraph", "text": desc},
                {
                    "type": "paragraph",
                    "text": "Run by the plugin `%s`, with the parameters the object declares beside its `path:`."
                    % self.declaration.path,
                },
            ],
        }

    def _plugin(self, ctx: "Context", shape: "Shape") -> output.Implementation:
        impl = resolve_plugin(ctx, shape.project_name, self.declaration.path)
        subtype = impl.config.get("subtype") or qual_config.OTHER
        if subtype != self.SUBTYPE:
            raise QualPluginError(
                "the plugin '%s' supplies a check of the '%s' subtype, and is declared under 'qual: %s:'; declare it "
                "under 'qual: %s:'" % (self.declaration.path, subtype, self.SUBTYPE, subtype)
            )
        return impl

    def inapplicable(self, shape: "Shape"):
        from ..shape import Shape

        if not isinstance(shape, Shape):
            return "a plugin's check is asked of the object that declares it"
        if self.owner is not None and shape is not self.owner:
            return "it is declared by '%s', and asked of nothing else" % self.owner.name
        return None

    async def implementation_async(self, ctx: "Context", shape: "Shape") -> dict:
        """The plugin that answers, by its hash: how it is declared, its code and what it runs on.

        In the place of the version of a built-in check. A plugin that does not
        resolve has none, and neither does the check: a verdict reached without
        one is not remembered ('test()').
        """
        impl = self._plugin(ctx, shape)
        # Fetched here where the package fetches its script ('fileFrom'), so
        # that its content is there to be keyed on.
        script = await output.materialize_script(ctx, impl)
        with open(script, "rb") as stream:
            content = hashlib.sha256(stream.read().replace(b"\r\n", b"\n")).hexdigest()
        plugin = "%s:%s" % (impl.identity_key(), content)
        return {"plugin": hashlib.sha256(plugin.encode()).hexdigest()[:32]}

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """The check as the object declares it: its 'path:', and what is handed to the plugin.

        Among what it is handed is the object itself, as a file in the plugin's
        'format:', written with the object's own 'export:' block among the
        layers - which the shape's hash leaves out
        ('shape._NON_GEOMETRIC_CONFIG_KEYS') - so another tolerance is another
        verdict.
        """
        declared = json.dumps(self.declaration.config, sort_keys=True, default=str)
        impl = self._plugin(ctx, shape)
        format_name = impl.config.get("format")
        if not format_name:
            return declared
        export_impl, _ = shape.output_getopts(
            ctx,
            format_name,
            project=ctx.get_project(shape.project_name),
            options_project=impl.project,
            verb=output.data_verb(format_name),
        )
        return "%s|%s" % (declared, json.dumps(export_impl.keyed_config, sort_keys=True, default=str))

    async def test(
        self, tests_to_run: list, ctx: "Context", shape: "Shape", test_ctx: typing.Optional[dict] = None
    ) -> bool:
        if test_ctx is None:
            test_ctx = {}
        if self.owner is None:
            self.owner = shape
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)

        try:
            impl = self._plugin(ctx, shape)
        except QualPluginError as e:
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "the check '%s' could not be run: %s", self.name, e)

        kinds = impl.config.get("kinds")
        kind = _kind_of(shape)
        if isinstance(kinds, list) and kinds and kind not in kinds:
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(
                shape,
                "the plugin '%s' checks %s, and this is a %s",
                self.declaration.path,
                " and ".join("%ss" % one for one in kinds),
                kind,
            )

        if not impl.config.get("cache"):
            test_ctx[self.NOT_CACHEABLE] = True
        # The run's directory is the run's until this is done with its answer: the
        # geometry a finding is about is read out of it after the run returns
        # ('_highlight_async'). And it is left until the next run, wherever it
        # is: the plugin may write a report there, and say so in what it found.
        with records.holding(told=True):
            return await self._judge_async(ctx, shape, impl, kind, test_ctx)

    async def _judge_async(
        self, ctx: "Context", shape: "Shape", impl: "Implementation", kind: str, test_ctx: dict
    ) -> bool:
        """Run the check on 'shape', and report what the plugin answered as this check's verdict."""
        try:
            answer = await self._run_async(ctx, shape, impl, kind)
        except Exception as e:  # pylint: disable=broad-except
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "the plugin '%s' did not answer: %s", self.declaration.path, e)

        for finding in answer.get("findings") or []:
            level, text = finding.get("level"), finding.get("text")
            if level == "warning":
                self.warned(shape, "%s", text)
            elif level == "info" or answer.get("passed") is not False:
                self.info(shape, "%s", text)
        if isinstance(answer.get("report"), dict):
            self.report(shape, answer["report"])
        if answer.get("highlights"):
            await self._highlight_async(ctx, shape, answer)

        passed = answer.get("passed")
        if passed is None:
            test_ctx[self.NOT_CACHEABLE] = True
            return self.skipped(shape, "%s", answer.get("skipped") or "the plugin could not answer here")
        if passed:
            return self.passed(shape)
        errors = [f.get("text") for f in answer.get("findings") or [] if f.get("level") == "error"]
        if not errors:
            return self.failed(shape, "the plugin '%s' says it does not pass", self.declaration.path)
        verdict = self.TEST_FAILED
        for text in errors:
            verdict = self.failed(shape, "%s", text)
        return verdict

    async def restore_artifact_async(self, ctx: "Context", shape, artifact: dict) -> bool:
        return await highlight.restore_async(ctx, artifact)

    async def _highlight_async(self, ctx: "Context", shape: "Shape", answer: dict) -> None:
        geometry = []
        for item in answer.get("highlights") or []:
            try:
                with open(item["file"], "rb") as stream:
                    data = stream.read()
            except OSError as e:
                pc_logging.debug("%s: %s: the geometry '%s' could not be read: %s" % (shape.name, self.name, item, e))
                continue
            geometry.append({"name": item.get("name"), "kind": item.get("kind"), "brep": data})
        if not geometry:
            return
        errors = [f.get("text") for f in answer.get("findings") or [] if f.get("level") == "error"]
        artifact = await highlight.make_async(
            ctx,
            shape,
            self.name,
            errors[0] if errors else "What '%s' found" % self.name,
            "'%s', with what the check '%s' found drawn in the colour of a finding" % (shape.name, self.name),
            geometry,
        )
        if artifact is not None:
            self.artifact(shape, artifact)

    async def _export_async(
        self, ctx: "Context", shape: "Shape", impl: "Implementation", directory: str
    ) -> typing.Optional[str]:
        """The object as a file in the plugin's 'format:', or None when it declares none.

        Written into a directory of PartCAD's own and copied into the run
        directory - held open, 'records.Opened' - through its descriptor
        ('records.put_tree'), never by its path: the exporter writes by path, and
        so does an export put back from its cache, and a process an earlier run
        left behind can swap the run directory's path for a link at any moment.
        """
        format_name = impl.config.get("format")
        if not format_name:
            return None
        # Held through its descriptor from the moment it is made
        # ('records.staging'): what is read back of it is what is in the
        # directory made, never what its path names by then.
        with records.staging("partcad-qual-") as staging:
            name = await self._export_into_async(ctx, shape, impl, format_name, staging)
            if not staging.still_there():
                raise Exception(
                    "the directory PartCAD made for the object, %s, was replaced while it was written: "
                    "nothing of it is used" % staging
                )
            records.put_tree(directory, staging)
        if not records.is_kept_file(directory, name):
            raise Exception("the object was not written as '%s'" % format_name)
        return os.path.join(str(directory), name)

    async def _export_into_async(self, ctx: "Context", shape, impl, format_name, directory: str) -> str:
        """Write the object into 'directory' as 'subject.<extension>' of the plugin's 'format:'; its name."""
        project = ctx.get_project(shape.project_name)
        # The object's data, for a test to judge: an SVG or a DXF is the
        # export, never the picture ('output.data_verb'), and nothing it is
        # handed says who drew it - "Rendered by PartCAD" read as geometry is a
        # finding about the credit line. A plugin's 'formatOptions:' can still
        # ask for it.
        verb = output.data_verb(format_name)
        export_impl, _ = shape.output_getopts(
            ctx, format_name, project=project, options_project=impl.project, output_dir=directory, verb=verb
        )
        path = os.path.join(directory, "subject." + export_impl.extension(format_name))
        await shape.render_async(
            ctx,
            format_name,
            project=project,
            options_project=impl.project,
            filepath=path,
            verb=verb,
            **{output.CREDIT_KEY: False, **(impl.config.get("formatOptions") or {})},
        )
        if not records.is_written_file(path):
            raise Exception("the object was not written as '%s'" % format_name)
        return os.path.basename(path)

    async def _run_async(self, ctx: "Context", shape: "Shape", impl: "Implementation", kind: str) -> dict:
        # This run's alone: the one run after another has, or one beside it while
        # another run has that - its plugin still writing into it, or what it
        # wrote still being read.
        with records.own(run_directory(ctx, shape, self.name)) as place:
            # Opened once, through no link, and held for the run: what PartCAD
            # writes into it - the subject, and what comes back of a sandbox that
            # is sent files - goes through that descriptor, never by the path
            # again.
            with records.opened(place) as directory:
                return await self._run_in_async(ctx, shape, impl, kind, directory)

    async def _run_in_async(self, ctx: "Context", shape: "Shape", impl, kind: str, directory) -> dict:
        """The body of '_run_async', in the run directory as it is held open."""
        # Emptied through no link: a plugin's container has the state directory
        # mounted, and 'rmtree' then 'makedirs' made a directory where a link
        # had been left only when it dangled - and wrote through it otherwise.
        records.empty(directory)
        if directory.replaced:
            pc_logging.warning(
                "%s:%s: the qualification '%s': its run directory had been replaced by a link or a file, which was "
                "removed and not followed" % (shape.project_name, shape.name, self.name)
            )

        params = dict(impl.parameters)
        params.update(self.declaration.params)
        request = dict(params)
        package = ctx.get_project(shape.project_name)
        request.update(
            {
                "qualification": self.name,
                "subtype": self.SUBTYPE,
                "subject": "%s:%s" % (shape.project_name, shape.name),
                "subject_kind": kind,
                "package_dir": os.path.abspath(package.config_dir) if package is not None else None,
                "params": params,
            }
        )
        subject_file = await self._export_async(ctx, shape, impl, directory)
        # The plugin is handed the path: one that no longer names the directory
        # the subject went into is no run directory of this run's.
        if not directory.still_there():
            raise Exception(
                "its run directory was replaced since the run opened it - the path no longer names the directory "
                "the object was written into - so the check is not run"
            )
        if subject_file is not None:
            request["subject_file"] = os.path.abspath(subject_file)
            request["subject_format"] = impl.config.get("format")

        script = await output.materialize_script(ctx, impl)
        # Not held down to the CAD ceiling: the subject arrives as a file and
        # nothing in 'wrapper_qual' imports OCP. A check that writes geometry
        # brings its own kernel, in what it declares.
        runtime = ctx.get_python_runtime(
            version=impl.python_version(), image=impl.docker_image, cad=False, **output.gpu_argument(impl)
        )
        session = runtime.get_session("%s:%s" % (impl.section, impl.format_name))
        output.use_index_urls(runtime, session, impl.python_index_urls)
        await runtime.prepare_for_package(impl.project, session=session)
        for dep in impl.python_requirements:
            await runtime.ensure_async(dep, session=session)

        timeout = impl.config.get("timeout")
        timeout = float(timeout) if isinstance(timeout, (int, float)) and timeout > 0 else DEFAULT_TIMEOUT
        command = [
            wrapper.get("qual.py"),
            os.path.abspath(directory),
            os.path.abspath(impl.project.config_dir),
            os.path.abspath(script),
        ]
        # What comes back is written through the directory as it is held open
        # ('container_files.write_back').
        extra = request_paths.written(runtime, directory)
        try:
            exitcode, response_serialized, errors = await runtime.run_async(
                command, shape_envelope.serialize(request), session=session, timeout=timeout, **extra
            )
        except (asyncio.TimeoutError, TimeoutError):
            raise Exception("it did not finish within %g seconds ('timeout:' in its declaration)" % timeout)
        if exitcode != 0:
            raise Exception("%s%s" % (describe_exit_code(exitcode), (": " + errors.strip()[-2000:]) if errors else ""))
        result = shape_envelope.deserialize(response_serialized)
        if not isinstance(result, dict):
            raise Exception("it answered with something that is not a result")
        if not result.get("success", False):
            raise Exception(result.get("exception") or "it failed without saying why")
        return result
