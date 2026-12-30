#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A scene: where things are, without saying how they got there.

A scene is a placed arrangement of objects -- a workcell, a table with the
parts laid out on it, a simulation world. It is built exactly the way an
assembly is, out of the very same ASSY files, and every operation that works on
an assembly works on a scene: it renders, it exports, it has a bill of
materials, it can be inspected.

What separates the two is intent, and one rule follows from it. An assembly is
a *product*: it says what it is made of and, through the ``how:`` section of
each ``connect:``, how it is put together -- which is what the assembly
instruction book is generated from. A scene only states an end state. Nothing
in it was assembled, so there is nothing to say about the assembling, and
``how:`` is rejected rather than ignored (see 'SceneFactoryAssy'). The
``connect:``/``connectPorts:`` sections themselves stay: placing a robot's
gripper against the fixture it holds is a statement about where things are, and
saying it with the ports the two objects declare is better than saying it with
coordinates somebody worked out by hand.

Because it is an 'Assembly', a scene is also a legal child of one -- an
assembly may appear in a scene, which is the usual direction, and nothing
stops a scene from being reused inside another scene.

A scene is also a *world*, which an assembly is not: it may state the gravity
in it and the fluid it is filled with (``gravity:``, ``medium:``), and a
simulation of it is a simulation under that gravity, through that fluid; and
where that fluid ends and where the floor is (``surface:``, ``ground:``). Each
is optional and each default is what a scene has always meant -- Earth's
gravity as the engine states it, vacuum, and nothing there that is not in the
scene. See 'partcad.scene_world' for the units and why they are those.

