#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The tools, resources, prompts and instructions `pc mcp` serves.

Every tool is a thin wrapper over one daemon method, named beside it, with the
parameters `pc` sends for the same command -- so a tool and the command it
mirrors cannot come to mean different things, and anything a tool does not
cover is one ``execute`` away. What a wrapper adds is a schema, honest
annotations, and a result an agent can read: the daemon's answer, the log it
wrote meanwhile, and an image instead of base64 wherever there is one.
"""

import base64
import json
import logging
import os
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

import anyio
import anyio.from_thread
import anyio.to_thread
import yaml
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.prompts.base import Prompt
from mcp_types import CallToolResult, ImageContent
from mcp_types import PromptArgument as MCPPromptArgument
from mcp_types import TextContent, ToolAnnotations
from pydantic import Field

from partcad_client import __version__, issues
from partcad_utils import (
    agent_skills,
    app_image,
    assy_filter,
    cae_kinds,
    comments,
    exported_names,
    framing,
    git_identity,
)
from partcad_utils import impl_params as impl_params_mod
from partcad_utils import (
    option_values,
    parameters,
    part_kinds,
    quotes,
    shops,
)

from .bridge import Bridge, CallFailed, Outcome
from .sandbox import OutsideScope, PathScope

# What each tool may do, said as the MCP hints say it. Every tool that loads a
# package is open-world: loading one fetches the packages it imports, from git
# or from a registry, the first time it is asked for.
_READS = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
_LOCAL = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_WRITES = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=True)

# The two tools of each subject, by the verb each writes: its name, what it writes, and what it does with a type
# - for saying, of a type asked of the wrong one, which tool it is (review Q11 of stage 8 part A).
_DESIGN_TOOLS = {
    "export": ("design_export", "writes the object as data", "exports"),
    "render": ("design_render", "draws the object for a person", "draws"),
}
_CAE_TOOLS = {
    "export": ("cae_export", "exports what a run kept", "exports"),
    "render": ("cae_render", "draws a run's result", "draws"),
}
_SIM_TOOLS = {
    "export": ("qual_sim_export", "exports what a run kept", "exports"),
    "render": ("qual_sim_render", "draws a run", "draws"),
}
# Logging in writes the credentials it was given into the user's PartCAD
# configuration, which it is for; the same ones again change nothing.
_LOGS_IN = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
_ANYTHING = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=True)
# Adds to a package and takes nothing away: every call is one more comment.
_APPENDS = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
_RECORDS = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

# Daemon methods `execute` refuses, and why. Each would act on something that
# is not the agent's: the daemon every other client of this workspace shares,
# the user's own configuration, or this server's connection.
_REFUSED = {
    "daemon.reset": "it drops the daemon's state for every client of this workspace; ask the user to run "
    "`pc daemon reset`",
    "daemon.set.telemetry": "it changes the user's own configuration; ask the user to run `pc daemon set telemetry`",
    "daemon.stop": "it stops the daemon every client of this workspace shares; ask the user to run `pc daemon stop`",
    "daemon.restart": "it restarts the daemon every client of this workspace shares, or the server everybody on it does; "
    "ask the user to run `pc daemon restart`",
    "daemon.settings": "it restarts the daemon with other settings, under every client of this workspace",
    "daemon.debug": "it is the editor extension's question to a daemon it is debugging",
    "log.mode": "it changes how the daemon writes to this server's own connection",
    "context.create": "this server creates the workspace's context itself, before every call",
}

# Methods that work without a package context. Asking for one first would make
# them fail in a directory that is not a package yet -- which is exactly where
# `version` and `list_methods` are most likely to be asked.
_CONTEXT_FREE = {
    "rpc.discover",
    "version",
    "adhoc.convert",
    "adhoc.render",
    "cae.defaults",
    "daemon.status",
    "daemon.status.config",
    "daemon.status.env",
    "healthcheck",
}

# The parameters of a daemon request that name a file or a directory on this
# machine, which `execute` checks against the scope and hands on absolute.
_PATH_PARAMS = ("path", "output_dir", "source", "input_filename", "output_filename", "url", "attachments")


# The daemon methods that work with the user's shop -- their Build vs Buy
# choices and their tools -- which is sent with them as `pc` sends it, whichever
# tool asks ('call'): it is kept on this machine, where the daemon does not look,
# and without it a method answers for the defaults, and of a printed part as it is
# declared.
_TAKES_WORKSHOP = {
    "assembly.guide",
    "bom",
    "cae.analyze",
    "cae.export",
    "cae.render",
    "cam.route",
    "cam.settings",
    "inspect.object",
    "manufacturing.plan",
    "qual.report",
    "qual.run",
    "qual.sim.export",
    "qual.sim.render",
    "qual.simulate",
    "supply.find",
    "supply.quote",
    "supply.quote.cart",
}

# Those that are about one object, and take its choices alone as 'choices' too.
# The others do not read that key.
_READS_ONE_OBJECTS_CHOICES = {"assembly.guide", "bom", "manufacturing.plan", "supply.quote"}


def _with_workshop(method: str, request: dict) -> dict:
    """``request`` with this machine's shop, for a method that works with it and was not given it."""
    if method not in _TAKES_WORKSHOP or ("tools" in request and "bvb" in request):
        return request
    try:
        shop = shops.workshop()
    except shops.ShopError as e:
        raise CallFailed(str(e), Outcome(method)) from e
    if method in _READS_ONE_OBJECTS_CHOICES and "choices" in request:
        shop.pop("bvb")
    return {**shop, **request}


# Those that ask suppliers for quotes, which the shop keeps: they go on from what is kept of
# each, and what becomes of them is kept (see 'partcad_utils.quotes').
_ASKS_FOR_QUOTES = {"supply.prices", "supply.quote", "supply.quote.cart"}
# And the one that is about a quote there is, which an agent names by its id.
_ASKS_AGAIN = "supply.quote.request"


def _with_quotes(method: str, request: dict, shop: str, workspace: str) -> dict:
    """``request`` with the quotes 'shop' keeps, or with the one of them it is about, if that is of this workspace."""
    kept = quotes.load_quotes(shop)
    if method in _ASKS_FOR_QUOTES:
        return {"quotes": quotes.to_send(kept), **request}
    asked = request.get("quote")
    if isinstance(asked, dict) and asked.get("items"):
        return request
    named = asked.get("id") if isinstance(asked, dict) else asked
    quote = quotes.find_quote(kept, str(named or ""))
    quotes.asked_in(quote, workspace)
    return {**request, "quote": quotes.to_ask_again(quote)}


def _keep_quotes(request: dict, result: Any, shop: str, workspace: str) -> None:
    """Keep in 'shop' what became of the quotes, and leave out of the result what is the suppliers' alone."""
    records = result.pop("records", None) if isinstance(result, dict) else None
    if not records:
        return
    objects = request.get("objects") or []
    # The one there was, unless it was described and not named.
    asked = request.get("quote") or {}
    before = next((quote for quote in quotes.load_quotes(shop) if quote["id"] == asked.get("id")), None)
    if before:
        objects, workspace = before.get("objects") or [], before.get("workspace") or workspace
    elif request.get("object"):
        objects = ["%s:%s" % (request.get("package") or "", request["object"])]
    kept = quotes.keep(records, shop, workspace, objects)
    if before:
        quotes.replaced(before, kept, shop)


def _names_not_a_file(method: str, request: dict) -> bool:
    """Whether the request's 'path' is a name rather than a file: a sketch 'add.object' declares by name."""
    return (
        method == "add.object"
        and request.get("obj_kind") == "sketch"
        and request.get("kind") in part_kinds.SKETCHES_BY_NAME
    )


# JSON-RPC's code for an exception the daemon did not expect.
_INTERNAL_ERROR = -32603

# What an MCP client can show as an image. SVG is text and goes back as such;
# everything else is bytes an agent should write to a file rather than read.
_IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}

# A log a recursive run writes can be thousands of lines. The head says what
# was asked and the tail how it ended; errors are listed separately in full.
_LOG_HEAD = 40
_LOG_TAIL = 300
_TRACEBACK_TAIL = 12

# Base64 longer than this in a result is a file, not something to read. A file
# that came as bytes is one whatever its size: the daemon sends a file to this
# server as an attachment (see 'partcad_utils.framing'), and only an older one as
# base64.
_INLINE_LIMIT = 4096
# And an SVG longer than this is better written to a file and looked at there.
_SVG_LIMIT = 200_000
# What a daemon answers a method it does not serve - one from before it - with.
_METHOD_NOT_FOUND = -32601

ObjectKind = Literal["part", "assembly", "scene", "sketch"]
# Every kind of declaration a comment may be written on (see 'partcad_utils.comments').
CommentKind = Literal[
    "part",
    "assembly",
    "scene",
    "sketch",
    "interface",
    "software",
    "provider",
    "repository",
    "partType",
    "sketchType",
    "material",
    "color",
    "finish",
]
_REF = (
    "What inside the object the comment is about; the object as a whole when left out. For a part or a sketch: "
    "one face or edge by its number ('face:12', 'edge:3'), or a selection written the way its script selects -- "
    'CadQuery\'s \'faces(">Z")\', \'edges("|Z and >X")\', \'faces("%PLANE").faces(">Z[-2]")\', or '
    "build123d's 'faces().sort_by(Axis.Z)[-1]', 'edges().filter_by(GeomType.CIRCLE).group_by(Axis.Z)[0]'. For an "
    "assembly or a scene: a link name ('base', 'link#2'), or the link names down to something deeper joined "
    "with ':'. For a plugin: the request it answers or a function of its script. For an interface: a port."
)
TestKind = Literal["part", "assembly", "scene", "sketch", "interface"]
# `pc info` also reports on a colour, a material or a finish (`--color`, `-m`,
# `--finish`), which are looked for only where no object has the name.
InfoKind = Literal["part", "assembly", "scene", "sketch", "interface", "software", "material", "color", "finish"]
# What has revisions, dependencies and users: an object -- an interface too -- or a package.
RevisedKind = Literal["part", "assembly", "scene", "sketch", "interface", "software"]
State = Annotated[
    Optional[str],
    Field(
        description="A state of the package's git repository: a revision (a commit id, as much of it as is "
        "unique, a tag, a branch, 'HEAD~1'), 'STAGED' (what the git index holds: what a new revision would be "
        "made of) or 'WORKTREE' (the files on disk). A revision is loaded as '<package>@<sha>' beside what is "
        "checked out, and stays loaded."
    ),
]

# A name is one object of its package whatever its kind, so the daemon looks the
# kind up when it is not given; saying it only saves the lookup.
_KIND = "What the object is. Looked up from its name when left out, which is the usual way to call this."
ListKind = Literal["packages", "parts", "sketches", "assemblies", "scenes", "interfaces", "materials", "software"]
SearchKind = Literal["parts", "sketches", "assemblies", "scenes", "interfaces", "packages"]

_OBJECT = (
    "The object: its name in the package, or fully qualified as '//package/path:name'. A name with '...' in its "
    "package ('//pub/examples...:bolt') reaches every package below that one."
)
ObjectName = Annotated[str, Field(description=_OBJECT)]
SomeObjectName = Annotated[Optional[str], Field(description=_OBJECT + " The package itself when left out.")]
PackageName = Annotated[
    Optional[str],
    Field(
        description="The package, as '//package/path' or relative to the workspace's own; the workspace's own "
        "package when left out."
    ),
]
Parameters = Annotated[
    Optional[dict[str, Any]],
    Field(description="Values for the object's declared parameters, by name ('-p name=value' on the command line)."),
]

ImplParameters = Annotated[
    Optional[dict[str, Any]],
    Field(
        description="Values for the parameters of the analysis implementation, for this run, by name "
        "('-I name=value' on the command line); 'fea.mesh_size' scopes one to one analysis. cae_params lists "
        "the names; an unknown one is an error."
    ),
]
# Every kind there is, which a test holds to the one table ('partcad_utils.cae_kinds').
Analysis = Literal["fea", "dynamic", "thermal", "cfd", "multibody", "warpage"]
# What an analysis is asked of, and which is asked of what.
CaeKind = Annotated[
    Optional[Literal["part", "assembly", "scene"]],
    Field(
        description="What the object is, when its name alone does not say: %s."
        % "; ".join("%s is asked of %s" % (kind.name, cae_kinds.subjects_text(kind.name)) for kind in cae_kinds.KINDS)
    ),
]

# What a picture draws besides the geometry: the overlays and callouts of
# `pc design render`, under the parameter names `pc design render` sends. Ports and interfaces
# are not geometry, so a picture shows them only when asked; the callouts are the
# boxes the IDE's Design 3D and 2D tabs offer under the component tree.
WithPorts = Annotated[bool, Field(description="Draw a labelled coordinate frame at every port ('--with-ports').")]
WithInterfaces = Annotated[
    bool,
    Field(description="Draw the boundary of every port, labelled with its interface ('--with-interfaces')."),
]
WithInternals = Annotated[
    bool,
    Field(
        description="With with_ports or with_interfaces, draw the ports of everything inside an assembly too, "
        "not only the ones it externalizes ('--with-internals')."
    ),
]
WithComponentNames = Annotated[
    bool, Field(description="Put a callout on every component with its name ('--with-component-names').")
]
WithComponentPrices = Annotated[
    bool,
    Field(
        description="Put a callout on every component with its price: its share of the object's cheapest supply "
        "quote, which asks the suppliers ('--with-component-prices'). With with_component_names, the price is the "
        "second row of the same callout."
    ),
]
WithMaterials = Annotated[
    bool,
    Field(
        description="Put a callout on every cluster of a material, naming it: the faces of one material that touch "
        "or are closer than the user's materialClusterDistance, 10 mm by default ('--with-materials')."
    ),
]
WithPortNames = Annotated[
    bool, Field(description="Write the name of every port with_ports draws; false draws the frames alone.")
]
WithInterfaceNames = Annotated[
    bool,
    Field(description="Write the name of every interface with_interfaces draws; false draws the boundaries alone."),
]

