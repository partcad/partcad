#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Renders of what a run left: an analysis's result and a simulation's run, drawn from its record.

What 'pc cae render' and 'pc qual sim render' write (docs/design/export-and-render.md,
3.4, 4.4, 5.1, 5.2 and 8). The subject is a run: it is made, or read back from the
cache, as 'pc cae <analysis>' and 'pc qual test --simulation' make it, and its
picture is drawn from what it left - the coloured model of an analysis, the
pictures and the recording a simulation plugin left in its run directory - by a
file type of '<domain>: render:', never by running the producer again. How it
is looked at is in no key of the producer: a picture from elsewhere, another
five seconds of the recording, is drawn and not re-run.

**Where a file type of a record is declared.** Under the domain's own section,
nested - 'analysis: render: png:' and 'analysis: multibody: render: webm:' - and layered as
'output.py' layers a design's, lowest first:

  1. the built-in package ('//builtin/render', which declares all three);
  2. the package whose implementation ran - a solver's or a plugin's - in its
     '<domain>: render:' and then in its implementation's own 'render:'
     ('analysis: fea: render: png:'), which says how its results are drawn;
  3. the package a '<package>:<type>' names;
  4. the options package ('-e');
  5. the object's package, then the object: each first the camera of its
     'render: png:' ('CAMERA_TYPE', specification 15), then its 'render:'
     entry of the same type for the view alone ('VIEW_FIELDS': the camera, the
     canvas, the background - "one viewpoint, said once"), then its
     '<domain>: render:';
     and the package's, for an analysis, then its 'analysis: <analysis>: render:' -
     "pictures of the FEA of my parts", said where the parts are;
  6. the declaration: the scenario's, or the 'qual: sim:' entry's, 'render:';
  7. the command line.

The scripts are the built-in package's ('render_result.py', 'render_run.py')
unless a layer names another 'path', and every field that is not PartCAD's own
is handed to the one that runs. A render is cached on its own, under the
digest of what it is drawn from, its file type and its resolved options
('render_key').
"""

from __future__ import annotations

import hashlib
import json
import os
import typing

from . import logging as pc_logging
from . import output, records

if typing.TYPE_CHECKING:
    from .context import Context
    from .output import Implementation
    from .project import Project
    from .shape import Shape

# The two domains whose runs are rendered, by the section each declares its
# implementations in - and its render types, nested under it.
CAE = output.CAE
SIMULATE = output.SIMULATE
DOMAINS = (CAE, SIMULATE)

# The section a domain's render types are nested under, and the one its export
# types will be. Reserved inside a domain's section, a scenario and a
# 'qual: sim:' entry: never the name of an implementation, and never a
# parameter handed to a solver or a plugin.
RENDER = output.RENDER
EXPORT = output.EXPORT
NESTED = (RENDER, EXPORT)

# What the object's own 'render:' entry of a type says to a picture of one of
# its records: how it is looked at, and nothing about what is drawn - the
# camera, the canvas and the background ("one viewpoint, said once").
VIEW_FIELDS = output.OPTION_GROUPS["camera"] + (
    "size",
    "width",
    "height",
    "background",
    "antialias",
    "perspective",
    "margin",
    "zoom",
)

# The fields of a request that name the files it is drawn from, carried for a
# sandbox that is sent files rather than sharing them (see 'request_paths'):
# 'poses' and 'mesh_frames' are directories, a run's frames, sent whole.
INPUT_KEYS = ("model", "result", "plan", "before", "after", "video", "poses", "mesh_frames")

# What a render of a run drawn from its poses is handed besides its inputs, and
# no part of its key: the scene's geometry, which the run's key stands for; and
# the bounds a drawing of a mesh run is held to, which are no part of what it draws.
UNKEYED_KEYS = ("wrapped", "progress", "poses_ready", "draw_limits")

# Where a video of a result says how far it has got, beside the file it writes
# (review N4), and how much drawing work a second the window it is waited for
# in is sized by: what a frame of a million-point result was drawn at, halved.
PROGRESS_SUFFIX = ".progress"
WORK_PER_SECOND = 2_000_000


class RenderError(ValueError):
    """A render of a record cannot be made as asked: its file type, or an option it cannot take."""


class NotDeclared(RenderError):
    """Nothing declares the file type asked for under this verb of the record: it is the other verb's, or nobody's."""


def section(config_obj, domain, verb=RENDER) -> dict:
    """The '<domain>: render:' section of a configuration - or with 'verb', its 'export:' - '{type: declaration}', empty where it says none."""
    if not isinstance(config_obj, dict):
        return {}
    nested = config_obj.get(domain)
    if not isinstance(nested, dict):
        return {}
    found = nested.get(verb)
    return found if isinstance(found, dict) else {}


def own_render(config, verb=RENDER) -> dict:
    """A declaration's own 'render:' (or 'export:') - a scenario's, a 'qual: sim:' entry's, an implementation's - or empty."""
    found = config.get(verb) if isinstance(config, dict) else None
    return found if isinstance(found, dict) else {}


def view_only(declaration) -> dict:
    """What a design's 'render:' entry says of how a picture is looked at: its 'VIEW_FIELDS' alone."""
    declaration = output.normalize(declaration)
    if not isinstance(declaration, dict):
        return {}
    return {key: value for key, value in declaration.items() if key in VIEW_FIELDS}


