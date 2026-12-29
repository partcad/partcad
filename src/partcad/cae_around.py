#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An object in a stream: what PartCAD makes ready for whoever answers a ``cfd:`` scenario with ``domain: around``.

A flow around an object is the one analysis that has an outside. Before anybody
is asked, the object is put where its scenario says it is in its scene
('Around.prepare_async'): what else stands there is taken beside it, the world is
resolved, and its shadow along each direction of the stream and the polygon it
stands on are measured, once for all of the points of a sweep. Then each point is
asked, as a run of its own ('request'), and what comes of its force is worked out
('finished', by 'partcad.cae_derived'), and at last what is of the sweep as a
whole ('together').

What an implementation is handed, beside what every analysis is::

    wrapped         the object where it is in the scene, and the ports of
                    'boundary' with it: one frame, the scene's, for everything
    world           'scene_world.facts', its medium's 'velocity' the stream's
    stream          {speed (m/s), direction ([x, y, z], of length one)}
    ground          'fixed' or 'moving', where there is one: 'world.ground.height'
    reference       {area (m^2), length (m), point ([x, y, z], mm)}: what its
                    'moment' is about, and what its coefficients are made with
    silhouette      {area (mm^2), center (mm), width, height, length (mm)}: the
                    object's shadow along the stream
    bodies          the names of an assembly's own children, in the order they are
                    in 'wrapped', where it is one: whose forces 'bodies' are
    surroundings    what else is in the scene, where anything is

