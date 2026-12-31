#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import os
import sys
import typing

from partcad_utils import ask_again
from partcad_utils.parameters import has_value, parameter_value

from . import locality
from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, telemetry, wrapper
from .plugin import Plugin
from .plugin_factory_file import PluginFactoryFile
from .runtime_python import PythonRuntime, shape_docker_image

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# How many times one call of a plugin may ask which of its places is nearest
# the user before PartCAD stops answering: a plugin chooses a shop, not a route.
MAX_PLACE_QUESTIONS = 8


async def query_with_deadline(plugin: Plugin, run, timeout: int, subject: typing.Optional[str] = None):
    """Await ``run()`` on behalf of ``plugin``, for at most ``timeout`` seconds.

    A plugin script is third-party code doing whatever it likes in a sandbox of
    its own, and PartCAD waited for it with nothing bounding the wait. That is
    fine until a script is slow rather than broken: the LDraw repository plugin
    that ``//pub/universe/lego/ldraw`` is served by enumerates a category by
    fetching every part in it from ldraw.org, one HTTP request per part, and the
    library has 104 categories and some twenty thousand parts. A recursive
    listing of the public index asks it for every one of them, so ``pc list -r
    //pub`` stopped printing anything and never came back.

    Returns ``None`` when the deadline passes, which every caller here already
    treats as "this plugin has no answer", and records the reason on the plugin
    so that it is not asked again for the rest of this command (see
    ``Plugin.deadline_is_current``). The second half matters as much as the first:
    a package tree served by one plugin asks it once per sub-package per object
    kind, so paying the deadline over and over is the same wedge in slower
    motion -- LDraw's 104 categories, three kinds each, at three minutes apiece
    is fifteen hours.

    The deadline is over the *script*, not over the sandbox it runs in.
    Provisioning a Python sandbox means creating a conda environment and
    installing the CAD stack into it, which legitimately takes many minutes on a
    cold machine and is shared by every package that uses it; that is why
    ``run()`` carries the bound down to the interpreter run itself (see
    PythonRuntime.run_async_onced) rather than it being applied out here.
    """
    try:
        return await run()
    except (asyncio.TimeoutError, TimeoutError):
        # The long form is said once, where it happened; what the refused
        # queries after it repeat is the short reason, because there is one of
        # them per package the plugin serves.
        plugin.mark_deadline_exceeded("skipped: the plugin script exceeded its %d second deadline" % timeout)
        plugin.error(
            "%s: the plugin script did not answer within %d seconds "
            "(raise 'plugin.query.timeout' / PC_PLUGIN_QUERY_TIMEOUT to wait longer); "
            "this plugin is not asked again" % (subject or plugin.name, timeout)
        )
        return None


