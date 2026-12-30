#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a scene is seen: what it stands against, and what lights it.

A scene says where things are (see 'partcad.scene') and what its world is like
(see 'partcad.scene_world'). It may also say how it looks, which an assembly
cannot: a workcell is seen against the wall of a factory and lit by the lamps
over its bench, and a picture of it is a picture of that, where a product is
shown against whatever the person looking at it is looking from.

    background  the colour the scene is seen against: any CSS colour
                ('#20232A', 'rgb(32 35 42)', 'slategray'), a colour PartCAD
                catalogues (':wall-white', '//pub/std/...:ral-9010'), or
                [red, green, blue] from 0 to 1, the way SDFormat's
                '<background>' and MuJoCo's 'rgb1' write one. Opaque: what
                would show through it is not the scene's to say.
    lighting    what lights it:
        studio    how strongly PartCAD's own lights light it: the rig the 3D
                  view has always been lit with, a room's light, a spot, point
                  lights and a sky over the model, placed from its size. 1 is
                  as it always was, 0 is off (or 'true' and 'false'), and
                  anything else scales every one of them.
        ambient   light falling on every face from everywhere alike, as a
                  colour: a face of colour C under '#808080' alone is drawn as
                  C seen in that grey. SDFormat's '<ambient>'.
        lights    lights of the scene's own, each one of
                    directional  from infinitely far, along 'direction';
                    point        from 'position', every way;
                    spot         from 'position', along 'direction', in a cone
                                 'angle' degrees from its axis to its edge,
                                 fading over the outer 'penumbra' of it.
                  with a 'color' and an 'intensity': 1 draws a face turned
                  squarely to the light in its own colour, as SDFormat's and
                  MuJoCo's lights of a full 'diffuse' do. 'range' (mm) is how
                  far a point or a spot light reaches. A light does not dim
                  with distance before that, as neither engine's does by
                  default and as PartCAD's own do not: a scene is drawn at
                  every scale, and a light that faded as the square of the
                  distance would light a 10 mm part and a 10 m hall alike in
                  no way anybody declares.

Positions are millimetres and directions vectors, in the scene's own frame (Z
up), as every placement in a scene is; angles are degrees. The names are the
ones the two engines PartCAD simulates in already use, so that a world read from
one carries over: SDFormat's '<scene>' ('ambient', 'background') and '<light>'
('type' point, directional or spot, 'diffuse', 'intensity', 'direction',
'attenuation/range', 'spot/outer_angle' and 'falloff'); MuJoCo's '<light>'
('type', 'pos', 'dir', 'diffuse', 'range', 'cutoff') and its headlight
('visual/headlight active'), which is what 'studio' is here.

**PartCAD's defaults.** What a scene leaves unsaid, and how everything that is
not a scene is seen, are the constants below: the 3D view as it has always
looked in the PartCAD IDE, against the editor's own background there, '#1F1F1F'
(the "Dark Modern" theme VSCodium opens in, and what a video is drawn against
already), lit by the studio alone. 'ide/vscode/src/webview/look.ts' is the
webview's copy of them, and a test holds the two together.

**Who else says.** A user says it for everything, once, in the configuration's
'look' section, written as a scene's look is but placing no lights
('configured()'); a scene that states a field states it over that. Nearer
still, the IDE's settings ('partcad.viewer.*') stand over the configuration in
the 3D view, and a file type's own 'background' and 'lighting' - a package's
'render:', a shape's, '--background' - over everything in a render. So a
shaded picture and the 3D view draw one object one way unless somebody said
otherwise for one of them.

A file PartCAD renders is drawn on that background and lit by that lighting
where it is a shaded picture or a video, whose file type says 'look: true'
(see 'output.LOOK_KEY'), as 'raster_scene.Lighting' lights it: the studio's
rig scaled, the ambient colour beside it and the scene's lights in their
colours, as 'applyLook' in 'scene.ts' does. What is left unsaid is the file
type's own default: white behind a picture, '#1F1F1F' behind a video. A
drawing of lines keeps its paper, and is lit by nothing.