and what it answers with, of what it can: 'force' and 'moment' (N, N·m) or 'drag',
'lift' and 'side'; 'bodies'; 'peak_pressure', 'min_pressure', 'peak_speed'. The
rest is worked out here.
"""

from __future__ import annotations

import math
import re
import typing

from partcad_utils.utils import resolve_resource_path

from . import cae as pc_cae
from . import cae_derived, cae_flow
from . import logging as pc_logging
from . import scene_world, shape_envelope
from .geom import Location

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project
    from .scene import Scene
    from .shape import Shape

# The request's keys that no other analysis has.
STREAM_KEY = "stream"
GROUND_KEY = "ground"
REFERENCE_KEY = "reference"
SILHOUETTE_KEY = "silhouette"
BODIES_KEY = "bodies"
SURROUNDINGS_KEY = "surroundings"

# What an entry of 'points' of an answer is under.
# What of an object's standing turns on its weight and its ground: how the names
# of the measurements that do start.
STANDS = ("tipping_", "sliding_", "liftoff_", "overturning_", "restoring_")

PLACEMENT_KEY = "placement"
PARTS_KEY = "parts"
POINTS_KEY = "points"


async def scene_of_async(ctx: Context, shape: Shape, config):
    """The scene 'config' names, unbuilt, with the object in it where it takes one; None where it names none.

    Raises:
        CaeConfigError: it names one that is not there, or that cannot be made.
    """
    from . import simulation

    reference = config.settings.get(pc_cae.SCENE)
    if reference is None:
        return None
    package, name = resolve_resource_path(shape.project_name, reference)
    project: typing.Optional["Project"] = ctx.get_project(package)
    declared = project.get_scene_config(name) if project is not None else None
    if declared is None:
        raise pc_cae.CaeConfigError(
            "'%s: %s:' names '%s:%s', and there is no such scene" % (config.label, pc_cae.SCENE, package, name)
        )
    parameters = declared.get("parameters") if isinstance(declared, dict) else None
    parameters = parameters if isinstance(parameters, dict) else {}
    values = {}
    if simulation.SUBJECT_PARAMETER in parameters:
        values[simulation.SUBJECT_PARAMETER] = "%s:%s" % (shape.project_name, shape.name)
        if simulation.SUBJECT_KIND_PARAMETER in parameters:
            values[simulation.SUBJECT_KIND_PARAMETER] = getattr(shape, "kind", None) or "part"
        if simulation.SUBJECT_OFFSET_PARAMETER in parameters and config.settings.get(cae_flow.OFFSET) is not None:
            values[simulation.SUBJECT_OFFSET_PARAMETER] = simulation.format_offset(config.settings[cae_flow.OFFSET])
    scene = ctx.get_scene("%s:%s" % (package, name), values or None)
    if scene is None:
        raise pc_cae.CaeConfigError("'%s: %s:' could not be made: %s:%s" % (config.label, pc_cae.SCENE, package, name))
    await scene.prepare_async()
    return scene


def _solids(node):
    """Every solid of a node, where it is in the frame the node is placed in."""
    if shape_envelope.KEY_BREP in node:
        yield node
        return
    for child in node.get(shape_envelope.KEY_ASSEMBLY) or ():
        yield from _solids(shape_envelope.placed(child, node.get(shape_envelope.KEY_LOCATION)))


def _is(shape: Shape, item: Shape) -> bool:
    return (getattr(item, "project_name", None), getattr(item, "name", None)) == (shape.project_name, shape.name)


async def _placed_async(ctx: Context, shape: Shape, config, scene: typing.Optional[Scene]) -> tuple:
    """Where the object is in its scene, and what else is there as a node of its own, or None."""
    offset = Location(config.settings.get(cae_flow.OFFSET) or [[0, 0, 0], [0, 0, 1], 0])
    if scene is None:
        return offset, None
    await scene.do_instantiate()
    mine = [child for child in scene.children if _is(shape, child.item)]
    others = [child for child in scene.children if child not in mine]
    if len(mine) > 1:
        raise pc_cae.CaeConfigError(
            "The scene '%s' holds the object %d times, and which of them '%s:' asks about is not said"
            % (config.settings[pc_cae.SCENE], len(mine), config.label)
        )
    if mine and mine[0].location is not None:
        if config.settings.get(cae_flow.OFFSET) is not None:
            from . import simulation

            taken = (scene.config.get("parameters") or {}).get(simulation.SUBJECT_OFFSET_PARAMETER)
            if taken is None:
                raise pc_cae.CaeConfigError(
                    "The scene '%s' says where the object is itself, so '%s: %s:' would say it twice"
                    % (config.settings[pc_cae.SCENE], config.label, cae_flow.OFFSET)
                )
        offset = Location(mine[0].location)
    beside = []
    for child in others:
        node = await child.item.get_wrapped(ctx)
        if node is None:
            raise pc_cae.CaeConfigError(
                "'%s' of the scene '%s' has no geometry for the stream to go around"
                % (child.name or child.item.name, config.settings[pc_cae.SCENE])
            )
        beside.append(shape_envelope.placed(node, child.location, name=child.name))
    return offset, ({shape_envelope.KEY_ASSEMBLY: beside, "name": SURROUNDINGS_KEY} if beside else None)


class Around:
    """One scenario of a flow around an object, made ready: see the module's docstring."""

    def __init__(self, shape, config):
        self.shape = shape
        self.config = config
        self.points = config.points()
        self.world: dict = {}
        self.placement = Location()
        self.surroundings: typing.Optional[dict] = None
        self.bodies: typing.Optional[list] = None
        # Where each of those is in the scene and what it is, as a simulation says it of its parts.
        self.parts: typing.Dict[str, dict] = {}
        self.ground: typing.Optional[str] = None
        self.streams: typing.List[cae_derived.Stream] = []
        self.references: typing.List[cae_derived.Reference] = []
        self.silhouettes: typing.List[dict] = []
        self.standing: typing.Optional[cae_derived.Standing] = None
        self.inertia: typing.Optional[list] = None
        self.scene = None
        self.stream: dict = {}
        # What of the object is not known, as sentences: what is not worked out for it.
        self.notes: typing.List[str] = []
        # Why each measurement PartCAD would have worked out was not, by its name: what a criterion that reads it is told.
        self.unknown: typing.Dict[str, str] = {}

    async def world_async(self, ctx: Context) -> "Around":
        """The world, the ground and the streams of it: all that is known without building anything.

        Raises:
            CaeConfigError: there is no stream, no medium, or a floor nobody says where is.
        """
        config = self.config
        self.scene = await scene_of_async(ctx, self.shape, config)
        self.world = config.world(ctx, self.shape.project_name, self.scene)
        medium = self.world[scene_world.MEDIUM_KEY]
        stream = config.stream
        if stream is None:
            if not medium.get(scene_world.VELOCITY):
                raise pc_cae.CaeConfigError(
                    "'%s:' asks what flows around the object, and says no '%s:', and neither does its medium move: "
                    "state how fast it goes, as 'stream: {speed: 20 m/s}'" % (config.label, cae_flow.STREAM)
                )
            stream = cae_flow.of_velocity(medium[scene_world.VELOCITY])
        # What it is asked in, whoever stated it: a sweep as it is written.
        self.stream = stream
        if medium.get("density") is None:
            raise pc_cae.CaeConfigError(
                "'%s:' asks what flows around the object, and its medium, '%s', states no 'density'"
                % (config.label, medium[scene_world.MATERIAL])
            )
        self.ground = config.settings.get(cae_flow.GROUND)
        if self.ground == cae_flow.NONE:
            self.world.pop(scene_world.GROUND_KEY, None)
            self.ground = None
        elif scene_world.GROUND_KEY in self.world:
            self.ground = self.ground or cae_flow.FIXED
        elif self.ground is not None:
            raise pc_cae.CaeConfigError(
                "'%s: %s: %s' asks for a floor, and %s: name a scene with a 'ground:'"
                % (
                    config.label,
                    cae_flow.GROUND,
                    self.ground,
                    "it names no scene" if self.scene is None else "its scene states none",
                )
            )
        if medium.get(scene_world.PROFILE):
            if scene_world.GROUND_KEY not in self.world:
                raise pc_cae.CaeConfigError("'%s:': %s" % (config.label, scene_world.NO_GROUND))
            if self.ground == cae_flow.MOVING:
                raise pc_cae.CaeConfigError(
                    "'%s:' is asked over a floor that goes with the stream, and its medium has a 'profile', which is "
                    "what a floor that stands still makes of a wind: state one of them" % config.label
                )
        up = cae_derived.up_of(self.world)
        self.streams = [
            cae_flow.resolved(point.stream or stream, up, float(medium["density"])) for _n, _p, point in self.points
        ]
        for each in self.streams:
            try:
                cae_derived.axes_of(each.direction, up)
            except ValueError as e:
                raise pc_cae.CaeConfigError("'%s: %s:': %s" % (config.label, cae_flow.STREAM, e)) from e
        return self

    async def prepare_async(self, ctx: Context) -> "Around":
        """And the rest: the object where it is, what is beside it, and what it is to the stream and the ground."""
        from . import measure, subject_facts

        if not self.streams:
            await self.world_async(ctx)
        self.placement, self.surroundings = await _placed_async(ctx, self.shape, self.config, self.scene)
        up = self.streams[0].up
        ground = (self.world.get(scene_world.GROUND_KEY) or {}).get(scene_world.HEIGHT)
        node = await self.shape.get_wrapped(ctx)
        if node is None:
            raise pc_cae.CaeConfigError("Cannot analyse '%s': it has no geometry" % self.shape.name)
        solids = list(_solids(self.place(node)))
        # The object's own length is along the level stream: tilted, a tall one is longer than it is.
        first = self.points[0][2].stream or self.stream
        level = cae_derived.turned(first[cae_flow.DIRECTION], up, first[cae_flow.YAW])
        directions = [stream.direction for stream in self.streams]
        measured = await measure.silhouettes(ctx, solids, directions + [level], up, ground)
        *self.silhouettes, along = measured["silhouettes"]
        if getattr(self.shape, "kind", None) == "assembly":
            await self.shape.do_instantiate()
            self.bodies = [child.name or child.item.name for child in self.shape.children]
            self.parts = {
                name: {
                    "part": "%s:%s" % (child.item.project_name, child.item.name),
                    "placement": (self.placement * (child.location or Location())).as_packed(),
                }
                for name, child in zip(self.bodies, self.shape.children)
            }

        facts, unknown = await subject_facts.facts_async(
            ctx,
            self.shape,
            ("mass", "center_of_mass", "inertia"),
            placed=lambda point: list(self.placement.transform_point(point)),
        )
        center = facts.get("center_of_mass")
        self.inertia = self._turned(facts.get("inertia"))
        gravity = self.world.get(scene_world.GRAVITY_KEY)
        self.standing = cae_derived.Standing(
            facts.get("mass"),
            center,
            math.sqrt(sum(each**2 for each in gravity)) if gravity is not None else pc_cae.GRAVITY,
            measured.get("support") or (),
            await self._friction_async(ctx, [solids[index] for index in measured.get("touching") or ()]),
        )
        if self.ground is None:
            self._not_known(STANDS, "it stands on no ground, which is the scene's to say ('ground:')")
        elif "mass" in unknown:
            self._not_known(STANDS, "it takes the object's mass, and %s" % unknown["mass"])
            self.notes.append(
                "whether it stands where it is was not worked out, because its mass is not known: %s" % unknown["mass"]
            )
        point = await self._point_async(ctx, center)
        stated = self.config.settings.get(cae_flow.REFERENCE) or {}
        area = stated.get(cae_flow.AREA, cae_flow.FRONTAL)
        length = stated.get(cae_flow.LENGTH) or along["length"] * 1e-3
        self.references = [
            cae_derived.Reference(silhouette["area"] * 1e-6 if area == cae_flow.FRONTAL else area, length or 1.0, point)
            for silhouette in self.silhouettes
        ]
        return self

    def _not_known(self, kinds: typing.Sequence[str], why: str) -> None:
        """Say why no measurement whose name starts with one of 'kinds' was worked out; what was said first stays."""
        for name in cae_derived.NAMES:
            if name.startswith(tuple(kinds)):
                self.unknown.setdefault(name, why)

    async def _friction_async(self, ctx: Context, touching) -> typing.Optional[float]:
        """What the object grips the ground with: the lower of what it and the ground each say, and None unless both do.

        How well one thing grips another is a number of the two of them: what one
        of them is made of says nothing of it by itself. An assembly grips it with whatever of it is 'touching': the lowest of
        those, and nothing where one of them does not say, since it may be the
        one that lets go.
        """
        from . import physics

        if self.ground is None:
            return None
        own = None
        resolved = await physics.resolved_async(ctx, self.shape)
        if resolved is not None and resolved[0].get("friction") is not None:
            own = float(resolved[0]["friction"])
        elif getattr(self.shape, "kind", None) == "assembly":
            each = [
                next(iter(physics.physics_by_shape(ctx, {"solid": solid}).values()), {}).get("friction")
                for solid in touching
            ]
            stated = [float(one) for one in each if one is not None]
            if stated and len(stated) == len(each):
                own = min(stated)
        said = (self.world.get(scene_world.GROUND_KEY) or {}).get("friction")
        if own is None or said is None:
            silent = [
                who
                for who, value in (("what it stands on the ground with", own), ("the ground of its scene", said))
                if value is None
            ]
            why = "%s no friction (the 'mu' of a material)" % (
                silent[0] + " states" if len(silent) == 1 else "%s and %s state" % tuple(silent)
            )
            self.notes.append(
                "whether it slides was not worked out, because how it grips the ground is not known: " + why
            )
            self._not_known(("sliding_",), why)
            return None
        return min(own, float(said))

    async def _point_async(self, ctx: Context, center) -> list:
        """What the moments are about, in the scene's frame."""
        from . import shape_ports

        stated = (self.config.settings.get(cae_flow.REFERENCE) or {}).get(cae_flow.POINT)
        if isinstance(stated, str):
            for record in await shape_ports.ports_async(self.shape, ctx, deep=True):
                if record.name == stated:
                    return list(self.placement.transform_point(record.location.translation))
            raise pc_cae.CaeConfigError(
                "'%s: %s: %s:' names the port '%s', and the object has none of that name"
                % (self.config.label, cae_flow.REFERENCE, cae_flow.POINT, stated)
            )
        if stated is not None:
            return list(self.placement.transform_point(stated))
        if center is not None:
            return list(center)
        # No mass to be centred anywhere: the middle of what the stream meets.
        return list(self.silhouettes[0]["center"])

    def place(self, node: dict) -> dict:
        """A node of the object's, where the object is in the scene."""
        return shape_envelope.placed(node, self.placement)

    def placed_boundary(self, boundary: typing.List[dict]) -> typing.List[dict]:
        """The ports the conditions landed on, where they are in the scene."""
        moved = []
        for record in boundary:
            record = dict(record)
            record["location"] = (self.placement * Location(record["location"])).as_packed()
            if record.get("sketch") is not None:
                sketch = record["sketch"]
                sketch = sketch if isinstance(sketch, list) else [sketch]
                record["sketch"] = [shape_envelope.placed(each, self.placement) for each in sketch]
            if record.get(cae_flow.DISK) is not None and not record.get("sketch"):
                raise pc_cae.CaeConfigError(
                    "'%s: %s:' puts a rotor on '%s', whose port draws nothing: a rotor sweeps what the 'sketch' of its "
                    "port draws, a circle" % (self.config.label, cae_flow.DISK, record.get("interface_label"))
                )
            moved.append(record)
        return moved

    def reads(self) -> set:
        """What of 'cae.READS' an implementation has to say it reads, beyond what the section states ('AnalysisConfig.reads')."""
        found = {"surroundings"} if self.surroundings is not None else set()
        if (self.world.get(scene_world.MEDIUM_KEY) or {}).get(scene_world.PROFILE):
            found.add(scene_world.READS_PROFILE)
        return found

    def request(self, index: int) -> dict:
        """What one point is asked with, over what every analysis is (see the module's docstring)."""
        stream, reference = self.streams[index], self.references[index]
        world = dict(self.world)
        world[scene_world.MEDIUM_KEY] = {
            **world[scene_world.MEDIUM_KEY],
            scene_world.VELOCITY: [each * stream.speed for each in stream.direction],
        }
        said = {
            "world": world,
            STREAM_KEY: {"speed": stream.speed, "direction": list(stream.direction)},
            REFERENCE_KEY: {
                "area": reference.area,
                "length": reference.length,
                "point": [float(each) for each in reference.point],
            },
            SILHOUETTE_KEY: dict(self.silhouettes[index]),
        }
        if self.ground is not None:
            said[GROUND_KEY] = self.ground
        if self.bodies:
            said[BODIES_KEY] = list(self.bodies)
        if self.surroundings is not None:
            said[SURROUNDINGS_KEY] = self.surroundings
        return said

    def weighed(self) -> dict:
        """What the object weighs, in kg, where that is centred, in mm, and how it is spread, in kg*m^2: for whoever reads 'mass'.

        The last two in the scene's frame, the inertia about the centre of mass
        and as the three rows of its tensor. None for what is not known.
        """
        standing = self.standing
        return {
            "mass": standing.mass if standing is not None else None,
            "center_of_mass": standing.center if standing is not None else None,
            "inertia": self.inertia,
        }

    def _turned(self, inertia) -> typing.Optional[list]:
        """The tensor of inertia of the object as it stands in the scene, of the one in its own frame ('ixx', 'ixy', ...)."""
        if not inertia:
            return None
        own = [[float(inertia.get("i%s" % "".join(sorted(a + b)), 0.0)) for b in "xyz"] for a in "xyz"]
        # Each of the object's axes, in the scene.
        axes = [self.placement.rotate_vector([1.0 if k == at else 0.0 for k in range(3)]) for at in range(3)]
        return [
            [sum(axes[k][a] * own[k][m] * axes[m][b] for k in range(3) for m in range(3)) for b in range(3)]
            for a in range(3)
        ]

    def answered(self) -> dict:
        """What an answer says beside what was measured: what the moments are about, and where the object and each member are."""
        first = self.references[0]
        said: dict = {
            cae_flow.REFERENCE: {cae_flow.POINT: list(first.point), cae_flow.LENGTH: first.length * 1e3},
            # Where the object is in its scene, for whoever wants what was measured in the object's own frame.
            PLACEMENT_KEY: self.placement.as_packed(),
        }
        if self.parts:
            said[PARTS_KEY] = self.parts
        return said

    def finished(self, index: int, measured: dict) -> dict:
        """What one point came to: what was measured there, and what follows from it."""
        stream, reference, silhouette = self.streams[index], self.references[index], self.silhouettes[index]
        found = cae_derived.completed(measured, stream, reference)
        if stream.speed > 0.0:
            # A fluid that stands still comes from no side, and presses with nothing: neither is said of it.
            found.setdefault("frontal_area", silhouette["area"] * 1e-6)
        viscosity = self.world[scene_world.MEDIUM_KEY].get("viscosity")
        if viscosity and stream.speed > 0.0:
            found.setdefault("reynolds", stream.density * stream.speed * reference.length / viscosity)
        if silhouette["width"] > 0.0 and stream.speed > 0.0:
            shedding = cae_derived.shedding(stream, silhouette["width"] * 1e-3)
            found.setdefault("strouhal_frequency", shedding * self._part_of_speed(silhouette["center"][2]))
        if self.ground is not None and self.standing is not None:
            # Over whatever it said of the same: one answer for every implementation.
            found.update(cae_derived.standing(found, stream, reference, self.standing))
        return found

    def _part_of_speed(self, z: float) -> float:
        """How much of the stream's speed the wind has at 'z', in mm: less near a ground its medium has a profile over."""
        profile = self.world[scene_world.MEDIUM_KEY].get(scene_world.PROFILE)
        ground = self.world.get(scene_world.GROUND_KEY) or {}
        return scene_world.part_of_speed(profile, z - ground.get(scene_world.HEIGHT, 0.0))

    def together(self, answers: typing.List[dict]) -> dict:
        """The measurements of a sweep: a list of each, in the order of its points, and what is of all of them.

        One that some point has no answer to is None there: no number is made up
        for it, and a criterion that reads it says so.
        """
        names = list(dict.fromkeys(name for answer in answers for name in answer))
        found: dict = {name: [answer.get(name) for answer in answers] for name in names}
        if cae_flow.swept(self.stream) == [cae_flow.PITCH]:
            about = [answer.get("moment") for answer in answers]
            turning = [
                None if moment is None else cae_derived.pitching(moment, stream)
                for moment, stream in zip(about, self.streams)
            ]
            level = cae_derived.turned(self.stream[cae_flow.DIRECTION], self.streams[0].up, self.stream[cae_flow.YAW])
            found.update(
                cae_derived.over_pitch(
                    [answer.get("lift") for answer in answers],
                    turning,
                    self.references[0],
                    level,
                    self.standing.center if self.standing is not None else None,
                )
            )
            found.update(cae_derived.lift_slope(found.get("cl") or [], self.stream[cae_flow.PITCH]))
        return found


def said_notes(around: Around, where: str) -> None:
    """Say what was not worked out for an object, once for its scenario: as a warning where its criteria turn on it."""
    asked = re.search(r"\b(%s)" % "|".join(STANDS), str(around.config.validation or ""))
    for note in around.notes:
        (pc_logging.warning if asked else pc_logging.info)("%s: %s" % (where, note))