# The design type whose camera aims every picture and video of a record of the
# object - specification 15, "one viewpoint, said once": a scene's
# 'render: png: viewport_origin' aims 'pc design render -t png', and
# 'pc qual sim render -t png' and '-t webm' of it alike, unless something
# nearer says otherwise.
CAMERA_TYPE = "png"
CAMERA_FIELDS = output.OPTION_GROUPS["camera"]


# The types of a simulation's own 'render:' whose camera aims its recording and
# the default picture of a run drawn from its poses, in the order asked: the
# camera type first, then the recording's own.
OWN_VIEWPOINT_TYPES = ("png", "webm")
VIEWPOINT_FIELDS = ("viewport_origin", "viewport_up")


def own_viewpoint(ctx: Context, shape: typing.Optional[Shape], declaration) -> dict:
    """Where a simulation's own 'render:' says it is looked at from: '{viewport_origin, viewport_up}' of it, or empty.

    Specification 15 (review E2 of the N re-check): a scene's 'render: png:'
    viewpoint aims a simulation's pictures unless the simulation's own
    'render:' says otherwise - and that is, nearest first, the declaration's
    ('qual: sim: <name>: render:'), the object's 'analysis: multibody: render:', and its
    package's (section 8). Of each, 'png' and then 'webm' ('OWN_VIEWPOINT_TYPES');
    the first that says either key says both of its own, and nothing below it
    is asked. What a recording is made from ('simulation.snapshot_request'),
    and what a run drawn from its poses is drawn from by default.
    """
    package = ctx.get_project(shape.project_name) if shape is not None else None
    layers_ = [
        own_render(declaration),
        section(getattr(shape, "config", None), SIMULATE),
        section(getattr(package, "config_obj", None), SIMULATE),
    ]
    for layer in layers_:
        for format_name in OWN_VIEWPOINT_TYPES:
            entry = output.normalize(layer.get(format_name))
            if isinstance(entry, dict) and any(entry.get(key) for key in VIEWPOINT_FIELDS):
                return {key: entry[key] for key in VIEWPOINT_FIELDS if entry.get(key)}
    return {}


def camera_only(declaration) -> dict:
    """What a design's 'render:' entry says of where a picture is looked from: its camera alone."""
    return {key: value for key, value in view_only(declaration).items() if key in CAMERA_FIELDS}


