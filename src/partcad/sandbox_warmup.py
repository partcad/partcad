#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Building the sandboxes a workspace asks for before anybody asks for a part of it.

The first script a machine runs waits for its sandbox: gigabytes of packages, minutes of
'pip'. A server that is one of several is put in front of people as soon as it says that it
is ready, so it does that first ('warmup' in its configuration). Nothing is built, and no
script of the workspace is run: an interpreter is started in each environment, which is
what having one comes to.
"""

import asyncio
import os
from typing import Any, Dict, Iterator, List, Optional, Tuple

from partcad_utils import pcignore

from . import logging as pc_logging
from . import sandbox_versions
from .runtime_python import package_requirements, shape_docker_image, shape_requirements

# Whose declarations can say what their script runs in.
_SECTIONS = ("sketches", "parts", "assemblies")


def _own_packages(ctx) -> Iterator:
    """The packages of the workspace itself: its root and the ones in its directories. What they import is not loaded."""
    waiting = [ctx.get_project(ctx.name)]
    while waiting:
        project = waiting.pop()
        if project is None or project.broken or project.skipped:
            continue
        yield project
        with os.scandir(project.config_dir) as entries:
            names = sorted(entry.name for entry in entries if entry.is_dir())
        for name in names:
            if pcignore.is_subpackage(os.path.join(project.config_dir, name)):
                prefix = project.name if project.name.endswith("/") else project.name + "/"
                waiting.append(ctx.get_project(prefix + name))


def _wanted(ctx) -> Dict[Tuple[str, Optional[str], Tuple[str, ...]], Tuple[Any, dict]]:
    """Each environment something in the workspace runs in: which Python, which image, and what is installed besides."""
    default = sandbox_versions.DEFAULT_PYTHON_VERSION
    # What reads a file, measures and draws runs here, whatever the packages say.
    wanted: Dict[Tuple[str, Optional[str], Tuple[str, ...]], Tuple[Any, dict]] = {(default, None, ()): (None, {})}
    for project in _own_packages(ctx):
        version = str(project.python_version or default)
        for section in _SECTIONS:
            for config in (project.config_obj.get(section) or {}).values():
                config = config if isinstance(config, dict) else {}
                needs = (*package_requirements(project), *shape_requirements(config))
                wanted.setdefault((version, shape_docker_image(config, project), needs), (project, config))
    return wanted


async def warm_up_async(ctx) -> List[str]:
    """Have every sandbox of the workspace ``ctx`` is of; why each that cannot be had cannot."""
    problems = []
    for (version, image, _), (project, config) in _wanted(ctx).items():
        try:
            runtime = ctx.get_python_runtime(version, image=image)
            session = runtime.get_session(project.name if project is not None else ctx.name)
            if project is not None:
                await runtime.prepare_for_package(project, session=session)
                await runtime.prepare_for_shape(config, session=session)
            # What a session asks for is installed as something runs in it.
            code, _, said = await runtime.run_async(["-c", "pass"], session=session)
            if code:
                raise RuntimeError(str(said).strip()[-500:] or "its interpreter ended with %s" % code)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # pylint: disable=broad-except
            # The next one may be there all the same, and what runs in this one says it again.
            where = "Python %s%s" % (version, " in %s" % image if image else "")
            pc_logging.debug("The sandbox of %s cannot be had: %s" % (where, e))
            problems.append("the sandbox of %s: %s" % (where, e))
    return problems