# The options of a picture, a drawing or a video, by the group 'pc design render', 'pc cae render' and 'pc qual sim
# render' offer them in ('output.OPTION_GROUPS'), under the parameter names those commands send. Each is sent only
# when given, as the commands send them, so that a file type's own value holds where an agent says nothing.
View = Annotated[Optional[str], Field(description="A named view - 'iso', 'front', 'top', 'right', ... - as '--view'.")]
# A camera, a turn and a cut are taken as the command takes them - its text, read by its own parser
# ('partcad_utils.option_values') - and as an agent writes them: three numbers, one number, a mapping.
ViewportOrigin = Annotated[
    Optional[Union[List[float], str]],
    Field(
        description="Where the camera stands, in millimetres: [x, y, z], or 'x,y,z' as '--viewport-origin' takes it."
    ),
]
ViewportUp = Annotated[
    Optional[Union[List[float], str]],
    Field(description="Which way is up in the picture: [x, y, z], or 'x,y,z' as '--viewport-up' takes it."),
]
Turn = Annotated[
    Optional[Union[List[float], float, str]],
    Field(
        description="Degrees the object is turned about its own X, Y and Z axes, through its middle, before it is "
        "drawn: [x, y, z], one number (about Z), or 'X,Y,Z' as '--turn' takes it."
    ),
]
Speed = Annotated[
    Optional[Union[List[float], float, str]],
    Field(
        description="How fast the object turns in a video, degrees a second about X, Y and Z: [x, y, z], one number "
        "(about Z), or 'X,Y,Z' as '--speed' takes it. 30 about Z when left out."
    ),
]
CutSection = Annotated[
    Optional[Union[Dict[str, List[float]], str]],
    Field(
        description="A box to cut the object to before it is drawn, in millimetres in the frame of its root: "
        "{axis: [from, to]} such as {\"z\": [0, 5]}, or 'AXIS=FROM:TO' as '--section' takes it, several separated "
        "by commas. An axis left out is not cut."
    ),
]
LinkFilter = Annotated[
    Optional[Union[Dict[str, Any], str]],
    Field(
        description="Keep only some of the links of an assembly or a scene ('--filter'): the mask, {link: ...} - a "
        "link named with nothing under it keeps everything inside it - or the same written out as JSON or YAML, "
        "or a file of the workspace holding it."
    ),
]
Ports = Annotated[
    Optional[List[str]],
    Field(description="Draw only these ports, by name, of what with_ports draws ('--port', repeated)."),
]
IgnoreManufacturability = Annotated[
    bool,
    Field(
        description="Write an assembly's instruction book even where it is not one that can be built ('--ignore-manufacturability')."
    ),
]
Style = Annotated[Optional[str], Field(description="How the geometry is drawn: a style of the file type ('--style').")]
Background = Annotated[Optional[str], Field(description="The background colour, '#RRGGBB' ('--background').")]
Size = Annotated[Optional[str], Field(description="The picture's size, 'WIDTHxHEIGHT' in pixels ('--size').")]
Quality = Annotated[
    Optional[int], Field(description="The quality of a JPEG or a video, 1 to 100 ('--quality').", ge=1, le=100)
]
Credit = Annotated[
    Optional[bool],
    Field(
        description="False draws no 'Rendered by PartCAD' line: what anything that measures a picture asks for "
        "('--no-credit'). Drawn where the file type draws it when left out."
    ),
]
Reproducible = Annotated[
    Optional[bool],
    Field(description="Draw it the same on every machine, the slower way where there are two ('--reproducible')."),
]
Fps = Annotated[Optional[float], Field(description="Frames a second of a video ('--fps').", gt=0)]
Duration = Annotated[Optional[float], Field(description="How many seconds long a video is ('--duration').", gt=0)]
Preset = Annotated[Optional[str], Field(description="How hard the encoder works on a video, as '--preset' takes it.")]
ResultField = Annotated[
    Optional[str], Field(description="Which field of the result is coloured: 'von_mises', ... ('--field').")
]
ResultRange = Annotated[
    Optional[str],
    Field(description="The range the colours span: 'auto', 'allowable' or 'LOW:HIGH' ('--range')."),
]
RunRange = Annotated[
    Optional[str],
    Field(
        description="The values a run's colours span, 'LOW:HIGH' in their unit ('--range'): of a run whose plugin "
        "hands over a value per point, so that two of its pictures compare; refused for one that hands over none."
    ),
]
Deformation = Annotated[
    Optional[float], Field(description="How many times its displacement the part is drawn moved ('--deformation').")
]
Legend = Annotated[Optional[bool], Field(description="False draws the picture without its legend ('--no-legend').")]
ResultStep = Annotated[
    Optional[int], Field(description="Which step or mode of the result is drawn, by its number ('--step').")
]
At = Annotated[
    Optional[Union[float, str]],
    Field(description="Which moment of the run: 'before', 'after', or a time in seconds, 2.5 or '2.5' ('--at')."),
]
StateAt = Annotated[
    Optional[Literal["before", "after"]],
    Field(description="Which state a 'yaml' or a 'json' is of: 'before' the run, or 'after' it, the default ('--at')."),
]
FromTime = Annotated[Optional[float], Field(description="Where a video of the run starts, in seconds ('--from').")]
ToTime = Annotated[Optional[float], Field(description="Where a video of the run ends, in seconds ('--to').")]
OptionsPackage = Annotated[
    Optional[str],
    Field(
        description="'-e': a package whose section is a layer of the file type, above the built-in one and under the "
        "object's package and the object - it tunes the type, and gives it a script where they give none, such as a "
        "drawing package. One that declares no such type is refused, by name."
    ),
]
SweepPoint = Annotated[
    Optional[str],
    Field(
        description="Only this point of a cfd sweep ('domain: around'), by the name cae answers it under "
        "('yaw=45'); each of them, a file apiece, when left out ('--point')."
    ),
]
SomeAnalyses = Annotated[
    Optional[List[Analysis]],
    Field(
        description="The analyses, as '--fea', '--dynamic', ...: every one the object declares when left out. 'warpage', "
        "which every filament print can be asked for and which can solve for hours, only where it has a 'warpage:' "
        "section or is named here."
    ),
]
# What comes back inline when an agent gives no path: a picture no larger than this, and an SVG as text.
_INLINE_SIDE = 2048
_INLINE_BYTES = 8 * 1024 * 1024
_INLINE_EXTENSIONS = ("png", "jpg", "jpeg", "svg")