class RecordImplementation(output.Implementation):
    """A render type of a record: 'output.Implementation', read from '<domain>: render:'.

    Its section is RENDER - it writes a picture or a video, carries the credit
    line and is handed 'credit' - and what its package says about it (its
    interpreter, requirements, image, 'reads:') is read from that package's
    '<domain>: render: <type>' rather than from its top-level 'render:'.
    """

    def __init__(
        self, domain: str, format_name: str, config: dict, project: typing.Optional[Project] = None, verb=RENDER
    ):
        super().__init__(verb, format_name, config, project)
        self.domain = domain
        self.verb = verb

    def _declared(self, key):
        if self.project is None:
            return None
        declaration = output.normalize(section(self.project.config_obj, self.domain, self.verb).get(self.format_name))
        return declaration.get(key) if isinstance(declaration, dict) else None

    @property
    def keyed_config(self) -> dict:
        left_out = {output.NICKNAME_KEY, output.KEEPS_KEY, output.READS_KEY, *INPUT_KEYS}
        return {key: value for key, value in self.config.items() if key not in left_out}


def builtin(ctx: Context):
    """The built-in package of renders, whose '<domain>: render:' every record's file type is layered over."""
    return ctx.get_project(output.BUILTIN_PACKAGES[RENDER])


# The script a result is read by where it is drawn - never in the daemon
# (review K1): what 'partcad.cae.prepare_result_async' runs. No file type of
# anybody's, so nothing layers over it; the built-in package's own sandbox.
PREPARE_SCRIPT = "result_prepare.py"
PREPARE_TYPE = "result"


def prepare_implementation(ctx: Context) -> RecordImplementation:
    """The implementation a result is read, coloured, planned and written by, in its drawing process."""
    return RecordImplementation(CAE, PREPARE_TYPE, {"path": PREPARE_SCRIPT}, builtin(ctx), verb=RENDER)


def layers(
    ctx: Context,
    domain: str,
    format_name: str,
    shape: typing.Optional[Shape],
    declaration: dict,
    impl_project=None,
    impl_name: typing.Optional[str] = None,
    named_project=None,
    options_project=None,
    analysis: typing.Optional[str] = None,
    verb: str = RENDER,
) -> list:
    """Every layer of a record's file type, lowest first: '[(package name, declaration, project)]'.

    See the module's docstring for the order. 'project' is the package a layer
    is the declaration of, where a 'path' it names is relative to: None for the
    view a design's 'render:' lends, which names no script. With 'verb' EXPORT,
    the layers of an export type of the record - '<domain>: export:' - which no
    view of a design's lends anything to.
    """
    found = []

    def add(owner, declaration_, project: typing.Optional[Project]):
        declaration_ = output.normalize(declaration_)
        if isinstance(declaration_, dict) and declaration_:
            found.append((owner, declaration_, project))

    viewed = verb == RENDER
    base = builtin(ctx)
    if base is not None:
        add(base.name, section(base.config_obj, domain, verb).get(format_name), base)
    if impl_project is not None:
        add(impl_project.name, section(impl_project.config_obj, domain, verb).get(format_name), impl_project)
        if impl_name:
            implementation = (impl_project.config_obj.get(domain) or {}).get(impl_name)
            if isinstance(implementation, dict):
                add(impl_project.name, own_render(implementation, verb).get(format_name), impl_project)
    for project in (named_project, options_project):
        if project is not None:
            add(project.name, section(project.config_obj, domain, verb).get(format_name), project)
    package = ctx.get_project(shape.project_name) if shape is not None else None
    if package is not None:
        drawn = (package.config_obj.get(RENDER) or {}) if viewed else {}
        if viewed and format_name != CAMERA_TYPE:
            add(package.name, camera_only(drawn.get(CAMERA_TYPE)), None)
        add(package.name, view_only(drawn.get(format_name)), None)
        add(package.name, section(package.config_obj, domain, verb).get(format_name), package)
        if domain == CAE and analysis:
            add(
                package.name,
                own_render((package.config_obj.get(domain) or {}).get(analysis), verb).get(format_name),
                package,
            )
    if shape is not None:
        drawn = (shape.config.get(RENDER) or {}) if viewed else {}
        if viewed and format_name != CAMERA_TYPE:
            add(shape.project_name, camera_only(drawn.get(CAMERA_TYPE)), None)
        add(shape.project_name, view_only(drawn.get(format_name)), None)
        add(shape.project_name, section(shape.config, domain, verb).get(format_name), package)
        add(shape.project_name, own_render(declaration, verb).get(format_name), package)
    return found