Like 'gravity' and 'medium', none of it is what anything is made of: it is in
'shape._NON_GEOMETRIC_CONFIG_KEYS', so lighting a scene otherwise rebuilds
nothing.
"""

from __future__ import annotations

import math
import os
import sys
import typing

# The wrappers directory is on the path for anything that imports 'partcad'
# (see 'shape.py'); said again so that this module stands on its own.
_WRAPPERS = os.path.join(os.path.dirname(__file__), "wrappers")
if _WRAPPERS not in sys.path:
    sys.path.append(_WRAPPERS)
import css_color  # noqa: E402  # pyright: ignore[reportMissingImports] -- found on the sys.path set above

if typing.TYPE_CHECKING:
    from .context import Context

# The keys of a scene's declaration, and of its 'lighting'.
BACKGROUND_KEY = "background"
LIGHTING_KEY = "lighting"
STUDIO_KEY = "studio"
AMBIENT_KEY = "ambient"
LIGHTS_KEY = "lights"
# What a scene's look is declared under: each stated whole, or not at all.
LOOK_KEYS = (BACKGROUND_KEY, LIGHTING_KEY)

# The kinds of light a scene may place.
LIGHT_TYPES = ("directional", "point", "spot")

# PartCAD's defaults: what a scene that says nothing looks like, and how a part,
# a sketch or an assembly is seen. Their twin is 'DEFAULT_LOOK' in
# 'ide/vscode/src/webview/look.ts'.
DEFAULT_BACKGROUND = "#1F1F1F"
DEFAULT_STUDIO = 1.0
DEFAULT_AMBIENT = "#000000"

# What a light says when it says no more.
DEFAULT_LIGHT_TYPE = "point"
DEFAULT_LIGHT_COLOR = "#FFFFFF"
DEFAULT_LIGHT_INTENSITY = 1.0
# Straight down, as both engines' lights shine unless told otherwise.
DEFAULT_LIGHT_DIRECTION = (0.0, 0.0, -1.0)
# MuJoCo's 'cutoff', and a spot with a hard edge, as SDFormat's 'falloff' of 0.
DEFAULT_SPOT_ANGLE = 45.0
DEFAULT_SPOT_PENUMBRA = 0.0

# What each kind of light may say beside 'type', 'color' and 'intensity'.
_LIGHT_KEYS = {
    "directional": ("direction",),
    "point": ("position", "range"),
    "spot": ("position", "direction", "range", "angle", "penumbra"),
}


class LookError(ValueError):
    """A scene whose background or lighting cannot be made sense of.

    Raised rather than drawn with a default, as 'scene_world.WorldError' is: a
    scene that said it was lit by one lamp, drawn under the studio's, is a
    picture of something else that looks like an answer.
    """


def defaults() -> dict:
    """PartCAD's look, as 'facts()' says one: what a scene stating nothing is seen as."""
    return {
        BACKGROUND_KEY: DEFAULT_BACKGROUND,
        LIGHTING_KEY: {STUDIO_KEY: DEFAULT_STUDIO, AMBIENT_KEY: DEFAULT_AMBIENT, LIGHTS_KEY: []},
    }


def color_of(
    value, what: str, where: str, ctx: typing.Optional[Context] = None, project_name: typing.Optional[str] = None
) -> str:
    """'value' as '#RRGGBB': a CSS colour, a catalogued colour's display, or [r, g, b] from 0 to 1.

    'what' names the field in a message. A colour declaration is looked up only
    given 'ctx', relative to 'project_name', the way a part's colour is.

    Raises:
        LookError: it is none of those, or it is not opaque.
    """
    rgba = None
    if isinstance(value, (list, tuple)):
        if len(value) not in (3, 4) or any(
            isinstance(channel, bool) or not isinstance(channel, (int, float)) or not 0 <= channel <= 1
            for channel in value
        ):
            raise LookError(
                "%s: '%s' as a list is [red, green, blue] from 0 to 1, such as [0.7, 0.7, 0.7]; got %r"
                % (where, what, value)
            )
        alpha = float(value[3]) if len(value) == 4 else 1.0
        # Half up, rather than Python's half to even: 0.7 is '#B3B3B3' as it is everywhere else.
        rgba = tuple(int(math.floor(float(channel) * 255 + 0.5)) for channel in value[:3]) + (alpha,)
    elif isinstance(value, str) and value.strip():
        rgba = css_color.parse(value)
        if rgba is None and ctx is not None:
            from . import cmf as pc_cmf

            declaration = pc_cmf.lookup(ctx, "color", value.strip(), project_name or "", quiet=True)
            if declaration is not None:
                rgba = pc_cmf.display(ctx, declaration)
                if rgba is None:
                    raise LookError(
                        "%s: '%s' names the colour '%s', which says nothing about how it looks (no 'display')"
                        % (where, what, value)
                    )
        if rgba is None:
            raise LookError(
                "%s: '%s' is a colour - '#20232A', 'slategray', a colour declaration such as ':wall', "
                "or [red, green, blue] from 0 to 1 - and %r is none" % (where, what, value)
            )
    else:
        raise LookError("%s: '%s' is a colour, such as '#20232A'; got %r" % (where, what, value))
    if rgba[3] < 1.0:
        raise LookError(
            "%s: '%s' is opaque: %r lets through what is behind it, and what that is is not the scene's to say"
            % (where, what, value)
        )
    return css_color.to_hex(rgba[:3] + (1.0,))