@telemetry.instrument()
class PluginFactoryPython(PluginFactoryFile):
    runtime: PythonRuntime
    cwd: str
    # Set by each subclass's '_create()'.
    plugin: Plugin

    def __init__(
        self,
        ctx: "Context",
        source_project: "Project",
        target_project: "Project",
        config,
        can_create=False,
        python_version=None,
        extension=".py",
    ):
        super().__init__(
            ctx,
            source_project,
            target_project,
            config,
            extension=extension,
            can_create=can_create,
        )
        self.cwd = config.get("cwd", None)

        if python_version is None:
            # TODO(clairbee): stick to a default constant or configured version
            python_version = self.project.python_version
        if python_version is None:
            # Stay one step ahead of the minimum required Python version
            python_version = sandbox_versions.DEFAULT_PYTHON_VERSION
        # A provider script may use either CadQuery or build123d, so it takes
        # the stricter of the two floors.
        python_version = sandbox_versions.at_least(python_version, sandbox_versions.MIN_PYTHON_VERSION_CADQUERY)

        # Not held down to the CAD ceiling: what a plugin answers is a dict of
        # strings, which the wrapper reads without OCP. Asked for above the
        # ceiling it gets that Python, and no CAD stack to use (see
        # 'query_async'); at or below it, the stack as before.
        self.runtime = self.ctx.get_python_runtime(
            python_version, image=shape_docker_image(self.config, self.project), cad=False
        )
        self.session = self.runtime.get_session(source_project.name)

    def cad_requirements(self) -> list:
        """What a provider script is given to model with: CadQuery and its stack, where the sandbox carries one."""
        if not self.runtime.carries_cad_stack:
            return []
        return [
            sandbox_versions.OCP_TESSELLATE,
            sandbox_versions.NLOPT,
            sandbox_versions.CADQUERY,
            sandbox_versions.NUMPY,
            sandbox_versions.TYPING_EXTENSIONS,
            sandbox_versions.CADQUERY_OCP,
        ]

    def attach_login(self, plugin: Plugin) -> None:
        """Let 'plugin.login()' ask this script its 'login' - an api every kind of script plugin may answer."""
        plugin.query_login = self.query_login

    async def query_login(self, request):
        return await self.query_script(self.plugin, "login", request)

    def info(self, plugin: Plugin):
        return {
            "sandbox_version": self.runtime.version,
            "sandbox_path": self.runtime.path,
        }

    async def prepare_script(self, plugin) -> bool:
        """
        Finish initialization of PythonRuntime
        which was too expensive to do in the constructor
        """

        # Install dependencies of this package
        await self.runtime.prepare_for_package(self.project, session=self.session)
        await self.runtime.prepare_for_shape(self.config, session=self.session)

        return await super().prepare_script(plugin)

    async def query_script(self, plugin: Plugin, script_name: str, request):
        """Run 'script_name' of the script with 'request', and answer the questions it asks PartCAD on the way.

        A plugin may ask which of its places is nearest the user
        ('partcad_user.choose_place', see 'wrappers/plugin_callbacks.py'). That
        comes back as '{"place": ...}' rather than as an answer: PartCAD
        chooses, from this context's configuration - the client's - and runs the
        script again from the top with the choice to hand. The plugin is told
        the place it named, never where the user is.

        It may also answer that there is no answer yet, or that there will be
        none ('partcad_utils.ask_again'). Only a request that says it is not to
        wait is answered that: for anybody else it is a failure, and is
        reported as one.
        """
        while True:
            result = await self._query_script_once(plugin, script_name, request)
            # Of a provider alone: what a repository answers is a package's own words.
            if (
                isinstance(result, dict)
                and (ask_again.STATUS in result or ask_again.RETRY_AFTER in result)
                and not request.get(ask_again.NON_BLOCKING)
                and self.config.get("type") in ("manufacturer", "store")
            ):
                found = ask_again.outcome(result)
                if found[ask_again.STATUS] != ask_again.COMPLETED:
                    plugin.error("%s: %s" % (plugin.name, ask_again.in_words(found)))
                    return None
            if not (isinstance(result, dict) and isinstance(result.get("place"), dict)):
                return result
            answers = request.setdefault("callbacks", {}).setdefault("places", [])
            if len(answers) >= MAX_PLACE_QUESTIONS:
                plugin.error(
                    "%s: asked which place is nearest more than %d times in one call" % (plugin.name, len(answers))
                )
                return None
            answers.append(locality.choose(self.ctx.user_config, result["place"]))

    async def _query_script_once(self, plugin: Plugin, script_name: str, request):
        extra = ""
        if script_name in ("avail", "open"):
            vendor = request.get("vendor", None)
            sku = request.get("sku", None)
            if not vendor and not sku:
                # An 'open' of no item is of the inventory itself.
                extra = request.get("name") or ""
            else:
                if not vendor:
                    vendor = "None"
                if not sku:
                    sku = "None"
                extra = vendor + ":" + sku
        elif isinstance(request, dict) and request.get("key"):
            # A repository plugin is asked for many keys at once (one per
            # sub-package and object kind, gathered concurrently). Without the
            # key in it, every one of those actions has the same name, and the
            # progress display, which tracks actions by name, loses count of
            # them: "action_key not found" once per overlap.
            extra = request["key"]
        timeout = self.ctx.user_config.plugin_query_timeout
        # What this particular query was for. A repository plugin serves a whole
        # tree of packages, so its name alone would not say which of them the
        # answer (or the refusal below) belongs to; the key does.
        subject = plugin.name
        if isinstance(request, dict) and request.get("key"):
            subject += " '%s'" % request["key"]
        with pc_logging.Action(
            script_name.capitalize(),
            plugin.project_name,
            plugin.name,
            extra,
        ):
            if plugin.deadline_is_current():
                # Reported on every refused query rather than once: one plugin
                # serves a whole tree of packages, and every one of them that
                # comes out empty has to say why, or this command would print a
                # listing that quietly is not the complete one it looks like.
                plugin.error("%s: %s" % (subject, plugin.deadline_exceeded))
                return None

            prepared = await self.prepare_script(plugin)
            if not prepared:
                pc_logging.error("Failed to prepare %s of %s" % (script_name, plugin.name))
                return None

            # Get the path to the wrapper script
            # which needs to be executed
            wrapper_path = wrapper.get("plugin.py")

            # Build the request
            request["partcad_version"] = sys.modules["partcad"].__version__
            request["verbose"] = pc_logging.getLevel() <= pc_logging.DEBUG
            request["api"] = script_name
            # What the user knows the plugin by, and what 'pc login' takes: a
            # package is called what whoever imports it calls it, so a script
            # that wrote its own name down would name something else.
            request["plugin"] = plugin.name
            # What every plugin is told about the user: the country, state and
            # city, the language and the currency, and nothing that identifies
            # them (see 'UserConfig.user_info'). The whole of the 'user' section -
            # names, addresses - goes to a manufacturer alone, which ships what it
            # makes and is asked for a quote to an address.
            request["userInfo"] = self.ctx.user_config.user_info()
            if self.config.get("type") == "manufacturer":
                request["user"] = self.ctx.user_config.pii_config.to_dict()
            request["parameters"] = {}
            if "parameters" in self.config:
                for param_name, param in self.config["parameters"].items():
                    # Only a parameter with a value: an object-type one nothing set stays out.
                    if has_value(param):
                        request["parameters"][param_name] = parameter_value(param)

            # TODO(clairbee): Add support for patching. Copy files or drop runpy
            # patch = {}
            # if "patch" in self.config:
            #     patch.update(self.config["patch"])
            # request["patch"] = patch

            # Serialize the request
            request_serialized = shape_envelope.serialize(request)

            # TODO-199: Use a requirements.txt or pyproject.toml for version specifications
            # TODO-200: Create a version resolution mechanism that can handle dependency conflicts
            # TODO-201: Implement a version update strategy for security patches
            #
            # CadQuery for a script that may use it -- in a sandbox that carries
            # the CAD stack. Above the ceiling none of it has a wheel, and a
            # plugin that asked for such a Python is given what it declared.
            for requirement in self.cad_requirements():
                await self.runtime.ensure_async(requirement, session=self.session)
            cwd = self.project.config_dir
            if self.cwd is not None:
                cwd = os.path.join(self.project.config_dir, self.cwd)
            command = [
                wrapper_path,
                os.path.abspath(self.path),
                os.path.abspath(cwd),
            ]
            completed = await query_with_deadline(
                plugin,
                lambda: self.runtime.run_async(
                    command,
                    request_serialized,
                    session=self.session,
                    timeout=timeout,
                ),
                timeout,
                subject,
            )
            if completed is None:
                return None
            exitcode, response_serialized, errors = completed

            if exitcode != 0 and len(errors) == 0:
                errors = "%s: %s: Failed to instantiate" % (self.project.name, plugin.name)
                pc_logging.debug(
                    "%s: %s: Failed to execute command: '%s' with exitcode %s"
                    % (plugin.project_name, plugin.name, " ".join(command), exitcode)
                )

            if len(errors) > 0:
                error_lines = errors.split("\n")
                for error_line in error_lines:
                    plugin.error("%s: %s" % (plugin.name, error_line))

            try:
                result = shape_envelope.deserialize(response_serialized)
            except Exception as e:
                plugin.error("Exception while deserializing %s: %s" % (plugin.name, e))
                return None

            if result is None:
                # The script ended with 'output = None': not an answer, and not
                # an exception it raised either. Said here, so that whoever
                # reports the missing answer has something to point to.
                plugin.error("%s: answered nothing to '%s'" % (plugin.name, script_name))
                return None

            if isinstance(result, dict) and "exception" in result:
                plugin.error("%s: %s" % (plugin.name, result["exception"]))
                return None

            self.ctx.stats_plugin_queries += 1

            return result