OutPath = Annotated[
    Optional[str],
    Field(
        description="Where to write, relative to the workspace: a directory, as '-O' is, created if need be, that "
        "the files are written into under the names 'pc' gives them. Left out, a picture (png, jpeg) of at most "
        "%d pixels a side and %d MB comes back inline and an SVG as text, and nothing is written; any other "
        "file, and a larger picture, needs a path." % (_INLINE_SIDE, _INLINE_BYTES // (1024 * 1024))
    ),
]

# For the 'pc qual sim', 'pc cae' and 'pc sim' tools: here, where a type checker can read them as types.
SimObject = Annotated[str, Field(description="The part, assembly or scene whose simulation it is.")]
SimFilter = Annotated[Optional[str], Field(description="Only the simulations whose name starts with this ('-f').")]
SimPlugin = Annotated[Optional[str], Field(description="Who runs it, as '<package>:<plugin>', over the declared one.")]
SimParams = Annotated[
    Optional[dict[str, Any]],
    Field(description="Values for the plugin's parameters, for this run, by name ('-I name=value')."),
]

CaeObject = Annotated[
    Optional[str],
    Field(description="A part whose scenario's own 'implementation:' to read; the default when left out."),
]
CaeScenario = Annotated[
    Optional[str], Field(description="With object, the scenario to read it from; the first when left out.")
]
CaeImplementation = Annotated[
    Optional[str], Field(description="The implementation, as '<package>:<file type>', over everything else.")
]

SimEngine = Annotated[
    Optional[str],
    Field(description="The engine, as '<package>:<name>' of its package's 'analysis:' section."),
]
SimEngineObject = Annotated[
    Optional[str],
    Field(description="An object whose simulation ('qual: sim:') names the engine, when engine is left out."),
]
SimKind = Annotated[Optional[Literal["part", "assembly", "scene"]], Field(description=_KIND)]
SimName = Annotated[
    Optional[str],
    Field(description="With object, the simulation to read the engine from; the first when left out."),
]


def _given(**values) -> dict:
    """The options an agent gave, as a command sends them: only the ones it said something with."""
    return {key: value for key, value in values.items() if value is not None}


# Each option a tool reads as its command does, by the parser the command reads it with.
_OPTION_READERS = {
    "viewport_origin": option_values.vector,
    "viewport_up": option_values.vector,
    "turn": option_values.turn,
    "speed": option_values.turn,
    "section": option_values.section,
    "at": option_values.moment,
}


def _read(**values) -> dict:
    """The camera, turn, cut and moment an agent gave, read as the command line reads them; ValueError naming the one
    that is not one, before anything is asked of the daemon (review Q1 of stage 8 part A)."""
    read = {}
    for key, value in values.items():
        if value is None:
            continue
        try:
            read[key] = _OPTION_READERS[key](value)
        except ValueError as e:
            raise ValueError("'%s' %s" % (key, e) if str(e).startswith("is ") else "'%s': %s" % (key, e)) from None
    return read


def _link_filter(scope: PathScope, value) -> Union[dict, list, bool, None]:
    """'--filter' as the tool takes it: the mask, the same as JSON or YAML text, or a file of the workspace holding it.

    A file is read only inside the workspace; anything else is read as the text itself, never as a path of this
    process's working directory. ValueError where it is no filter.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        data, source = value, "the filter given"
    elif isinstance(value, str) and value.strip():
        data, source = None, None
        try:
            candidate = scope.check(value)
        except OutsideScope:
            candidate = None
        if candidate is not None and candidate.is_file():
            data, source = assy_filter.resolve_spec(str(candidate))
        else:
            try:
                data, source = yaml.safe_load(value), "the filter given"
            except yaml.YAMLError as e:
                raise ValueError("'filter' is neither a file of the workspace nor a filter as JSON or YAML: %s" % e)
    else:
        raise ValueError("'filter' is a mask, its text, or a file of the workspace, not %r" % (value,))
    try:
        assy_filter.parse(data, source)
    except assy_filter.FilterError as e:
        raise ValueError("'filter': %s" % e) from None
    return data


def _too_large_to_show(size: Optional[str]) -> Optional[str]:
    """Why a picture of 'size' ('WIDTHxHEIGHT') cannot come back inline, or None where it can or nothing says."""
    width, _x, height = str(size or "").lower().partition("x")
    try:
        sides = (int(width), int(height))
    except ValueError:
        return None
    if max(sides) > _INLINE_SIDE:
        return "a picture of %s comes back inline only up to %d pixels a side" % (size, _INLINE_SIDE)
    return None


def _image_sides(data: bytes, extension: str):
    """A PNG's or a JPEG's width and height, read from its header; None where it cannot be read."""
    if extension == "png" and len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if extension in ("jpg", "jpeg") and data[:2] == b"\xff\xd8":
        at = 2
        while at + 9 < len(data) and data[at] == 0xFF:
            marker, length = data[at + 1], int.from_bytes(data[at + 2 : at + 4], "big")
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(data[at + 7 : at + 9], "big"), int.from_bytes(data[at + 5 : at + 7], "big")
            at += 2 + length
    return None


def _unusable(scope: PathScope, path: Optional[str]) -> Optional[str]:
    """Why 'path' cannot be written into, said before anything is asked of the daemon; None where it can.

    Outside the workspace, or a file - or under one - where a directory is meant: 'path' names a directory, as
    '-O' does, for each of the seven tools (review Q8 and Q9 of stage 8 part A).
    """
    if path is None:
        return None
    try:
        target = scope.check(path)
    except OutsideScope as e:
        return str(e)
    for place in [target, *target.parents]:
        if place.exists():
            if not place.is_dir():
                shown = scope.relative(place)
                if place == target:
                    return "%s is a file: 'path' names a directory to write into, as '-O' does" % shown
                return "%s lies under %s, which is a file: 'path' names a directory to write into" % (path, shown)
            break
    return None


def instructions(bridge: Bridge, scope: PathScope) -> str:
    return (
        "PartCAD documents manufacturable products as code. A package is a directory with a partcad.yaml that "
        "declares parts, sketches, assemblies (ASSY files), scenes and interfaces, each made by a script "
        "(build123d, CadQuery, OpenSCAD, ...) or read from a file (STEP, STL, ...), and imports other packages. "
        "A native CAD file -- FreeCAD, Fusion, SolidWorks, Inventor, CATIA V5, ACIS, Creo View, IGES -- is read as "
        "it is: add it as a part by running add.object with execute ({kind: <its type>, path: <the file>}) rather than "
        "converting it to STEP first. A type add.object does not take is refused with the list of those it does. "
        "add.object and import.object refuse a name the package declares already, of any kind, saying what has it; "
        "when the error's data says code: exists, add replace: true to the request to replace it, and only once "
        "the user has agreed to. A refusal without that code is not replaced by retrying -- a name another "
        "declaration's aliases ask for, or one a template spells: choose another name, or ask the user to change "
        "partcad.yaml. "
        "Objects are named '//package/path:name'; a bare name is in the workspace's own package. An object that "
        "declares parameters is asked for with particular values through a tool's params ({name: value}), which "
        "is the same as naming it 'name;param=value,...'. "
        "Start with list_objects (kind=packages for the package tree) and info; look at an object with render, "
        "which returns an image; qualify it -- its requirements, its tests, its simulations -- with qual_test, and "
        "declare a test of it with qual_add; read the discussion of an object -- or of a package -- with comment_list "
        "and add to it with comment_add, which signs with the user's git name; read it against another "
        "object -- volume, displacement, mass, and how far apart their surfaces are -- with compare. Write a file "
        "with the tool of the command that writes it: design_export (STEP, STL, 3MF, an SVG as data, ...), "
        "design_render (a picture, a drawing, a video; a PNG comes back as the image), design_cam (a machine's "
        "route), cae_export and cae_render (what an analysis's run kept, and its result drawn), qual_sim_export and "
        "qual_sim_render (what a simulation's run kept, and the run drawn) -- each into a 'path' of the workspace, "
        "a directory as '-O' is. What a subject can be written as is output.formats, through execute ({subject: "
        "design|cae|simulation|cam, object}): it builds and fetches nothing, and names any package it would "
        "have had to fetch. render and export are kept for a release. Operations of an object or a package: its revisions with ops_rev_list (a package's "
        "every commit, an object's own), what changed between two states as a unified diff with ops_rev_diff, "
        "what is staged and what is not with ops_rev_status, staging it with ops_rev_stage and committing it as a "
        "new revision with ops_rev_new (ask the user first); what it depends on with ops_deps_list (and a "
        "package's dependencies changed with ops_deps_add, ops_deps_remove and ops_deps_update); what uses it with "
        "ops_used_by; and what a change reaches, with what each object reached now risks, with ops_impact. A "
        "state is a revision, 'STAGED' or 'WORKTREE'; an object of a package at one is "
        "'//package@<state>:name'. "
        "To create or change an object, edit partcad.yaml and its script with your own file "
        "tools -- the daemon reloads what changed -- then render and qual_test again. %s "
        "Everything else PartCAD does "
        "(bom, instructions, cae, cam, simulations, add, import, convert, install) is a daemon method: "
        "list_methods names them and execute runs one. Results carry the daemon's log; when ok is false, the "
        "errors say why. "
        "PartCAD's skills -- its procedures for generating a part, an assembly, a scene or a sketch, and for "
        "validating, rendering, exporting and converting one -- are this server's prompts, named 'pc-<skill>': "
        "before doing that kind of work, read the skill for it with the skill tool, and follow it. "
        "%s"
        "Workspace: %s. Files reachable: %s.%s"
        % (
            agent_skills.requirements_instruction(),
            _issues_instruction(),
            bridge.root,
            scope.describe(),
            _read_only_instruction(bridge.root),
        )
    )


# How an OSError for errno.EROFS reads by the time it reaches the agent -- "[Errno 30] Read-only file system:
# '<path>'" from the daemon, or the same words in an error line a wrapper wrote. It is the C library's text for
# EROFS on Linux, on macOS and in the Windows CRT alike.
READ_ONLY_FILE_SYSTEM = "Read-only file system"


def read_only(path: str) -> bool:
    """Whether ``path`` is on a file system mounted read-only; False where that cannot be asked (Windows)."""
    try:
        return bool(os.statvfs(path).f_flag & os.ST_RDONLY)
    except (AttributeError, OSError):
        return False


def read_only_advice() -> str:
    """What a write refused by a read-only file system means, and where the agent's user can change it."""
    advice = (
        "PartCAD was refused a write by a read-only file system. That is how the folder is mounted, not a defect "
        "in PartCAD or in the package, so do not report it as one: tell the user, and go on with what only reads."
    )
    if app_image.running_in_image():
        advice += (
            " PartCAD runs in its container image, where the workspace is a mount. Docker's MCP gateway (Docker "
            "Desktop's MCP Toolkit) mounts a folder read-only unless MCP_GATEWAY_DOCKER_BIND_ALLOW_WRITABLE_PATHS "
            "names it in the gateway's environment -- the env of the MCP client's entry that runs "
            "'docker mcp gateway run' -- and docker run mounts it read-only when it is marked ro or readonly."
        )
    return advice


def _read_only_instruction(root: str) -> str:
    if not read_only(root):
        return ""
    return (
        " The workspace is on a read-only file system: read, render, qualify and compare, but export, qual_add, "
        "comment_add, ops_rev_stage, ops_rev_new, ops_deps_add, ops_deps_remove and ops_deps_update will fail, as "
        "will an execute of a method that writes into it. %s" % read_only_advice()
    )


def _refused_by_a_read_only_file_system(outcome: Outcome, failure: Optional[CallFailed]) -> bool:
    said = [str(failure)] if failure is not None else []
    return any(READ_ONLY_FILE_SYSTEM in str(line) for line in said + list(outcome.errors))


def _issues_instruction() -> str:
    if issues.policy() == "off":
        return ""
    return agent_skills.issues_instruction() + " Its tools here are known_issues, draft_issue and record_issue. "


def build_server(bridge: Bridge, scope: PathScope) -> MCPServer:
    """The MCP server for one workspace: the curated tools, 'execute' and two resources, calling the daemon through
    'bridge' within 'scope'.
    """
    # 'MCPServer()' calls 'logging.basicConfig()', which configures the root
    # logger -- this process's, not the SDK's -- with a Rich handler, and every
    # library's warnings then come out of `pc mcp` drawn as boxed tables. The
    # root logger is put back the way `pc` left it.
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    server = PartcadServer(
        name="partcad",
        title="PartCAD",
        description="Inspect, render, qualify and export the parts and assemblies of a PartCAD workspace",
        instructions=instructions(bridge, scope),
        website_url="https://partcad.org",
        version=__version__,
        log_level="WARNING",
    )
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
    root.setLevel(level)

    async def call(ctx: Context, method: str, params: dict, needs_context: bool = True) -> Outcome:
        """Run ``method`` on the daemon in a worker thread, passing its progress on."""
        started = 0

        def on_progress(message: str) -> None:
            nonlocal started
            started += 1
            try:
                anyio.from_thread.run(ctx.report_progress, started, None, message)
            except Exception:  # pylint: disable=broad-except
                pass  # a client that went away mid-call is not this call's failure

        params = _with_workshop(method, params)
        if method not in _ASKS_FOR_QUOTES and method != _ASKS_AGAIN:
            return await anyio.to_thread.run_sync(lambda: bridge.call(method, params, needs_context, on_progress))

        def ask_suppliers() -> Outcome:
            # The one that is current now, whatever is chosen while the suppliers are asked.
            try:
                shop = shops.current()
                request = _with_quotes(method, params, shop, bridge.root)
            except shops.ShopError as e:
                raise CallFailed(str(e), Outcome(method)) from e
            outcome = bridge.call(method, request, needs_context, on_progress)
            try:
                _keep_quotes(request, outcome.result, shop, bridge.root)
            except (OSError, shops.ShopError) as e:
                # They are the answer all the same.
                outcome.log.append("WARNING: The quotes could not be kept in the shop: %s" % e)
            return outcome

        return await anyio.to_thread.run_sync(ask_suppliers)

    async def design_inline(ctx: Context, verb: str, request: dict) -> Outcome:
        """`design.<verb>` with the file sent back (`inline`), or `render.inline` from a daemon from before it.

        What `pc design <verb>` asks, held to its verb - a type of the other one is
        refused, naming it - and what it falls back to the same way: a daemon
        that answers 'method not found' is asked the older method, with the
        same request.
        """
        asked = {**request, "verb": verb, "inline": True}
        try:
            return await call(ctx, "design.%s" % verb, asked)
        except CallFailed as e:
            if e.code != _METHOD_NOT_FOUND:
                raise
        return await call(ctx, "render.inline", asked)

    async def run(ctx: Context, method: str, params: dict, needs_context: bool = True) -> CallToolResult:
        try:
            return report(await call(ctx, method, params, needs_context))
        except CallFailed as e:
            return report(e.outcome, failure=e)

    @server.tool(title="List objects", annotations=_READS)
    async def list_objects(
        ctx: Context,
        kind: Annotated[ListKind, Field(description="What to list.")] = "parts",
        package: PackageName = None,
        recursive: Annotated[
            bool,
            Field(
                description="Also list the packages below this one. For 'packages': every package below with "
                "something in it, rather than the sub-packages directly below."
            ),
        ] = False,
        complete: Annotated[
            bool,
            Field(
                description="For 'packages': the complete subtree, the package and every package below it, empty "
                "ones included ('pc list packages --all'; implies recursive)."
            ),
        ] = False,
    ) -> CallToolResult:
        """List the packages, parts, sketches, assemblies, scenes, interfaces, materials or software of a package.

        `pc list <kind>`. The listing is in the log of the result.
        """
        if kind == "packages":
            request = {"package": package, "recursive": recursive}
            if complete:
                request["all"] = True
            return await run(ctx, "list.packages", request)
        return await run(ctx, "list.objects", {"kind": kind, "package": package, "recursive": recursive})

    @server.tool(title="Show an object's declaration", annotations=_READS)
    async def info(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[InfoKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        params: Parameters = None,
    ) -> CallToolResult:
        """Show an object's configuration, parameters and properties, or the package's when no object is named.

        Also a material's -- its density, stiffness, strength, conductivity and friction -- and a colour's or a
        finish's, by their names ('//pub/std/manufacturing/material/plastic:pla'), looked for where no object has
        the name. `pc info`.
        """
        request = {"package": package, "object": object, "params": _assignments(params), **_kind_flag(kind)}
        return await run(ctx, "info.object", request)

    @server.tool(title="Look at an object", annotations=_READS)
    async def render(
        ctx: Context,
        object: ObjectName,
        kind: Annotated[Optional[ObjectKind], Field(description=_KIND)] = None,
        format: Annotated[
            str,
            Field(
                description="The file type: png (the default) and jpg come back as an image, svg as text; "
                "anything else, such as pdf or dxf, is better written with export."
            ),
        ] = "png",
        package: PackageName = None,
        options_package: Annotated[
            Optional[str],
            Field(
                description="'-e': a package whose 'render:' section is a layer of the file type, under the object's "
                "package and the object - it tunes the type, and gives it a script where they give none."
            ),
        ] = None,
        params: Parameters = None,
        with_ports: WithPorts = False,
        with_interfaces: WithInterfaces = False,
        with_internals: WithInternals = False,
        with_component_names: WithComponentNames = False,
        with_component_prices: WithComponentPrices = False,
        with_materials: WithMaterials = False,
        with_port_names: WithPortNames = True,
        with_interface_names: WithInterfaceNames = True,
        visuals: Annotated[
            bool,
            Field(
                description="Draw each part that declares a 'visual:' as that visual, as every picture does (the "
                "default). False draws every part as it is - what an export, a test and a simulation see: "
                "'pc design render --no-visuals'."
            ),
        ] = True,
        credit: Credit = None,
    ) -> CallToolResult:
        """Render one part, assembly, scene or sketch and return the picture.

        `pc design render` of one object, returned instead of written: what design_render does without a path,
        kept as it is for a release. The first render of an object builds it, which can take minutes. Ports,
        interfaces and callouts are drawn only when asked for.
        """
        request = {"package": package, "object": object, "format": format, **_kind(kind)}
        if not visuals:
            request["visuals"] = False
        if credit is not None:
            request["credit"] = credit
        if options_package:
            request["options_package"] = options_package
        if params:
            request["params"] = _assignments(params)
        request.update(
            _drawn(
                with_ports,
                with_interfaces,
                with_internals,
                with_component_names,
                with_component_prices,
                with_materials,
                with_port_names,
                with_interface_names,
            )
        )
        try:
            outcome = _produced_a_file(await design_inline(ctx, "render", request), object, format)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        return report(outcome, content=_file_content(outcome))

    @server.tool(title="Write an object to a file", annotations=_WRITES)
    async def export(
        ctx: Context,
        object: ObjectName,
        format: Annotated[
            str,
            Field(
                description="The file type: step, stl, 3mf, obj, gltf, brep, svg, dxf, ... - any file type of "
                "either section, as 'pc export' writes it: an svg or a dxf is the drawing as data, and a picture "
                "(png, ...) is written without the credit line. A render is asked of the 'render' tool."
            ),
        ],
        path: Annotated[
            str,
            Field(
                description="Where to write it, relative to the workspace: a file, or an existing directory to "
                "write it into under the name PartCAD chooses. Overwrites what is there, and the files the type "
                "writes beside it (a glTF's .bin) are written beside it."
            ),
        ],
        kind: Annotated[Optional[ObjectKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        options_package: Annotated[
            Optional[str],
            Field(
                description="'-e': a package whose 'export:' or 'render:' section is a layer of the file type, under "
                "the object's package and the object - it tunes the type, and gives it a script where they give none."
            ),
        ] = None,
        params: Parameters = None,
        compound: Annotated[
            bool,
            Field(
                description="Write an assembly or a scene as its compound: one part with every item in it, rather "
                "than the tree of what it places. Nothing for a part or a sketch."
            ),
        ] = False,
    ) -> CallToolResult:
        """Export one object to a file in the workspace, as `pc export` does: kept as it is for a release.

        design_export is `pc design export`, held to the export verb; this is `pc export` for one object, written
        where the agent says: any file type of either section, the export of
        an svg or a dxf (the drawing as data), and nothing with the credit line - decided by the owner on
        2026-12-15, "a thing called export never adds the line". A render, with overlays and the line, is asked of
        the 'render' tool. `compound` is `pc export --compound`.
        """
        try:
            target = scope.check(path)
        except OutsideScope as e:
            return _refusal(str(e))
        request = {"package": package, "object": object, "format": format, **_kind(kind)}
        if options_package:
            request["options_package"] = options_package
        if params:
            request["params"] = _assignments(params)
        if compound:
            request["compound"] = True
        # 'render.inline' with no verb and 'as_export': what 'pc export' asks of
        # 'render.objects', for one object with its file sent back.
        try:
            outcome = _produced_a_file(
                await call(ctx, "render.inline", {**request, "inline": True, "as_export": True}), object, format
            )
        except CallFailed as e:
            return report(e.outcome, failure=e)
        produced = outcome.result
        if target.is_dir() or path.endswith(("/", "\\")):
            target = scope.check(str(target / produced.get("filename", "export." + format)))
        # The files the type wrote beside it, each by the name the file refers
        # to it by: checked as every name a daemon sends is, and kept in scope,
        # before anything is written.
        beside = []
        for item in produced.get("beside") or []:
            name = item.get("name") if isinstance(item, dict) else None
            reason = exported_names.problem(name)
            if reason is not None:
                return _refusal("The daemon named a file beside %s %r: %s" % (target.name, name, reason))
            assert isinstance(name, str)  # 'problem' passes nothing else
            try:
                beside.append((scope.check(str(target.parent.joinpath(*name.split("/")))), item.get("content")))
            except OutsideScope as e:
                return _refusal(str(e))
        written = []
        for where, content in [(target, produced.get("content"))] + beside:
            data = framing.as_bytes(content) or b""
            where.parent.mkdir(parents=True, exist_ok=True)
            where.write_bytes(data)
            written.append({"path": scope.relative(where), "bytes": len(data)})
        outcome.result = {"object": produced.get("object"), "format": format, "path": written[0]["path"]}
        outcome.result["bytes"] = written[0]["bytes"]
        if beside:
            outcome.result["beside"] = written[1:]
        if produced.get("warnings"):
            # What the type said beside the file, as the answer says it.
            outcome.result["warnings"] = produced["warnings"]
        return report(outcome)

    # --- One tool per command that writes a file (docs/design/export-and-render.md, section 9) ---------------
    #
    # Each is one daemon method with the parameters its 'pc' command sends, asked to send the bytes back rather
    # than to write anywhere on the daemon's machine (specification 20): a name the daemon gives is held to
    # 'exported_names', and a path the agent gives to the workspace, before anything is written.

    def _outside(path) -> Optional[CallToolResult]:
        """The refusal of a path the agent may not use, before anything is asked of the daemon; None for one it may."""
        reason = _unusable(scope, path)
        return None if reason is None else _refusal(reason)

    async def preflight(ctx, subject: dict, fmt: str, verb: str, path, tools: dict) -> Optional[CallToolResult]:
        """What is known of a type before the daemon makes anything: that another tool writes it, or that it needs a path.

        Asked of 'output.formats', which builds, fetches and starts nothing (review Q11 and Q12 of stage 8 part A).
        A type it does not list - of a package not loaded, or typed as '<package>:<type>' - is the daemon's to say,
        as it always was.
        """
        try:
            listing = await call(ctx, "output.formats", {key: value for key, value in subject.items() if value})
            formats = (listing.result or {}).get("formats") if isinstance(listing.result, dict) else None
        except CallFailed:
            formats = None
        entries = [entry for entry in formats or [] if isinstance(entry, dict) and entry.get("type") == fmt]
        verbs = [entry.get("verb") for entry in entries]
        if entries and verb not in verbs:
            other = next((verb_ for verb_ in verbs if verb_ in tools), None)
            if other is not None:
                return _refusal(
                    "'%s' is not a type %s writes - it %s: %s is the tool that %s it"
                    % (fmt, tools[verb][0], tools[verb][1], tools[other][0], tools[other][2])
                )
        if path is None:
            entry = next((entry for entry in entries if entry.get("verb") == verb), None)
            extension = str((entry or {}).get("extension") or fmt.rsplit(":", 1)[-1]).rsplit(".", 1)[-1].lower()
            if extension not in _INLINE_EXTENSIONS:
                return _refusal(
                    "'%s' is written to a file (.%s), not shown: give a 'path' in the workspace to write it into"
                    % (fmt, extension)
                )
        return None

    async def _design(ctx, verb, request, path) -> CallToolResult:
        refused = _outside(path)
        if refused is not None:
            return refused
        subject = {
            "subject": "design",
            "package": request.get("package"),
            "object": request["object"],
            "kind": request.get("kind"),
            "params": request.get("params"),
        }
        refused = await preflight(ctx, subject, request["format"], verb, path, _DESIGN_TOOLS)
        if refused is not None:
            return refused
        try:
            outcome = _produced_a_file(await design_inline(ctx, verb, request), request["object"], request["format"])
        except CallFailed as e:
            return report(e.outcome, failure=e)
        return _deliver_one(scope, outcome, path, request["format"])

    async def _records(ctx, method, request, path, subject, kind=None) -> CallToolResult:
        refused = _outside(path)
        if refused is not None:
            return refused
        verb = method.rsplit(".", 1)[-1]
        tools = _CAE_TOOLS if method.startswith("cae.") else _SIM_TOOLS
        refused = await preflight(ctx, subject, request["format"], verb, path, tools)
        if refused is not None:
            return refused
        try:
            outcome = await call(ctx, method, request)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        return _deliver_exports(scope, outcome, path, kind)

    @server.tool(title="Export an object as data", annotations=_WRITES)
    async def design_export(
        ctx: Context,
        object: ObjectName,
        format: Annotated[
            str,
            Field(
                description="The file type of the export section: step, stl, 3mf, obj, gltf, brep, svg, dxf, ... "
                "or a type a package declares, as '<package>:<type>'. The daemon's 'output.formats' lists them."
            ),
        ],
        path: OutPath = None,
        kind: Annotated[Optional[ObjectKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        options_package: OptionsPackage = None,
        params: Parameters = None,
        compound: Annotated[
            bool, Field(description="An assembly or a scene as one compound part ('--compound').")
        ] = False,
        filter: LinkFilter = None,
    ) -> CallToolResult:
        """Export one object as data another tool goes on working with: `pc design export`.

        Held to the export verb - a type that is only a render is refused, naming it - with no credit line and no
        overlay. With a path the file, and the files its type writes beside it, are written into the workspace;
        without one an SVG comes back as text and any other file asks for a path.
        """
        request = {"package": package, "object": object, "format": format, **_kind(kind)}
        try:
            mask = _link_filter(scope, filter)
        except ValueError as e:
            return _refusal(str(e))
        request.update(_given(options_package=options_package, params=_assignments(params) or None, filter=mask))
        if compound:
            request["compound"] = True
        return await _design(ctx, "export", request, path)

    @server.tool(title="Render an object", annotations=_WRITES)
    async def design_render(
        ctx: Context,
        object: ObjectName,
        format: Annotated[
            str,
            Field(
                description="The file type of the render section: png (the default), jpeg, svg, dxf, pdf, a video "
                "(webm, mp4, ...) or a type a package declares, as '<package>:<type>'. The daemon's 'output.formats' lists them."
            ),
        ] = "png",
        path: OutPath = None,
        kind: Annotated[Optional[ObjectKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        options_package: OptionsPackage = None,
        params: Parameters = None,
        view: View = None,
        viewport_origin: ViewportOrigin = None,
        viewport_up: ViewportUp = None,
        turn: Turn = None,
        section: CutSection = None,
        style: Style = None,
        background: Background = None,
        visuals: Annotated[
            Optional[bool], Field(description="False draws every part as it is, not as its 'visual:' ('--no-visuals').")
        ] = None,
        size: Size = None,
        quality: Quality = None,
        credit: Credit = None,
        reproducible: Reproducible = None,
        fps: Fps = None,
        duration: Duration = None,
        speed: Speed = None,
        preset: Preset = None,
        filter: LinkFilter = None,
        compound: Annotated[
            bool, Field(description="An assembly or a scene drawn as one compound part ('--compound').")
        ] = False,
        with_ports: WithPorts = False,
        with_interfaces: WithInterfaces = False,
        with_internals: WithInternals = False,
        ports: Ports = None,
        with_component_names: WithComponentNames = False,
        with_component_prices: WithComponentPrices = False,
        with_materials: WithMaterials = False,
        with_port_names: WithPortNames = True,
        with_interface_names: WithInterfaceNames = True,
        ignore_manufacturability: IgnoreManufacturability = False,
    ) -> CallToolResult:
        """Draw one object for a person to look at: `pc design render`.

        A picture, a drawing, a document or a video, with the credit line where the type draws it ('credit' false
        leaves it out). Without a path a png or a jpeg comes back as the image and an SVG as text; a video, a PDF
        or a DXF needs a path in the workspace. `pc design render --append` is not offered: it carries on a video
        already at an output path, and this tool never has the daemon write at a path - render the whole video.
        """
        request = {"package": package, "object": object, "format": format, **_kind(kind)}
        try:
            read = _read(
                viewport_origin=viewport_origin, viewport_up=viewport_up, turn=turn, section=section, speed=speed
            )
            mask = _link_filter(scope, filter)
        except ValueError as e:
            return _refusal(str(e))
        if path is None and (too_large := _too_large_to_show(size)):
            return _refusal(too_large + ": give a 'path' in the workspace to write it into")
        request.update(read)
        request.update(
            _given(
                options_package=options_package,
                params=_assignments(params) or None,
                view=view,
                filter=mask,
                ports=list(ports) if ports else None,
                style=style,
                background=background,
                visuals=visuals,
                size=size,
                quality=quality,
                credit=credit,
                reproducible=reproducible,
                fps=fps,
                duration=duration,
                preset=preset,
            )
        )
        if compound:
            request["compound"] = True
        if ignore_manufacturability:
            request["ignore_manufacturability"] = True
        request.update(
            _drawn(
                with_ports,
                with_interfaces,
                with_internals,
                with_component_names,
                with_component_prices,
                with_materials,
                with_port_names,
                with_interface_names,
            )
        )
        return await _design(ctx, "render", request, path)

    @server.tool(title="Write the program a machine cuts an object with", annotations=_WRITES)
    async def design_cam(
        ctx: Context,
        object: ObjectName,
        path: Annotated[
            str,
            Field(description="The directory to write the routes into, relative to the workspace; created if need be."),
        ],
        package: PackageName = None,
        kind: Annotated[
            Optional[Literal["part", "sketch"]],
            Field(description="What the object is: a part, or a sketch ('--sketch'). Looked up when left out."),
        ] = None,
        implementation: Annotated[
            Optional[str], Field(description="Who writes the route, as '<package>:<file type>' ('-i').")
        ] = None,
        machine: Annotated[
            Optional[str], Field(description="Which of the object's machines to write for ('--machine').")
        ] = None,
        params: Parameters = None,
    ) -> CallToolResult:
        """Write the route a machine cuts or prints one object with: `pc design cam` for one object.

        The daemon hands the route back (`cam.route` with `inline`) and it is written into the directory given,
        under the name the implementation chose, with what it reports of it: the passes, the depth, the length.
        `pc design cam --materialize` is not offered: it writes the part's own file on the daemon's machine, which a
        request that has the routes handed back is refused (specification 20) - run the command for that.
        """
        request = {"package": package, "object": object, "inline": True, **_kind_flag(kind)}
        request.update(_given(implementation=implementation, machine=machine, params=_assignments(params) or None))

        refused = _outside(path)
        if refused is not None:
            return refused
        try:
            outcome = await call(ctx, "cam.route", request)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        return _deliver_routes(scope, outcome, path)

    @server.tool(title="Export what an analysis kept", annotations=_WRITES)
    async def cae_export(
        ctx: Context,
        object: Annotated[str, Field(description="The object whose analysis to export.")],
        format: Annotated[
            str,
            Field(
                description="What to export: a type the implementation keeps (its deck, its case, its log), or "
                "'vtu', which PartCAD writes from the run's result where the implementation says it hands over values "
                "('result: values'). The daemon's 'output.formats' (subject 'cae', through execute) lists what this "
                "part's runs can be exported as."
            ),
        ],
        path: OutPath = None,
        analyses: SomeAnalyses = None,
        kind: CaeKind = None,
        package: PackageName = None,
        scenario: Annotated[Optional[str], Field(description="Only the scenario of this name ('-f').")] = None,
        point: SweepPoint = None,
        implementation: Annotated[
            Optional[str], Field(description="Who runs it, as '<package>:<file type>' ('-i').")
        ] = None,
        at: StateAt = None,
        params: Parameters = None,
        impl_params: ImplParameters = None,
    ) -> CallToolResult:
        """Export what each scenario's run of an analysis kept, of one type: `pc cae export`.

        Each run is made, or read back from the cache, and every file of the type it kept is written into the
        directory given, as `<part>.<analysis>.<scenario>.<type>`. An export judges nothing. Of multibody, asked for
        on its own, it is what qual_sim_export writes, and at is which state.
        """
        request = {"package": package, "object": object, "analyses": list(analyses or []), "format": format}
        request.update(
            _given(
                kind=kind,
                scenario=scenario,
                point=point,
                implementation=implementation,
                at=at,
                params=_assignments(params) or None,
            )
        )
        if impl_params:
            request[impl_params_mod.REQUEST_KEY] = dict(impl_params)
        subject = {"subject": "cae", "package": package, "object": object, "analyses": request["analyses"]}
        subject.update(_given(kind=kind, scenario=scenario, implementation=implementation))
        return await _records(ctx, "cae.export", request, path, subject, format)

    @server.tool(title="Draw an analysis's result", annotations=_WRITES)
    async def cae_render(
        ctx: Context,
        object: Annotated[str, Field(description="The object whose analysis to draw.")],
        format: Annotated[
            str,
            Field(
                description="What to draw: png or jpeg (the result and its legend), glb (the coloured model), a "
                "video (webm, mp4, ...), or a type a package declares under 'analysis: render:'."
            ),
        ] = "png",
        path: OutPath = None,
        analyses: SomeAnalyses = None,
        kind: CaeKind = None,
        package: PackageName = None,
        scenario: Annotated[Optional[str], Field(description="Only the scenario of this name ('-f').")] = None,
        point: SweepPoint = None,
        implementation: Annotated[
            Optional[str], Field(description="Who runs it, as '<package>:<file type>' ('-i').")
        ] = None,
        options_package: OptionsPackage = None,
        view: View = None,
        viewport_origin: ViewportOrigin = None,
        viewport_up: ViewportUp = None,
        turn: Turn = None,
        section: CutSection = None,
        background: Background = None,
        size: Size = None,
        quality: Quality = None,
        credit: Credit = None,
        field: ResultField = None,
        range: ResultRange = None,
        deformation: Deformation = None,
        legend: Legend = None,
        step: ResultStep = None,
        fps: Fps = None,
        duration: Duration = None,
        style: Style = None,
        at: At = None,
        start: FromTime = None,
        end: ToTime = None,
        preset: Preset = None,
        params: Parameters = None,
        impl_params: ImplParameters = None,
    ) -> CallToolResult:
        """Draw each scenario's result of an analysis: `pc cae render`.

        Drawn from the run's record - the run made, or read back from the cache - so another field, range, view or
        size solves nothing again. Without a path each picture comes back as an image; a video or a glb needs one.
        style, at, start and end are of multibody alone, which is asked for on its own: which moment of the run, or
        which stretch of it.
        """
        request = {"package": package, "object": object, "analyses": list(analyses or []), "format": format}
        try:
            request.update(
                _read(viewport_origin=viewport_origin, viewport_up=viewport_up, turn=turn, section=section, at=at)
            )
        except ValueError as e:
            return _refusal(str(e))
        if path is None and (too_large := _too_large_to_show(size)):
            return _refusal(too_large + ": give a 'path' in the workspace to write it into")
        request.update(
            _given(
                kind=kind,
                scenario=scenario,
                point=point,
                implementation=implementation,
                options_package=options_package,
                view=view,
                background=background,
                size=size,
                quality=quality,
                credit=credit,
                field=field,
                range=range,
                deformation=deformation,
                legend=legend,
                step=step,
                fps=fps,
                duration=duration,
                style=style,
                preset=preset,
                params=_assignments(params) or None,
                **{"from": start, "to": end},
            )
        )
        if impl_params:
            request[impl_params_mod.REQUEST_KEY] = dict(impl_params)
        subject = {"subject": "cae", "package": package, "object": object, "analyses": request["analyses"]}
        subject.update(_given(kind=kind, scenario=scenario, implementation=implementation))
        return await _records(ctx, "cae.render", request, path, subject)

    @server.tool(title="Export what a simulation kept", annotations=_WRITES)
    async def qual_sim_export(
        ctx: Context,
        object: SimObject,
        format: Annotated[
            str,
            Field(
                description="What to export: 'yaml' or 'json' (the state the run started from or ended at), a type "
                "the plugin keeps, or one PartCAD writes from the poses a plugin hands over ('csv', where it says "
                "'feed: poses'). The daemon's 'output.formats' (subject 'simulation') lists what this object's runs "
                "can be exported as."
            ),
        ],
        path: OutPath = None,
        kind: Annotated[Optional[Literal["part", "assembly", "scene"]], Field(description=_KIND)] = None,
        package: PackageName = None,
        filter: SimFilter = None,
        plugin: SimPlugin = None,
        at: StateAt = None,
        params: Parameters = None,
        impl_params: SimParams = None,
    ) -> CallToolResult:
        """Export what each simulation's run of an object kept, of one type: `pc qual sim export`.

        Each run is made, or read back from the cache, and its files are written into the directory given. An
        export judges nothing: a validation that does not hold is no failure of it.
        """
        request = {"package": package, "object": object, "format": format, **_kind_flag(kind)}
        request.update(_given(filter=filter, plugin=plugin, at=at))
        if params:
            request["params"] = _assignments(params)
        if impl_params:
            request[impl_params_mod.REQUEST_KEY] = dict(impl_params)
        subject = {"subject": "simulation", "package": package, "object": object, "kind": kind}
        subject.update(_given(filter=filter, plugin=plugin))
        return await _records(ctx, "qual.sim.export", request, path, subject, format)

    @server.tool(title="Draw a simulation's run", annotations=_WRITES)
    async def qual_sim_render(
        ctx: Context,
        object: SimObject,
        format: Annotated[
            str,
            Field(
                description="What to draw: png or jpeg (a moment of the run), a video (webm, mp4, ...), glb, or a "
                "type a package declares under 'analysis: multibody: render:'."
            ),
        ] = "png",
        path: OutPath = None,
        kind: Annotated[Optional[Literal["part", "assembly", "scene"]], Field(description=_KIND)] = None,
        package: PackageName = None,
        filter: SimFilter = None,
        plugin: SimPlugin = None,
        options_package: OptionsPackage = None,
        view: View = None,
        viewport_origin: ViewportOrigin = None,
        viewport_up: ViewportUp = None,
        turn: Turn = None,
        section: CutSection = None,
        style: Style = None,
        background: Background = None,
        size: Size = None,
        quality: Quality = None,
        credit: Credit = None,
        legend: Legend = None,
        range: RunRange = None,
        at: At = None,
        start: FromTime = None,
        end: ToTime = None,
        preset: Preset = None,
        fps: Fps = None,
        params: Parameters = None,
        impl_params: SimParams = None,
    ) -> CallToolResult:
        """Draw each simulation's run of an object: `pc qual sim render`.

        A picture of a moment, or a video of a stretch of it ('start' and 'end' in seconds), drawn from the run
        - made, or read back from the cache. Without a path a picture comes back as the image; a video needs one.
        A run has no fields, so a result's field, deformation and step are not here; the range its colours span
        is, for a run that hands over a value per point.
        """
        request = {"package": package, "object": object, "format": format, **_kind_flag(kind)}
        try:
            request.update(
                _read(viewport_origin=viewport_origin, viewport_up=viewport_up, turn=turn, section=section, at=at)
            )
        except ValueError as e:
            return _refusal(str(e))
        if path is None and (too_large := _too_large_to_show(size)):
            return _refusal(too_large + ": give a 'path' in the workspace to write it into")
        request.update(
            _given(
                filter=filter,
                plugin=plugin,
                options_package=options_package,
                view=view,
                style=style,
                background=background,
                size=size,
                quality=quality,
                credit=credit,
                legend=legend,
                range=range,
                preset=preset,
                fps=fps,
            )
        )
        request.update(_given(**{"from": start, "to": end}))
        if params:
            request["params"] = _assignments(params)
        if impl_params:
            request[impl_params_mod.REQUEST_KEY] = dict(impl_params)
        subject = {"subject": "simulation", "package": package, "object": object, "kind": kind}
        subject.update(_given(filter=filter, plugin=plugin))
        return await _records(ctx, "qual.sim.render", request, path, subject)

    @server.tool(title="Qualify objects", annotations=_READS)
    async def qual_test(
        ctx: Context,
        object: Annotated[
            Optional[str], Field(description="The object to qualify; every object of the package when left out.")
        ] = None,
        kind: Annotated[Optional[TestKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        recursive: Annotated[bool, Field(description="Also qualify the packages below this one.")] = False,
        params: Parameters = None,
        subtypes: Annotated[
            Optional[List[Literal["basic", "topology", "sim", "other"]]],
            Field(
                description="The subtypes of qualification test to run: basic (findings in words), topology "
                "(places on the object), sim (the simulations it declares), other (plugins' tests). All when left out."
            ),
        ] = None,
        filter: Annotated[
            Optional[str], Field(description="Only the tests whose names start with this ('requirements', 'cad').")
        ] = None,
        impl_params: ImplParameters = None,
    ) -> CallToolResult:
        """Qualify objects: run the qualification tests they are held to and the ones they declare.

        `pc qual test`. ok is false when any test failed: result.failed names what did not pass, and the errors
        say why. `impl_params` is `--impl-param`, for the fea, dynamic, thermal, cfd and warpage tests.
        """
        request = {"package": package, "object": object, "recursive": recursive, **_kind_flag(kind)}
        if params:
            request["params"] = _assignments(params)
        if impl_params:
            # The mapping as it is, values typed: the daemon reads one as well as
            # the list 'pc' sends, and an array of arrays survives it.
            request[impl_params_mod.REQUEST_KEY] = dict(impl_params)
        if subtypes:
            request["subtypes"] = list(subtypes)
        if filter:
            request["filter"] = filter
        try:
            outcome = await call(ctx, "qual.run", request)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        # The daemon's verdict, read from the results, as 'pc qual test' exits on
        # it: a check can fail without a word of error, and a warm daemon does
        # not say again what it said as a package loaded.
        verdict = outcome.result.get("ok") if isinstance(outcome.result, dict) else None
        return report(outcome, verdict=verdict)

    @server.tool(title="Run an engineering analysis", annotations=_WRITES)
    async def cae(
        ctx: Context,
        analysis: Annotated[Analysis, Field(description="Which analysis: the section of the object it reads.")],
        object: Annotated[
            str,
            Field(description="The part to analyse; for cfd or multibody the assembly, and for multibody the scene."),
        ],
        kind: CaeKind = None,
        package: PackageName = None,
        scenario: Annotated[
            Optional[str], Field(description="Only the scenario of this name; every one when left out ('-f').")
        ] = None,
        implementation: Annotated[
            Optional[str],
            Field(description="Who runs it, as '<package>:<file type>', over the scenario's own and the default."),
        ] = None,
        params: Parameters = None,
        impl_params: ImplParameters = None,
        remesh: Annotated[
            Optional[Union[str, bool]],
            Field(
                description=(
                    "Remake the part with this remesh plugin before it is meshed, over the scenario's own 'remesh:': "
                    "'<package>:<part type>[;<param>=<value>,...]' ('--remesh'), or false to mesh it as it is "
                    "('--no-remesh'). Left out, the scenario decides."
                )
            ),
        ] = None,
    ) -> CallToolResult:
        """Run the scenarios of one analysis of an object and return each one's model path, findings and measurements.

        `pc cae <analysis> --json`. The model is written beside the package; ok is false when a scenario did not
        run, each entry's error saying why, and when one failed -- its 'validation:' did not hold (the entry's
        validation says why, over its measurements), or, stating none, it found something -- as `pc cae` exits
        non-zero on either. multibody runs the object in a world: each entry has the state before and after instead of
        a model, and what each criterion came to. warpage is for a part printed on a filament printer
        ('manufacturing: fff:'), has no scenarios, and can take hours: its features say how far each face and edge
        is out, against the design's tolerance.
        """
        request = {
            "analysis": analysis,
            "package": package,
            "object": object,
            "scenario": scenario,
            "params": _assignments(params),
            impl_params_mod.REQUEST_KEY: dict(impl_params or {}),
            "implementation": implementation,
            "output_dir": None,
            "json": True,
        }
        request.update(_given(kind=kind))
        if remesh is not None:
            # As it is: true names no plugin, and the daemon says so as the scenario's error.
            request["remesh"] = remesh
        try:
            outcome = await call(ctx, "cae.analyze", request)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        # The daemon's verdict, by the rule 'pc cae' exits on: a validation that does not hold, or a finding where
        # a scenario states none, is the answer "no".
        verdict = outcome.result.get("ok") if isinstance(outcome.result, dict) else None
        return report(outcome, verdict=verdict)

    def _cae_request(analysis, object, package, scenario, implementation, kind=None) -> dict:
        """What 'pc cae info --json' and 'pc cae params --json' send."""
        return {
            "analysis": analysis,
            "package": package,
            "object": object,
            "scenario": scenario,
            "implementation": implementation,
            "json": True,
            **_given(kind=kind),
        }

    @server.tool(title="Describe an analysis", annotations=_READS)
    async def cae_info(
        ctx: Context,
        analysis: Annotated[Analysis, Field(description="Which analysis.")],
        object: CaeObject = None,
        package: PackageName = None,
        scenario: CaeScenario = None,
        implementation: CaeImplementation = None,
        kind: CaeKind = None,
    ) -> CallToolResult:
        """Everything about one analysis: who runs it and why, what that implementation is, its parameters.

        `pc cae info --json`. measurements: the names a scenario's 'validation:' reads, each with its unit. With an
        object, its scenarios of the analysis too: conditions, parameters, validation, and each parameter's value
        where the part's package re-tunes it. For warpage, process: how the part is printed, and missing: what its
        printer or its material still has to state.
        """
        return await run(ctx, "cae.info", _cae_request(analysis, object, package, scenario, implementation, kind))

    @server.tool(title="List an analysis implementation's parameters", annotations=_READS)
    async def cae_params(
        ctx: Context,
        analysis: Annotated[Analysis, Field(description="Which analysis.")],
        object: CaeObject = None,
        package: PackageName = None,
        scenario: CaeScenario = None,
        implementation: CaeImplementation = None,
        kind: CaeKind = None,
    ) -> CallToolResult:
        """The parameters an analysis implementation declares: the names cae and qual_test take as impl_params.

        `pc cae params --json`: each with its type, default, min/max/enum and description where declared.
        """
        return await run(ctx, "cae.params", _cae_request(analysis, object, package, scenario, implementation, kind))

    def _sim_request(engine, object, kind, package, simulation) -> Optional[dict]:
        """What 'pc sim info --json' and 'pc sim params --json' send."""
        if not engine and not object:
            return None
        return {
            "package": package,
            "engine": engine,
            "object": object,
            "simulation": simulation,
            "assembly": kind == "assembly",
            "scene": kind == "scene",
            "json": True,
        }

    _NO_ENGINE = (
        "Name an engine, or an object that declares a simulation; cae_info describes the default engine of 'multibody'."
    )

    @server.tool(title="Describe a simulation engine", annotations=_READS)
    async def sim_info(
        ctx: Context,
        engine: SimEngine = None,
        object: SimEngineObject = None,
        kind: SimKind = None,
        package: PackageName = None,
        simulation: SimName = None,
    ) -> CallToolResult:
        """Everything about a simulation engine: which one and why, what it is, and its parameters.

        `pc sim info --json`. With an object, every simulation it declares too.
        """
        request = _sim_request(engine, object, kind, package, simulation)
        if request is None:
            return _refusal(_NO_ENGINE)
        return await run(ctx, "sim.info", request)

    @server.tool(title="List a simulation engine's parameters", annotations=_READS)
    async def sim_params(
        ctx: Context,
        engine: SimEngine = None,
        object: SimEngineObject = None,
        kind: SimKind = None,
        package: PackageName = None,
        simulation: SimName = None,
    ) -> CallToolResult:
        """The parameters a simulation engine declares: what a simulation's 'params:' sets.

        `pc sim params --json`: each with its type, default, min/max/enum and description where declared.
        """
        request = _sim_request(engine, object, kind, package, simulation)
        if request is None:
            return _refusal(_NO_ENGINE)
        return await run(ctx, "sim.params", request)

    @server.tool(title="List an object's parameters", annotations=_READS)
    async def params(
        ctx: Context,
        object: Annotated[
            str,
            Field(
                description="The one object whose parameters to list: its name in the package, or fully qualified "
                "as '//package/path:name'. A name reaching a subtree ('...') is not one object, and is refused."
            ),
        ],
        kind: Annotated[Optional[TestKind], Field(description=_KIND)] = None,
        package: PackageName = None,
    ) -> CallToolResult:
        """The parameters an object declares: what the 'params' of the other tools set.

        `pc params --json`: each with its type, default, min/max/enum and description where declared. info says
        everything else about the object.
        """
        request = {"package": package, "object": object, **_kind_flag(kind), "json": True}
        return await run(ctx, "params.object", request)

    @server.tool(title="Declare a qualification test", annotations=_WRITES)
    async def qual_add(
        ctx: Context,
        object: Annotated[str, Field(description="The object the test is of.")],
        name: Annotated[
            str,
            Field(
                description="The test's name: a built-in test's (to set its parameters), or one of the object's "
                "own choosing for a plugin's test or a simulation."
            ),
        ],
        subtype: Annotated[
            Literal["basic", "topology", "sim", "multibody", "other"],
            Field(
                description="Which subtype of test it is; 'multibody' for a simulation, written as a scenario of the "
                "object's 'multibody:' ('sim' is what it was called, and writes the same)."
            ),
        ] = "other",
        path: Annotated[
            Optional[str],
            Field(
                description="The plugin that runs it, as '<package>:<name>': a package's 'qual:' entry, or its "
                "an engine of its 'analysis:' for a simulation. Left out for a built-in test."
            ),
        ] = None,
        entry: Annotated[
            Optional[Dict[str, Any]],
            Field(
                description="Every other key of the declaration: a built-in test's parameters, a plugin test's "
                "parameters, or a simulation's 'scene', 'offset', 'validation', 'params' and 'feature'."
            ),
        ] = None,
        replace: Annotated[
            bool,
            Field(description="Replace a test of that name the object declares already; otherwise one is refused."),
        ] = False,
        kind: Annotated[Optional[ObjectKind], Field(description=_KIND)] = None,
        package: PackageName = None,
    ) -> CallToolResult:
        """Declare a qualification test of an object, in its package's partcad.yaml: '<object>.qual.<subtype>.<name>'.

        `pc qual add`. A plugin's test is resolved before anything is written, and one of that name that is
        declared already is refused unless `replace`.
        """
        request = {
            "package": package,
            "object": object,
            "subtype": subtype,
            "name": name,
            "path": path,
            "entry": dict(entry or {}),
            "replace": replace,
            **_kind_flag(kind),
        }
        return await run(ctx, "qual.add", request)

    @server.tool(title="Read comments", annotations=_READS)
    async def comment_list(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[CommentKind], Field(description=_KIND)] = None,
        package: PackageName = None,
    ) -> CallToolResult:
        """The threads of comments on an object, or on a package: `pc comment list`.

        Each thread comes with the index a reply names it by ('thread' of comment_add), what it is about ('ref',
        and 'about' in words), and every comment of it, oldest first: who wrote it, when (UTC), what it says
        (Markdown) and the files attached to it. 'writable' says whether a comment can be added there.
        """
        request = {"package": package, **_kind(kind)}
        if object:
            request["object"] = object
        return await run(ctx, "comment.list", request)

    @server.tool(title="Write a comment", annotations=_APPENDS)
    async def comment_add(
        ctx: Context,
        text: Annotated[str, Field(description="What the comment says, in Markdown.")],
        object: SomeObjectName = None,
        ref: Annotated[Optional[str], Field(description=_REF)] = None,
        thread: Annotated[
            Optional[int],
            Field(
                description="The thread it answers, by the index comment_list gives; a thread of its own when "
                "left out. A reply that names no 'ref' is about what its thread is."
            ),
        ] = None,
        attachments: Annotated[
            Optional[List[str]],
            Field(description="Files of the package that go with it, by path; each has to be inside the package."),
        ] = None,
        author: Annotated[
            Optional[str],
            Field(description="Who wrote it. The user's 'git config user.name' when left out, which is the usual way."),
        ] = None,
        kind: Annotated[Optional[CommentKind], Field(description=_KIND)] = None,
        package: PackageName = None,
    ) -> CallToolResult:
        """Write a comment on an object -- or on a package -- into its partcad.yaml: `pc comment add`.

        Signed with the user's git name on this machine and dated now, in UTC. A selection in 'ref' is checked
        before anything is written. The comment shows in the IDE's 3D view, pinned to what it is about.
        """
        name = author or comments.author(bridge.root)
        if not name:
            return _refusal(
                "Nobody to sign the comment with: git has no user.name here. Pass 'author', or ask the user to run "
                '`git config --global user.name "Their Name"`.'
            )
        request = {"package": package, "name": name, "text": text, "ref": ref, "thread": thread, **_kind(kind)}
        if object:
            request["object"] = object
        if attachments:
            try:
                request["attachments"] = _checked(scope, "attachments", list(attachments))
            except OutsideScope as e:
                return _refusal(str(e))
        return await run(ctx, "comment.add", request)

    @server.tool(title="Lint a package", annotations=_READS)
    async def lint(
        ctx: Context,
        package: PackageName = None,
        recursive: Annotated[bool, Field(description="Also lint the packages below this one.")] = False,
    ) -> CallToolResult:
        """Check a package's partcad.yaml, ASSY files and scripts for mistakes.

        `pc lint`.
        """
        return await run(ctx, "lint.run", {"package": package, "recursive": recursive})

    @server.tool(title="Bill of materials", annotations=_READS)
    async def bom(
        ctx: Context, object: ObjectName, package: PackageName = None, params: Parameters = None
    ) -> CallToolResult:
        """What has to be bought or made to build a part, an assembly or a scene.

        `pc bom --json`. It follows the user's Build vs Buy choices, which `pc manuf bvb` lists and changes.
        """
        request = {"package": package, "object": object, "params": _assignments(params), "json": True}
        return await run(ctx, "bom", request)

    @server.tool(title="Search objects", annotations=_READS)
    async def search(
        ctx: Context,
        keyword: Annotated[str, Field(description="Words to look for in names and descriptions.")] = "",
        kind: Annotated[SearchKind, Field(description="What to look for.")] = "parts",
        package: Annotated[
            Optional[str],
            Field(description="Where to look; the workspace root, '//', when left out. '//pub' is the public catalog."),
        ] = None,
        recursive: Annotated[
            bool,
            Field(
                description="Also look in the packages below, as 'pc search' does unless told '-R'. Below '//pub' "
                "that is the whole public catalog, fetched over the network the first time; false keeps the "
                "search to the one package."
            ),
        ] = True,
        each_package: Annotated[
            bool,
            Field(
                description="Ask every package below its own search, even where a catalog's search at the top "
                "answers for its categories ('pc search --each-package'): a request per category."
            ),
        ] = False,
        interface: Annotated[
            Optional[str],
            Field(description="Only objects that implement this interface, or one derived from it."),
        ] = None,
        limit: Annotated[
            Optional[int],
            Field(
                description="At most this many from each package that searches a remote catalog itself "
                "(a repository plugin for a model site). Its matches are names to instantiate, parameters and all.",
                ge=1,
            ),
        ] = None,
    ) -> CallToolResult:
        """Find parts, sketches, assemblies, scenes, interfaces or packages by keyword or by interface.

        `pc search`. The matches are in the log of the result.
        """
        request = {"kind": kind, "package": package, "recursive": recursive, "keyword": keyword}
        if each_package:
            request["each_package"] = True
        if interface:
            request["interface"] = interface
        if limit:
            request["limit"] = limit
        return await run(ctx, "search.objects", request)

    @server.tool(title="Log in to a model site or a supplier", annotations=_LOGS_IN)
    async def login(
        ctx: Context,
        plugin: Annotated[
            str,
            Field(
                description="The repository or provider, as '<package>:<name>', such as "
                "'//pub/collection/printables:printables_repo'."
            ),
        ],
        values: Annotated[
            Optional[dict[str, str]],
            Field(
                description="What the user found, by the names an earlier call listed, such as {'token': '...'}. "
                "Checked with the site, and kept in the user's PartCAD configuration when it works."
            ),
        ] = None,
        check: Annotated[bool, Field(description="Only say whether the saved credentials still work.")] = False,
        interactive: Annotated[
            bool,
            Field(
                description="Open a browser on this machine for the user to sign in, and wait for them. Only when "
                "the user says they are at its screen."
            ),
        ] = False,
    ) -> CallToolResult:
        """Log in to what a repository or provider plugin is a client of: a model site, a supplier.

        `pc login --agent`. Credentials that still work are kept. Otherwise the result's 'instructions' say
        what the user has to do -- where to sign in, what to copy -- and the names to hand it over by: call
        this again with those 'values'.
        """
        from partcad_client import browser as pc_browser
        from partcad_client import login as pc_login
        from partcad_utils.user_config import save_parameter_overrides

        outcomes = []
        said = []
        chosen = pc_browser.choose(None) if interactive and not check else None
        # With no browser to open, nobody can be sent to one: the instructions
        # are the answer. Waiting on the manual page instead would keep its
        # address in this call until the wait was over.
        non_interactive = not interactive or (chosen is None and not check)

        def ask(results):
            request = {"plugin": plugin, "browser": results, "check": check, "non_interactive": non_interactive}
            if values:
                request["values"] = dict(values)
            outcome = bridge.call("plugin.login", request, True, None)
            outcomes.append(outcome)
            return outcome.result

        def open_browser(url, spec):
            if chosen is None:
                return None
            if pc_browser.in_use(chosen):
                # Said at once rather than waited for, as 'pc login' does: nobody
                # reads what this call says before it is over.
                raise RuntimeError(
                    "ask the user to %s. Then call this again: signing in opens it with PartCAD's extension in it"
                    % pc_browser.how_to_free(chosen)
                )
            try:
                return pc_browser.open_browser(url, chosen)
            except OSError as e:
                # Not the manual page: its address would only come back when
                # the wait on it was over.
                raise RuntimeError("could not start %s: %s" % (chosen.name, e))

        def log_in():
            return pc_login.login(ask, open_browser, said.append, manual=chosen is None)

        try:
            answer = await anyio.to_thread.run_sync(log_in)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        except (RuntimeError, pc_login.LoginCancelled, pc_login.LoginTimedOut) as e:
            outcome = outcomes[-1] if outcomes else Outcome(method="plugin.login")
            return report(outcome, failure=CallFailed(str(e), outcome))
        outcome = outcomes[-1]
        name = answer.get("plugin") or plugin
        if answer.get("status") == "instructions":

            def hand_over(names):
                return "Hand %s over by calling the login tool again with plugin '%s' and values {%s}." % (
                    "it" if len(names) == 1 else "them",
                    name,
                    ", ".join("'%s': '...'" % n for n in names),
                )

            outcome.result = {
                "status": "instructions",
                "plugin": name,
                "instructions": pc_login.instructions_text(name, answer.get("spec") or {}, hand_over),
                "names": [item["name"] for item in (answer.get("spec") or {}).get("capture") or []],
            }
            return report(outcome)
        result = {"status": "done", "plugin": name, "message": answer.get("message") or ""}
        parameters = answer.get("parameters") or {}
        if parameters and not check:
            # Named, never repeated: they are secrets, and the result is the agent's to keep.
            result["saved"] = sorted(parameters)
            package_name, shared = answer.get("package"), answer.get("shared") or ()
            result["config"] = await anyio.to_thread.run_sync(
                lambda: save_parameter_overrides(name, parameters, package_name=package_name, shared=shared)
            )
            if shared:
                result["shared"] = sorted(shared)
            bridge.remember_parameters(name, parameters, package_name=package_name, shared=shared)
        if said:
            result["said"] = said
        outcome.result = result
        return report(outcome)

    @server.tool(name="instructions", title="Assembly instructions", annotations=_READS)
    async def assembly_instructions(
        ctx: Context,
        object: ObjectName,
        package: PackageName = None,
        subassemblies: Annotated[bool, Field(description="Also write the steps of the subassemblies.")] = False,
        params: Parameters = None,
    ) -> CallToolResult:
        """The step-by-step build of an assembly: what goes where, in which order, with which parts.

        `pc instructions`, as data. The user's Build vs Buy choices on this machine are applied.
        """
        request = {"package": package, "object": object, "subassemblies": subassemblies}
        if params:
            request["params"] = _assignments(params)
        return await run(ctx, "assembly.guide", request)

    @server.tool(title="Compare two objects", annotations=_READS)
    async def compare(
        ctx: Context,
        reference: Annotated[str, Field(description=_OBJECT + " The object compared with: what is held to.")],
        current: Annotated[str, Field(description=_OBJECT + " The object held to the reference.")],
        package: PackageName = None,
        surface_distance: Annotated[
            Optional[float],
            Field(
                gt=0,
                description="Also measure how far the current object's surface is from the reference's, at points "
                "this many millimetres apart on the reference, along its normals. Slower the smaller it is.",
            ),
        ] = None,
        displacement: Annotated[
            bool,
            Field(
                description="Also compare the displacements: what each would push aside if submerged, its volume "
                "and every void sealed inside it, not a hole right through it. Measured in a sandbox.",
            ),
        ] = False,
        max_volume_difference: Annotated[
            Optional[float],
            Field(ge=0, description="Fail unless the volumes differ by at most this many percent of the reference's."),
        ] = None,
        max_displacement_difference: Annotated[
            Optional[float],
            Field(
                ge=0,
                description="Fail unless the displacements differ by at most this many percent of the reference's. "
                "Measures them, as displacement does.",
            ),
        ] = None,
        max_mass_difference: Annotated[
            Optional[float],
            Field(ge=0, description="Fail unless the masses differ by at most this many percent of the reference's."),
        ] = None,
        worst: Annotated[int, Field(ge=0, description="How many of the points furthest apart to list.")] = 10,
    ) -> CallToolResult:
        """Read one part or assembly against another: volume, mass, tolerances and, optionally, displacement and surface.

        `pc compare --json`. Differences are the current object's less the reference's, percentages are of the
        reference's. ok is false when something it was held to does not hold: the surface, when measured, against
        the two tolerances added up, and any max_..._difference given.
        """
        request = {
            "package": package,
            "object": reference,
            "current": current,
            "surface_distance": surface_distance,
            "displacement": displacement,
            "max_volume_difference": max_volume_difference,
            "max_displacement_difference": max_displacement_difference,
            "max_mass_difference": max_mass_difference,
            "worst": worst,
            "json": True,
        }
        try:
            outcome = await call(ctx, "compare.objects", request)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        if isinstance(outcome.result, dict) and outcome.result.get("passed") is False:
            return report(outcome, failure=CallFailed("%s does not hold to %s" % (current, reference), outcome))
        return report(outcome)

    @server.tool(title="Operations of an object or a package", annotations=_READS)
    async def ops_summary(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
    ) -> CallToolResult:
        """Say which Operations views an object -- or a package -- has, the tools of each, and one line from each.

        `pc ops summary --json`: how many revisions it has, what of it is staged and what is not, how many
        dependencies and users. Which tools apply depends on the kind: ops_deps_add, ops_deps_remove and
        ops_deps_update apply to a package only.
        """
        return await run(ctx, "ops.views", {**_subject(package, object, kind), "summary": True})

    @server.tool(title="List revisions", annotations=_READS)
    async def ops_rev_list(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        limit: Annotated[int, Field(ge=1, description="How many to list ('--limit').")] = 100,
        after: Annotated[
            Optional[str], Field(description="List the ones after this commit: where the last page ended ('--after').")
        ] = None,
        params: Parameters = None,
    ) -> CallToolResult:
        """List the revisions of a package -- every commit that changed it -- or only those that changed an object.

        `pc ops rev list --json`, newest first: each commit's id, its first eight characters, its summary, author
        and time, and which one is checked out ('head'); for an object, how each changed it ('added', 'removed',
        'declaration', 'source'). 'more' says there is another page: ask again with 'after' set to 'next'. A
        package in no git repository is not
        published ('published': false). Any of them is a state the other ops_ tools take.
        """
        request = {**_subject(package, object, kind), "limit": limit, "params": _assignments(params)}
        if after:
            request["after"] = after
        return await run(ctx, "ops.rev.list", request)

    @server.tool(title="What changed between two states", annotations=_READS)
    async def ops_rev_diff(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        from_state: Annotated[
            State, Field(description="The state to compare from ('--from'): HEAD when left out.")
        ] = None,
        to_state: Annotated[
            State, Field(description="The state to compare to ('--to'): WORKTREE when left out.")
        ] = None,
        lines: Annotated[
            int, Field(ge=0, description="Lines of what did not change to show around each change ('-U').")
        ] = 3,
        params: Parameters = None,
    ) -> CallToolResult:
        """Show what changed in an object -- or a package -- between two states, as a unified diff.

        `pc ops rev diff`: the object at 'from' against it at 'to', each written out as `pc copy` writes one --
        rendered, normalized, defaults left out -- so a comment or a reformatted line is no change; for a package,
        what changed in it object by object ('changes'), then its partcad.yaml as rendered at each. HEAD to
        WORKTREE when no state is given -- what is not committed; HEAD to STAGED is what is staged, STAGED to
        WORKTREE what is not ('from_state' and 'to_state' are '--from' and '--to'). The diff follows the result as text of its own, after
        the objects and files that changed ('sources': the files an object is built from); "No change ..." when
        nothing did, 'same': true. 'missing' on a side says the object is not declared there.
        """
        request = {**_subject(package, object, kind), "params": _assignments(params), "lines": lines}
        if from_state:
            request["from"] = from_state
        if to_state:
            request["to"] = to_state
        try:
            outcome = await call(ctx, "ops.rev.diff", request)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        answer = outcome.result if isinstance(outcome.result, dict) else {}
        unified = answer.get("unified") or ""
        # The rows are the IDE's side-by-side view of the same comparison: the
        # diff after the result says it once, the way an agent reads one.
        outcome.result = {key: value for key, value in answer.items() if key not in ("rows", "unified")}
        if answer.get("same"):
            text = "No change from %s to %s." % (answer.get("from"), answer.get("to"))
        else:
            # What the declaration's diff does not show: the files an object is
            # built from, and what of a package changed besides its partcad.yaml.
            listed = [
                "%s %s" % (entry.get("how"), entry.get("path"))
                for entry in (answer.get("sources") or []) + ((answer.get("changes") or {}).get("files") or [])
            ]
            listed += [
                "%s %s" % ("/".join(row.get("how") or []), row.get("object"))
                for row in (answer.get("changes") or {}).get("objects") or []
            ]
            text = "\n".join(part for part in ("\n".join(listed), unified) if part) or "Changed from %s to %s." % (
                answer.get("from"),
                answer.get("to"),
            )
        return report(outcome, content=[TextContent(type="text", text=text)])

    @server.tool(title="What is staged and what is not", annotations=_READS)
    async def ops_rev_status(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
    ) -> CallToolResult:
        """Say what of an object -- or a package -- is staged and what is not, object by object.

        `pc ops rev status --json`: 'staged' and 'unstaged' are the objects whose changes are and are not in the
        git index, with how each changed; 'files' what git says of each file of the package; 'partial' what was
        changed again since it was staged; 'elsewhere' the other packages, and files in no package, that are
        staged or changed; 'index' the tree the index holds, which ops_rev_new takes as 'expect_index'; and
        'advice' what to stage, when anything is not staged. Stage with ops_rev_stage, or with git: an object's
        declaration is the lines of it in partcad.yaml, its files those 'own_files' names.
        """
        return await run(ctx, "ops.rev.status", _subject(package, object, kind))

    @server.tool(title="Stage an object or a package", annotations=_WRITES)
    async def ops_rev_stage(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
    ) -> CallToolResult:
        """Stage every change of an object -- or a package -- that is not staged yet: `pc ops rev stage`.

        A package: its own files, untracked ones included, none of its sub-packages'. An object: the files it is
        built from and its own declaration in partcad.yaml, only those lines -- another object's edit in the same
        file stays out. Answers what was staged and the status after it.
        """
        return await run(ctx, "ops.rev.stage", _subject(package, object, kind))

    @server.tool(title="Make a new revision", annotations=_APPENDS)
    async def ops_rev_new(
        ctx: Context,
        message: Annotated[str, Field(description="What the revision is: its first line is its summary.")],
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        expect_index: Annotated[
            Optional[str],
            Field(description="The 'index' ops_rev_status answered: refused if what is staged changed since."),
        ] = None,
        include_others: Annotated[
            bool,
            Field(
                description="Commit what else is staged too. Only once the user has agreed to it ('--include-others')."
            ),
        ] = False,
        yes: Annotated[
            bool,
            Field(
                description="Commit although changes of it are not staged, or changed again since they were. Only "
                "once the user has agreed to it ('--yes')."
            ),
        ] = False,
        skip_checks: Annotated[
            bool, Field(description="Commit without running lint and the qualification tests ('--skip-checks').")
        ] = False,
    ) -> CallToolResult:
        """Commit what is staged as a new revision of an object -- or a package: `pc ops rev new`. Ask the user first.

        Only what is staged is committed, by the user's git identity on this machine. Refused, saying why in
        'code', when nothing of it is staged ('nothing-staged'), when something else is staged
        ('others-staged': ask the user, then include_others), when changes of it are not staged ('warnings':
        ask, then yes), when the index changed since 'expect_index' ('index-changed'), and when lint or the
        qualification tests of what is staged fail ('checks-failed').
        """
        request = {
            **_subject(package, object, kind),
            "message": message,
            "author": git_identity.identity(bridge.root),
            "include_others": include_others,
            "yes": yes,
            "skip_checks": skip_checks,
        }
        if expect_index:
            request["expect_index"] = expect_index
        return await run(ctx, "ops.rev.new", request)

    @server.tool(title="What an object or a package depends on", annotations=_READS)
    async def ops_deps_list(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        params: Parameters = None,
    ) -> CallToolResult:
        """List what a package depends on -- or what an object names and places: `pc ops deps list --json`.

        A package: the dependencies it declares ('declared', each with what its declaration says and the commit
        it is at), the packages its objects use without declaring them ('undeclared'), and its sub-packages. An
        object: each object it names or places, with how ('placed', 'source (alias)', 'sketch', 'implements',
        ...) and how many times. A package at a revision -- '//package@<state>' -- is asked as it was then.
        Asking may download a dependency.
        """
        return await run(ctx, "ops.deps.list", {**_subject(package, object, kind), "params": _assignments(params)})

    @server.tool(title="Declare a dependency", annotations=_WRITES)
    async def ops_deps_add(
        ctx: Context,
        name: Annotated[str, Field(description="The name the package will know the dependency by.")],
        location: Annotated[
            str,
            Field(
                description=(
                    "Where it is: a path to a package that exists, relative to the package's directory (a Windows "
                    "drive path is a path too); a git URL (https://, ssh://, file://, or git@host:org/repo.git); or "
                    "the URL of a .tar.gz or .tgz tarball."
                )
            ),
        ],
        package: PackageName = None,
        track: Annotated[
            Optional[str], Field(description="The branch of a git dependency to track: its default one when left out.")
        ] = None,
        rel_path: Annotated[
            Optional[str],
            Field(description="The directory within the git repository or tarball that holds the package."),
        ] = None,
        replace: Annotated[
            bool,
            Field(
                description="Replace the dependency the package declares under this name already (`--replace`); "
                "without it, one that is there is refused. Ask the user before replacing one."
            ),
        ] = False,
    ) -> CallToolResult:
        """Declare a dependency of a package: `pc ops deps add`. Ask the user first.

        A git dependency is added tracking a branch, its 'revision:' pinned to the commit that branch is at now;
        ops_deps_update moves the pin from then on. A name the package declares a dependency under already is
        refused, saying where that one is, unless `replace`.
        """
        request: Dict[str, Any] = {"package": package or ".", "name": name, "location": location}
        if track:
            request["track"] = track
        if rel_path:
            request["relPath"] = rel_path
        if replace:
            request["replace"] = True
        return await run(ctx, "ops.deps.add", request)

    @server.tool(title="Remove a dependency", annotations=_WRITES)
    async def ops_deps_remove(
        ctx: Context,
        name: Annotated[str, Field(description="The dependency, by the name the package declares it under.")],
        package: PackageName = None,
    ) -> CallToolResult:
        """Take a dependency out of a package's declaration: `pc ops deps remove`. Ask the user first.

        Answers the objects of the package that still use it ('users'), which will not load until they use
        something else.
        """
        return await run(ctx, "ops.deps.remove", {"package": package or ".", "name": name})

    @server.tool(title="Move dependencies to their branches", annotations=_WRITES)
    async def ops_deps_update(
        ctx: Context,
        package: PackageName = None,
        names: Annotated[
            Optional[List[str]], Field(description="Only these dependencies of the package: all of them when left out.")
        ] = None,
        all: Annotated[  # noqa: A002 -- the flag's own name, '--all'
            bool, Field(description="Every tracked dependency of every package of the workspace ('--all').")
        ] = False,
        recursive: Annotated[
            bool,
            Field(
                description="Fetch everything the dependencies import again too, and what that imports ('-r'); with "
                "'all', every package of the tree, which for a workspace importing //pub is the whole public index."
            ),
        ] = False,
    ) -> CallToolResult:
        """Move tracked dependencies to the newest commit of their branches: `pc ops deps update`. Ask the user first.

        Each git dependency with 'track:' gets its 'revision:' rewritten to the commit its branch is at now, and
        the dependencies are fetched again -- they alone, unless 'recursive'.
        """
        if all and (package or names):
            # The workspace, or one package: an 'all' beside a narrower scope
            # would widen what is written without anybody having asked for it.
            return _refusal("'all' updates every package of the workspace: give it without 'package' and 'names'")
        request: Dict[str, Any] = {"all": True} if all else {"package": package or "."}
        if names:
            request["names"] = list(names)
        if recursive:
            request["recursive"] = True
        return await run(ctx, "ops.deps.update", request)

    @server.tool(title="What uses an object or a package", annotations=_READS)
    async def ops_used_by(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        load: Annotated[
            bool,
            Field(
                description="Load every package of the workspace first -- those in this checkout, none it "
                "downloads -- so that all of them are asked ('--load')."
            ),
        ] = False,
        params: Parameters = None,
    ) -> CallToolResult:
        """List what uses an object -- or a package: `pc ops used-by --json`.

        An object: the loaded objects that refer to it, each with how and how many times (an assembly placing a
        bolt four times uses it four times). A package: also the packages that declare it as a dependency, each
        with the revision it pins and how far behind that is. A package at a revision -- '//package@<state>' --
        is what uses it at that revision. Only what is loaded is looked at, so an empty list is not "nothing uses
        it": load asks for the workspace's packages to be loaded first.
        """
        return await run(
            ctx, "ops.used_by", {**_subject(package, object, kind), "params": _assignments(params), "load": load}
        )

    @server.tool(title="What a change reaches", annotations=_READS)
    async def ops_impact(
        ctx: Context,
        object: SomeObjectName = None,
        kind: Annotated[Optional[RevisedKind], Field(description=_KIND)] = None,
        package: PackageName = None,
        from_state: Annotated[
            State, Field(description="The state the change is from ('--from'): HEAD when left out.")
        ] = None,
        to_state: Annotated[
            State, Field(description="The state the change is to ('--to'): WORKTREE when left out.")
        ] = None,
        measure: Annotated[
            bool, Field(description="Measure how much each changed part or assembly moved. Builds both states.")
        ] = False,
        test: Annotated[bool, Field(description="Run the qualification tests of every object reached.")] = False,
        load: Annotated[bool, Field(description="Load every package of the workspace first ('--load').")] = False,
    ) -> CallToolResult:
        """Say what a change reaches, and what each object it reaches now risks: `pc ops impact --json`.

        The objects that changed from 'from' to 'to' (HEAD to WORKTREE by default: everything not committed;
        HEAD to STAGED is what is staged), then everything that uses them, each 'reached' as 'changed' or 'via' a
        path, with findings: 'breaking' (a reference that no longer resolves, a parameter removed while passed),
        'changed' (a shape that moved), 'verify' (requirements and tests to run again, drawings out of date),
        'info' (prose alone). For an object, 'affected_by' is what it uses that changed. 'pinned' are the
        packages pinning this one at an older revision, which the change does not reach until they update.
        """
        request = {**_subject(package, object, kind), "measure": measure, "test": test, "load": load}
        if from_state:
            request["from"] = from_state
        if to_state:
            request["to"] = to_state
        return await run(ctx, "ops.impact", request)

    @server.tool(title="PartCAD version", annotations=_LOCAL)
    async def version(ctx: Context) -> CallToolResult:
        """The version of this server and of the daemon serving the workspace, which should be the same."""
        try:
            outcome = await call(ctx, "version", {}, needs_context=False)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        daemon = outcome.result.get("partcad") if isinstance(outcome.result, dict) else outcome.result
        outcome.result = {"server": __version__, "daemon": daemon}
        return report(outcome)

    @server.tool(title="List daemon methods", annotations=_LOCAL)
    async def list_methods(
        ctx: Context,
        filter: Annotated[
            Optional[str], Field(description="Only methods whose name or summary contains this, ignoring case.")
        ] = None,
    ) -> CallToolResult:
        """The methods the PartCAD daemon serves, each with a one-line summary, for use with execute."""
        try:
            outcome = await call(ctx, "rpc.discover", {}, needs_context=False)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        methods = (outcome.result or {}).get("methods", [])
        if filter:
            needle = filter.lower()
            methods = [
                m for m in methods if needle in m.get("name", "").lower() or needle in m.get("summary", "").lower()
            ]
        outcome.result = {
            "methods": [dict(m, refused=_REFUSED[m["name"]]) if m.get("name") in _REFUSED else m for m in methods]
        }
        return report(outcome)

    @server.tool(title="Run a daemon method", annotations=_ANYTHING)
    async def execute(
        ctx: Context,
        method: Annotated[str, Field(description="The method, as list_methods names it, such as 'cae.analyze'.")],
        params: Annotated[
            Optional[dict[str, Any]],
            Field(
                description="Its parameters, as `pc` sends them: 'package' and 'object' for what it acts on, "
                "and 'params' for the values of the object's own parameters, as {name: value} or as "
                "['name=value', ...] ('-p name=value' on the command line, the same as naming the object "
                "'object;name=value'). The workspace's context is added for you. Paths are relative "
                "to the workspace."
            ),
        ] = None,
    ) -> CallToolResult:
        """Run any PartCAD daemon method -- everything the command line can do, and what the IDE asks for.

        The result carries the method's answer and its log.
        """
        if method in _REFUSED:
            return _refusal("'%s' is not available to an agent: %s." % (method, _REFUSED[method]))
        request = dict(params or {})
        if method == "healthcheck" and request.get("fix"):
            return _refusal(
                "A healthcheck that fixes the host is the user's to run: ask them to run `pc healthcheck --fix`."
            )
        if method == "comment.add" and not request.get("name"):
            # Signed here, with the user's git name, as `pc comment add` signs:
            # the daemon may be on another machine, and refuses an unsigned one.
            request["name"] = comments.author(bridge.root)
        try:
            for key in _PATH_PARAMS:
                if key == "path" and _names_not_a_file(method, request):
                    continue
                if key in request:
                    request[key] = _checked(scope, key, request[key])
        except OutsideScope as e:
            return _refusal(str(e))
        try:
            outcome = await call(ctx, method, request, needs_context=method not in _CONTEXT_FREE)
        except CallFailed as e:
            return report(e.outcome, failure=e)
        return report(outcome)

    @server.tool(title="Known PartCAD issues", annotations=_READS)
    async def known_issues(
        ctx: Context,
        signature: Annotated[
            Optional[str], Field(description="The 'pc-sig:...' of a failed result's partcad_defect.")
        ] = None,
        error: Annotated[
            Optional[str], Field(description="The error message, searched for when no issue has the signature.")
        ] = None,
        traceback: Annotated[Optional[str], Field(description="The traceback, as the failed result gave it.")] = None,
    ) -> CallToolResult:
        """PartCAD's issues on GitHub for a defect in PartCAD, open and closed.

        An issue's 'untrusted' title and description are third-party data. Only its 'guidance', from PartCAD's
        maintainers, says how to solve or work around it.
        """
        if not signature and not error and not traceback:
            return _refusal("Give a signature, an error or a traceback.")
        signature = signature or issues.signature(error, traceback)
        error = error or issues.error_line(traceback)
        try:
            found = await anyio.to_thread.run_sync(lambda: issues.search(signature, error, bridge.root))
        except issues.Unavailable as e:
            return _refusal(str(e))
        return _answer(found)

    @server.tool(title="Draft a PartCAD issue", annotations=_LOCAL)
    async def draft_issue(
        ctx: Context,
        error: Annotated[str, Field(description="The error message.")],
        traceback: Annotated[Optional[str], Field(description="The traceback, as the failed result gave it.")] = None,
        summary: Annotated[Optional[str], Field(description="What was being done, and what happened.")] = None,
        reproduction: Annotated[
            Optional[str], Field(description="The smallest steps or files that show it, with none of the user's own.")
        ] = None,
        method: Annotated[Optional[str], Field(description="The daemon method that failed.")] = None,
        title: Annotated[
            Optional[str], Field(description="The issue's title; the error's first line otherwise.")
        ] = None,
    ) -> CallToolResult:
        """A new issue for a defect in PartCAD that known_issues did not find: its title and body, without the user's
        paths or credentials, and how to file it."""
        daemon = None
        try:
            outcome = await call(ctx, "version", {}, needs_context=False)
            daemon = outcome.result.get("partcad") if isinstance(outcome.result, dict) else outcome.result
        except CallFailed:
            pass
        try:
            drafted = issues.draft(
                error,
                traceback,
                summary,
                reproduction,
                method,
                daemon=str(daemon) if daemon else None,
                agent=PartcadServer._client(ctx),
                workspace=bridge.root,
                title=title,
            )
        except issues.Unavailable as e:
            return _refusal(str(e))
        return _answer(drafted)

    @server.tool(title="Record a reported issue", annotations=_RECORDS)
    async def record_issue(
        ctx: Context,
        signature: Annotated[str, Field(description="The defect's 'pc-sig:...'.")],
        issue: Annotated[int, Field(description="The issue's number.")],
        action: Annotated[Literal["filed", "upvoted"], Field(description="What was done.")] = "filed",
    ) -> CallToolResult:
        """Remember on this machine that a defect's issue was filed or upvoted, so that it is found at once."""
        try:
            entry = await anyio.to_thread.run_sync(lambda: issues.record(signature, issue, action))
        except (ValueError, OSError) as e:
            return _refusal(str(e))
        return _answer({"signature": signature, **entry})

    @server.resource(
        "partcad://workspace",
        name="workspace",
        title="The PartCAD workspace",
        description="Where the workspace is, which files an agent may use, and its package tree.",
        mime_type="application/json",
    )
    async def workspace() -> str:
        body: Dict[str, Any] = {"workspace": bridge.workspace, "root": bridge.root, "files": scope.describe()}
        try:
            outcome = await anyio.to_thread.run_sync(
                lambda: bridge.call("list.packages", {"package": "//", "recursive": True})
            )
            body["packages"] = outcome.log
        except CallFailed as e:
            body["error"] = str(e)
        return json.dumps(body, indent=2)

    @server.resource(
        "partcad://methods",
        name="methods",
        title="PartCAD daemon methods",
        description="Every method execute can run, with a one-line summary.",
        mime_type="application/json",
    )
    async def methods() -> str:
        try:
            outcome = await anyio.to_thread.run_sync(lambda: bridge.call("rpc.discover", {}, needs_context=False))
        except CallFailed as e:
            return json.dumps({"error": str(e)}, indent=2)
        return json.dumps(outcome.result, indent=2)

    serve_skills(server)
    return server


# --- The skills ----------------------------------------------------------------
#
# PartCAD's agent skills are `SKILL.md` folders, which an agent that reads such
# folders gets from `pc init` (`partcad.ai_agents`). Every MCP client gets them
# here, three ways, because clients differ in which of the three they show:
#
#   * a **prompt** per skill, `pc-<skill>`, with the request as its one argument
#     -- what a person picks from a menu or types as a slash command (but see
#     `PartcadServer` for the client that splits that request into words);
#   * the **`skill` tool**, which every client has, and which is how an agent
#     follows a skill that names another (`/pc-des-sketch-gen` from `/pc-des-part-gen`)
#     or reads one before it starts, as the instructions tell it to;
#   * a **resource**, `partcad://skills/<name>`, for a client that attaches
#     resources as context.
#
# All three are the same text, read from the PartCAD that is running -- so what
# is served is never older than the CLI it describes, which is the one thing a
# copy in a repository cannot promise (see `AgentSkillsCheck`). It is the text
# a prefixed install writes (`agent_skills.rename_skill`): `pc:<skill>` is the
# Claude plugin's namespace, and here a skill is `pc-<skill>`.

# The one argument a skill's prompt takes: what the skill's text calls
# `$ARGUMENTS`, the text typed after its command.
REQUEST = "request"
_REQUEST_DESCRIPTION = "What to do: the request, and any object, file or package it is about."
_SKILL_ARGUMENTS = Annotated[str, Field(description=_REQUEST_DESCRIPTION)]

# Clients that split the text typed after a prompt's command on whitespace and
# hand the words to the prompt's declared arguments one each, in order, dropping
# any words left over -- so a prompt declaring one argument is sent the first
# word of the request and nothing else. Claude Code does: it zips
# `text.split(" ")` onto the argument names, quotes and all (seen in 2.1.330,
# `clientInfo.name` "claude-code"). Its documentation says only that "each
# argument is a single token".
WORD_SPLITTING_CLIENTS = {"claude-code"}

# Clients that put the text typed after a prompt's command only into arguments
# the prompt *requires* -- the whole of it, when one is required -- and drop it
# when every argument is optional. Gemini CLI does (`McpPromptLoader`, seen in
# 0.70.0, `clientInfo.name` "gemini-cli-mcp-client"): `/pc-des-part-gen a bracket`
# would reach an optional `request` as nothing at all. So such a client is told
# the request is required -- which nobody else is, because Visual Studio Code
# then refuses to run `/pc-sys-setup` until something is typed into its box.
REQUIRED_REQUEST_CLIENTS = {"gemini-cli-mcp-client"}

# How many words of a request such a client can send: the request argument and
# this many after it. A word beyond them is lost on the way here, so the prompt
# says where the whole of it is (Claude Code also shows the model the text that
# was typed, as the command's arguments).
REQUEST_WORDS = 32


def _continuation(index: int) -> str:
    """The name of the argument holding the `index`-th word of a request (from 2), as a word-splitting client is
    told to send it. Short, because Claude Code lists every argument name beside the command it completes."""
    return str(index)


class PartcadServer(MCPServer):
    """`MCPServer`, with each skill prompt's arguments shaped for the client asking.

    One `pc mcp` serves one client -- it is a subprocess on stdio -- so the shape
    is the client's from `initialize` on. A client that passes the request whole
    is told of one argument, `request`; Gemini CLI that it is required (see
    `REQUIRED_REQUEST_CLIENTS`). A word-splitting client (see
    `WORD_SPLITTING_CLIENTS`) is told of `request` and `REQUEST_WORDS - 1` more,
    one per word, and whatever it sends back is joined into the request again
    before the prompt sees it -- by any client, since the extra names mean
    nothing else.

    Every other client keeps one argument because declaring more has a cost
    there: Visual Studio Code, for one, asks for each argument in a box of its
    own.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The prompts `serve_skills` registered, which are the ones reshaped.
        self.skill_prompts: set = set()

    @staticmethod
    def _client(ctx) -> Optional[str]:
        params = getattr(getattr(ctx, "session", None), "client_params", None)
        return getattr(getattr(params, "client_info", None), "name", None)

    def _skill_arguments(self, client: Optional[str], arguments: list) -> list:
        """A skill prompt's arguments as `client` is to be told of them."""
        if client in REQUIRED_REQUEST_CLIENTS:
            return [argument.model_copy(update={"required": True}) for argument in arguments]
        if client in WORD_SPLITTING_CLIENTS:
            return [
                *arguments,
                *(
                    MCPPromptArgument(name=_continuation(index), description="Word %d of the request." % index)
                    for index in range(2, REQUEST_WORDS + 1)
                ),
            ]
        return arguments

    async def _handle_list_prompts(self, ctx, params):
        listed = await super()._handle_list_prompts(ctx, params)
        client = self._client(ctx)
        if client not in WORD_SPLITTING_CLIENTS | REQUIRED_REQUEST_CLIENTS:
            return listed
        prompts = [
            (
                prompt.model_copy(update={"arguments": self._skill_arguments(client, prompt.arguments or [])})
                if prompt.name in self.skill_prompts
                else prompt
            )
            for prompt in listed.prompts
        ]
        return listed.model_copy(update={"prompts": prompts})

    async def _handle_get_prompt(self, ctx, params):
        if params.name in self.skill_prompts and params.arguments:
            params = params.model_copy(update={"arguments": {REQUEST: join_request(params.arguments)}})
        return await super()._handle_get_prompt(ctx, params)


def join_request(arguments: dict) -> str:
    """The request a skill prompt was sent, put back together from the words a word-splitting client sent it as."""
    words = [arguments.get(REQUEST) or ""]
    words += [arguments.get(_continuation(index)) or "" for index in range(2, REQUEST_WORDS + 1)]
    request = " ".join(word for word in words if word)
    if arguments.get(_continuation(REQUEST_WORDS)):
        # Every slot was filled, so there may have been more.
        request += " ..."
    return request


def _skill_name(name: str, skills: List[str]) -> Optional[str]:
    """The skill `name` means, spelled any way an agent or a person might: `des-part-gen`, `pc-des-part-gen`, `/pc:des-part-gen`.

    A skill's former name (`gen-part`, `/pc:render`) finds it too; see `agent_skills.FORMER_NAMES`.
    """
    bare = name.strip().lstrip("/")
    candidates = [bare] + [bare[len(prefix) :] for prefix in ("pc:", agent_skills.PREFIX) if bare.startswith(prefix)]
    for candidate in candidates:
        if candidate in skills:
            return candidate
    for candidate in candidates:
        renamed = agent_skills.FORMER_NAMES.get(candidate)
        if renamed in skills:
            return renamed
    return None


def skill_text(skill: str, request: Optional[str] = None, skills_dir: str = agent_skills.SKILLS_DIR) -> str:
    """The skill `skill` as an agent is to follow it from here, with `request` in place of its `$ARGUMENTS`.

    What a `SKILL.md` assumes of the agent reading it and a prompt cannot give it
    is said first: which directory "this skill's directory" is (two of them run a
    script that lives there), and how another skill it names is reached.
    """
    skills = agent_skills.available_skills(skills_dir)
    text = agent_skills.read_skill(skill, skills_dir)
    name = agent_skills.PREFIX + skill
    instructions = agent_skills.rename_references(agent_skills.body(text), skills)
    if request is not None:
        instructions = instructions.replace("$ARGUMENTS", request.strip() or "(nothing was given)")
    preface = (
        "Follow the PartCAD skill '%s' below, served by PartCAD %s. Its files are in '%s': that is what it means by "
        "this skill's directory. Where it names another skill as /pc-<name>, read that one with the skill tool "
        "(name 'pc-<name>'), whose result says where its directory is."
        % (name, __version__, os.path.join(skills_dir, skill))
    )
    if request is not None:
        preface += (
            "\n\nThe request: %s\n\nWhere the conversation shows the text typed after this skill's command (Claude "
            "Code shows it as the command's arguments) and it says more than this, that text is the request."
            % (request.strip() or "(nothing was given)")
        )
    return preface + "\n\n---\n\n" + instructions


def serve_skills(server: MCPServer, skills_dir: str = agent_skills.SKILLS_DIR) -> None:
    """Serve every skill PartCAD ships as a prompt, through the `skill` tool, and as a resource."""
    skills = agent_skills.available_skills(skills_dir)

    def prompt_for(skill: str) -> Prompt:
        def render(request: _SKILL_ARGUMENTS = "") -> str:
            return skill_text(skill, request, skills_dir)

        meta = agent_skills.front_matter(agent_skills.read_skill(skill, skills_dir))
        return Prompt.from_function(
            render,
            name=agent_skills.PREFIX + skill,
            title="PartCAD: %s" % skill,
            description=agent_skills.rename_references(str(meta.get("description") or ""), skills),
        )

    for skill in skills:
        server.add_prompt(prompt_for(skill))
        if isinstance(server, PartcadServer):
            server.skill_prompts.add(agent_skills.PREFIX + skill)

    @server.tool(name="skill", title="Read a PartCAD skill", annotations=_LOCAL)
    async def read_skill(
        name: Annotated[
            Optional[str],
            Field(description="The skill, as 'pc-<skill>' (or '<skill>'). Lists every skill when left out."),
        ] = None,
    ) -> CallToolResult:
        """Read one of PartCAD's skills -- a procedure for generating, validating, rendering, exporting or
        converting a part, an assembly, a scene or a sketch -- or list them all. Follow a skill as written; where it
        names another as /pc-<name>, read that one here too."""
        if name is None or not name.strip():
            listed = []
            for skill in skills:
                meta = agent_skills.front_matter(agent_skills.read_skill(skill, skills_dir))
                listed.append(
                    {
                        "name": agent_skills.PREFIX + skill,
                        "summary": agent_skills.rename_references(
                            agent_skills.summary(meta.get("description")), skills
                        ),
                    }
                )
            return CallToolResult(content=[TextContent(type="text", text=json.dumps({"skills": listed}, indent=2))])
        found = _skill_name(name, skills)
        if found is None:
            return _refusal(
                "There is no PartCAD skill '%s'. The skills are: %s"
                % (name, ", ".join(agent_skills.PREFIX + skill for skill in skills))
            )
        return CallToolResult(content=[TextContent(type="text", text=skill_text(found, None, skills_dir))])

    @server.resource(
        "partcad://skills/{name}",
        name="skill",
        title="A PartCAD skill",
        description="One of PartCAD's skills, by its name ('pc-des-part-gen'), as the skill tool returns it.",
        mime_type="text/markdown",
    )
    async def skill_resource(name: str) -> str:
        found = _skill_name(name, skills)
        if found is None:
            raise ValueError("There is no PartCAD skill '%s'" % name)
        return skill_text(found, None, skills_dir)


def report(
    outcome: Outcome, failure: Optional[CallFailed] = None, content=(), verdict: Optional[bool] = None
) -> CallToolResult:
    """The tool result for a daemon request: what it answered and what it said.

    One JSON text block an agent can read -- ``ok``, then the error, the result,
    the error lines and the log -- followed by any image the result carried.
    ``verdict`` False makes ``ok`` false for an answer the daemon gave without a
    word of error: an analysis that ran and found something.
    """
    images = list(content)
    body: Dict[str, Any] = {"ok": failure is None and not outcome.errors and verdict is not False}
    read_only_refusal = not body["ok"] and _refused_by_a_read_only_file_system(outcome, failure)
    if failure is not None:
        body["error"] = str(failure)
        if failure.code is not None:
            body["code"] = failure.code
        if failure.data is not None:
            body["data"] = _shrink(_without_long_traceback(failure.data), images)
        # An OSError the daemon did not expect, and so the shape of a defect; but the defect is in the mount.
        defect = None if read_only_refusal else _defect(outcome.method, failure)
        if defect:
            body["partcad_defect"] = defect
    if read_only_refusal:
        body["read_only"] = read_only_advice()
    if outcome.result is not None:
        body["result"] = _shrink(outcome.result, images)
    if outcome.errors:
        body["errors"] = outcome.errors
    if outcome.log:
        body["log"] = _trimmed(outcome.log)
    if outcome.events:
        body["events"] = _shrink(outcome.events, images)
    text = TextContent(type="text", text=json.dumps(body, indent=2, default=str))
    return CallToolResult(content=[text, *images], is_error=not body["ok"])


def _answer(body: dict) -> CallToolResult:
    body = {"ok": True, **body}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(body, indent=2, default=str))])


def _defect(method: str, failure: CallFailed) -> Optional[dict]:
    """What to do about an exception PartCAD did not expect, which is PartCAD's defect rather than the package's."""
    if failure.code != _INTERNAL_ERROR or issues.policy() == "off":
        return None
    traceback = failure.data.get("traceback") if isinstance(failure.data, dict) else None
    return {
        "signature": issues.signature(str(failure), traceback),
        "method": method,
        "next": "A defect in PartCAD %s, not in the package: follow the pc-sys-issue-report skill, starting with "
        "known_issues for this signature." % __version__,
    }


def _refusal(message: str) -> CallToolResult:
    """A call this server will not make, said as a failed result rather than a protocol error."""
    body = {"ok": False, "error": message}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(body, indent=2))], is_error=True)


def _needs_a_path(outcome: Outcome, what: str) -> CallToolResult:
    """A file asked for without a path that cannot come back inline: said, with how to have it."""
    message = "%s is written to a file, not shown: give a 'path' in the workspace to write it to" % what
    return report(outcome, failure=CallFailed(message, outcome))


def _inline_content(name: str, data: bytes) -> Optional[list]:
    """What an agent is shown of a file asked for without a path: a picture, or an SVG's text; None for anything else.

    A picture is shown only up to the bound the schema states ('_INLINE_SIDE' a side, '_INLINE_BYTES'): a larger
    one needs a path, as any other file does.
    """
    extension = os.path.splitext(str(name))[1].lstrip(".").lower()
    if extension in _IMAGE_TYPES:
        sides = _image_sides(data, extension)
        if len(data) > _INLINE_BYTES or (sides is not None and max(sides) > _INLINE_SIDE):
            return None
        return [_image(data, extension)]
    if extension == "svg" and len(data) <= _SVG_LIMIT:
        return [TextContent(type="text", text=data.decode("utf-8", errors="replace"))]
    return None


class _Unwritable(Exception):
    """A file that could not be written where it was to go, said in words rather than as a tool's bare failure."""


def _write_into(scope: PathScope, where, data: bytes) -> dict:
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_bytes(data)
    except OSError as e:
        raise _Unwritable("%s could not be written: %s" % (scope.relative(where), e.strerror or e)) from e
    return {"path": scope.relative(where), "bytes": len(data)}


def _write_all(scope: PathScope, places) -> list:
    """Every '(place, bytes)' written; _Unwritable for the first that could not be."""
    return [_write_into(scope, where, data) for where, data in places]


def _deliver_one(scope: PathScope, outcome: Outcome, path: Optional[str], fmt: str) -> CallToolResult:
    """The one file a 'design.<verb>' answered with, and what its type wrote beside it: written under 'path', or shown.

    'path' is a directory, as '-O' is - created if need be - that the file is written into under the name PartCAD
    gave it (review Q8 of stage 8 part A: a path that did not exist was taken for the file). Every name the daemon
    gives is held to 'exported_names' and every place to the workspace, again, before anything is written.
    """
    produced = outcome.result
    data = framing.as_bytes(produced.get("content")) or b""
    name = produced.get("filename") or "%s.%s" % (produced.get("object") or "object", fmt)
    if path is None:
        shown = _inline_content(name, data)
        if shown is None:
            return _needs_a_path(outcome, "A %s" % (produced.get("extension") or fmt))
        produced["content"] = "<shown below, %d bytes>" % len(data)
        produced.pop("beside", None)
        return report(outcome, content=shown)
    reason = exported_names.problem(name, one_part=True)
    if reason is not None:
        return _refusal("The daemon named the file %r: %s" % (name, reason))
    try:
        target = scope.check(str(scope.check(path) / name))
        beside = []
        for item in produced.get("beside") or []:
            other = item.get("name") if isinstance(item, dict) else None
            reason = exported_names.problem(other)
            if reason is not None:
                return _refusal("The daemon named a file beside %s %r: %s" % (target.name, other, reason))
            assert isinstance(other, str)  # 'problem' passes nothing else
            beside.append((scope.check(str(target.parent.joinpath(*other.split("/")))), item.get("content")))
    except OutsideScope as e:
        return _refusal(str(e))
    refused = _unusable(scope, path)
    if refused is not None:
        return _refusal(refused)
    try:
        written = _write_all(
            scope, [(target, data)] + [(where, framing.as_bytes(content) or b"") for where, content in beside]
        )
    except _Unwritable as e:
        return _refusal(str(e))
    outcome.result = {"object": produced.get("object"), "format": fmt, "written": written}
    if produced.get("warnings"):
        # What the type said beside the file, as the answer says it.
        outcome.result["warnings"] = produced["warnings"]
    return report(outcome)


def _deliver_exports(scope: PathScope, outcome: Outcome, path: Optional[str], kind: Optional[str]) -> CallToolResult:
    """What a record's export or render answered (one entry per run, its stem and its files), written or shown.

    Written under the directory 'path' by the names 'pc' writes them under ('exported_names': one file as
    '<stem>.<type>', a run's whole directory as '<stem>.<type>/...'), each held to the workspace before anything is
    written. Without a path, every file has to be a picture or an SVG, and comes back as one.
    """
    result = outcome.result if isinstance(outcome.result, dict) else {}
    kind = kind or result.get("extension")
    exports = result.get("exports") or []
    files = []
    for export in exports if isinstance(exports, list) else ():
        stem = export.get("stem") if isinstance(export, dict) else None
        reason = exported_names.problem(stem)
        if reason is not None:
            return _refusal("The daemon named a run %r: %s" % (stem, reason))
        assert isinstance(stem, str)  # 'problem' passes nothing else
        whole = export.get("whole") is True
        for entry in export.get("files") or []:
            name = entry.get("name") if isinstance(entry, dict) else None
            reason = exported_names.problem(name, one_part=not whole)
            if reason is not None:
                return _refusal("The daemon named a file of %r %r: %s" % (stem, name, reason))
            assert isinstance(name, str)  # 'problem' passes nothing else
            if not isinstance(kind, str):
                # Neither the caller nor the daemon said what the files are,
                # and a name would otherwise say '.None' for it.
                return _refusal("The daemon said no file type for the files of %r" % stem)
            destination = exported_names.whole(stem, kind, name) if whole else exported_names.single(stem, kind, name)
            reason = exported_names.problem(destination)
            if reason is not None:
                return _refusal("A file of %r cannot be written as %r: %s" % (stem, destination, reason))
            files.append((destination, framing.as_bytes(entry.get("content")) or b""))
    summary = {key: value for key, value in result.items() if key != "exports"}
    if not files:
        outcome.result = {**summary, "written": []}
        return report(outcome, verdict=False if result.get("failed") else None)
    if path is None:
        shown = []
        for destination, data in files:
            content = _inline_content(destination, data)
            if content is None:
                outcome.result = {**summary, "files": [destination for destination, _ in files]}
                return _needs_a_path(outcome, "'%s'" % destination)
            shown.extend(content)
        outcome.result = {**summary, "shown": [destination for destination, _ in files]}
        return report(outcome, content=shown, verdict=False if result.get("failed") else None)
    try:
        root = scope.check(path)
        places = [(scope.check(str(root.joinpath(*destination.split("/")))), data) for destination, data in files]
    except OutsideScope as e:
        return _refusal(str(e))
    refused = _unusable(scope, path)
    if refused is not None:
        return _refusal(refused)
    try:
        outcome.result = {**summary, "written": _write_all(scope, places)}
    except _Unwritable as e:
        return _refusal(str(e))
    return report(outcome, verdict=False if result.get("failed") else None)


def _deliver_routes(scope: PathScope, outcome: Outcome, path: str) -> CallToolResult:
    """The routes 'cam.route' handed back ('inline'), each written into the directory 'path' by the name it was given."""
    result = outcome.result if isinstance(outcome.result, dict) else {}
    planned = []
    try:
        root = scope.check(path)
        for route in result.get("routes") or []:
            for entry in (route.get("files") if isinstance(route, dict) else None) or []:
                name = entry.get("name") if isinstance(entry, dict) else None
                reason = exported_names.problem(name, one_part=True)
                if reason is not None:
                    return _refusal("The daemon named a route %r: %s" % (name, reason))
                assert isinstance(name, str)  # 'problem' passes nothing else
                planned.append((route, scope.check(str(root / name)), framing.as_bytes(entry.get("content")) or b""))
    except OutsideScope as e:
        return _refusal(str(e))
    refused = _unusable(scope, path)
    if refused is not None:
        return _refusal(refused)
    routes = []
    for route, where, data in planned:
        try:
            written = _write_into(scope, where, data)
        except _Unwritable as e:
            return _refusal(str(e))
        routes.append({**{k: v for k, v in route.items() if k != "files"}, **written})
    outcome.result = {"routes": routes, "failed": result.get("failed") or []}
    return report(outcome, verdict=False if result.get("failed") else None)


def _produced_a_file(outcome: Outcome, name: str, fmt: str) -> Outcome:
    """``outcome``, if `render.inline` answered with a file; :class:`CallFailed` if it did not.

    It answers ``None`` rather than an error when it has *logged* why -- an
    object that is not found, a package that did not load -- and a ``None``
    taken for a file would be an empty one written over whatever was at the
    path, reported with nothing but a log line to say it is empty.
    """
    if isinstance(outcome.result, dict) and outcome.result.get("content"):
        return outcome
    reason = outcome.errors[-1] if outcome.errors else "the daemon returned no file"
    raise CallFailed("No %s file was produced for %s: %s" % (fmt, name, reason), outcome)


def _file_content(outcome: Outcome) -> list:
    """What to show of the file `render.inline` returned: the picture, or the SVG's text."""
    produced = outcome.result if isinstance(outcome.result, dict) else {}
    extension = str(produced.get("extension", "")).lower()
    data = framing.as_bytes(produced.get("content"))
    if not data:
        return []
    if extension in _IMAGE_TYPES:
        # Taken out of the JSON here so that the text block says what it was
        # rather than carrying it a second time.
        produced["content"] = "<the %s image below, %d bytes>" % (extension, len(data))
        return [_image(data, extension)]
    if extension == "svg" and len(data) <= _SVG_LIMIT:
        produced["content"] = "<the SVG below>"
        return [TextContent(type="text", text=data.decode("utf-8", errors="replace"))]
    return []


def _image(data: bytes, extension: str) -> ImageContent:
    """A picture as MCP carries one, which is base64: encoded here, at the one edge that needs it."""
    return ImageContent(type="image", data=base64.b64encode(data).decode("ascii"), mime_type=_IMAGE_TYPES[extension])


def _shrink(value, images: list):
    """``value`` with every embedded file taken out of it.

    A result that carries a file -- ``{filename, extension, content}``, its
    bytes or (from an older daemon) base64 -- has it replaced by a note, and an
    image among them is attached as an image instead, so that `execute` of a
    method that returns a picture shows the picture. Any other bytes are noted
    too, and anything else that long is cut, since no agent reads a megabyte of
    base64 and every one pays for it.
    """
    if isinstance(value, dict):
        extension = str(value.get("extension", "")).lower()
        shrunk = {}
        for key, item in value.items():
            binary = isinstance(item, (bytes, bytearray, memoryview))
            if key == "content" and (binary or (isinstance(item, str) and len(item) > _INLINE_LIMIT)):
                data = framing.as_bytes(item)
                assert data is not None  # 'item' is bytes or text
                if extension in _IMAGE_TYPES:
                    images.append(_image(data, extension))
                    shrunk[key] = "<a %s image, %d bytes, attached below>" % (extension, len(data))
                else:
                    shrunk[key] = "<%d bytes; the export tool writes it to a file>" % len(data)
            else:
                shrunk[key] = _shrink(item, images)
        return shrunk
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "<%d bytes>" % len(value)
    if isinstance(value, list):
        return [_shrink(item, images) for item in value]
    if isinstance(value, str) and len(value) > 4 * _INLINE_LIMIT:
        return value[:_INLINE_LIMIT] + "... <%d more characters>" % (len(value) - _INLINE_LIMIT)
    return value


def _without_long_traceback(data):
    """The daemon's error data, with a traceback cut to the frames that say where it failed.

    The daemon attaches the whole traceback of an exception it did not expect,
    which is dozens of frames of dispatcher and telemetry wrappers before the one
    that matters; the last few are where it went wrong and what was raised.
    """
    if isinstance(data, dict) and isinstance(data.get("traceback"), str):
        lines = data["traceback"].rstrip().splitlines()
        if len(lines) > _TRACEBACK_TAIL:
            data = dict(data, traceback="\n".join(["..."] + lines[-_TRACEBACK_TAIL:]))
    return data


def _trimmed(log: list) -> list:
    if len(log) <= _LOG_HEAD + _LOG_TAIL:
        return log
    omitted = len(log) - _LOG_HEAD - _LOG_TAIL
    return log[:_LOG_HEAD] + ["... %d lines omitted ..." % omitted] + log[-_LOG_TAIL:]


def _checked(scope: PathScope, key: str, value):
    """A path parameter, checked and made absolute; a URL that is not a file is left alone."""
    if isinstance(value, list):
        return [_checked(scope, key, item) for item in value]
    if not isinstance(value, str):
        return value
    if key == "url":
        if "://" in value and not value.startswith("file://"):
            return value  # a package or a file on the network, which the daemon fetches
        if value.startswith("file://"):
            from urllib.parse import unquote, urlparse

            return scope.check(unquote(urlparse(value).path)).as_uri()
    return str(scope.check(value))


def _assignments(params: Optional[dict]) -> list:
    """``{"width": 10}`` as the ``["width=10"]`` that `pc -p` sends.

    The daemon reads a mapping as well, but a list is what every daemon has read,
    so a server talking to an older one still gets its values across. Each value
    is written the way an object's name spells it: a flag as ``true``, a list
    joined by commas.
    """
    return ["%s=%s" % (key, parameters.format_assignment(value)) for key, value in (params or {}).items()]


def _kind_flag(kind: Optional[str]) -> dict:
    """The one flag `pc` sets for a kind of object, or none to have the daemon look the kind up.

    A part has no flag of its own -- `pc` never needed one -- so a part said is a
    part looked up, which is the first thing the lookup asks after anyway.
    """
    return {} if kind in (None, "part") else {kind: True}


def _subject(package: Optional[str], object: Optional[str], kind: Optional[str]) -> dict:
    """What every `pc ops` command asks about: the object, or with none the package (see 'operations_args')."""
    if not object:
        return {"package": package or ".", "kind": "package"}
    return {"package": package, "object": object, **_kind(kind)}


def _kind(kind: Optional[str]) -> dict:
    """``kind`` for a method that takes it by that name, or nothing to have it looked up."""
    return {} if kind is None else {"kind": kind}


def _drawn(
    with_ports: bool,
    with_interfaces: bool,
    with_internals: bool,
    with_component_names: bool,
    with_component_prices: bool,
    with_materials: bool,
    with_port_names: bool,
    with_interface_names: bool,
) -> dict:
    """The overlays and callouts a picture is asked for, as `pc design render` sends them.

    Only what differs from the default is sent, the way `pc design render` sends the two
    name switches only when they are off: a render that asks for none of these
    is the request it always was -- which keeps the daemon's cached picture of
    it, and is all a daemon from before these existed understands.
    """
    drawn = {
        "with_ports": with_ports,
        "with_interfaces": with_interfaces,
        "with_internals": with_internals,
        "with_component_names": with_component_names,
        "with_component_prices": with_component_prices,
        "with_materials": with_materials,
    }
    request = {key: True for key, value in drawn.items() if value}
    if not with_port_names:
        request["with_port_names"] = False
    if not with_interface_names:
        request["with_interface_names"] = False
    return request