def _number(value, what: str, where: str, low: float = 0.0, high: typing.Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise LookError("%s: '%s' is a number; got %r" % (where, what, value))
    if value < low or (high is not None and value > high):
        bound = "from %g to %g" % (low, high) if high is not None else "%g or more" % low
        raise LookError("%s: '%s' is %s; got %r" % (where, what, bound, value))
    return float(value)


def _vector(value, what: str, where: str, nonzero: bool = False) -> typing.List[float]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)) or len(value) != 3:
        raise LookError("%s: '%s' is [x, y, z]; got %r" % (where, what, value))
    vector = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)) or not math.isfinite(component):
            raise LookError("%s: '%s' is [x, y, z] of numbers; %r is not one" % (where, what, component))
        vector.append(float(component))
    if nonzero:
        length = math.sqrt(sum(component * component for component in vector))
        if length == 0:
            raise LookError("%s: '%s' is the way a light shines, and [0, 0, 0] is no way" % (where, what))
        vector = [component / length for component in vector]
    return vector


def background_of(
    config: dict, where: str, ctx: typing.Optional[Context] = None, project_name=None
) -> typing.Optional[str]:
    """The colour a scene's declaration says it is seen against, as '#RRGGBB', or None.

    Raises:
        LookError: 'background' is there and is not an opaque colour.
    """
    config = config or {}
    if BACKGROUND_KEY not in config:
        return None
    return color_of(config[BACKGROUND_KEY], BACKGROUND_KEY, where, ctx, project_name)


def _light(index: int, value, where: str, ctx: typing.Optional[Context], project_name) -> dict:
    """One entry of 'lights', with what it leaves unsaid filled in."""
    named = "%s: 'lights' entry %d" % (where, index + 1)
    if not isinstance(value, dict):
        raise LookError("%s is a mapping with a 'type' (%s); got %r" % (named, ", ".join(LIGHT_TYPES), value))
    kind = value.get("type", DEFAULT_LIGHT_TYPE)
    if kind not in LIGHT_TYPES:
        raise LookError("%s: 'type' is one of %s; got %r" % (named, ", ".join(LIGHT_TYPES), kind))
    allowed = ("type", "color", "intensity") + _LIGHT_KEYS[kind]
    unknown = sorted(str(key) for key in value if key not in allowed)
    if unknown:
        if kind == "directional" and "position" in unknown:
            raise LookError(
                "%s is a directional light, which shines from infinitely far along its 'direction' and has no "
                "'position'; a light from a place is a 'point' or a 'spot'" % named
            )
        raise LookError("%s: a %s light takes %s, not %s" % (named, kind, ", ".join(allowed), ", ".join(unknown)))
    light = {
        "type": kind,
        "color": color_of(value.get("color", DEFAULT_LIGHT_COLOR), "color", named, ctx, project_name),
        "intensity": _number(value.get("intensity", DEFAULT_LIGHT_INTENSITY), "intensity", named),
    }
    if kind in ("point", "spot"):
        if "position" not in value:
            raise LookError("%s: a %s light shines from a 'position', [x, y, z] in mm" % (named, kind))
        light["position"] = _vector(value["position"], "position", named)
        if "range" in value:
            light["range"] = _number(value["range"], "range", named)
            if light["range"] <= 0:
                raise LookError(
                    "%s: 'range' is how far it reaches, in mm, and %r reaches nothing" % (named, value["range"])
                )
    if kind in ("directional", "spot"):
        light["direction"] = _vector(value.get("direction", DEFAULT_LIGHT_DIRECTION), "direction", named, True)
    if kind == "spot":
        light["angle"] = _number(value.get("angle", DEFAULT_SPOT_ANGLE), "angle", named, 0.0, 90.0)
        if light["angle"] <= 0:
            raise LookError("%s: 'angle' is the cone's, from its axis to its edge, and 0 lights nothing" % named)
        light["penumbra"] = _number(value.get("penumbra", DEFAULT_SPOT_PENUMBRA), "penumbra", named, 0.0, 1.0)
    return light