def formats(
    ctx: Context,
    domain: str,
    shape: typing.Optional[Shape] = None,
    declaration=None,
    impl_project=None,
    impl_name=None,
    extra=(),
    analysis=None,
    verb=RENDER,
) -> list:
    """Every render (or 'verb') type a record of 'domain' can be written as here, sorted: what a refusal lists."""
    names = set(section(getattr(builtin(ctx), "config_obj", None), domain, verb))
    for project in (impl_project, *extra):
        if project is not None:
            names.update(section(project.config_obj, domain, verb))
    if impl_project is not None and impl_name:
        names.update(own_render((impl_project.config_obj.get(domain) or {}).get(impl_name), verb))
    if shape is not None:
        package = ctx.get_project(shape.project_name)
        if package is not None:
            names.update(section(package.config_obj, domain, verb))
            if domain == CAE and analysis:
                names.update(own_render((package.config_obj.get(domain) or {}).get(analysis), verb))
        names.update(section(shape.config, domain, verb))
    names.update(own_render(declaration, verb))
    return sorted(str(name) for name in names)


def getopts(
    ctx: Context, domain: str, format_name: str, shape: Shape, declaration: dict, **found
) -> RecordImplementation:
    """The file type 'format_name' of a record of 'domain', layered: its implementation and every field it is handed.

    'found' is what 'layers' takes beyond the subject - and 'verb', EXPORT for
    an export type of the record ('<domain>: export:'). Raises RenderError
    where nothing declares the type, or nothing names a script for it.
    """
    verb = found.get("verb", RENDER)
    stack = layers(ctx, domain, format_name, shape, declaration, **found)
    if not stack:
        raise NotDeclared(
            "'%s' is no %s type of %s: %s"
            % (
                format_name,
                "render" if verb == RENDER else "export",
                "an analysis's result" if domain == CAE else "a simulation's run",
                ", ".join(
                    formats(
                        ctx,
                        domain,
                        shape,
                        declaration,
                        found.get("impl_project"),
                        found.get("impl_name"),
                        [p for p in (found.get("named_project"), found.get("options_project")) if p is not None],
                        analysis=found.get("analysis"),
                        verb=verb,
                    )
                )
                or "none is declared",
            )
        )
    opts = {}
    implementing = None
    for owner, declaration_, project in stack:
        opts = output.merge(opts, output.stamp(declaration_, owner))
        if declaration_.get("path") and project is not None:
            implementing = project
    if not opts.get("path") or implementing is None:
        raise RenderError("Nothing names the script that writes '%s' of %s" % (format_name, domain))
    return RecordImplementation(domain, format_name, opts, implementing, verb=verb)


def asked_view(params: dict) -> list:
    """The options of the camera, the cut and the look a request asks for by name, as typed: what a recording cannot take."""
    asked = []
    for key, typed in (
        ("view", "--view"),
        ("viewport_origin", "--viewport-origin"),
        ("viewport_up", "--viewport-up"),
        ("turn", "--turn"),
        ("section", "--section"),
        ("style", "--style"),
        ("background", "--background"),
    ):
        if params.get(key) not in (None, "", [], {}):
            asked.append(typed)
    return asked


