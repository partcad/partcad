#
# OpenVMP, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-01-04
#
# Licensed under Apache License, Version 2.0.
#

import typing

from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, wrapper
from .part_factory import PartFactory
from .process_crash import describe_exit_code
from .sketch import Sketch

if typing.TYPE_CHECKING:
    from .context import Context
    from .part import Part
    from .project import Project


class PartFactorySweep(PartFactory):
    WRAPPERS = ("sweep.py",)

    PYTHON_SANDBOX_VERSION = sandbox_versions.DEFAULT_PYTHON_VERSION

    depth: float
    source_project_name: str
    source_sketch_name: str
    source_sketch_spec: str
    sketch: Sketch

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("InitSweep", target_project.name, config["name"]):
            super().__init__(
                ctx,
                source_project,
                target_project,
                config,
            )

            if "axis" in config:
                self.axis = config["axis"]
                self.accumulate = True
            else:
                self.axis = config["axisCoords"]
                self.accumulate = False

            self.ratio = config.get("ratio", None)

            self.source_sketch_name = config.get("sketch", "sketch")
            if "project" in config:
                self.source_project_name = config["project"]
                if self.source_project_name == "this" or self.source_project_name == "":
                    self.source_project_name = source_project.name
            else:
                if ":" in self.source_sketch_name:
                    self.source_project_name, self.source_sketch_name = source_project.resolve(
                        self.source_sketch_name,
                    )
                else:
                    self.source_project_name = source_project.name
            self.source_sketch_spec = self.source_project_name + ":" + self.source_sketch_name

            self._create(config)
            sweep_config = {}
            if "axis" in config:
                sweep_config["axis"] = self.axis
            if "axisCoords" in config:
                sweep_config["axisCoords"] = self.axis
            if "ratio" in config:
                sweep_config["ratio"] = self.ratio
            # Which sketch is swept, for the reason spelled out in
            # PartFactoryExtrude: two parts that differ only in their sketch
            # otherwise hash the same and share one cache entry.
            self.part.hash.add_string(self.source_sketch_spec)
            self.part.hash.add_dict(sweep_config)
            # Until the sketch's own key is folded in (see 'prepare_async'),
            # what the sketch contains is not in this key.
            self.part.cache_dependencies_broken = True

    async def prepare_async(self, part: "Part") -> None:
        """Resolve the sketch, and key this part on what it contains too.

        The name of the sketch is in the key already; its content is not, and
        without it an edited sketch goes on being swept from the entry
        the old one produced.
        """
        sketch = self.ctx.get_sketch(self.source_sketch_spec, referrer=self.project.name)
        if sketch is None:
            # Reported by 'instantiate', which is where it always was.
            return
        if await part.add_cache_key_of(sketch):
            part.cache_dependencies_broken = False
        else:
            # A sketch with no key - 'cache: false' - has content nothing here
            # can vouch for, so neither has what is built out of it.
            part.cacheable = False

    async def instantiate(self, part):
        with pc_logging.Action("Sweep", part.project_name, part.name):
            try:
                # 'cast': one that is not found fails on the next line, and is reported below.
                self.sketch = typing.cast(
                    Sketch, self.project.ctx.get_sketch(self.source_sketch_spec, referrer=self.project.name)
                )
                sketch_env = await self.sketch.get_wrapped(self.ctx)
                if sketch_env is None:
                    part.error("%s: %s: the source sketch produced no shape" % (part.project_name, part.name))
                    return None

                # The sweep (Bezier path plus OCCT BRepOffsetAPI_MakePipe) runs in
                # a sandbox: the source sketch and the swept solid cross as BREP
                # envelopes and the path is plain data, so the core never touches
                # a live OCP object.
                runtime = self.ctx.get_python_runtime(version=self.PYTHON_SANDBOX_VERSION)
                await runtime.ensure_async(sandbox_versions.OCP)

                wrapper_path = wrapper.get("sweep.py")
                request = {
                    "sketch": sketch_env,
                    "axis": self.axis,
                    "ratio": self.ratio,
                    "accumulate": self.accumulate,
                    "name": "%s:%s" % (part.project_name, part.name),
                    "label": part.name,
                    # Validated and moved by the wrapper, while the shape is live (see 'Shape.finish_request').
                    shape_envelope.KEY_FINISH: part.finish_request(),
                }
                request_serialized = shape_envelope.serialize(request)
                exitcode, response_serialized, errors = await runtime.run_async(
                    [wrapper_path, "sweep"], request_serialized
                )
                if exitcode != 0 and not errors:
                    errors = "%s: %s: sweep failed: %s" % (part.project_name, part.name, describe_exit_code(exitcode))
                if errors:
                    pc_logging.error(errors)
                    raise Exception(errors)

                result = shape_envelope.deserialize(response_serialized)
                if not result["success"]:
                    part.error("%s: %s" % (part.name, result["exception"]))
                    return None

                self.ctx.stats_parts_instantiated += 1
                return result["shape"]
            except Exception as e:
                part.error("%s: %s: failed to create a swept part: %s" % (part.project_name, part.name, e))
                pc_logging.exception(f"Failed to create a swept part: {e}")
                return None