def lighting_of(config: dict, where: str, ctx=None, project_name=None) -> typing.Optional[dict]:
    """What a scene's declaration says lights it, or None.

    Only what it says: '{"studio": 0.5}' for a scene that only dims the studio,
    so that whatever it leaves unsaid is the viewer's to fill in (see
    'defaults()'). Each light is filled in whole, since a light is all the
    scene's.

    Raises:
        LookError: 'lighting' is there and says something that is not a lighting.
    """
    config = config or {}
    if LIGHTING_KEY not in config:
        return None
    value = config[LIGHTING_KEY]
    if not isinstance(value, dict):
        raise LookError("%s: 'lighting' is a mapping of 'studio', 'ambient' and 'lights'; got %r" % (where, value))
    unknown = sorted(str(key) for key in value if key not in (STUDIO_KEY, AMBIENT_KEY, LIGHTS_KEY))
    if unknown:
        raise LookError("%s: 'lighting' takes 'studio', 'ambient' and 'lights', not %s" % (where, ", ".join(unknown)))
    lighting = {}
    if STUDIO_KEY in value:
        studio = value[STUDIO_KEY]
        lighting[STUDIO_KEY] = float(studio) if isinstance(studio, bool) else _number(studio, "lighting: studio", where)
    if AMBIENT_KEY in value:
        lighting[AMBIENT_KEY] = color_of(value[AMBIENT_KEY], "lighting: ambient", where, ctx, project_name)
    if LIGHTS_KEY in value:
        lights = value[LIGHTS_KEY]
        if lights is None:
            lights = []
        if not isinstance(lights, (list, tuple)):
            raise LookError("%s: 'lighting: lights' is a list of lights; got %r" % (where, lights))
        lighting[LIGHTS_KEY] = [_light(index, light, where, ctx, project_name) for index, light in enumerate(lights)]
    return lighting


def facts(config: dict, where: str, ctx: typing.Optional[Context] = None, project_name=None) -> typing.Optional[dict]:
    """How a scene's declaration says it is seen, or None when it says nothing about it.

    '{"background": "#20232A", "lighting": {...}}', each key only when it is
    stated, colours resolved to '#RRGGBB' and lights filled in: what the IDE's
    3D view lays over its own settings and PartCAD's defaults, and what a render
    of the scene is drawn with.

    Raises:
        LookError: either is declared and cannot be made sense of.
    """
    look = {}
    background = background_of(config, where, ctx, project_name)
    if background is not None:
        look[BACKGROUND_KEY] = background
    lighting = lighting_of(config, where, ctx, project_name)
    if lighting is not None:
        look[LIGHTING_KEY] = lighting
    return look or None


def layered(inherited: typing.Optional[dict], own: typing.Optional[dict]) -> typing.Optional[dict]:
    """What a scene that refers to another is seen as: 'own' over 'inherited', key by key.

    Both are what 'facts()' answers. Key by key, as an enrich lays its own
    declaration over its source's (see 'adopt_source_config'): a reference that
    states 'lighting:' is lit as it says, and not partly as the scene it points
    at is.
    """
    look = {**(inherited or {}), **(own or {})}
    return look or None


def resolved(look: typing.Optional[dict]) -> dict:
    """'look' (what 'facts()' answers, or None) with what it leaves unsaid taken from PartCAD's defaults."""
    result = defaults()
    look = look or {}
    if BACKGROUND_KEY in look:
        result[BACKGROUND_KEY] = look[BACKGROUND_KEY]
    result[LIGHTING_KEY].update(look.get(LIGHTING_KEY) or {})
    return result