def recording_viewpoint(snapshot) -> str:
    """Where a run's pictures and recording were taken from, as a refusal says it."""
    if not isinstance(snapshot, dict):
        return "the scene's own viewpoint"
    origin = snapshot.get("viewport_origin")
    up = snapshot.get("viewport_up")
    said = snapshot.get("view")
    text = "looking from %s" % _vector(origin) if origin else "the scene's own viewpoint"
    if said:
        text = "the '%s' view, %s" % (said, text)
    if up:
        text += ", %s up" % _vector(up)
    return text


def _vector(value) -> str:
    try:
        return "(%s)" % ", ".join("%g" % float(c) for c in value)
    except (TypeError, ValueError):
        return str(value)


def render_key(ctx: Context, impl: Implementation, script: str, inputs: dict, request: dict, keyed=None):
    """The key a render is cached under, or None: what it is drawn from, by content, and everything it is drawn with.

    The digest of every file it reads stands for the record's key: the same
    result, solved again to the same bytes, is the same picture, and another
    result never is. Beside it the file type as layered, without the paths of
    its inputs (which are this machine's), the sandbox it runs in and the code;
    and 'keyed', what else it is drawn from - the run's key, for one drawn
    from its poses, which stands for the scene it was drawn in.
    """
    from . import cache_artifacts

    digest = hashlib.sha256()
    for key in sorted(inputs):
        path = inputs[key]
        if not path:
            continue
        digest.update(key.encode("utf-8") + b"\0")
        try:
            # What it reads, as code PartCAD ran wrote it: through the directory
            # held that it is in - the record, the spool - and through no link
            # at any step ('records.open_written'); a file that is not one makes
            # a render no cache entry.
            owner, relative = records.holder(path)
            if owner is not None and relative == "":
                # A directory of frames: every file of it, by name and content.
                names = sorted(name for name in records.regular_files(owner) if "/" not in name)
                with records.one_wait():
                    files = [(name, records.open_file(owner, name)) for name in names if not name.startswith(".")]
            elif os.path.isdir(path) and not os.path.islink(path):
                files = [
                    (name, records.open_written(os.path.join(path, name)))
                    for name in sorted(os.listdir(path))
                    if not name.startswith(".")
                ]
            else:
                files = [(None, records.open_written(path))]
            for name, handle in files:
                if handle is None:
                    return None
                with handle:
                    if name is not None:
                        digest.update(name.encode("utf-8") + b"\0")
                    read = handle.read
                    for block in iter(lambda: read(1 << 20), b""):
                        digest.update(block)
        except OSError:
            return None
    question = {
        "domain": getattr(impl, "domain", None),
        "format": impl.format_name,
        "request": {key: value for key, value in request.items() if key not in INPUT_KEYS and key not in UNKEYED_KEYS},
        "environment": impl.environment_cache_key(),
        "source": impl.source_cache_key(),
    }
    if getattr(impl, "verb", RENDER) != RENDER:
        # An export type of a record, which no render type's key may be.
        question["verb"] = impl.verb
    if keyed:
        question["keyed"] = keyed
    try:
        json.dumps(question, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return None
    return cache_artifacts.question_hash("render of a record", digest.hexdigest(), question, [script])


def _full_request(impl: Implementation, inputs: dict, request: dict) -> dict:
    """What 'impl' is run with: its type's parameters, 'request' over them, and where each of 'inputs' is."""
    full = dict(impl.parameters)
    if request.get("size") is not None:
        # The command line's size is the picture's: the type's own 'width' and
        # 'height', which 'render_raster.size_of' lets override a 'size', do
        # not override this one.
        for side in ("width", "height"):
            if side not in request:
                full.pop(side, None)
    full.update(request)
    for key, value in inputs.items():
        if value:
            full[key] = os.path.abspath(value)
    full[output.INPUT_FILES_KEY] = [key for key in INPUT_KEYS if full.get(key)]
    return full


async def render_async(
    ctx: Context,
    shape: Shape,
    impl: Implementation,
    inputs: dict,
    request: dict,
    path: str,
    wrapped=None,
    keyed=None,
    cache=True,
    unkeyed=(),
    who=None,
    subject=None,
) -> dict:
    """Write one render of a record to 'path': 'impl' run on 'inputs' (by request key) with 'request'; its result.

    Read back from the cache where the same render was made of the same files,
    and stored there when it is made - unless 'cache' says not: a video drawn
    live, beside a run whose frames are still landing, is neither (it is stored
    once it is over, if it is the run's: 'store_async'). 'wrapped' is
    the geometry a run drawn from its poses is drawn in - the scene's, handed
    to the script as a design's picture is handed its object - and 'keyed' what
    stands for it in the key ('render_key'), and for the inputs named in
    'unkeyed': a run's frames, which its key stands for. Raises with what the
    implementation said when it writes nothing.

    What the implementation says beside its file is said of 'who' - the
    simulation or the analysis drawn, as its other lines are - or else of
    'shape' (review V3 of stage 9: a simulation's were said of the scene it is
    drawn in, '//builtin/scene:subject;subject=...'); and said again for a
    render read back from the cache, which is the same render. 'subject' is
    the '(package, item)' a video's drawing is an action of and opens its
    window for - the object simulated - or else 'shape' (review W4 of stage 9).
    """
    from . import cache_artifacts

    script = await output.materialize_script(ctx, impl)
    full = _full_request(impl, inputs, request)
    store = getattr(ctx, "cache_artifacts", None) if cache else None
    who = who or "%s:%s" % (shape.project_name, shape.name)
    # The directory the render is written into - one the caller named, the
    # user's own among them - held from before anything is put into it until
    # it is stored: the script is somebody else's code, and can put a link to
    # another directory in its place ('records.held_output').
    with records.held_output(os.path.dirname(os.path.abspath(path))) as held:
        key = None
        if store is not None:
            key = render_key(
                ctx,
                impl,
                script,
                {k: v for k, v in inputs.items() if k not in unkeyed},
                {k: v for k, v in full.items() if k != output.INPUT_FILES_KEY},
                keyed,
            )
            found = await cache_artifacts.restore_files_async(store, key, path)
            if found is not None and records.is_written_file(path):
                pc_logging.debug("%s: '%s' drawn from the cache" % (shape.name, impl.format_name))
                found = _named_after(found, path)
                output.report_messages(found, who)
                return found
        if wrapped is not None:
            full["wrapped"] = wrapped
        if (full.get("result") or full.get("poses")) and str(full.get("output_format") or "").lower() == "video":
            # A video of a result, or of a run, says how far it has got, beside
            # its file: read while it is drawn, for its start, its window and
            # its progress (reviews N4, and H5 of the G re-check - a second
            # watch drew a whole video for 46 s with no word).
            full["progress"] = os.path.join(
                os.path.dirname(os.path.abspath(path)), "." + os.path.basename(path) + PROGRESS_SUFFIX
            )
            result = await _drawn_watched(shape, ctx, impl, script, full, path, who, subject)
        else:
            result = await shape._run_implementation_async(  # pylint: disable=protected-access
                ctx, impl, script, full, path
            )
        if not held.still_there():
            raise RenderError(str(records.replaced(held, "the '%s' render" % impl.format_name)))
        if isinstance(result, dict):
            from . import cae

            cae.said_unbounded(result.get("unbounded"))
        if not isinstance(result, dict) or not result.get("success"):
            said = (result or {}).get("exception") if isinstance(result, dict) else None
            raise RenderError(said or "the '%s' render wrote nothing" % impl.format_name)
        if not records.is_written_file(path):
            raise RenderError("the '%s' render said it succeeded and wrote no file" % impl.format_name)
        output.report_messages(result, who)
        if store is not None and key is not None:
            await _store(store, key, result, path, shape)
        return result


async def store_async(
    ctx: Context, impl: Implementation, inputs: dict, request: dict, path: str, result: dict, keyed=None, unkeyed=()
) -> bool:
    """Store the render at 'path' as 'render_async' would have, made with these: whether it was.

    For a render made otherwise than by 'render_async' that is the answer all
    the same - a video drawn live, beside a run, that passed over none of its
    frames is the run's video, which drawing it again afterwards makes once more
    (review G3 of the D re-check) - so that the same request is read back.
    """
    store = getattr(ctx, "cache_artifacts", None)
    if store is None or not records.is_written_file(path):
        return False
    script = await output.materialize_script(ctx, impl)
    full = _full_request(impl, inputs, request)
    key = render_key(
        ctx,
        impl,
        script,
        {k: v for k, v in inputs.items() if k not in unkeyed},
        {k: v for k, v in full.items() if k != output.INPUT_FILES_KEY},
        keyed,
    )
    if key is None:
        return False
    return bool(await _store(store, key, result, path))


# What a stored render keeps of the other files its type said it wrote: their
# names, as what each adds to the name of the file asked for.
_BESIDE_KEY = "__beside__"


def beside(result, path):
    """The suffixes of the other files a render type said it wrote ('output.FILES_KEY'); None where one is not '<file><suffix>'.

    A render's other files are named after its file - 'vmesh' writes the grid
    its bitstream is coded on as '<file>.json' (review V3 of stage 9) - so that
    a render read back from the cache under another name has them under that
    name too, and a client names each after the run ('exported_names.single').
    """
    listed = result.get(output.FILES_KEY) if isinstance(result, dict) else None
    if not isinstance(listed, list):
        return []
    base = os.path.basename(path)
    suffixes = []
    for name in listed:
        name = str(name)
        if name == base:
            continue
        if not name.startswith(base) or len(name) == len(base) or "/" in name or "\\" in name:
            return None
        suffixes.append(name[len(base) :])
    return suffixes


async def _store(store, key, result, path, shape: typing.Optional[Shape] = None) -> bool:
    """Store the render at 'path' and the files its type said it wrote beside it, under 'key'."""
    from . import cache_artifacts

    suffixes = beside(result, path)
    if suffixes is None:
        pc_logging.debug(
            "%s: the '%s' render wrote files not named after its own, so it is not cached"
            % (getattr(shape, "name", "?"), os.path.basename(path))
        )
        return False
    base = os.path.basename(path)
    kept = dict(result, **{_BESIDE_KEY: suffixes})
    return bool(await cache_artifacts.store_files_async(store, key, kept, path, [base + each for each in suffixes]))


def _named_after(found: dict, path: str) -> dict:
    """A render read back from the cache, the other files it lists named after 'path', as they were put back."""
    suffixes = found.pop(_BESIDE_KEY, None)
    if isinstance(suffixes, list):
        found[output.FILES_KEY] = [os.path.basename(path) + str(each) for each in suffixes]
    return found


async def _drawn_watched(shape: Shape, ctx: Context, impl: Implementation, script, full, path, who=None, subject=None):
    """Run a video's renderer, reading how far it has got as it draws: its start said, its window opened, its progress.

    The renderer writes '{"done", "of", "triangles", "work"}' beside its file
    ('render_result._Progress'). The first answer opens the line saying what
    is drawn - so many frames of so many triangles - and a window sized by its
    work ('pc_logging.Timeout'), so that a client waits for it rather than its
    five minutes; every answer after moves the action's progress. A sandbox
    that shares no files with this machine says nothing until it is done, and
    the video is drawn all the same.

    Its lines are said of 'who', and its action and window are of 'subject'
    ('(package, item)'): a simulation's, not the scene it is drawn in, which
    said '//builtin/scene:subject;subject=...: drawing a video' (review W4 of
    stage 9). Else of 'shape'.
    """
    import asyncio

    progress = full["progress"]
    package, item = subject or (shape.project_name, shape.name)
    where = who or "%s:%s" % (package, item)
    state: dict[str, typing.Any] = {"window": None}

    def read():
        data = records.read_back(progress)
        try:
            said = json.loads(data) if data else None
        except ValueError:
            return None
        return said if isinstance(said, dict) else None

    async def watch():
        while True:
            await asyncio.sleep(0.5)
            said = read()
            if said is None:
                continue
            done, of = said.get("done"), said.get("of")
            if said.get("live"):
                # Drawn as the run goes: how many of the frames taken so far.
                landed = said.get("landed")
                if not state.get("said"):
                    state["said"] = True
                    pc_logging.info("%s: drawing the video of the run as it goes" % where)
                if isinstance(done, int) and isinstance(landed, int) and landed > 0:
                    pc_logging.progress(min(1.0, done / landed))
                continue
            if state["window"] is None and isinstance(of, int) and of > 0:
                triangles, work = said.get("triangles"), said.get("work")
                pc_logging.info(
                    "%s: drawing a video of %d frames of %s triangles" % (where, of, triangles if triangles else "its")
                )
                seconds = max(60.0, 2.0 * float(work or 0) / WORK_PER_SECOND)
                state["window"] = pc_logging.Timeout(seconds, package, item, reason="drawing a video of %d frames" % of)
                state["window"].__enter__()
            if isinstance(done, int) and isinstance(of, int) and of > 0:
                # And the count, which the editor's "Save to ..." says: so many
                # of so many frames drawn (review of H6).
                pc_logging.progress(min(1.0, done / of), done=min(done, of), of=of)

    with pc_logging.Action("Video", package, item):
        watcher = asyncio.ensure_future(watch())
        try:
            return await shape._run_implementation_async(  # pylint: disable=protected-access
                ctx, impl, script, full, path
            )
        finally:
            watcher.cancel()
            try:
                await watcher
            except (asyncio.CancelledError, Exception):  # pylint: disable=broad-except
                pass
            if state["window"] is not None:
                state["window"].__exit__(None, None, None)
            try:
                os.remove(progress)
            except OSError:
                pass


def fuses_live(ctx: Context, impl: Implementation) -> bool:
    """Whether a video of 'impl' can be drawn beside the run it is of, from frames as they land.

    Where its renderer shares this machine's files, it reads each frame where it
    lands and writes the video where it is read. A sandbox that is sent its files
    - the 'docker' one in 'upload' mode, the 'remote' one - is sent each frame as
    it lands and read the video from as it grows, by its service's 'deliver' and
    'tail' (see 'exchanging'); one whose service is too old for those, and a
    container of the implementation's own, is sent the frames there are when it
    starts and hands its video back when it is over, so there it is drawn
    afterwards.
    """
    if getattr(impl, "container", None):
        return False
    try:
        runtime = ctx.get_python_runtime(version=impl.python_version(), image=impl.docker_image)
    except Exception:  # pylint: disable=broad-except
        return False
    if not getattr(runtime, "EXCHANGES_FILES", False):
        return True
    return exchanging(ctx, impl) is not None


def exchanging(ctx: Context, impl: Implementation):
    """The sandbox a video of 'impl' is drawn in, where it is sent its files and can be sent more and read from as it runs.

    None where it shares this machine's files - nothing has to be sent - and
    where its service cannot do either ('live_files'). What 'run_render' sends
    a run's frames into and reads the growing video out of.
    """
    try:
        runtime = ctx.get_python_runtime(version=impl.python_version(), image=impl.docker_image)
    except Exception:  # pylint: disable=broad-except
        return None
    if not getattr(runtime, "EXCHANGES_FILES", False):
        return None
    live = getattr(runtime, "live_files", None)
    try:
        return runtime if callable(live) and live() else None
    except Exception:  # pylint: disable=broad-except
        return None