And a scene is something *seen*, which an assembly is not either: it may say
what it stands against and what lights it (``background:``, ``lighting:``), and
the 3D view and every picture of it are drawn so. See 'partcad.scene_look' for
the keys and the defaults a scene that says nothing is seen with.
"""

import math
import typing

from . import scene_look, scene_world, telemetry
from .assembly import Assembly

if typing.TYPE_CHECKING:
    from .context import Context


def _without(config: typing.Optional[dict], keys: typing.Collection[str]) -> dict:
    """'config' less 'keys'."""
    return {key: value for key, value in (config or {}).items() if key not in keys}


@telemetry.instrument()
class Scene(Assembly):
    path: typing.Optional[str] = None
    # Set by the factory of a scene that refers to another - an alias, an
    # enrich - to what 'look_facts()' asks of it: the scene it points at, or
    # None, and what it declares itself (see 'scene_factory.SceneReference').
    look_reference: typing.Optional[typing.Callable[[], tuple]] = None

    def __init__(self, project_name: str, config: typing.Optional[dict] = None):
        # A fresh dictionary rather than a shared default: 'ShapeConfiguration'
        # writes a generated name into whatever it is handed, so one default
        # dictionary would be one name for every scene that was built without a
        # configuration.
        super().__init__(project_name, {} if config is None else config)
        # What every consumer branches on: the shape cache keys on it, the
        # renderer maps it to the 'scenes' section, and the viewer labels the
        # object with it.
        self.kind = "scene"

    def _where(self) -> str:
        return "%s:%s" % (self.project_name, self.name)

    @property
    def gravity(self) -> typing.Optional[list]:
        """The gravity this scene states, as [x, y, z] in m/s^2, or None if it states none.

        None rather than a number when nothing was stated, and that is the
        default rather than a gap: it leaves gravity to the engine, whose own
        default is Earth's along -Z, which is what every scene was simulated
        under before a scene could say anything else.

        Read from the configuration as it stands, which for an enrich or an
        alias is what it resolved to (see 'adopt_source_config'), so a scene
        that only re-states another's gravity reads the same way.

        Raises:
            scene_world.WorldError: what is declared is not three numbers.
        """
        return scene_world.gravity_of(self.config, self._where())

    def medium_reference(self) -> typing.Optional[str]:
        """The material this scene says it is filled with, as written, or None (vacuum)."""
        return scene_world.medium_reference_of(self.config, self._where())

    def world_references(self) -> dict:
        """The materials this scene's world names, as written, by what each is: 'medium', 'surface', 'ground'."""
        where = self._where()
        surface, ground = scene_world.surface_of(self.config, where), scene_world.ground_of(self.config, where)
        named = {
            "medium": self.medium_reference(),
            "surface": surface and surface[scene_world.ABOVE],
            "ground": ground and ground[scene_world.MATERIAL],
        }
        return {what: reference for what, reference in named.items() if reference is not None}

    def get_medium(self, ctx: "Context"):
        """The material this scene is filled with, or None for vacuum.

        Resolved against this scene's own package, exactly as a part's material
        is (see 'Shape.get_material()'): ':water' is "the 'water' this package
        catalogues".

        Raises:
            scene_world.WorldError: it names a material nothing answers to.
        """
        reference = self.medium_reference()
        if reference is None:
            return None
        return scene_world.resolve_medium(ctx, self.project_name, reference, self._where())

    def world_facts(self, ctx: "Context") -> typing.Optional[dict]:
        """What an exporter is handed about this scene's world, or None if it states nothing.

        See 'scene_world.facts()' for the shape of it, and 'output.WORLD_KEY'
        for when it is handed over at all.
        """
        return scene_world.facts(ctx, self.project_name, self.config, self._where())

    def look_facts(self, ctx: "Context", leave: typing.Collection[str] = ()) -> typing.Optional[dict]:
        """How this scene says it is seen, or None if it says nothing about it.

        See 'scene_look.facts()' for the shape of it. Colours a scene names by
        reference are resolved against its own package, as its medium is.

        A scene that refers to another - an alias, an enrich - is seen as that
        one is, under what it states itself (see 'scene_look.layered()'): the
        one it points at answers for its own declaration, so a colour it names
        by reference is the one its own package catalogues, whichever package
        the reference is in. It is asked only for what the reference leaves
        unsaid: what the reference replaces is not its look, and a colour there
        that nothing answers to is no reason to refuse the reference's own.

        'leave' names the keys a reference to this scene states itself, which
        are left out of the answer and so never resolved.

        Raises:
            scene_look.LookError: what is declared cannot be made sense of.
        """
        where = self._where()
        if self.look_reference is None:
            return scene_look.facts(_without(self.config, leave), where, ctx, self.project_name)
        source, declaration = self.look_reference()
        declaration = _without(declaration, leave)
        own = scene_look.facts(declaration, where, ctx, self.project_name)
        replaced = set(leave) | {key for key in scene_look.LOOK_KEYS if key in declaration}
        inherited = source.look_facts(ctx, leave=replaced) if source is not None else None
        return scene_look.layered(inherited, own)

    def _levels_info(self, ctx: "Context") -> dict:
        """What 'pc info' says of this scene's free surface and its ground, each only where it states one."""
        info = {}
        surface = scene_world.surface_of(self.config, self._where())
        ground = scene_world.ground_of(self.config, self._where())
        for label, stated, key, made_of, bare in (
            ("Surface", surface, scene_world.ABOVE, "Above", "a vacuum"),
            ("Ground", ground, scene_world.MATERIAL, "Material", None),
        ):
            if stated is None:
                continue
            info[label] = {"Height": "%g mm" % stated[scene_world.HEIGHT]}
            if stated[key] is not None:
                found = scene_world.resolve_medium(ctx, self.project_name, stated[key], self._where(), "it names")
                info[label][made_of] = found.material_info()
            elif bare is not None:
                info[label][made_of] = bare
        return info

    def shape_info(self, ctx: "Context"):
        """'pc info' of an assembly, plus the world - its gravity, medium, surface and ground - and how it is seen.

        Reported as the facts the simulation will use rather than as the
        declaration, which is printed beside this already: the question somebody
        running 'pc info' on an underwater scene is asking is what density the
        water was taken to be, and which package said so. Its background and
        lighting are said as they resolved, colours named by reference as the
        colour they are drawn in. Nothing is added for a scene that states none
        of it, which is most of them.
        """
        info = super().shape_info(ctx)
        try:
            gravity = self.gravity
            if gravity is not None:
                info["Gravity"] = "%s m/s^2" % ", ".join("%g" % component for component in gravity)
            reference = self.medium_reference()
            if reference is not None:
                medium = self.get_medium(ctx)
                assert medium is not None
                info["Medium"] = medium.material_info()
                stated = scene_world.medium_of(self.config, self._where()) or {}
                velocity, profile = stated.get(scene_world.VELOCITY), stated.get(scene_world.PROFILE)
                if velocity is not None and any(velocity):
                    info["Medium"]["Velocity"] = "%s m/s (%g m/s)" % (
                        ", ".join("%g" % component for component in velocity),
                        math.sqrt(sum(component * component for component in velocity)),
                    )
                if profile is not None:
                    info["Medium"]["Profile"] = "as stated %g m over the ground, %s%s" % (
                        profile[scene_world.HEIGHT] * 1e-3,
                        (
                            "a roughness length of %g mm" % profile[scene_world.ROUGHNESS]
                            if scene_world.ROUGHNESS in profile
                            else "a power law of %g" % profile[scene_world.EXPONENT]
                        ),
                        (
                            ", and no slower under %g m" % (profile[scene_world.MINIMUM] * 1e-3)
                            if profile[scene_world.MINIMUM]
                            else ""
                        ),
                    )
            info.update(self._levels_info(ctx))
        except scene_world.WorldError as e:
            # Reported in the answer rather than raised out of it: 'pc info' is
            # how somebody finds out what is wrong with the declaration.
            info.setdefault("Errors", []).append(str(e))
        try:
            info.update(scene_look.words(self.look_facts(ctx) or {}))
        except scene_look.LookError as e:
            info.setdefault("Errors", []).append(str(e))
        return info