def words(look: dict) -> typing.Dict[str, str]:
    """What 'pc info' says of a scene's look: a line for its background, one for its lighting."""
    info = {}
    if BACKGROUND_KEY in look:
        info["Background"] = look[BACKGROUND_KEY]
    lighting = look.get(LIGHTING_KEY)
    if lighting is not None:
        parts = []
        if STUDIO_KEY in lighting:
            studio = lighting[STUDIO_KEY]
            parts.append("no studio lights" if studio == 0 else "the studio lights at %g" % studio)
        if AMBIENT_KEY in lighting:
            parts.append("%s ambient light" % lighting[AMBIENT_KEY])
        for light in lighting.get(LIGHTS_KEY, []):
            parts.append("a %s %s light of %g" % (light["color"], light["type"], light["intensity"]))
        info["Lighting"] = "; ".join(parts) if parts else "as PartCAD's"
    return info


def beneath(look: typing.Optional[dict], below: typing.Optional[dict]) -> typing.Optional[dict]:
    """'look' over 'below', field by field down into 'lighting': how a nearer look is laid over a farther one.

    Both are what 'facts()' answers. Unlike 'layered', which a scene referring
    to another uses, a 'lighting' that says only 'studio' keeps 'below''s
    'ambient': a scene and the configuration are two people's words about one
    picture, and the 3D view lays a scene over its settings the same way
    ('resolveLook' in 'look.ts').
    """
    look = look or {}
    below = below or {}
    result = {}
    background = look.get(BACKGROUND_KEY, below.get(BACKGROUND_KEY))
    if background is not None:
        result[BACKGROUND_KEY] = background
    if LIGHTING_KEY in look or LIGHTING_KEY in below:
        result[LIGHTING_KEY] = {**(below.get(LIGHTING_KEY) or {}), **(look.get(LIGHTING_KEY) or {})}
    return result or None


# What the configuration's 'look' is called where it is wrong.
CONFIGURED_WHERE = "the configuration's 'look'"

# What has been said about the configuration's 'look' already: it is read for
# every show and every render, and a mistake in it is one mistake.
_said = set()


def _configured_value(key: str, value):
    """A field of the configuration's 'look', as a scene would write it: the text of a variable read as YAML reads it."""
    if key == STUDIO_KEY and isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "false"):
            return text == "true"
        try:
            return float(text)
        except ValueError:
            return value
    return value


def configured(user_config) -> typing.Optional[dict]:
    """What this machine's configuration says things are seen as ('look' in it), as 'facts()' says it, or None.

    The farthest layer but PartCAD's own: a scene's look stands over it, and so
    does a file type's 'background' or 'lighting' in a render and the 3D view's
    settings in the IDE. It applies to everything, so it places no lights: a
    light is somewhere in a scene's frame, and the configuration has no frame.

    A field that cannot be made sense of is said once, as a warning, and left
    to PartCAD, as the 3D view leaves a setting it cannot read: the
    configuration is a preference about how things are shown, and a typo in it
    is no reason to refuse a picture of something else.
    """
    from . import logging as pc_logging

    section = getattr(user_config, "look", None)
    if section is None:
        return None

    def warn(message):
        if message not in _said:
            _said.add(message)
            pc_logging.warning("%s; PartCAD's own is used instead" % message)

    if not isinstance(section, dict):
        warn("%s is a mapping of 'background' and 'lighting', not %r" % (CONFIGURED_WHERE, section))
        return None
    look = {}
    for key in sorted(str(key) for key in section if key not in LOOK_KEYS):
        warn("%s takes 'background' and 'lighting', not '%s'" % (CONFIGURED_WHERE, key))
    if section.get(BACKGROUND_KEY) is not None:
        try:
            look[BACKGROUND_KEY] = color_of(section[BACKGROUND_KEY], BACKGROUND_KEY, CONFIGURED_WHERE)
        except LookError as e:
            warn(str(e))
    lighting = section.get(LIGHTING_KEY)
    if lighting is not None and not isinstance(lighting, dict):
        warn("%s: 'lighting' is a mapping of 'studio' and 'ambient', not %r" % (CONFIGURED_WHERE, lighting))
    elif lighting:
        said = {}
        for key, value in lighting.items():
            if key == LIGHTS_KEY:
                warn(
                    "%s: 'lighting' places no 'lights': a light stands somewhere in a scene, and the "
                    "configuration is about everything; a scene's own 'lighting: lights:' place them" % CONFIGURED_WHERE
                )
                continue
            try:
                said.update(lighting_of({LIGHTING_KEY: {key: _configured_value(key, value)}}, CONFIGURED_WHERE) or {})
            except LookError as e:
                warn(str(e))
        if said:
            look[LIGHTING_KEY] = said
    return look or None
