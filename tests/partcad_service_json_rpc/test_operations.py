#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the shared operations core.

These lock in two contracts: the event contract the VS Code extension depends
on, and the user-visible output of the report-style operations that back the
``pc`` commands (message wording, Process labels, totals). The heavy ``partcad``
context is replaced by a faithful fake so the operation glue (param extraction,
event emission, formatting) is exercised without a real CAD environment.
"""

import asyncio
import base64
import contextlib
import copy
import importlib
import io
import json
import os
import sys
import types

import handed_out  # a helper of these tests, on their path
import pytest

import partcad.utils as pc_utils
from partcad_service_json_rpc.core import cancellation, events, operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_utils import framing, staging

# ---- fakes -----------------------------------------------------------------


class RecordingLogging:
    """Stand-in for ``partcad.logging`` that remembers what was reported.

    PartCAD's level functions forward to a ``logging.Logger``, so a caller may
    pass either a preformatted string (``info("x %s" % v)``) or a lazy template
    plus args (``info("x %s", v)``). Both have to be recorded as the same final
    line: that line is what the user, and the behave suite, actually see.
    """

    def __init__(self):
        self.records = []  # (level, formatted message), in order
        self.processes = []  # (op, package) of every Process entered
        self.actions = []  # (op, package) of every Action entered

    def _record(self, level, msg, args):
        self.records.append((level, str(msg) % args if args else str(msg)))

    def debug(self, msg, *args, **kwargs):
        self._record("debug", msg, args)

    def info(self, msg, *args, **kwargs):
        self._record("info", msg, args)

    def warning(self, msg, *args, **kwargs):
        self._record("warning", msg, args)

    def error(self, msg, *args, **kwargs):
        self._record("error", msg, args)

    def exception(self, msg, *args, **kwargs):
        self._record("exception", msg, args)

    @contextlib.contextmanager
    def Process(self, op, package, item=None):
        self.processes.append((op, package))
        yield

    @contextlib.contextmanager
    def Action(self, op, package, item=None):
        self.actions.append((op, package))
        yield

    def messages(self, level=None):
        return [message for lvl, message in self.records if level is None or lvl == level]

    def only(self, level="info"):
        """The single message reported at ``level`` (the list operations emit one)."""
        messages = self.messages(level)
        assert len(messages) == 1, messages
        return messages[0]


class FakeUserConfig:
    def __init__(self, internal_state_dir="/nonexistent"):
        self.internal_state_dir = internal_state_dir
        self.force_update = False
        self.threads_max = 1
        self.parameter_config = types.SimpleNamespace(to_dict=lambda: {})


class FakeUtils:
    """The subset of ``partcad.utils`` the operations reach for.

    Reimplemented rather than imported so the tests stay off the heavy package.
    It covers the plain ``name`` and ``//pkg:name`` forms; globs and the
    deprecated single-slash root are out of scope here.
    """

    @staticmethod
    def resolve_resource_path(current_project_name, pattern):
        if ":" not in pattern:
            pattern = ":" + pattern
        project_pattern, item_pattern = pattern.split(":")
        if project_pattern == "":
            project_pattern = current_project_name
        elif not project_pattern.startswith("//"):
            separator = "" if current_project_name.endswith("/") else "/"
            project_pattern = current_project_name + separator + project_pattern
        return project_pattern, item_pattern


class FakeNeedsUpdateException(Exception):
    """Stand-in for ``partcad.exception.NeedsUpdateException``."""


class FakeSandboxLock:
    """``partcad.sandbox_lock``, which every operation on a context sizes its slots through."""

    def __init__(self):
        self.followed = []

    def follow(self, config):
        self.followed.append(config)


class FakeCacheHash:
    """``partcad.cache_hash``, which every operation on a context sets a file's fingerprint sample through."""

    def __init__(self):
        self.followed = []

    def follow(self, config):
        self.followed.append(config)


class FakePartcad:
    __version__ = "0.7.158"

    def __init__(self):
        self.logging = RecordingLogging()
        self.user_config = FakeUserConfig()
        self.sandbox_lock = FakeSandboxLock()
        self.cache_hash = FakeCacheHash()
        self.utils = FakeUtils()
        # A real 'partcad' exposes this, and the load operations catch through
        # it to tell "PartCAD is too old" apart from an ordinary failure.
        self.exception = types.SimpleNamespace(NeedsUpdateException=FakeNeedsUpdateException)
        self.fast_only = FakeFastOnly(self.logging)
        # The real one: what a render writes into and is read back out of is a
        # directory held through its descriptor ('records.staging').
        from partcad import records

        self.records = records


class FakeFastOnly:
    """'partcad.fast_only', reading the same 'timeout' the real one reads.

    Whether an object is slow is the real module's question, and is tested
    beside it; what is under test here is which objects an operation asks.
    """

    def __init__(self, logging):
        self._logging = logging

    def leaves_out(self, shape):
        seconds = getattr(shape, "timeout", None)
        if seconds is None:
            return False
        self._logging.info("Skipping '%s:%s'" % (shape.project_name, shape.name))
        return True

    def leaves_out_declared(self, project, kind, name, quiet=False):
        config = project.object_config(kind, name) or {}
        return config.get("timeout") is not None


class FakeShape:
    """A part, or an assembly as the operations that build one see it.

    ``uncached`` is what the first phase of a two-phase assembly build finds:
    the assemblies this one places that are not cached yet (see
    ``operations._stage_subassemblies``). Empty is the ordinary case -- a part,
    or an assembly with nothing left to build first -- and the operation then
    goes on exactly as it did before there were two phases.
    """

    def __init__(self, name="thing", project_name="//", uncached=(), kind="assembly"):
        self.shown = False
        self.name = name
        self.project_name = project_name
        # As on a real Shape: what the package registers it under, and what the
        # first phase reports so a client can ask for it again.
        self.kind = kind
        self.uncached = list(uncached)
        self.instantiated = False

    async def get_uncached_subassemblies_async(self, ctx):
        return list(self.uncached)

    async def get_wrapped(self, ctx):
        self.instantiated = True
        return {"shape": self.name}

    def show(self, ctx=None, tab=None, scenario=None):
        self.shown = True
        self.shown_on = tab
        self.shown_scenario = scenario
        # Which context it was shown in, and not merely that it was shown. A
        # 'show()' with none falls back to a module-level context that a daemon
        # cannot count on having, and a fake that dropped the argument is what let
        # that go unnoticed.
        self.shown_in = ctx

    def render(self, ctx, export_type, filepath=None, **kwargs):
        self.rendered = (export_type, filepath)
        self.render_options = kwargs


class FakeObject:
    """A part, sketch, assembly, interface or software as the report operations see it."""

    def __init__(
        self, name, desc=None, project_name=None, project=None, config=None, info=None, path=None, summary=None
    ):
        self.name = name
        self.desc = desc
        # 'Shape.finalized' -- the test operation refuses an object that is not.
        self.finalized = True
        self.shown = False
        self._summary = summary
        self.summarized_for = None
        self.config = config if config is not None else ({"desc": desc} if desc else {})
        self._info = dict(info or {})
        # `Part`, `Sketch` and `Assembly` all declare `path` with a `None`
        # default, so the attribute is always readable; the factory fills it in
        # for file-backed objects. Note they do *not* carry `orig_name` as an
        # attribute - it only ever lands in `.config` - so the fake omits it too.
        self.path = path
        # Interfaces carry their package as an object (`.project`) and have no
        # `.project_name` at all; the other shapes carry the flat name. Set only
        # what the corresponding real class sets, so a lookup of the wrong one
        # fails here the way it fails in production.
        if project is not None:
            self.project = project
        if project_name is not None:
            self.project_name = project_name

    def matches(self, keyword):
        if not keyword:
            return False
        keyword = keyword.lower()
        return keyword in str(self.config).lower() or keyword in self.name.lower()

    def info(self):
        return dict(self._info)

    def get_summary(self, project=None):
        # 'Shape.get_summary(project=None)'. The package it was asked about is
        # recorded rather than used, which is what lets a test hold the inspect
        # operation to summarising the object's *own* package.
        self.summarized_for = project
        return self._summary

    def show(self, ctx=None, tab=None, scenario=None):
        self.shown = True
        self.shown_in = ctx


class FakeProject:
    def __init__(self, name="//", path="pkgdir", desc=None, url=None, config_obj=None, broken=False):
        self.name = name
        self.path = path
        self.desc = desc
        self.broken = broken
        # A real Project knows the 'partcad.yaml' it was parsed from; the
        # Context does not, which is what '_root_config_path' exists for.
        self.config_path = "/abs/partcad.yaml"
        self.config_dir = path
        self.broken_objects = {}
        self.config_obj = dict(config_obj or {})
        if url is not None:
            # Only imported packages have a `url` attribute; `list packages`
            # branches on `hasattr(project, "url")`.
            self.url = url
            self.config_obj.setdefault("url", url)
        self.parts = {}
        # The (kind, file type) pairs this package's configuration leaves out,
        # as 'Project._excludes' answers them: none unless a test says.
        self.excluded = set()
        # Which part names were asked of *this* package, and whether the whole
        # package was tested: how a test tells which package a request landed on.
        self.parts_requested = []
        self.tested_whole_package = False
        # What this package was asked to render, as 'render_async()' was called:
        # how a test tells which packages of a subtree a walk reached.
        self.render_requests = []
        self.sketches = {}
        self.assemblies = {}
        self.scenes = {}
        self.interfaces = {}
        self.software = {}
        # The kind a section holds one of, for 'object_descriptions()' below.
        self._sections = {
            "color": "colors",
            "material": "materials",
            "finish": "finishes",
            "sketch": "sketches",
            "part": "parts",
            "assembly": "assemblies",
            "scene": "scenes",
            "interface": "interfaces",
            "software": "software",
        }
        self.materials = {}
        # The colours and finishes it declares, by name: the declarations
        # themselves, as 'get_cmf()' answers them.
        self.colors = {}
        self.finishes = {}
        self.providers = {}
        self.children = []
        # The providers this package buys through, as `get_suppliers()` reports
        # them: empty on a package that declares none, which is the ordinary
        # case and the one the supply operation must not complain about.
        self.suppliers = {}
        # The assembly instruction books this package can produce, by assembly
        # name, and the refusal to produce one (an assembly with no steps).
        self.guides = {}
        self.guide_error = None
        self.guide_requests = []
        self.guide_options = []
        # A real package's parsed configuration carries its name, which is what
        # the client reads each row's label from.
        self.config_obj.setdefault("name", name)

    def _excludes(self, shape, format_name, options_project=None, verb=None):
        return (shape.kind, format_name) in self.excluded

    def object_count_known(self, kind):
        """How many objects of a kind this package declares.

        A real package counts the declarations it has read, without enumerating
        and without creating anything; these fakes are their own declarations.
        """
        return len(getattr(self, self._sections[kind]))

    def object_descriptions(self, kind, implicit=True, include=None):
        """What a listing prints, as a real package answers it.

        From the declarations rather than the objects there; here the two are
        the same fakes, so this reads their 'desc'. Plus the parts its objects
        make of their own files, which a fake sets in 'implicit' (see
        'partcad.implicit_parts').
        """
        rows = {name: getattr(obj, "desc", None) for name, obj in getattr(self, self._sections[kind]).items()}
        if kind == "part" and implicit:
            for name, config in self.implicit_parts(include).items():
                rows.setdefault(name, config.get("desc"))
        return rows

    def implicit_parts(self, include=None):
        """'{name: config}' of the parts this package's objects make that it does not declare."""
        return {
            name: config
            for name, config in getattr(self, "implicit", {}).items()
            if include is None or include(*config["implicitOf"].split(":", 1))
        }

    def object_names(self, kind):
        """The names a package declares objects of a kind under; these fakes are their own declarations."""
        return list(getattr(self, self._sections[kind]))

    def get_cmf(self, kind, name, quiet=False):
        """A colour, material or finish of this package, as 'Project.get_cmf()' answers it."""
        return getattr(self, self._sections[kind]).get(name)

    def declares_cmf(self, kind, name):
        """Whether this package declares that colour, material or finish, as 'Project.declares_cmf()' answers it.

        What 'pc info' asks of a name no object of the package has.
        """
        return name.partition(";")[0] in getattr(self, self._sections[kind])

    def not_written_to(self):
        """Why nothing may be written into this package, as 'Project.not_written_to()' answers it: never, here."""
        return None

    def get_child_project_names(self):
        return list(self.children)

    def get_assembly_config(self, name):
        # A real Project answers from its parsed 'partcad.yaml' whether it
        # declares an object of this kind under this name; both return None for
        # a name the package does not declare. That is what lets 'bom' tell an
        # assembly from a scene without loading either of them.
        obj = self.assemblies.get(name)
        return obj.config if obj is not None else None

    def get_scene_config(self, name):
        obj = self.scenes.get(name)
        return obj.config if obj is not None else None

    def get_part_config(self, name):
        obj = self.parts.get(name)
        return obj.config if obj is not None else None

    def declares_object(self, kind, name):
        # A real Project answers from its parsed 'partcad.yaml' whether it has
        # an object of this kind under this name, without building it. That is
        # what lets a run over a subtree for one name ('...:widget') pass over
        # the packages that declare no such object instead of reporting each of
        # them as a failure.
        section = {
            "sketch": "sketches",
            "interface": "interfaces",
            "part": "parts",
            "assembly": "assemblies",
            "scene": "scenes",
            "software": "software",
        }[kind]
        return name.partition(";")[0] in getattr(self, section)

    def object_kind(self, name, kinds=None):
        # What a real Project answers for a name it was handed without its kind,
        # in the order it asks (see 'partcad_utils.object_names'). These fakes
        # are their own declarations, so there is no cheap pass to tell apart
        # from the slow one; 'kind_lookups' is how a test tells that it asked.
        self.kind_lookups = getattr(self, "kind_lookups", []) + [name]
        for kind in ("part", "interface", "assembly", "sketch", "scene", "software"):
            if (kinds is None or kind in kinds) and self.declares_object(kind, name):
                return kind
        return None

    async def object_kind_async(self, name, kinds=None):
        return self.object_kind(name, kinds)

    def get_suppliers(self):
        return dict(self.suppliers)

    async def get_suppliers_async(self):
        return self.get_suppliers()

    async def assembly_guide_data_async(self, assembly_name, ignore_manufacturability=False, **options):
        self.guide_requests.append((assembly_name, ignore_manufacturability))
        self.guide_options.append(options)
        if self.guide_error is not None:
            raise self.guide_error
        return self.guides.get(assembly_name)

    def add(self, kind, obj):
        getattr(self, kind)[obj.name] = obj
        return self

    async def get_part_async(self, name):
        # Awaited rather than called by '_test_async': a part a URDF or STEP
        # assembly produces has to have that assembly built first.
        self.parts_requested.append(name)
        return self.parts.get(name)

    async def test_log_wrapper_async(self, ctx, tests=None, fast_only=False, subtypes=None, prefix=None, **kwargs):
        self.tested_kwargs = kwargs
        self.tested_whole_package = True
        self.tested_fast_only = fast_only
        self.tested_subtypes = subtypes

    def object_config(self, kind, name):
        obj = getattr(self, self._sections[kind]).get(name)
        return obj.config if obj is not None else None

    def get_assembly(self, name):
        return self.assemblies.get(name)

    async def render_async(self, **kwargs):
        self.render_requests.append(kwargs)

    def object_count(self, kind=None):
        # 'Context.get_packages(has_stuff=True)' asks one kind at a time; the
        # bare call is the whole package. Both, so the fake answers whichever
        # the code under test makes.
        counts = {
            "sketch": len(self.sketches),
            "part": len(self.parts),
            "assembly": len(self.assemblies),
            "scene": len(self.scenes),
        }
        if kind is None:
            return sum(counts.values())
        return counts.get(kind, 0)

    def matches(self, keyword):
        if not keyword:
            return False
        keyword = keyword.lower()
        return keyword in str(self.config_obj).lower() or keyword in self.name.lower()

    def info(self):
        info = {"Path": self.name}
        if self.config_obj.get("url") is not None:
            info["Url"] = self.config_obj["url"]
        if self.config_obj.get("importUrl") is not None:
            info["ImportUrl"] = self.config_obj["importUrl"]
        if self.desc:
            info["Desc"] = self.desc
        return info


class FakeContext:
    def __init__(self, name="//"):
        self.name = name
        self.current_project_path = name
        self.requested = []
        # (parent, kinds) of every warm-up a listing asked for.
        self.prefetched = []
        # What every walk was told to leave out ('-x'), in the order asked.
        self.excluded = []
        self.mates = {}
        # How many times an operation asked for the packages whose
        # configuration changed to be reloaded (see '_ctx').
        self.reloads = 0
        # What `ProviderCart.add_object()` puts in the cart, by object name: the
        # line items an object breaks down into.
        self.cart_contents = {}
        # The suppliers of each line item, by item name, and the providers they
        # name.
        self.item_suppliers = {}
        self.provider_plugins = {}
        self.stats_git_ops = 0
        self.user_config = FakeUserConfig()
        self.projects = {name: FakeProject(name=name)}
        # As on a real Context: the root package, and the only place the loaded
        # 'partcad.yaml' path can be read from.
        self.root = self.projects[name]
        # Instantiated objects, keyed by (kind, "package:name") as the context
        # is asked for them.
        self.shapes = {}
        # Stats attributes read by the info/getStats operation. Only the
        # counters: a real Context computes the declared half from the packages
        # it has loaded, and so does this (see the properties below). A number
        # that could simply be assigned here would let a test pass against a
        # payload the real context cannot produce.
        for name in (
            "stats_packages",
            "stats_packages_instantiated",
            "stats_sketches_instantiated",
            "stats_interfaces_instantiated",
            "stats_parts_instantiated",
            "stats_assemblies_instantiated",
            "stats_scenes_instantiated",
            "stats_memory",
        ):
            setattr(self, name, 0)

    def reload_changed_packages(self, packages=None, recursive=False):
        self.reloads += 1
        self.reload_targets = (packages, recursive)
        return []

    def _stats_declared(self, kind):
        return sum(project.object_count_known(kind) for project in self.projects.values())

    @property
    def stats_sketches_declared(self):
        return self._stats_declared("sketch")

    @property
    def stats_interfaces_declared(self):
        return self._stats_declared("interface")

    @property
    def stats_parts_declared(self):
        return self._stats_declared("part")

    @property
    def stats_assemblies_declared(self):
        return self._stats_declared("assembly")

    @property
    def stats_scenes_declared(self):
        return self._stats_declared("scene")

    def stats_recalc(self):
        self.stats_packages = 3

    def prefetch_object_configs(self, parent_name, kinds, exclude=()):
        """What a listing asks for before it walks, recorded rather than done.

        A real context sends the enumerations of a plugin-backed tree in flight
        together here; these packages are fakes with nothing to fetch, so what
        is worth keeping is that the listing asked, and for what.
        """
        self.prefetched.append((parent_name, tuple(kinds)))

    def _get_shape(self, kind, path, params=None):
        self.requested.append((kind, path, params))
        return self.shapes.get((kind, path))

    def get_part(self, path, params=None):
        return self._get_shape("part", path, params)

    def get_sketch(self, path, params=None):
        return self._get_shape("sketch", path, params)

    def get_assembly(self, path, params=None):
        return self._get_shape("assembly", path, params)

    def get_scene(self, path, params=None):
        return self._get_shape("scene", path, params)

    def get_interface(self, path, params=None):
        return self._get_shape("interface", path, params)

    def get_project(self, name):
        return self.projects.get(name)

    async def find_part_suppliers(self, cart_item, cart=None):
        # The stores the item was procured with, as the real one asks first,
        # or else the ones its own package is set up with here.
        if getattr(cart_item, "suppliers", None):
            return list(cart_item.suppliers)
        return list(self.item_suppliers.get(cart_item.name, []))

    def get_provider(self, name, params=None):
        return self.provider_plugins.get(name)

    def get_current_project_path(self):
        return self.current_project_path

    def resolve_package_path(self, package):
        """Mirrors ``Context.resolve_package_path`` for the non-glob forms."""
        if package is None:
            return self.get_current_project_path()
        while len(package) > 1 and package != "//" and package.endswith("/"):
            package = package[:-1]
        if package in ("/", "//"):
            return self.name
        if package in ("", "."):
            return self.get_current_project_path()
        if not package.startswith("/"):
            package = self.get_current_project_path() + "/" + package
        return package

    def get_all_packages(self, parent_name=None, has_stuff=True, exclude=()):
        self.excluded.append(list(exclude))
        projects = list(self.projects.values())
        if parent_name is not None:
            projects = [p for p in projects if p.name.startswith(parent_name)]
        projects = [p for p in projects if not any(p.name == e or p.name.startswith(e + "/") for e in exclude)]
        if has_stuff:
            # As in Context.get_packages(): packages with no sketch, part or
            # assembly are dropped -- which is why `list interfaces` asks for
            # has_stuff=False.
            projects = [p for p in projects if p.object_count() > 0]
        return [{"name": p.name, "desc": p.desc} for p in projects]


def make_session():
    seen = []
    session = Session(EventEmitter(lambda e, p: seen.append((e, p))))
    session.partcad = FakePartcad()
    session.partcad_ctx = FakeContext()
    return session, seen


def install_fake_partcad_modules(monkeypatch, modules):
    """Register fake ``partcad.*`` modules for the operations' lazy imports.

    Operations import their PartCAD dependencies inside the function body, so
    pre-seeding ``sys.modules`` keeps the real (CAD-heavy) package out of the
    test run. The ancestor packages are seeded too: ``import partcad.a.b as x``
    resolves the root through ``sys.modules`` and would otherwise import the
    real ``partcad``.
    """
    created = {}

    def ensure(name):
        module = created.get(name)
        if module is not None:
            return module
        module = types.ModuleType(name)
        module.__path__ = []  # marks it a package, so `from x.y import z` works
        created[name] = module
        monkeypatch.setitem(sys.modules, name, module)
        if "." in name:
            parent_name, _, child = name.rpartition(".")
            setattr(ensure(parent_name), child, module)
        return module

    for name, attributes in modules.items():
        module = ensure(name)
        for key, value in attributes.items():
            setattr(module, key, value)
    return created


def lines_of(message):
    return message.rstrip("\n").split("\n")


def row_for(message, name):
    """The single output row mentioning ``name``."""
    rows = [line for line in lines_of(message) if name in line]
    assert len(rows) == 1, rows
    return rows[0]


# ---- events and stats ------------------------------------------------------


def test_bind_log_stream_exposes_the_external_write_stream():
    import io

    session = Session()
    stream = io.StringIO()
    session.bind_log_stream(stream)
    assert session.log_write_stream is stream


def test_inspect_part_shows_the_part_and_signals_done():
    session, seen = make_session()
    part = FakeShape()
    session.partcad_ctx.shapes[("part", "//:foo")] = part
    operations.inspect_part(session, {"package": "//", "name": "foo"})
    assert ("part", "//:foo", {}) in session.partcad_ctx.requested
    assert part.shown is True
    assert seen[-1] == (events.SHOW_PART_DONE, None)


@pytest.mark.parametrize(
    "operation, kind",
    [
        (operations.inspect_part, "part"),
        (operations.inspect_sketch, "sketch"),
        (operations.inspect_interface, "interface"),
        (operations.inspect_assembly, "assembly"),
        (operations.inspect_scene, "scene"),
    ],
)
def test_inspect_shows_the_object_in_this_session_s_context(operation, kind):
    """Every kind, in the context the request is about.

    'Shape.show_async()' falls back to a module-level context when it is given
    none, and that fallback is a workaround for a client that cannot pass one. This
    daemon can: it has the context in hand, it may be serving several, and whether
    the global is set at all depends on how the session was brought up. Dropping it
    is how showing a sketch from the IDE's Explorer came to answer "A context is
    required to tessellate a shape tree" while 'pc ide view' - which goes through
    'inspect_object', and always passed it - worked.
    """
    session, _seen = make_session()
    shape = FakeShape(kind=kind)
    session.partcad_ctx.shapes[(kind, "//:foo")] = shape

    operation(session, {"package": "//", "name": "foo"})

    assert shape.shown is True
    assert shape.shown_in is session.partcad_ctx


def test_inspect_part_without_context_is_a_silent_noop():
    seen = []
    session = Session(EventEmitter(lambda e, p: seen.append((e, p))))
    session.partcad_ctx = None
    assert operations.inspect_part(session, {"package": "//", "name": "foo"}) is None
    assert seen == []


@pytest.mark.parametrize(
    "operation, params",
    [
        (operations.list_objects, {"kind": "parts"}),
        (operations.list_packages, {}),
        (operations.list_providers, {}),
        (operations.list_mates, {}),
        (operations.search_objects, {"kind": "parts"}),
        (operations.info_object, {}),
        (operations.render_objects, {}),
        (operations.convert_object, {"object_name": "widget"}),
        (operations.qual_run, {}),
        (operations.lint_run, {}),
        (operations.assembly_guide, {"object": "top"}),
        (operations.supply_quote, {"object": "top"}),
    ],
)
def test_context_aware_operations_are_silent_noops_without_a_context(operation, params):
    # The VS Code extension calls these before a package is loaded; they have to
    # report nothing rather than fail, exactly as the legacy LSP server did.
    session, seen = make_session()
    session.partcad_ctx = None
    assert operation(session, params) is None
    assert session.partcad.logging.records == []
    assert seen == []


def test_info_emits_stats_with_version_and_recalculated_counts():
    session, seen = make_session()
    operations.info(session, {})
    event, payload = seen[-1]
    assert event == events.STATS
    assert payload["version"] == "0.7.158"
    assert payload["stats"]["packages"] == 3
    assert payload["stats"]["path"] == "/abs/partcad.yaml"


@pytest.mark.parametrize("cwd", ["root", "package"])
def test_info_reports_the_root_config_path_whatever_the_working_directory(monkeypatch, tmp_path, cwd):
    """The path is not made relative to the service's working directory.

    That directory is the client's only over stdio. A POSIX daemon detaches
    into '/', and relative to that, by a `str.replace`, every '/' in the path
    became a '.': the Context view read '.abs.partcad.yaml'. The client works
    out what to show relative to its own workspace (see 'PartcadContext.ts').
    """
    session, seen = make_session()
    config_path = str(tmp_path / "partcad.yaml")
    session.partcad_ctx.projects["//"].config_path = config_path
    monkeypatch.chdir(os.path.abspath(os.sep) if cwd == "root" else tmp_path)

    operations.info(session, {})

    assert seen[-1][1]["stats"]["path"] == config_path


def test_a_listing_warms_the_kind_it_is_about_to_walk():
    """One round trip for the tree, rather than one per package.

    A plugin-backed tree answers an enumeration over the wire, and the walk
    below reads one package after another - so a listing that did not warm the
    kind first waited out a round trip per package (LDraw has ninety-odd
    categories).
    """
    session, _ = make_session()
    operations.list_objects(session, {"kind": "interfaces", "package": ".", "recursive": True})
    assert session.partcad_ctx.prefetched == [("//", ("interface",))]

    session, _ = make_session()
    operations.list_objects(session, {"kind": "parts", "package": ".", "recursive": False})
    assert session.partcad_ctx.prefetched == [("//", ("part",))]


def test_info_reports_what_is_declared_and_what_is_built_separately():
    """Two numbers per kind, and the declared one says which it is.

    The bare '<kind>' key carries the declared count too, so that an extension
    published before the pair existed keeps showing the same number it always
    did (see 'PartcadContext.ts').
    """
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    for index in range(12):
        project.parts["p%d" % index] = FakeShape(name="p%d" % index)
    session.partcad_ctx.stats_parts_instantiated = 3

    operations.info(session, {})
    stats = seen[-1][1]["stats"]

    # Twelve declared, three of them built: two questions, two numbers. The
    # declared half is counted from the packages, here as on a real context -
    # it is a property there, and a number this test could simply assign would
    # be a number the real payload never carries.
    assert stats["partsDeclared"] == 12
    assert stats["parts"] == 12
    assert stats["partsInstantiated"] == 3
    for kind in ("sketches", "interfaces", "assemblies", "scenes"):
        assert stats[kind + "Declared"] == stats[kind]
        assert kind + "Instantiated" in stats


def test_package_path_emits_execute_with_the_callback(tmp_path):
    session, seen = make_session()
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub", path=str(tmp_path))
    operations.package_path(session, {"package": "//sub", "callback": "partcad.addPart2"})
    event, payload = seen[-1]
    assert event == events.EXECUTE
    assert payload["command"] == "partcad.addPart2"
    assert payload["args"][0]["packageName"] == "//sub"
    assert payload["args"][0]["isAbsolute"] is True


def test_export_part_renders_to_filepath_and_signals_export_done():
    session, seen = make_session()
    part = FakeShape()
    session.partcad_ctx.shapes[("part", "//:foo")] = part
    operations.export_part(
        session,
        {"type": "stl", "path": "/tmp/out.stl", "package": "//", "name": "foo"},
    )
    assert part.rendered == ("stl", "/tmp/out.stl")
    assert seen[-1] == (events.EXPORT_PART_DONE, None)


@pytest.mark.parametrize("kind, method", [("part", "export_part"), ("assembly", "export_assembly")])
def test_the_legacy_export_methods_ask_for_the_export_and_no_credit_line(kind, method):
    """The IDE Explorer's "Export to SVG": an export, as its name says (decided by the owner on 2026-12-15)."""
    session, _ = make_session()
    shape = FakeShape(kind=kind)
    session.partcad_ctx.shapes[(kind, "//:foo")] = shape
    getattr(operations, method)(session, {"type": "svg", "path": "/tmp/out.svg", "package": "//", "name": "foo"})
    assert shape.rendered == ("svg", "/tmp/out.svg")
    assert shape.render_options == {"as_export": True}


# ---- inspect by path -------------------------------------------------------
#
# `inspect_file` backs the extension's save-triggered live reload: it finds the
# object a saved file defines, drops every cached instance of it so the client's
# follow-up inspect rebuilds it, and asks the client to inspect it. The cache
# keys are what `Project.get_object()` writes: the bare object name, or
# `"<name>;<param>=<value>,..."` for a parameterized instance.


def touch(path):
    path.write_text("")
    return str(path)


@pytest.mark.parametrize(
    "kind, extension, command",
    [
        ("assemblies", ".assy", "partcad.inspectAssembly"),
        ("parts", ".py", "partcad.inspectPart"),
        ("sketches", ".svg", "partcad.inspectSketch"),
    ],
)
def test_inspect_file_evicts_the_saved_object_with_its_parameterized_instances(tmp_path, kind, extension, command):
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    saved = touch(tmp_path / ("bracket" + extension))
    sibling = touch(tmp_path / ("bracket_v2" + extension))
    # The base object first: that is the order a package instantiates them in,
    # and the loops pick the first object whose file is the saved one.
    project.add(kind, FakeObject("bracket", path=saved))
    project.add(kind, FakeObject("bracket;size=10", path=saved))
    project.add(kind, FakeObject("bracket;size=20,thickness=2", path=saved))
    project.add(kind, FakeObject("bracket_v2", path=sibling))
    project.add(kind, FakeObject("bracket_mount", path=sibling))

    operations.inspect_file(session, {"path": saved})

    # The saved object and its parameterized instances are gone; the objects
    # that merely start with the same name are untouched (rebuilding them costs
    # a re-render each and nothing about them changed).
    assert sorted(getattr(project, kind)) == ["bracket_mount", "bracket_v2"]
    assert seen[-1] == (
        events.EXECUTE,
        {"command": command, "args": [{"name": "bracket", "pkg": "//"}, {}, True]},
    )


def test_inspect_file_invalidates_the_saved_sketch_before_evicting_it(tmp_path):
    # Sketches get their model invalidated in place as well, so that anything
    # still holding the instance (the viewer) does not keep the stale geometry.
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    saved = touch(tmp_path / "outline.svg")
    outline = FakeObject("outline", path=saved)
    outline.shape, outline.components = object(), ["stale"]
    project.add("sketches", outline)
    project.add("sketches", FakeObject("outline;width=5", path=saved))

    operations.inspect_file(session, {"path": saved})

    assert outline.shape is None
    assert outline.components == []
    assert project.sketches == {}
    assert seen[-1][1]["command"] == "partcad.inspectSketch"


def test_inspect_file_without_a_matching_file_changes_nothing(tmp_path):
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    project.add("parts", FakeObject("bracket", path=touch(tmp_path / "bracket.py")))

    operations.inspect_file(session, {"path": touch(tmp_path / "elsewhere.py")})

    assert sorted(project.parts) == ["bracket"]
    assert seen == []


# ---- search ----------------------------------------------------------------


def fake_search(select, takes_interface=True):
    """Build a stand-in for the ``partcad.actions.*.search_*`` functions.

    Mirrors ``partcad.actions.common._search``: keyword-filter the selected
    objects of the package, and of its children when recursive, and -- for the
    kinds whose objects have ports -- keep only the ones that implement the
    interface asked for. ``search_interfaces`` and ``search_packages`` take no
    interface, exactly as the real ones do not.
    """

    def search(ctx, package, recursive, keyword, interface=None, limit=None):
        search.interface = interface
        search.limit = limit
        names = [package]
        if recursive:
            # `_search` seeds the list with the package itself and then appends
            # get_all_packages(parent_name=package), which reports that package
            # again; mirrored here rather than deduplicated so the fake matches.
            names += [p["name"] for p in ctx.get_all_packages(parent_name=package)]
        found = []
        for name in names:
            project = ctx.projects.get(name)
            if project is None:
                continue
            found += [obj for obj in select(project) if not keyword or obj.matches(keyword)]
        if interface:
            found = [obj for obj in found if interface in getattr(obj, "interfaces", ())]
        return found

    search.interface = None
    search.limit = None
    if not takes_interface:

        def search_without_interface(ctx, package, recursive, keyword):
            return search(ctx, package, recursive, keyword)

        return search_without_interface
    return search


def install_fake_search(monkeypatch):
    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.actions.shape": {
                "search_parts": fake_search(lambda p: p.parts.values()),
                "search_sketches": fake_search(lambda p: p.sketches.values()),
                "search_assemblies": fake_search(lambda p: p.assemblies.values()),
                "search_scenes": fake_search(lambda p: p.scenes.values()),
                "search_interfaces": fake_search(lambda p: p.interfaces.values(), takes_interface=False),
            },
            "partcad.actions.package": {"search_packages": fake_search(lambda p: [p], takes_interface=False)},
        },
    )


@pytest.mark.parametrize(
    "kind, process_label",
    [
        ("parts", "Search Parts"),
        ("sketches", "Search Sketches"),
        ("assemblies", "Search Assemblies"),
        ("scenes", "Search Scenes"),
        ("interfaces", "Search Interfaces"),
    ],
)
def test_search_objects_reports_a_match_per_kind(monkeypatch, kind, process_label):
    install_fake_search(monkeypatch)
    session, _ = make_session()
    ctx = session.partcad_ctx
    root = ctx.projects["//"]
    # An interface knows its package as an object; the other shapes know it as a
    # flat name. Only the matching attribute is set, so the wrong one would
    # raise AttributeError here exactly as it did in production.
    if kind == "interfaces":
        obj = FakeObject("widget", desc="a cube widget", project=root)
    else:
        obj = FakeObject("widget", desc="a cube widget", project_name="//")
    root.add(kind, obj)

    operations.search_objects(session, {"kind": kind, "keyword": "cube", "package": "//"})

    log = session.partcad.logging
    assert log.processes == [(process_label, "//")]
    output = lines_of(log.only("info"))
    assert output[0] == "PartCAD %s with 'cube' keyword:" % kind
    assert output[1].startswith("\t// widget")
    assert output[1].endswith("a cube widget")
    assert output[-1] == "Matches: 1"


def test_search_objects_can_search_by_interface(monkeypatch):
    """Not by what the declaration says but by what the object connects by."""
    install_fake_search(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    plate = FakeObject("plate", desc="a plate with a hole", project_name="//")
    plate.interfaces = ["m3-thru"]
    root.add("parts", plate)
    root.add("parts", FakeObject("block", desc="nothing to connect to", project_name="//"))

    operations.search_objects(session, {"kind": "parts", "package": "//", "interface": "m3-thru"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output[0] == "PartCAD parts implementing 'm3-thru':"
    assert output[1].startswith("\t// plate")
    assert output[-1] == "Matches: 1"


def test_search_objects_says_so_when_both_are_given(monkeypatch):
    """Both filters hold, and the line above the results says which two."""
    install_fake_search(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    plate = FakeObject("plate", desc="a cube plate", project_name="//")
    plate.interfaces = ["m3-thru"]
    root.add("parts", plate)

    operations.search_objects(session, {"kind": "parts", "package": "//", "keyword": "cube", "interface": "m3-thru"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output[0] == "PartCAD parts implementing 'm3-thru' with 'cube' keyword:"
    assert output[-1] == "Matches: 1"


def test_a_hit_a_repository_found_is_printed_with_where_it_came_from(monkeypatch):
    """A hit is a name to instantiate, and the page it came from is its own line under it."""
    install_fake_search(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    hit = FakeObject("763622;file=1234", desc="Cable clip", project_name="//")
    hit.is_search_hit = True
    hit.url = "https://www.thingiverse.com/thing:763622"
    root.add("parts", hit)

    operations.search_objects(session, {"kind": "parts", "package": "//", "keyword": "clip"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output[1].startswith("\t// 763622;file=1234")
    assert output[1].endswith("Cable clip")
    assert output[2].strip() == "https://www.thingiverse.com/thing:763622"
    assert output[-1] == "Matches: 1"


def test_a_part_that_is_not_a_hit_is_printed_without_its_url(monkeypatch):
    """A declared part may say where it is from too, and the listing has never printed that."""
    install_fake_search(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    part = FakeObject("clip", desc="a clip", project_name="//")
    part.url = "https://example.com/clip"
    root.add("parts", part)

    operations.search_objects(session, {"kind": "parts", "package": "//", "keyword": "clip"})

    output = lines_of(session.partcad.logging.only("info"))
    assert not any("example.com" in line for line in output)


def test_the_limit_reaches_the_search(monkeypatch):
    """What '--limit' says is handed to the search, which hands it to each repository that searches itself."""
    install_fake_search(monkeypatch)
    session, _ = make_session()
    search_parts = sys.modules["partcad.actions.shape"].search_parts

    operations.search_objects(session, {"kind": "parts", "package": "//", "keyword": "clip", "limit": 5})

    assert search_parts.limit == 5


def test_searching_packages_by_interface_is_refused(monkeypatch):
    """A package has no ports, so there is nothing to answer rather than nothing found."""
    install_fake_search(monkeypatch)
    session, _ = make_session()

    operations.search_objects(session, {"kind": "packages", "package": "//", "interface": "m3-thru"})

    assert "not supported" in session.partcad.logging.only("error")
    assert session.partcad.logging.messages("info") == []


def test_search_packages_reports_the_package_with_its_url(monkeypatch):
    install_fake_search(monkeypatch)
    session, _ = make_session()
    session.partcad_ctx.projects["//"] = FakeProject(
        name="//",
        desc="a cube factory",
        url="https://example.com/cubes",
    )

    operations.search_objects(session, {"kind": "packages", "keyword": "cube", "package": "//"})

    log = session.partcad.logging
    assert log.processes == [("Search Packages", "//")]
    output = lines_of(log.only("info"))
    assert output[0] == "PartCAD packages with 'cube' keyword:"
    assert output[1].startswith("\t//")
    assert output[1].endswith("a cube factory")
    assert output[2].strip() == "https://example.com/cubes"
    assert output[-1] == "Matches: 1"


def test_search_objects_without_matches_reports_none(monkeypatch):
    install_fake_search(monkeypatch)
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("widget", desc="a sphere"))

    operations.search_objects(session, {"kind": "parts", "keyword": "cube", "package": "//"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output == ["PartCAD parts with 'cube' keyword:", "\t<none>"]


def test_search_objects_recursive_covers_child_packages(monkeypatch):
    install_fake_search(monkeypatch)
    session, _ = make_session()
    ctx = session.partcad_ctx
    for child in ("//pkg1", "//pkg2"):
        project = FakeProject(name=child)
        project.add("parts", FakeObject(child[2:] + "_part", desc="cube in " + child[2:], project_name=child))
        ctx.projects[child] = project

    operations.search_objects(session, {"kind": "parts", "keyword": "cube", "package": "//", "recursive": True})

    output = session.partcad.logging.only("info")
    assert row_for(output, "pkg1_part").startswith("\t//pkg1 pkg1_part")
    assert row_for(output, "pkg2_part").endswith("cube in pkg2")
    assert lines_of(output)[-1] == "Matches: 2"


# ---- ad-hoc conversion -----------------------------------------------------


class FakeConverter:
    """A ``convert_cad_file``/``convert_sketch_file`` stand-in."""

    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def __call__(self, input_filename, input_type, output_filename, output_type, **said):
        self.calls.append((input_filename, input_type, output_filename, output_type, *said.items()))
        if self.error is not None:
            raise self.error


def install_fake_convert(monkeypatch, part=None, sketch=None):
    part = part if part is not None else FakeConverter()
    sketch = sketch if sketch is not None else FakeConverter()
    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.adhoc.convert": {"convert_cad_file": part, "convert_sketch_file": sketch},
            # Mirrors partcad.shape; the duplicate ".py"/".json" extensions are
            # what make suffix inference ambiguous, so keep the tables whole.
            "partcad.shape": {
                "PART_EXTENSION_MAPPING": {
                    "step": "step",
                    "brep": "brep",
                    "stl": "stl",
                    "3mf": "3mf",
                    "threejs": "json",
                    "obj": "obj",
                    "iges": "iges",
                    "gltf": "json",
                    "cadquery": "py",
                    "build123d": "py",
                    "sdf": "py",
                    "scad": "scad",
                },
                "SKETCH_EXTENSION_MAPPING": {
                    "svg": "svg",
                    "dxf": "dxf",
                    "cadquery": "py",
                    "build123d": "py",
                },
            },
        },
    )
    return part, sketch


@pytest.mark.parametrize(
    "kind, input_name, output_name, expected",
    [
        ("part", "model.unknown", "out.step", "Cannot infer input type. Please specify --input explicitly."),
        ("sketch", "draw.unknown", "out.dxf", "Cannot infer input sketch type. Please specify --input explicitly."),
        ("part", "model.step", "out.unknown", "Cannot infer output type. Please specify --output explicitly."),
        ("sketch", "draw.svg", "out.unknown", "Cannot infer output sketch type. Please specify --output explicitly."),
    ],
)
def test_adhoc_convert_reports_uninferrable_types(monkeypatch, tmp_path, kind, input_name, output_name, expected):
    part, sketch = install_fake_convert(monkeypatch)
    session, _ = make_session()

    operations.adhoc_convert(
        session,
        {
            "kind": kind,
            "input_filename": str(tmp_path / input_name),
            "output_filename": str(tmp_path / output_name),
        },
    )

    assert session.partcad.logging.messages("error") == [expected]
    assert part.calls == [] and sketch.calls == []


def test_adhoc_convert_reads_a_sketch_at_the_origin_it_is_declared_with(monkeypatch, tmp_path):
    """What 'pc ide open --origin' sends: how the SVG is read, and only for a sketch that says."""
    part, sketch = install_fake_convert(monkeypatch)
    session, _ = make_session()
    source, target = str(tmp_path / "plate.svg"), str(tmp_path / "plate.dxf")

    operations.adhoc_convert(
        session, {"kind": "sketch", "input_filename": source, "output_filename": target, "origin": "drawing"}
    )
    operations.adhoc_convert(session, {"kind": "sketch", "input_filename": source, "output_filename": target})

    assert sketch.calls == [
        (source, "svg", target, "dxf", ("origin", "drawing")),
        (source, "svg", target, "dxf"),
    ]


def test_adhoc_convert_sketch_converts_and_reports_progress(monkeypatch, tmp_path):
    part, sketch = install_fake_convert(monkeypatch)
    session, _ = make_session()
    source, target = tmp_path / "circle.svg", tmp_path / "circle.dxf"

    operations.adhoc_convert(
        session,
        {"kind": "sketch", "input_filename": str(source), "output_filename": str(target)},
    )

    assert sketch.calls == [(str(source), "svg", str(target), "dxf")]
    assert part.calls == []
    assert session.partcad.logging.messages("info") == [
        "Converting %s (svg) to %s (dxf)..." % (source, target),
        "Conversion complete: %s" % target,
    ]


def test_adhoc_convert_part_derives_the_output_path_from_the_output_type(monkeypatch, tmp_path):
    part, sketch = install_fake_convert(monkeypatch)
    session, _ = make_session()
    source = tmp_path / "model.step"

    operations.adhoc_convert(
        session,
        {"kind": "part", "input_filename": str(source), "output_filename": None, "output_type": "threejs"},
    )

    expected_output = tmp_path / "model.json"
    assert part.calls == [(str(source), "step", str(expected_output), "threejs")]
    assert sketch.calls == []
    assert session.partcad.logging.messages("info")[-1] == "Conversion complete: %s" % expected_output


def test_adhoc_convert_reports_a_failed_conversion(monkeypatch, tmp_path):
    install_fake_convert(monkeypatch, part=FakeConverter(error=RuntimeError("unsupported geometry")))
    session, _ = make_session()

    result = operations.adhoc_convert(
        session,
        {
            "kind": "part",
            "input_filename": str(tmp_path / "model.step"),
            "output_filename": str(tmp_path / "model.stl"),
        },
    )

    assert result is None
    log = session.partcad.logging
    assert log.messages("error") == ["Failed to convert: unsupported geometry"]
    assert not any(m.startswith("Conversion complete") for m in log.messages("info"))


# ---- listing ---------------------------------------------------------------


@pytest.mark.parametrize(
    "kind, header, process_label",
    [
        ("parts", "PartCAD parts:", "ListParts"),
        ("sketches", "PartCAD sketches:", "ListSketches"),
        ("assemblies", "PartCAD assemblies:", "ListAssemblies"),
        ("interfaces", "PartCAD interfaces:", "ListInterfaces"),
    ],
)
def test_list_objects_reports_each_kind_with_its_header(kind, header, process_label):
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add(kind, FakeObject("widget", desc="a cube"))

    operations.list_objects(session, {"kind": kind, "package": "//"})

    log = session.partcad.logging
    assert log.processes == [(process_label, "//")]
    output = lines_of(log.only("info"))
    assert output[0] == header
    assert output[1].startswith("\twidget")
    assert output[1].endswith("a cube")
    assert output[-1] == "Total: 1"


def test_list_objects_survives_an_object_that_resolves_another_one():
    """Reading one object can put another into the package, and listing must not care.

    An interface declared as an alias takes its description from the interface
    it names, and resolving that one registers it - so the very act of printing
    a listing grows the dictionary the listing is walking.
    """
    session, _ = make_session()
    project = session.partcad_ctx.projects["//"]

    class _ResolvesOnRead(FakeObject):
        @property
        def desc(self):
            if "resolved" not in project.interfaces:
                project.add("interfaces", FakeObject("resolved", desc="the one it names"))
            return "an alias"

        @desc.setter
        def desc(self, value):
            pass

    project.add("interfaces", _ResolvesOnRead("alias"))

    operations.list_objects(session, {"kind": "interfaces", "package": "//"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output[0] == "PartCAD interfaces:"
    assert any(line.startswith("\talias") for line in output)


def test_list_objects_reports_none_for_an_empty_package():
    session, _ = make_session()

    operations.list_objects(session, {"kind": "parts", "package": "//"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output == ["PartCAD parts:", "\t<none>"]


def test_list_objects_reports_a_missing_package_without_listing():
    session, _ = make_session()

    operations.list_objects(session, {"kind": "parts", "package": "//nope"})

    log = session.partcad.logging
    assert log.messages("error") == ["Package //nope is not found"]
    assert log.processes == []
    assert log.messages("info") == []


def test_list_objects_recursive_prefixes_rows_with_the_package():
    session, _ = make_session()
    child = FakeProject(name="//pkg1")
    child.add("parts", FakeObject("widget", desc="a cube"))
    session.partcad_ctx.projects["//pkg1"] = child

    operations.list_objects(session, {"kind": "parts", "package": "//", "recursive": True})

    output = session.partcad.logging.only("info")
    assert row_for(output, "widget").startswith("\t//pkg1")
    assert lines_of(output)[-1] == "Total: 1"


def test_list_interfaces_recursive_covers_packages_with_nothing_else_in_them():
    # `list interfaces` walks every package (has_stuff=False); a package that
    # declares interfaces but no part, sketch or assembly would be skipped
    # otherwise.
    session, _ = make_session()
    child = FakeProject(name="//pkg1")
    child.add("interfaces", FakeObject("m3", desc="3mm circular interface"))
    session.partcad_ctx.projects["//pkg1"] = child

    operations.list_objects(session, {"kind": "interfaces", "package": "//", "recursive": True})

    output = session.partcad.logging.only("info")
    assert row_for(output, "m3").startswith("\t//pkg1")
    assert lines_of(output)[-1] == "Total: 1"


# --- '-x'/'--exclude': what a walk leaves out --------------------------------


def test_a_listing_leaves_an_excluded_package_and_what_is_below_it_out():
    session, _ = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//kept"] = FakeProject(name="//kept").add("parts", FakeObject("bolt"))
    ctx.projects["//gone"] = FakeProject(name="//gone").add("parts", FakeObject("nut"))
    ctx.projects["//gone/below"] = FakeProject(name="//gone/below").add("parts", FakeObject("washer"))

    operations.list_objects(session, {"kind": "parts", "package": "//", "recursive": True, "exclude": ["//gone"]})

    output = session.partcad.logging.only("info")
    assert row_for(output, "bolt").startswith("\t//kept")
    assert "nut" not in output and "washer" not in output
    assert ctx.excluded == [["//gone"]]


def test_a_recursive_test_does_not_test_an_excluded_package(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))
    sub = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = sub

    operations.qual_run(session, {"recursive": True, "object": "widget", "exclude": ["//sub"]})

    assert root.parts_requested == ["widget"]
    assert sub.parts_requested == []


def test_a_mate_listing_leaves_out_a_mate_with_either_end_excluded():
    """'ctx.mates' holds the mates of every package loaded, whatever loaded it,
    so the walk leaving a package out does not leave its mates out by itself."""
    session, _ = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//kept"] = FakeProject(name="//kept")
    ctx.mates = {
        "//kept:pin": {
            "//kept:hole": FakeObject("kept-kept", desc="kept to kept"),
            "//gone/below:hole": FakeObject("kept-gone", desc="kept to gone"),
        },
        "//gone:stud": {"//kept:hole": FakeObject("gone-kept", desc="gone to kept")},
    }

    operations.list_mates(session, {"package": "//", "recursive": True, "exclude": ["//gone"]})

    output = session.partcad.logging.only("info")
    assert "kept to kept" in output
    assert "kept to gone" not in output and "gone to kept" not in output
    assert lines_of(output)[-1] == "Total: 1 mating interfaces"


def test_a_provider_listing_leaves_an_excluded_package_out():
    session, _ = make_session()
    ctx = session.partcad_ctx
    for name in ("//kept", "//gone", "//gone/below"):
        project = FakeProject(name=name).add("parts", FakeObject("bolt"))
        project.add("providers", FakeObject("store" + name.replace("/", "-"), desc="sells " + name))
        ctx.projects[name] = project

    operations.list_providers(session, {"package": "//", "recursive": True, "exclude": ["//gone"]})

    output = session.partcad.logging.only("info")
    assert "sells //kept" in output
    assert "sells //gone" not in output
    assert ctx.excluded == [["//gone"]]


def test_an_excluded_package_is_named_the_way_a_package_is():
    """Relative to the current package, and with any '...' dropped: excluding a
    package always excludes everything below it, so the suffix says nothing."""
    ctx = FakeContext()
    ctx.current_project_path = "//pub"

    excluded = operations._excluded(ctx, {"exclude": ["universe/lego/ldraw", "//pub/electronics...", "//other/"]})

    assert excluded == ["//pub/universe/lego/ldraw", "//pub/electronics", "//other"]
    assert operations._excluded(ctx, {}) == []


def test_list_packages_reports_the_sub_packages_with_their_urls():
    """Without recursion a package's sub-packages are listed - not the package itself - every one of them."""
    session, _ = make_session()
    root = FakeProject(name="//", desc="Root package")
    root.children = ["//rpi", "//empty"]
    session.partcad_ctx.projects["//"] = root
    session.partcad_ctx.projects["//rpi"] = FakeProject(
        name="//rpi",
        desc="Raspberry Pi",
        url="https://example.com/repo",
    )
    # Nothing in it but what is below it: still a step on the way down.
    session.partcad_ctx.projects["//empty"] = FakeProject(name="//empty", desc="Only sub-packages")

    operations.list_packages(session, {"package": "//"})

    log = session.partcad.logging
    assert log.processes == [("ListPackages", "//")]
    output = lines_of(log.only("info"))
    assert output[0] == "PartCAD packages:"
    assert output[1].startswith("\t//rpi")
    assert output[1].endswith("Raspberry Pi")
    assert output[2].strip() == "https://example.com/repo"
    assert output[3].startswith("\t//empty") and output[3].endswith("Only sub-packages")
    assert not any("Root package" in line for line in output)


def test_list_packages_names_a_folder_declared_as_a_dependency_once():
    """A sub-folder may also be declared as a dependency: one row, not two."""
    session, _ = make_session()
    root = FakeProject(name="//", desc="Root package")
    root.children = ["//rpi", "//rpi"]
    session.partcad_ctx.projects["//"] = root
    session.partcad_ctx.projects["//rpi"] = FakeProject(name="//rpi", desc="Raspberry Pi")

    operations.list_packages(session, {"package": "//"})

    output = lines_of(session.partcad.logging.only("info"))
    assert [line for line in output if line.startswith("\t//rpi")] == [output[1]]


def test_list_packages_asks_a_plugin_package_for_its_description():
    session, _ = make_session()
    root = FakeProject(name="//", desc="Root package")
    root.children = ["//shop"]
    session.partcad_ctx.projects["//"] = root
    shop = FakeProject(name="//shop", desc=None)

    def load_metadata():
        shop.desc = "Its categories, as the plugin says them"

    shop.load_metadata = load_metadata
    session.partcad_ctx.projects["//shop"] = shop

    operations.list_packages(session, {"package": "//"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output[1].endswith("Its categories, as the plugin says them")


def test_list_packages_recursively_leaves_out_what_holds_nothing_unless_all_is_asked():
    """'-r' is every package below with something in it; '--all' the complete subtree, sorted, and recursive."""
    session, _ = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//"] = FakeProject(name="//", desc="Root package")
    ctx.projects["//shelf/b"] = FakeProject(name="//shelf/b", desc="Bolts").add("parts", FakeObject("bolt"))
    ctx.projects["//shelf"] = FakeProject(name="//shelf", desc="Only sub-packages")

    operations.list_packages(session, {"package": "//", "recursive": True})
    output = session.partcad.logging.only("info")
    assert "Bolts" in output and "Only sub-packages" not in output and "Root package" not in output

    session.partcad.logging.records.clear()
    operations.list_packages(session, {"package": "//", "all": True})
    names = [line.split()[0] for line in lines_of(session.partcad.logging.only("info"))[1:]]
    assert names == ["//", "//shelf", "//shelf/b"]


def test_list_packages_of_a_package_with_none_below_says_none():
    session, _ = make_session()
    session.partcad_ctx.projects["//"] = FakeProject(name="//", desc="Root package")

    operations.list_packages(session, {"package": "//"})

    assert lines_of(session.partcad.logging.only("info"))[1].strip() == "<none>"


# ---- info ------------------------------------------------------------------


def test_info_object_without_an_object_reports_the_package():
    session, _ = make_session()
    session.partcad_ctx.projects["//"] = FakeProject(
        name="//",
        desc="Root package",
        url="https://example.com/repo",
    )

    operations.info_object(session, {"package": "//"})

    assert session.partcad.logging.messages("info") == [
        "INFO: Path: '//'",
        "INFO: Url: 'https://example.com/repo'",
        "INFO: Desc: 'Root package'",
    ]


def test_info_object_reports_a_missing_package():
    session, _ = make_session()

    operations.info_object(session, {"package": "//nope"})

    assert session.partcad.logging.messages("error") == ["Package //nope is not found"]


@pytest.mark.parametrize(
    "flag, kind",
    [
        (None, "part"),
        ("sketch", "sketch"),
        ("interface", "interface"),
        ("assembly", "assembly"),
    ],
)
def test_info_object_reports_the_object_of_the_requested_kind(flag, kind):
    session, _ = make_session()
    for candidate in ("part", "sketch", "interface", "assembly"):
        session.partcad_ctx.shapes[(candidate, "//:widget")] = FakeObject(
            "widget",
            config={"kind": candidate},
            info={"Kind": candidate},
        )
    params = {"object": "widget"}
    if flag is not None:
        params[flag] = True

    operations.info_object(session, params)

    assert session.partcad.logging.messages("info") == [
        "CONFIGURATION: {'kind': '%s'}" % kind,
        "INFO: Kind: '%s'" % kind,
    ]


def test_info_object_reports_a_missing_object():
    session, _ = make_session()

    operations.info_object(session, {"object": "missing"})

    assert session.partcad.logging.messages("error") == ["Object //:missing not found"]


def test_info_object_looks_the_object_up_in_the_requested_package():
    # '--package' selected the package; a bare object name is that package's,
    # not the current one's.
    session, _ = make_session()
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub")
    session.partcad_ctx.shapes[("part", "//sub:widget")] = FakeObject(
        "widget",
        config={"kind": "part"},
        info={"Path": "//sub"},
    )

    operations.info_object(session, {"package": "//sub", "object": "widget"})

    assert session.partcad.logging.messages("error") == []
    assert session.partcad.logging.messages("info") == [
        "CONFIGURATION: {'kind': 'part'}",
        "INFO: Path: '//sub'",
    ]


def test_info_object_lets_a_qualified_object_name_win_over_the_requested_package():
    # An object given as '//other:name' is that package's object, whatever
    # '--package' said -- the same rule every other object operation follows.
    session, _ = make_session()
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub")
    session.partcad_ctx.shapes[("part", "//:widget")] = FakeObject(
        "widget",
        config={"kind": "part"},
        info={"Path": "//"},
    )

    operations.info_object(session, {"package": "//sub", "object": "//:widget"})

    assert session.partcad.logging.messages("info") == [
        "CONFIGURATION: {'kind': 'part'}",
        "INFO: Path: '//'",
    ]


def test_info_object_reports_a_missing_package_of_a_named_object():
    # The package is what is wrong here, so that is what is reported -- rather
    # than an "object not found" naming a package the request never selected.
    session, _ = make_session()

    operations.info_object(session, {"package": "//nope", "object": "widget"})

    assert session.partcad.logging.messages("error") == ["Package //nope is not found"]


# ---- building an assembly in two phases -------------------------------------
#
# The daemon's half of 'partcad_utils.staging': an assembly that places
# sub-assemblies nobody has built yet is not built here and now. The request
# comes back naming them, the client builds each one through
# 'assembly.instantiate', and asks again.


def _assembly_with(session, path, uncached=(), kind="assembly", sub_kind="assembly"):
    """Register an assembly that still has 'uncached' to build before it."""
    subs = [FakeShape(name=name, project_name=package, kind=sub_kind) for package, name in uncached]
    assembly = FakeShape(name=path.split(":")[-1], project_name=path.split(":")[0], kind=kind, uncached=subs)
    session.partcad_ctx.shapes[(kind, path)] = assembly
    return assembly


def _retry_error(caught):
    """The code and the entries a raised staging refusal carries."""
    assert caught.value.code == staging.RETRY_LATER
    return caught.value.data[staging.SUBASSEMBLIES]


def test_inspect_assembly_shows_it_when_there_is_nothing_to_build_first():
    session, seen = make_session()
    assembly = _assembly_with(session, "//:top")

    operations.inspect_assembly(session, {"package": "//", "name": "top"})

    assert assembly.shown is True
    assert seen[-1] == (events.SHOW_PART_DONE, None)


def test_inspect_assembly_asks_for_its_subassemblies_before_building_it():
    session, seen = make_session()
    assembly = _assembly_with(session, "//:top", uncached=[("//sub", "unit")])

    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_assembly(session, {"package": "//", "name": "top"})

    assert _retry_error(caught) == [{"package": "//sub", "name": "unit", "kind": "assembly"}]
    # Nothing was built and nothing was shown: the whole point is that the
    # request costs one declaration read rather than one assembly.
    assert assembly.shown is False
    assert seen == []


def test_export_assembly_asks_for_its_subassemblies_first():
    session, _ = make_session()
    assembly = _assembly_with(session, "//:top", uncached=[("//sub", "unit")])

    with pytest.raises(JsonRpcError) as caught:
        operations.export_assembly(session, {"package": "//", "name": "top", "type": "step", "path": "/tmp/top.step"})

    assert _retry_error(caught) == [{"package": "//sub", "name": "unit", "kind": "assembly"}]
    assert not hasattr(assembly, "rendered")


def test_a_scene_is_staged_like_the_assembly_it_is():
    session, _ = make_session()
    _assembly_with(session, "//:bench", uncached=[("//sub", "stack")], kind="scene")

    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_scene(session, {"package": "//", "name": "bench"})

    assert _retry_error(caught) == [{"package": "//sub", "name": "stack", "kind": "assembly"}]


def test_export_scene_asks_for_its_subassemblies_first():
    session, _ = make_session()
    _assembly_with(session, "//:bench", uncached=[("//sub", "stack")], kind="scene")

    with pytest.raises(JsonRpcError) as caught:
        operations.export_scene(session, {"package": "//", "name": "bench", "type": "step", "path": "/tmp/b.step"})

    assert _retry_error(caught) == [{"package": "//sub", "name": "stack", "kind": "assembly"}]


def test_inspect_object_stages_an_assembly_it_is_about_to_show():
    session, _ = make_session()
    _assembly_with(session, "//:top", uncached=[("//sub", "unit")])

    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(session, {"package": "//", "object": "top", "assembly": True})

    assert _retry_error(caught) == [{"package": "//sub", "name": "unit", "kind": "assembly"}]


def test_a_verbal_answer_builds_nothing_and_so_stages_nothing():
    """What an assembly is, in words, is read off the declaration.

    The object here answers nothing about sub-assemblies at all, which is what
    holds this to reporting the summary before any of that is asked.
    """
    session, _ = make_session()
    session.partcad_ctx.shapes[("assembly", "//:top")] = FakeObject("top", summary="a top level assembly")

    result = operations.inspect_object(session, {"package": "//", "object": "top", "assembly": True, "verbal": True})

    assert result == {"summary": "a top level assembly"}


def test_a_part_is_not_staged():
    """A part is built out of its own files; there is nothing to build first."""
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    operations.inspect_object(session, {"package": "//", "object": "widget"})

    assert part.shown is True


def test_the_viewer_tab_asked_for_goes_with_the_show():
    """'pc ide view --analysis-fea': the tab rides on the show (see 'protocol.KEY_TAB')."""
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    operations.inspect_object(session, {"package": "//", "object": "widget", "tab": "analysis-fea"})

    assert part.shown is True
    assert part.shown_on == "analysis-fea"


def test_a_show_with_no_tab_leaves_the_viewer_where_it_is():
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    operations.inspect_object(session, {"package": "//", "object": "widget"})

    assert part.shown_on is None


def test_the_scenario_asked_for_goes_with_the_tab():
    """'pc ide view --analysis-fea --scenario loaded': the tab, and which of its scenarios to select."""
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    operations.inspect_object(
        session, {"package": "//", "object": "widget", "tab": "analysis-fea", "scenario": "loaded"}
    )

    assert (part.shown_on, part.shown_scenario) == ("analysis-fea", "loaded")


def test_a_study_of_the_fea_tab_goes_with_the_show_by_its_own_id():
    """'pc ide view --analysis-fea-dynamic': the viewer opens the FEA tab on it."""
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    operations.inspect_object(
        session, {"package": "//", "object": "widget", "tab": "analysis-fea-dynamic", "scenario": "ringing"}
    )

    assert (part.shown_on, part.shown_scenario) == ("analysis-fea-dynamic", "ringing")


class FakeSectionable(FakeShape):
    """A shape whose show takes a section, as 'Shape.show()' does."""

    def show(self, ctx=None, tab=None, scenario=None, section=None):
        super().show(ctx, tab=tab, scenario=scenario)
        self.shown_section = section


def test_a_section_goes_with_the_show():
    """The 3D tab's section sliders: the object shown again, cut, and told so with the show."""
    session, _ = make_session()
    part = FakeSectionable(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    operations.inspect_object(session, {"package": "//", "object": "widget", "section": {"z": [0, 2.5], "x": None}})

    assert part.shown is True
    assert part.shown_section == {"z": [0.0, 2.5]}


def test_a_show_with_no_section_is_the_call_it_always_was():
    """A shape with an older 'show()' - no 'section' - is shown as it always was."""
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    operations.inspect_object(session, {"package": "//", "object": "widget", "section": {"x": None}})

    assert part.shown is True


def test_a_section_that_is_not_one_is_refused_before_anything_is_built():
    session, _ = make_session()
    part = FakeSectionable(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(session, {"package": "//", "object": "widget", "section": {"x": [3, 3]}})

    assert caught.value.code == operations.USAGE_ERROR
    assert part.shown is False


def test_a_section_of_an_interface_is_refused():
    session, _ = make_session()
    port = FakeSectionable(name="mount", kind="interface")
    session.partcad_ctx.shapes[("interface", "//:mount")] = port

    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(
            session, {"package": "//", "object": "mount", "interface": True, "section": {"x": [0, 1]}}
        )

    assert caught.value.code == operations.USAGE_ERROR
    assert "interface" in caught.value.message
    assert port.shown is False


@pytest.mark.parametrize("tab", [None, "3d", "bom"])
def test_a_scenario_on_a_tab_that_lists_none_is_refused(tab):
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    params = {"package": "//", "object": "widget", "scenario": "loaded"}
    if tab is not None:
        params["tab"] = tab
    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(session, params)

    assert caught.value.code == operations.USAGE_ERROR
    assert "analysis-fea, analysis-fea-static, " in caught.value.message
    assert part.shown is False


def test_a_tab_the_viewer_does_not_have_is_refused_before_anything_is_built():
    session, _ = make_session()
    part = FakeShape(name="widget")
    session.partcad_ctx.shapes[("part", "//:widget")] = part

    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(session, {"package": "//", "object": "widget", "tab": "buy"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "'buy'" in caught.value.message
    assert part.shown is False


def test_instantiate_assembly_builds_it_and_sends_back_a_status():
    session, _ = make_session()
    assembly = _assembly_with(session, "//sub:unit")

    result = operations.instantiate_assembly(session, {"package": "//sub", "name": "unit", staging.CACHE_ONLY: True})

    assert assembly.instantiated is True
    # The geometry stays here: what crosses the wire says it was built.
    assert result == {"object": "//sub:unit", staging.KIND: "assembly", "instantiated": True}
    assert assembly.shown is False


def test_instantiate_assembly_shows_the_result_when_it_is_not_cache_only():
    session, _ = make_session()
    assembly = _assembly_with(session, "//sub:unit")

    operations.instantiate_assembly(session, {"package": "//sub", "name": "unit", staging.CACHE_ONLY: False})

    assert assembly.shown is True


def test_instantiate_assembly_is_staged_in_its_turn():
    """A sub-assembly with sub-assemblies of its own refuses like anything else."""
    session, _ = make_session()
    _assembly_with(session, "//sub:unit", uncached=[("//sub", "bracket")])

    with pytest.raises(JsonRpcError) as caught:
        operations.instantiate_assembly(session, {"package": "//sub", "name": "unit"})

    assert _retry_error(caught) == [{"package": "//sub", "name": "bracket", "kind": "assembly"}]


def test_a_scene_is_instantiated_as_a_scene():
    """A scene alias points at a scene, and a package registers the two apart."""
    session, _ = make_session()
    scene = _assembly_with(session, "//:bench", kind="scene")

    result = operations.instantiate_assembly(session, {"package": "//", "name": "bench", staging.KIND: "scene"})

    assert scene.instantiated is True
    assert result == {"object": "//:bench", staging.KIND: "scene", "instantiated": True}


def test_a_scene_alias_names_the_scene_it_points_at():
    session, _ = make_session()
    _assembly_with(session, "//:bench_alias", uncached=[("//", "bench")], kind="scene", sub_kind="scene")

    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_scene(session, {"package": "//", "name": "bench_alias"})

    # Without the kind the client would ask for an assembly called 'bench',
    # which the package does not declare.
    assert _retry_error(caught) == [{"package": "//", "name": "bench", "kind": "scene"}]


def test_instantiate_assembly_reports_an_assembly_that_is_not_there():
    session, _ = make_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.instantiate_assembly(session, {"package": "//sub", "name": "nope"})

    assert caught.value.code == operations.USAGE_ERROR


def test_an_assembly_this_daemon_has_built_is_never_asked_for_again():
    """The bound on the exchange.

    An entry too large for memory and refused by every cache tier would be
    reported as missing however many times it is built. Having built it once,
    the daemon stops naming it and builds the parent inline instead -- slower
    than it should be, but an answer rather than a client asking forever.
    """
    session, _ = make_session()
    assembly = _assembly_with(session, "//:top", uncached=[("//sub", "unit")])
    session.staged.add(assembly.uncached[0])

    operations.inspect_assembly(session, {"package": "//", "name": "top"})

    assert assembly.shown is True


def test_instantiating_an_assembly_records_it_as_built():
    session, _ = make_session()
    assembly = _assembly_with(session, "//sub:unit")

    operations.instantiate_assembly(session, {"package": "//sub", "name": "unit"})

    assert assembly in session.staged


# ---- inspect ---------------------------------------------------------------


def test_inspect_object_looks_the_object_up_in_the_requested_package():
    # '--package' selected the package; a bare object name is that package's,
    # not the current one's.
    session, _ = make_session()
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub")
    widget = FakeObject("widget", summary="a widget from //sub")
    session.partcad_ctx.shapes[("part", "//sub:widget")] = widget

    result = operations.inspect_object(session, {"package": "//sub", "object": "widget", "verbal": True})

    assert session.partcad.logging.messages("error") == []
    assert result == {"summary": "a widget from //sub"}


def test_inspect_object_summarizes_the_package_the_object_belongs_to():
    # A qualified object name names its own package, whatever '--package' said,
    # so that -- and not the selected package -- is what the summary is about.
    session, _ = make_session()
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub")
    widget = FakeObject("widget", summary="a widget from the root")
    session.partcad_ctx.shapes[("part", "//:widget")] = widget

    operations.inspect_object(session, {"package": "//sub", "object": "//:widget", "verbal": True})

    assert widget.summarized_for is session.partcad_ctx.projects["//"]


def test_inspect_object_reports_a_missing_object_of_the_requested_package():
    session, _ = make_session()
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub")

    operations.inspect_object(session, {"package": "//sub", "object": "widget"})

    assert session.partcad.logging.messages("error") == ["Object //sub:widget is not found"]


# ---- test ------------------------------------------------------------------


class FakeTestBase:
    """'partcad.qual.qualification.Qualification' as '_test_async' reads it: the context keys."""

    NAMED = "named"
    IMPL_PARAMS = "impl_params"

    @staticmethod
    def of_one_object(test_ctx=None):
        return dict(test_ctx or {})


class FakeRecorder:
    """'partcad.qual.receipt.Recorder': what a run noted, as (method, arguments)."""

    def __init__(self, given=None):
        self.given = given
        self.noted = []

    def __getattr__(self, name):
        if not name.startswith(("record", "unmade", "walked")):
            raise AttributeError(name)
        return lambda *arguments, **_found: self.noted.append((name, arguments))


async def _recorded(recorder, test, shape, verdict_coroutine):
    return await verdict_coroutine


async def _recorded_interface(recorder, interface, verdict_coroutine):
    return await verdict_coroutine


# What a fake receipt was handed to write, one recorder per write.
RECEIPTS_WRITTEN = []


async def _write_receipt_async(ctx, recorder):
    RECEIPTS_WRITTEN.append(recorder)
    return []


def fake_receipt_module() -> dict:
    """'partcad.qual.receipt' for a fake PartCAD: noted and written nowhere (see 'test_qual_receipt_run' for the real)."""
    return {
        "Recorder": FakeRecorder,
        "recorded_async": _recorded,
        "recorded_interface_async": _recorded_interface,
        "record_results": lambda recorder, obj, results: recorder.record_results(obj, results),
        "simulation_verdict": lambda result: "passed",
        "write_async": _write_receipt_async,
    }


def install_fake_tests(monkeypatch, checks=()):
    """The check list '_test_async' imports. Empty by default: what is under test
    here is which package each request lands on, not what the checks then do.

    'select' keeps what a run of 'subtypes' asks for (a check with no subtype is
    basic), and 'for_shape' adds nothing: no fake object declares a plugin's test.
    """

    def select(quals, subtypes=None, prefix=None):
        chosen = subtypes or ("basic", "topology", "sim", "other")
        return [
            q for q in quals if getattr(q, "SUBTYPE", "basic") in chosen and (not prefix or q.name.startswith(prefix))
        ]

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.qual.registry": {
                "builtin": lambda: list(checks),
                "select": select,
                "for_shape": lambda quals, shape, subtypes=None, prefix=None: list(quals),
            },
            "partcad.qual.qualification": {"Qualification": FakeTestBase},
            "partcad.qual.receipt": fake_receipt_module(),
            # The Build vs Buy choices a run is handed are its own while it runs.
            "partcad.build_plan": {"use_choices": _use_choices, "reset_choices": _reset_choices},
        },
    )


# What the fake 'build_plan' was handed, in order: ("use", bvb) and ("reset", token).
BVB_CALLS = []


def _use_choices(bvb):
    BVB_CALLS.append(("use", bvb))
    return len(BVB_CALLS)


def _reset_choices(token):
    BVB_CALLS.append(("reset", token))


class RecordingCheck:
    """A check that remembers the context each object was tested with."""

    name = "recording"

    def __init__(self):
        self.contexts = []

    async def test_log_wrapper(self, tests_to_run, ctx, shape, test_ctx={}):
        self.contexts.append((shape.name, dict(test_ctx)))
        return True


def test_an_object_named_on_its_own_is_tested_as_named(monkeypatch):
    """'pc qual test widget' is a question about that object, and the checks are told so.

    The 'sim' check is the one that reads it: a claim with no condition to
    check fails when the object is asked about, and is skipped in a walk.
    """
    check = RecordingCheck()
    install_fake_tests(monkeypatch, [check])
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("widget"))

    operations.qual_run(session, {"object": "widget"})

    assert check.contexts == [("widget", {"named": True})]


def test_every_object_of_a_name_in_a_tree_is_a_walk_and_not_named(monkeypatch):
    """'...:widget' names an object, but every one of that name from here down."""
    check = RecordingCheck()
    install_fake_tests(monkeypatch, [check])
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub").add("parts", FakeObject("widget"))

    operations.qual_run(session, {"recursive": True, "object": "widget"})

    assert check.contexts == [("widget", {}), ("widget", {})]


def test_test_run_looks_the_object_up_in_the_requested_package(monkeypatch):
    # '--package' selected the package; a bare object name is that package's.
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    sub = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = sub

    operations.qual_run(session, {"package": "//sub", "object": "widget"})

    assert sub.parts_requested == ["widget"]
    assert session.partcad.logging.messages("error") == []


def test_test_run_recursive_tests_the_object_in_each_package(monkeypatch):
    # One object name over a subtree is that object in each of its packages --
    # resolving against the current package instead tested one of them N times.
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))
    sub = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = sub

    operations.qual_run(session, {"recursive": True, "object": "widget"})

    assert root.parts_requested == ["widget"]
    assert sub.parts_requested == ["widget"]


def test_a_recursive_test_run_tests_each_package_as_an_action(monkeypatch):
    """A package whose tests pass logs nothing, so without an action of its own
    -- and the DONE line every action ends in -- a long run's verbose log said
    nothing below its total."""
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub").add("parts", FakeObject("gadget"))

    operations.qual_run(session, {"recursive": True})

    assert sorted(a for a in session.partcad.logging.actions if a[0] == "Qual") == [("Qual", "//"), ("Qual", "//sub")]


def test_a_single_package_test_run_leaves_its_timing_to_the_process(monkeypatch):
    """One package is the whole run, and the run's own process says that."""
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("widget"))

    operations.qual_run(session, {})

    assert [a for a in session.partcad.logging.actions if a[0] == "Qual"] == []
    assert ("Qual", "//") in session.partcad.logging.processes


def test_test_run_recursive_runs_a_qualified_object_once(monkeypatch):
    # '//sub:widget' resolves to the same package whatever package it is reached
    # from, so a recursive run must not schedule -- and report -- that one object
    # once per package in the subtree.
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))
    sub = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = sub

    operations.qual_run(session, {"recursive": True, "object": "//sub:widget"})

    assert sub.parts_requested == ["widget"]
    assert root.parts_requested == []


def test_test_run_reports_a_package_a_qualified_object_name_cannot_reach(monkeypatch):
    # '--package' is checked by the caller, but '//nope:widget' names a package
    # of its own -- which used to be dereferenced as None.
    install_fake_tests(monkeypatch)
    session, _ = make_session()

    operations.qual_run(session, {"object": "//nope:widget"})

    assert session.partcad.logging.messages("error") == ["Package //nope is not found"]


# ---- '...': the package suffix that means "and everything below it" --------
#
# The same request '-r' makes, written where the package is named. Two things
# it does that a flag cannot, and both are covered here: it can say where the
# walk starts ('//sub...:widget' against a different '--package'), and it can
# be given to a command that has no '-r' at all ('pc info').
#
# The third is the rule about missing objects. A walk over one name asks every
# package of the subtree for its own object of that name, so a package that
# declares none has not failed -- only a walk that found none anywhere has.


def test_a_suffix_on_the_package_walks_the_subtree(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))
    sub = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = sub

    operations.qual_run(session, {"package": "//..."})

    assert root.tested_whole_package
    assert sub.tested_whole_package


def test_a_suffix_on_the_object_walks_the_subtree(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))
    sub = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = sub

    operations.qual_run(session, {"object": "...:widget"})

    assert root.parts_requested == ["widget"]
    assert sub.parts_requested == ["widget"]


def test_a_suffix_on_the_object_says_where_the_walk_starts(monkeypatch):
    # '//sub...:widget' is about '//sub' and what is below it, whatever the
    # root package holds -- which is what a flag could not have said.
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))
    sub = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    session.partcad_ctx.projects["//sub"] = sub

    operations.qual_run(session, {"object": "//sub...:widget"})

    assert sub.parts_requested == ["widget"]
    assert root.parts_requested == []


def test_a_walk_passes_over_the_packages_that_declare_no_such_object(monkeypatch):
    # The point of the syntax: three packages of forty declare a widget, and
    # the other thirty-seven are not thirty-seven failures.
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))
    bare = FakeProject(name="//bare")
    session.partcad_ctx.projects["//bare"] = bare

    operations.qual_run(session, {"object": "...:widget"})

    assert root.parts_requested == ["widget"]
    assert bare.parts_requested == []
    assert session.partcad.logging.messages("error") == []


def test_a_walk_that_found_the_object_nowhere_is_the_one_failure(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    session.partcad_ctx.projects["//sub"] = FakeProject(name="//sub")

    operations.qual_run(session, {"object": "...:nosuch"})

    assert session.partcad.logging.messages("error") == ["nosuch is not found in // or in any package below it"]


def test_the_suffix_reaches_a_command_that_has_no_recursive_flag():
    # 'pc info' never had a '-r'. '...' is how it is asked for one, which is
    # the whole reason the recursion is written on the package name.
    session, _ = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//"].add("parts", FakeObject("widget"))
    ctx.projects["//sub"] = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    for path in ("//:widget", "//sub:widget"):
        ctx.shapes[("part", path)] = FakeObject("widget", config={"kind": "part"}, info={"Path": path})

    operations.info_object(session, {"object": "...:widget"})

    reported = session.partcad.logging.messages("info")
    assert "OBJECT: //:widget" in reported
    assert "OBJECT: //sub:widget" in reported
    assert session.partcad.logging.messages("error") == []


def test_a_walk_renders_only_the_packages_that_have_the_object(monkeypatch):
    # A render asked of a package that declares no such object raises
    # 'EmptyShapesError' out of 'Project.render_async()', which used to end the
    # whole run -- so one package without a widget cost every other package its
    # render. The packages are filtered before anything is rendered.
    _fake_render_module(monkeypatch, lambda view, origin, up, turn=None: {})
    session, _ = make_session()
    session.partcad.output = types.SimpleNamespace(
        all_formats=lambda ctx: ["svg"],
        NON_WRAPPER_FORMATS=set(),
        SECTIONS=("export", "render"),
        format_names=lambda section: [],
        split_format=lambda project_name, fmt: (fmt, None),
    )
    ctx = session.partcad_ctx
    ctx.projects["//"].add("parts", FakeObject("widget"))
    has_it = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    has_not = FakeProject(name="//bare").add("parts", FakeObject("other"))
    ctx.projects["//sub"] = has_it
    ctx.projects["//bare"] = has_not

    operations.render_objects(session, {"format": "svg", "object": "...:widget"})

    assert [request["parts"] for request in has_it.render_requests] == [["widget"]]
    assert has_not.render_requests == []


@pytest.mark.parametrize(
    "operation, params",
    [
        (operations.bom, {"object": "...:frame"}),
        (operations.inspect_object, {"object": "...:frame"}),
        (operations.cae_analyze, {"analysis": "fea", "object": "...:frame"}),
        (operations.convert_object, {"kind": "part", "object_name": "...:frame"}),
    ],
)
def test_an_operation_that_answers_about_one_object_refuses_the_suffix(monkeypatch, operation, params):
    # A bill of materials, a viewer window, a CAE model and a rewritten
    # declaration are each one thing about one object, so "all of them" has no
    # obvious meaning. Refused outright: left alone, the suffix reaches
    # 'resolve_resource_path', which turns it into a '*' naming no package, and
    # the user is told that '//*:frame' is not found.
    install_fake_partcad_modules(monkeypatch, {"partcad.cae": {"ANALYSES": ("fea", "cfd")}})
    session, _ = make_session()
    session.partcad.cae = types.SimpleNamespace(ANALYSES=("fea", "cfd"))

    with pytest.raises(JsonRpcError) as caught:
        operation(session, params)

    assert "'...'" in str(caught.value)


# ---- package loading -------------------------------------------------------
#
# The operations that answer "which package is loaded, and what is in it". They
# had no coverage at all, which is how the extension shipped unable to load any
# package: they read `Context.config_path` and `Context.broken`, neither of
# which a Context has -- both belong to the root Project.


def test_package_load_reports_the_root_packages_config_path():
    session, seen = make_session()
    ctx = session.partcad_ctx
    session.partcad.Context = lambda path, user_config: ctx

    operations.package_load(session, {"path": "/abs"})

    loaded = [payload for event, payload in seen if event == events.PACKAGE_LOADED]
    assert loaded == [{"configPath": "/abs/partcad.yaml", "root": "//"}]
    assert events.PACKAGE_LOAD_FAILED not in [event for event, _ in seen]


def test_package_load_says_why_when_the_root_package_is_missing():
    session, seen = make_session()
    ctx = session.partcad_ctx
    session.partcad.Context = lambda path, user_config: ctx
    # A context whose root never loaded, which is the real "no package here".
    session.partcad_ctx.root = None

    operations.package_load(session, {"path": "/abs"})

    assert events.PACKAGE_LOAD_FAILED in [event for event, _ in seen]
    # ...and the reason is reported rather than swallowed, which is what left
    # the user with a bare "No PartCAD package is detected".
    errors = [payload for event, payload in seen if event == events.ERROR]
    assert len(errors) == 1
    assert "Failed to load package" in errors[0]


def test_load_package_contents_lists_objects_that_could_not_be_created():
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    project.broken_objects = {"part": {"tier01": "unknown part type 'ai-cadquery'"}}

    operations._load_package_contents(session, "//")

    (items,) = [payload for event, payload in seen if event == events.ITEMS]
    assert items["broken"] == [{"kind": "part", "name": "tier01", "reason": "unknown part type 'ai-cadquery'"}]
    # The user is told to go look, since the package otherwise appears empty.
    warnings = [payload for event, payload in seen if event == events.WARNING]
    assert any("could not be loaded" in w for w in warnings)


def test_a_listing_is_of_the_partcad_yaml_as_it_is_now():
    """'list.all' reads a package edited since it was loaded again before listing it, as every operation does.

    The editor lists a package to find out what it declares now: before a
    conversion, whether the object it was offered for may still be converted
    -- a script given parameters since may not. Answered from the
    'partcad.yaml' the warm context read first, the listing said it could, and
    the conversion that followed, which does go through '_ctx', converted the
    edited declaration.
    """
    session, seen = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//"].add("parts", FakeObject("cube", config={"name": "cube", "type": "cadquery"}))
    edited = FakeProject(name="//")
    edited.add("parts", FakeObject("cube", config={"name": "cube", "type": "cadquery", "parameters": {"width": {}}}))

    asked = []

    def reload_changed_packages(packages=None, recursive=False):
        asked.append((packages, recursive))
        ctx.projects["//"] = edited
        return ["//"]

    ctx.reload_changed_packages = reload_changed_packages

    operations.list_all(session, {"name": "//"})

    # The package listed, before it was listed (and again for the 'info'
    # every listing ends with, which goes through '_ctx' itself).
    assert asked[0] == (["//"], False)
    (items,) = [payload for event, payload in seen if event == events.ITEMS]
    assert [part.get("parameters") for part in items["parts"]] == [{"width": {}}]


def test_a_listing_of_a_package_below_the_root_reads_that_package_again():
    """'list.all' checks the package it lists, whichever one that is, not the current one.

    For a listing 'name' is a package, where to the editor's other methods it
    is an object -- so a package name, having no ':', named no package at all,
    and what was checked was the current package and what that declares. A
    package below it that it does not declare was listed from the
    'partcad.yaml' read first, while the conversion that followed, which names
    that package, converted the edited declaration.
    """
    session, seen = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//child"] = FakeProject(name="//child")
    ctx.projects["//child"].add("parts", FakeObject("cube", config={"name": "cube", "type": "cadquery"}))
    edited = FakeProject(name="//child")
    edited.add("parts", FakeObject("cube", config={"name": "cube", "type": "cadquery", "parameters": {"width": {}}}))

    asked = []

    def reload_changed_packages(packages=None, recursive=False):
        asked.append((packages, recursive))
        if "//child" in (packages or ()):
            ctx.projects["//child"] = edited
            return ["//child"]
        return []

    ctx.reload_changed_packages = reload_changed_packages

    operations.list_all(session, {"name": "//child"})

    # The package listed, before it was listed: what the conversion of one of
    # its objects checks too.
    assert asked[0] == (["//child"], False)
    (items,) = [payload for event, payload in seen if event == events.ITEMS]
    assert items["name"] == "//child"
    assert [part.get("parameters") for part in items["parts"]] == [{"width": {}}]


def test_a_listing_of_a_partcad_yaml_that_no_longer_parses_lists_nothing_and_says_why():
    """Reported as the listing's failure, as a package that does not load is, and nothing is listed."""
    import yaml

    session, seen = make_session()

    def unparseable(packages=None, recursive=False):
        yaml.safe_load("parts: [\n")

    session.partcad_ctx.reload_changed_packages = unparseable

    assert operations.list_all(session, {"name": "//"}) is None

    assert [payload for event, payload in seen if event == events.ITEMS] == []
    errors = [payload for event, payload in seen if event == events.ERROR]
    assert len(errors) == 1 and "Invalid configuration file" in errors[0], errors


def test_load_package_contents_lists_the_packages_software():
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    project.add(
        "software",
        FakeObject("firmware", config={"name": "firmware", "type": "raw", "fileHash": "sha256:abc"}, path="fw.bin"),
    )

    operations._load_package_contents(session, "//")

    (items,) = [payload for event, payload in seen if event == events.ITEMS]
    # Reported beside the geometry, because software is part of what the package
    # ships and the client has no other way to find out that it is there.
    assert items["software"] == [
        {
            "name": "firmware",
            "type": "raw",
            "fileHash": "sha256:abc",
            "item_path": os.path.join(project.config_dir, "fw.bin"),
        }
    ]


def test_load_package_contents_lists_the_parts_its_objects_make_of_their_files():
    """A STEP assembly's components are in the explorer before anything has built the assembly.

    As 'pc list parts' lists them (see 'partcad.implicit_parts'), with no
    'item_path': the file one is read from is derived data, nothing to open in
    an editor. One a build has registered already is listed as registered.
    """
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    project.add("parts", FakeObject("gearbox/shaft", config={"name": "gearbox/shaft", "type": "step"}, path="s.step"))
    project.implicit = {
        "gearbox/shaft": {"name": "gearbox/shaft", "type": "step", "implicitOf": "assembly:gearbox"},
        "gearbox/housing": {
            "name": "gearbox/housing",
            "type": "step",
            "desc": "Component 'housing' of the STEP assembly 'gearbox'",
            "implicitOf": "assembly:gearbox",
        },
    }

    operations._load_package_contents(session, "//")

    (items,) = [payload for event, payload in seen if event == events.ITEMS]
    by_name = {part["name"]: part for part in items["parts"]}
    assert by_name["gearbox/housing"] == {
        "name": "gearbox/housing",
        "type": "step",
        "desc": "Component 'housing' of the STEP assembly 'gearbox'",
        "implicitOf": "assembly:gearbox",
        "item_path": None,
    }
    assert by_name["gearbox/shaft"]["item_path"] == os.path.join(project.config_dir, "s.step")
    assert [part["name"] for part in items["parts"]].count("gearbox/shaft") == 1


def test_list_parts_lists_the_parts_its_objects_make_of_their_files():
    session, _ = make_session()
    project = session.partcad_ctx.projects["//"]
    project.implicit = {
        "gearbox/housing": {"name": "gearbox/housing", "desc": "The housing", "implicitOf": "assembly:gearbox"},
    }

    operations.list_objects(session, {"kind": "parts", "package": "//"})

    output = lines_of(session.partcad.logging.only("info"))
    assert output[1].startswith("\tgearbox/housing")
    assert output[1].endswith("The housing")
    assert output[-1] == "Total: 1"


def test_load_package_contents_lists_the_packages_colours_materials_and_finishes():
    from partcad import cmf, material

    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    project.colors = {
        "red": cmf.Color("red", "//", {"display": "#C91A09", "desc": "Signal red"}),
        "preview": cmf.Color("preview", "//", {"display": "#00FF00", "manufacturable": False}),
        "stone": cmf.Color("stone", "//", {"type": "alias", "source": "//vendor:Medium Stone Grey"}),
    }
    project.materials = {"alu": material.Material("alu", "//", {"density": 2700, "color": ":natural"})}
    project.finishes = {"satin": cmf.Finish("satin", "//", {"display": {"roughness": 0.6}})}

    operations._load_package_contents(session, "//")

    (items,) = [payload for event, payload in seen if event == events.ITEMS]
    # Beside the objects, so the explorer can list them; what each says of
    # itself and nothing it would have to look up in another package - an
    # alias's target is in '//vendor', which listing this one must not load.
    assert items["colors"] == [
        {"name": "red", "type": "color", "desc": "Signal red", "display": "#C91A09", "manufacturable": True},
        {"name": "preview", "type": "color", "display": "#00FF00", "manufacturable": False},
        {"name": "stone", "type": "alias", "desc": "alias of //vendor:Medium Stone Grey", "manufacturable": True},
    ]
    assert items["materials"] == [{"name": "alu", "type": "material", "manufacturable": True}]
    assert items["finishes"] == [{"name": "satin", "type": "finish", "manufacturable": True}]


def test_load_package_contents_skips_a_child_package_it_cannot_read():
    session, seen = make_session()
    project = session.partcad_ctx.projects["//"]
    project.children = ["//good", "//missing"]
    session.partcad_ctx.projects["//good"] = FakeProject(name="//good")
    # '//missing' resolves to None, as it does for a package that failed to load.

    operations._load_package_contents(session, "//")

    (items,) = [payload for event, payload in seen if event == events.ITEMS]
    assert [p["name"] for p in items["packages"]] == ["//good"]
    warnings = [payload for event, payload in seen if event == events.WARNING]
    assert any("//missing" in w for w in warnings)


# ---- the viewer's tabs -----------------------------------------------------
#
# What the Digital Thread's panel shows beside the geometry: the assembly
# instruction book, and where to buy what an object is made of.


class FakeDocumentError(Exception):
    """Stand-in for ``partcad.exception.AssemblyDocumentError``."""


class FakeCartItem:
    """Stand-in for ``partcad.plugin_provider_data_cart.ProviderCartItem``."""

    def __init__(self, name, count=1, vendor=None, sku=None, count_per_sku=1, suppliers=None):
        self.name = name
        self.count = count
        self.vendor = vendor
        self.sku = sku
        self.count_per_sku = count_per_sku
        self.suppliers = suppliers or {}


class FakeCart:
    """Stand-in for ``partcad.plugin_provider_data_cart.ProviderCart``.

    ``add_object()`` is what decides the line items -- an assembly becomes the
    things it is made of, a part is one thing -- and the context says which,
    raising for an object it does not know exactly as the real cart does.
    """

    def __init__(self, qos=None):
        self.qos = qos
        self.parts = {}

    async def add_object(self, ctx, name, recursive=False, bvb=None):
        self.recursive = recursive
        ctx.carted_with = bvb
        if name not in ctx.cart_contents:
            raise Exception("Part or assembly '%s' not found" % name)
        for item in ctx.cart_contents[name]:
            self.parts[item.name] = item

    def add_item(self, item, count=1):
        copied = copy.deepcopy(item)
        self.parts[copied.name] = copied
        return copied

    def compose(self):
        parts = {
            name: {"count": part.count, "vendor": part.vendor, "sku": part.sku} for name, part in self.parts.items()
        }
        return {"parts": parts, "qos": self.qos, "skus": []}


class FakeQuoteRequest:
    """Stand-in for ``partcad.plugin_request_provider_quote.ProviderRequestQuote``."""

    def __init__(self, cart):
        self.cart = cart
        self.result = None

    def set_result(self, result):
        self.result = result


class FakeProvider:
    def __init__(self, name, price=None, currency=None, url=None, desc=None, error=None):
        self.name = name
        self.desc = desc
        self.url = url
        self.config = {"parameters": {"currency": {"default": currency}}} if currency else {}
        self.price = price
        self.error = error
        self.quoted = []

    async def load(self, cart_item):
        pass

    async def query_quote(self, request):
        if self.error is not None:
            raise Exception(self.error)
        # One cart per line item is what makes a per-part price possible at all.
        self.quoted.append(sorted(request.cart.parts.keys()))
        return {"price": self.price, "cartId": "cart-" + self.name, "qos": request.cart.qos}


def install_fake_supply(monkeypatch):
    # What is under test is the real 'partcad.supply_quote', with what it
    # imports lazily faked below. It is imported here, before 'partcad' is
    # replaced, and hung on the fake: reached through a fake package that has no
    # path, it used to be found only when another test in the same worker had
    # happened to import it first, so these tests passed or failed by the order
    # a worker ran them in.
    real = importlib.import_module("partcad.supply_quote")
    created = install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.plugin_provider_data_cart": {
                "ProviderCart": FakeCart,
                "resolve_cart_object": lambda ctx, name: ctx.cart_objects.get(name),
            },
            "partcad.plugin_request_provider_quote": {"ProviderRequestQuote": FakeQuoteRequest},
        },
    )
    created["partcad"].supply_quote = real
    monkeypatch.setitem(sys.modules, "partcad.supply_quote", real)


# ---- the viewing angle of a render -----------------------------------------
#
# `pc render --view` (and the `--viewport-origin`/`--viewport-up` pair it is
# shorthand for) reaches the daemon as three params, which `render_objects`
# resolves into the very export parameters a `render:` file type is configured
# with. What the names mean is `partcad.render`'s to say and is tested there;
# what is tested here is the glue on either side of it.


def _fake_render_module(monkeypatch, resolve_viewport):
    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.render": {"resolve_viewport": resolve_viewport},
            "partcad.exception": {"AssemblyDocumentError": type("AssemblyDocumentError", (Exception,), {})},
            "partcad.render_overlay": {"Overlay": types.SimpleNamespace(of=lambda **kw: None)},
            # How many packages are rendered at once: real here only because
            # '_render_packages_async' sizes its semaphore from it.
            "partcad.sandbox_lock": {"process_slots": types.SimpleNamespace(count=1)},
        },
    )


def make_supply_session(monkeypatch):
    """A package with an assembly of two parts, one of them sold by two stores."""
    install_fake_supply(monkeypatch)
    session, _ = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//"].suppliers = {"//:cheap": {}, "//:dear": {}}
    ctx.cart_contents = {
        "//:top": [FakeCartItem("//:bolt", count=4, vendor="acme", sku="B-1"), FakeCartItem("//:nut", count=4)],
        "//:bolt": [FakeCartItem("//:bolt", count=1, vendor="acme", sku="B-1")],
    }
    ctx.cart_objects = {
        "//:bolt": FakeObject("bolt", desc="A bolt", project_name="//"),
        "//:nut": FakeObject("nut", desc="A nut", project_name="//"),
    }
    ctx.item_suppliers = {"//:bolt": ["//:dear", "//:cheap"], "//:nut": []}
    ctx.provider_plugins = {
        "//:cheap": FakeProvider("//:cheap", price=1.5, currency="USD", url="https://cheap.example"),
        "//:dear": FakeProvider("//:dear", price=4.0, currency="USD"),
    }
    # Where it is to go: a quote is known by that too.
    ctx.user_config = types.SimpleNamespace(user_info=lambda: {"country": "US"}, address=lambda: {"zipCode": "62701"})
    return session, ctx


def test_supply_lists_the_line_items_with_their_suppliers_cheapest_first(monkeypatch):
    session, ctx = make_supply_session(monkeypatch)

    result = operations.supply_quote(session, {"package": "//", "object": "top"})

    assert result["object"] == "//:top"
    assert [item["name"] for item in result["items"]] == ["//:bolt", "//:nut"]
    bolt = result["items"][0]
    assert (bolt["count"], bolt["vendor"], bolt["sku"], bolt["desc"]) == (4, "acme", "B-1", "A bolt")
    # Cheapest first: what the tab is read for is which supplier to order from.
    assert [option["name"] for option in bolt["suppliers"]] == ["//:cheap", "//:dear"]
    assert bolt["suppliers"][0]["price"] == 1.5
    assert bolt["suppliers"][0]["currency"] == "USD"
    assert bolt["suppliers"][0]["url"] == "https://cheap.example"
    assert bolt["suppliers"][0]["cartId"] == "cart-//:cheap"
    # A line item with no supplier is still a line item: it has to be sourced.
    assert result["items"][1]["suppliers"] == []
    assert result["totals"] == [{"currency": "USD", "price": 1.5}]
    assert ("Supply", "//") in session.partcad.logging.processes


def test_supply_quotes_each_line_item_on_its_own(monkeypatch):
    # A cart of the whole assembly comes back as one price for all of it, which
    # cannot say what any one part costs.
    session, ctx = make_supply_session(monkeypatch)

    operations.supply_quote(session, {"package": "//", "object": "top"})

    assert ctx.provider_plugins["//:cheap"].quoted == [["//:bolt"]]


def test_supply_fills_its_cart_with_the_build_vs_buy_choices(monkeypatch):
    """The Buy tab sends the choices as 'pc supply quote' does; the cart is filled with this object's."""
    session, ctx = make_supply_session(monkeypatch)
    bvb = {"//:top": {"//:bolt": "build"}, "//:else": {"//:nut": "build"}}

    operations.supply_quote(session, {"package": "//", "object": "top", "bvb": bvb})
    assert ctx.carted_with == {"//:top": {"//:bolt": "build"}}

    # The IDE's own spelling: the choices of the object on screen.
    operations.supply_quote(session, {"package": "//", "object": "top", "choices": {"//:nut": "build"}})
    assert ctx.carted_with == {"//:top": {"//:nut": "build"}}


def test_supply_of_a_part_is_the_one_thing_to_order(monkeypatch):
    session, _ = make_supply_session(monkeypatch)

    result = operations.supply_quote(session, {"package": "//", "object": "bolt"})

    assert [item["name"] for item in result["items"]] == ["//:bolt"]
    assert result["items"][0]["count"] == 1


def test_supply_says_nothing_when_the_package_declares_no_supplier(monkeypatch):
    # In the IDE an error is a modal popup, one per part, and a package with no
    # supplier is the ordinary case rather than a failure.
    session, ctx = make_supply_session(monkeypatch)
    ctx.projects["//"].suppliers = {}

    result = operations.supply_quote(session, {"package": "//", "object": "top"})

    assert all(item["suppliers"] == [] for item in result["items"])
    assert result["totals"] == []
    assert session.partcad.logging.messages("error") == []


def test_supply_asks_the_stores_the_assembly_package_names(monkeypatch):
    # The parts' own package names no supplier, but the package of the
    # assembly they are procured for does, and the cart says so on each item.
    session, ctx = make_supply_session(monkeypatch)
    ctx.projects["//"].suppliers = {}
    ctx.cart_contents["//:top"][0].suppliers = {"//:cheap": {}}

    result = operations.supply_quote(session, {"package": "//", "object": "top"})

    assert [option["name"] for option in result["items"][0]["suppliers"]] == ["//:cheap"]
    assert result["items"][1]["suppliers"] == []
    assert session.partcad.logging.messages("error") == []


def test_supply_keeps_a_supplier_that_would_not_quote(monkeypatch):
    session, ctx = make_supply_session(monkeypatch)
    ctx.provider_plugins["//:cheap"] = FakeProvider("//:cheap", error="Not enough stock")

    options = operations.supply_quote(session, {"package": "//", "object": "top"})["items"][0]["suppliers"]

    # The one that answered wins the sort; the refusal is carried, not hidden.
    assert [option["name"] for option in options] == ["//:dear", "//:cheap"]
    assert options[1]["error"] == "Not enough stock"
    assert "price" not in options[1]


def test_supply_reads_a_price_that_is_not_a_number_as_no_price(monkeypatch):
    """A quote is whatever a provider's own script put in it

    Everything downstream treats the price as a number -- the options are sorted
    by it and the cheapest of each are added up -- so a string where a number
    belongs must cost that one supplier its price, not fail the whole request.
    """
    session, ctx = make_supply_session(monkeypatch)
    ctx.provider_plugins["//:cheap"] = FakeProvider("//:cheap", price="$1.50", currency="USD")
    ctx.provider_plugins["//:dear"] = FakeProvider("//:dear", price="4.00", currency="USD")

    result = operations.supply_quote(session, {"package": "//", "object": "top"})

    options = {option["name"]: option for option in result["items"][0]["suppliers"]}
    assert options["//:cheap"]["price"] is None
    # A number that merely arrived as a string is still a number.
    assert options["//:dear"]["price"] == 4.0
    # The one that could be read wins the sort, and is what the total is of.
    assert [option["name"] for option in result["items"][0]["suppliers"]] == ["//:dear", "//:cheap"]
    assert result["totals"] == [{"currency": "USD", "price": 4.0}]


def test_supply_reports_an_object_that_cannot_be_ordered(monkeypatch):
    session, _ = make_supply_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.supply_quote(session, {"package": "//", "object": "missing"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "Nothing to supply for //:missing" in str(caught.value)


def _priced(monkeypatch, session, ctx, kind="assembly", name="top"):
    """'supply.prices' over the supply session above, with the price rule stood in for.

    The rule is 'partcad.component_prices', which has tests of its own; what is
    under test here is that the daemon hands it this object's quote and parts.
    """
    shared = []

    async def component_names_async(shape):
        return ["//:bolt", "//:nut"] if kind != "part" else ["//:%s" % name]

    async def prices_async(ctx, names, items):
        shared.append((names, [item["name"] for item in items]))
        return {"//:bolt": {"price": 1.5 / 4, "currency": "USD"}}

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.component_prices": {
                "component_names_async": component_names_async,
                "prices_async": prices_async,
            },
        },
    )
    shape = FakeObject(name, project_name="//")
    shape.kind = kind
    ctx.shapes[(kind, "//:%s" % name)] = shape
    return shared


def test_prices_are_the_objects_quote_shared_out_over_its_parts(monkeypatch):
    session, ctx = make_supply_session(monkeypatch)
    shared = _priced(monkeypatch, session, ctx)

    result = operations.supply_prices(session, {"package": "//", "object": "top", "kind": "assembly"})

    assert result == {"object": "//:top", "prices": {"//:bolt": {"price": 0.375, "currency": "USD"}}}
    # The very quote the Buy tab shows, shared over what the assembly is made of.
    assert shared == [(["//:bolt", "//:nut"], ["//:bolt", "//:nut"])]
    assert ("Prices", "//") in session.partcad.logging.processes


def test_prices_are_only_of_what_anybody_sells(monkeypatch):
    session, ctx = make_supply_session(monkeypatch)
    _priced(monkeypatch, session, ctx)

    with pytest.raises(JsonRpcError) as caught:
        operations.supply_prices(session, {"package": "//", "object": "outline", "kind": "sketch"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "Only parts, assemblies and scenes are bought" in caught.value.message


def test_a_render_asks_for_the_prices_of_the_shape_it_draws(monkeypatch):
    """The price source an overlay carries is the same rule, for the shape being rendered."""
    session, ctx = make_supply_session(monkeypatch)
    _priced(monkeypatch, session, ctx)
    shape = types.SimpleNamespace(kind="assembly", project_name="//", name="top")

    prices = asyncio.run(operations._component_prices_async(session.partcad, ctx, shape))

    assert prices == {"//:bolt": {"price": 0.375, "currency": "USD"}}
    # A sketch has no components anybody sells, and is not asked about.
    sketch = types.SimpleNamespace(kind="sketch", project_name="//", name="outline")
    assert asyncio.run(operations._component_prices_async(session.partcad, ctx, sketch)) == {}


CLUSTER = {"material": "//:abs", "name": "abs", "at": [5.0, 0.0, 0.0], "nodes": [[0], [1]], "faces": 12}

# What 'render_overlay.NO_MATERIALS' says, as the stand-in for it has it.
NO_MATERIALS = "Nothing drawn here states what it is made of"


def _clustered(monkeypatch, ctx, kind="assembly", name="top", configured=10.0, uncached=(), found=(CLUSTER,)):
    """'cmf.clusters' over a session holding one object, with the sandbox stood in for.

    The rule is 'material_clusters' among the wrappers, which has tests of its
    own; what is under test here is that the daemon hands it this object's tree
    and the distance, and answers with what it says.
    """
    asked = []

    async def material_clusters(ctx, tree, distance, cacheable=True):
        asked.append((tree, distance, cacheable))
        return list(found)

    async def section_async(ctx, tree, section, cacheable=True, owner=None):
        # Cut as a cut of the object's own: its cuts take turns, whoever asks.
        assert owner == "//:%s" % name
        return dict(tree, cut=section)

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.measure": {"material_clusters": material_clusters},
            "partcad.render_overlay": {"material_distance": lambda ctx: configured, "NO_MATERIALS": NO_MATERIALS},
            "partcad.shape_section": {"normalize": lambda section: section or None, "section_async": section_async},
        },
    )
    shape = FakeObject(name, project_name="//")
    shape.kind = kind

    async def get_wrapped(ctx):
        return {"name": "//:%s" % name, "assembly": []}

    async def get_uncached_subassemblies_async(ctx):
        return list(uncached)

    shape.get_wrapped = get_wrapped
    shape.get_uncached_subassemblies_async = get_uncached_subassemblies_async
    shape.artifacts_cacheable = lambda: True
    shape.section_owner = lambda: "//:%s" % name
    ctx.shapes[(kind, "//:%s" % name)] = shape
    return asked


def test_the_clusters_of_each_material_are_found_in_the_objects_tree(monkeypatch):
    session, _ = make_session()
    ctx = session.partcad_ctx
    asked = _clustered(monkeypatch, ctx, configured=7.5)

    result = operations.cmf_clusters(session, {"package": "//", "object": "top", "kind": "assembly"})

    assert result == {"object": "//:top", "distance": 7.5, "section": None, "clusters": [CLUSTER]}
    # The tree the 3D view is drawn from, as close as the user configured.
    assert asked == [({"name": "//:top", "assembly": []}, 7.5, True)]
    assert ("Materials", "//") in session.partcad.logging.processes


def test_an_object_nothing_of_which_states_a_material_is_a_warning_the_daemon_says(monkeypatch):
    """Said in the log, where every client hears it, rather than written by the IDE's pane: as 'pc render' says it."""
    session, _ = make_session()
    _clustered(monkeypatch, session.partcad_ctx, found=())

    result = operations.cmf_clusters(session, {"package": "//", "object": "top", "kind": "assembly"})

    assert result["clusters"] == []
    assert session.partcad.logging.messages("warning") == ["//:top: %s" % NO_MATERIALS]
    # Nothing to count, so no count.
    assert not [message for message in session.partcad.logging.messages("info") if "cluster(s)" in message]

    # One that does is counted, and warns of nothing.
    session, _ = make_session()
    _clustered(monkeypatch, session.partcad_ctx)
    operations.cmf_clusters(session, {"package": "//", "object": "top", "kind": "assembly"})
    assert session.partcad.logging.messages("warning") == []
    assert "//:top: 1 cluster(s) of 1 material(s), 10 mm apart at most" in session.partcad.logging.messages("info")


def test_a_request_can_say_how_close_is_one_cluster(monkeypatch):
    session, _ = make_session()
    asked = _clustered(monkeypatch, session.partcad_ctx)

    result = operations.cmf_clusters(session, {"package": "//", "object": "top", "kind": "assembly", "distance": 0})

    assert result["distance"] == 0
    assert asked[0][1] == 0
    # Infinity too, which JSON's '1e400' decodes to: it would measure every pair apart.
    for wrong in (-1, "near", True, float("inf"), float("nan")):
        with pytest.raises(JsonRpcError) as caught:
            operations.cmf_clusters(session, {"package": "//", "object": "top", "kind": "assembly", "distance": wrong})
        assert caught.value.code == operations.USAGE_ERROR


def test_the_clusters_are_of_what_the_3d_view_is_cut_to(monkeypatch):
    """A callout names only what is drawn: the tree is cut to the view's section before it is clustered."""
    session, _ = make_session()
    asked = _clustered(monkeypatch, session.partcad_ctx)
    section = {"z": [0.0, 5.0]}

    result = operations.cmf_clusters(
        session, {"package": "//", "object": "top", "kind": "assembly", "section": section}
    )

    assert result["section"] == section
    assert asked[0][0] == {"name": "//:top", "assembly": [], "cut": section}


@pytest.mark.parametrize("kind", ["assembly", "scene"])
def test_the_sub_assemblies_are_built_first_one_request_each(monkeypatch, kind):
    """Phase one of the build its tree needs, as for every request that ends in one: nothing is clustered yet."""
    session, _ = make_session()
    sub = FakeShape(name="arm", project_name="//", kind="assembly")
    asked = _clustered(monkeypatch, session.partcad_ctx, kind=kind, uncached=[sub])

    with pytest.raises(JsonRpcError) as caught:
        operations.cmf_clusters(session, {"package": "//", "object": "top", "kind": kind})

    assert [staging.identity(item) for item in _retry_error(caught)] == ["//:arm"]
    assert asked == []


def test_only_what_is_made_has_materials(monkeypatch):
    session, _ = make_session()
    _clustered(monkeypatch, session.partcad_ctx)

    with pytest.raises(JsonRpcError) as caught:
        operations.cmf_clusters(session, {"package": "//", "object": "outline", "kind": "sketch"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "Only parts, assemblies and scenes are made of materials" in caught.value.message


def test_assembly_guide_returns_the_document_of_the_assembly(monkeypatch):
    install_fake_partcad_modules(monkeypatch, {"partcad.exception": {"AssemblyDocumentError": FakeDocumentError}})
    session, _ = make_session()
    document = {"title": "top", "pages": [{"title": "top", "blocks": []}]}
    guide = {"document": document, "plan": {"id": "root"}, "pages": {"root": 0}}
    session.partcad_ctx.projects["//"].guides["top"] = guide

    result = operations.assembly_guide(session, {"package": "//", "object": "top"})

    assert result == {"assembly": "//:top", **guide}
    assert session.partcad_ctx.projects["//"].guide_requests == [("top", False)]
    # A client that says nothing about what to include gets the whole book, which
    # is what it always got -- the model included, its pictures as data URIs.
    assert session.partcad_ctx.projects["//"].guide_options == [
        {"recursive": True, "build_parts": True, "choices": {}, "format": None, "document": True, "image_bytes": False}
    ]
    assert ("Guide", "//") in session.partcad.logging.processes


def test_assembly_guide_passes_what_to_include_and_the_choices_of_the_object(monkeypatch):
    # The CLI cannot tell which fully qualified name its 'OBJECT' is, so it sends
    # the choices of every object it has saved any for, and the daemon picks.
    install_fake_partcad_modules(monkeypatch, {"partcad.exception": {"AssemblyDocumentError": FakeDocumentError}})
    session, _ = make_session()
    session.partcad_ctx.projects["//"].guides["top"] = {"document": {}, "plan": {}, "pages": {}}
    bvb = {"//:top": {"//:bracket": "build"}, "//:other": {"//:bracket": "buy"}}

    operations.assembly_guide(
        session,
        {"package": "//", "object": "top", "subassemblies": False, "build_parts": True, "bvb": bvb},
    )

    (options,) = session.partcad_ctx.projects["//"].guide_options
    assert options["recursive"] is False
    assert options["build_parts"] is True
    assert options["choices"] == {"//:bracket": "build"}


def test_assembly_guide_leaves_out_what_the_client_does_not_keep(monkeypatch):
    # 'pc instructions' keeps only the file, and the model beside it was every
    # illustration sent a second time; the IDE asks for the model's pictures as
    # bytes, which it makes Blob URLs of.
    install_fake_partcad_modules(monkeypatch, {"partcad.exception": {"AssemblyDocumentError": FakeDocumentError}})
    session, _ = make_session()
    session.partcad_ctx.projects["//"].guides["top"] = {"plan": {}, "pages": {}}

    operations.assembly_guide(session, {"package": "//", "object": "top", "format": "html", "document": False})
    operations.assembly_guide(session, {"package": "//", "object": "top", "image_bytes": True})

    first, second = session.partcad_ctx.projects["//"].guide_options
    assert (first["format"], first["document"], first["image_bytes"]) == ("html", False, False)
    assert (second["document"], second["image_bytes"]) == (True, True)


def test_assembly_guide_refuses_a_format_it_does_not_write(monkeypatch):
    install_fake_partcad_modules(monkeypatch, {"partcad.exception": {"AssemblyDocumentError": FakeDocumentError}})
    session, _ = make_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.assembly_guide(session, {"package": "//", "object": "top", "format": "docx"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "not as 'docx'" in str(caught.value)


def test_assembly_guide_reports_a_refusal_as_a_usage_error(monkeypatch):
    # An assembly PartCAD cannot write instructions for -- one that is not an
    # ASSY file, or not meant to be built -- is what the user asked for, not a
    # failure of the machinery, and the reader is told why.
    install_fake_partcad_modules(monkeypatch, {"partcad.exception": {"AssemblyDocumentError": FakeDocumentError}})
    session, _ = make_session()
    session.partcad_ctx.projects["//"].guide_error = FakeDocumentError("//:top is a 'file' assembly")

    with pytest.raises(JsonRpcError) as caught:
        operations.assembly_guide(session, {"package": "//", "object": "top"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "is a 'file' assembly" in str(caught.value)


def test_assembly_guide_reports_a_missing_assembly(monkeypatch):
    install_fake_partcad_modules(monkeypatch, {"partcad.exception": {"AssemblyDocumentError": FakeDocumentError}})
    session, _ = make_session()

    assert operations.assembly_guide(session, {"package": "//", "object": "nope"}) is None
    assert session.partcad.logging.messages("error") == ["Assembly //:nope is not found"]


def test_bom_names_the_assembly_it_could_not_find():
    # A name the package declares as nothing at all is looked for as an
    # assembly, and the refusal says so. Reporting a bare "Object" instead tells
    # the reader the least useful true thing there is.
    session, _ = make_session()

    assert operations.bom(session, {"package": "//", "object": "ghost"}) is None
    assert session.partcad.logging.messages("error") == ["Assembly //:ghost is not found"]


def test_bom_names_the_part_it_could_not_find():
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("cube"))

    assert operations.bom(session, {"package": "//", "object": "cube", "json": True}) is None
    assert session.partcad.logging.messages("error") == ["Part //:cube is not found"]


def test_bom_of_a_part_is_what_it_is_procured_as(monkeypatch):
    """A part declared as one gets the part's BoM, not a refusal for not being an assembly."""
    asked = []

    async def part_bom_detailed_async(ctx, part, build=frozenset()):
        asked.append(part)
        return {"//:sheet": {"kind": "stock", "count": 1, "desc": "A sheet", "vendor": "acme", "sku": "S-1"}}

    install_fake_partcad_modules(
        monkeypatch, {"partcad.assembly": {"part_bom_detailed_async": part_bom_detailed_async}}
    )
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("blank"))
    blank = FakeObject("blank", project_name="//")
    session.partcad_ctx.shapes[("part", "//:blank")] = blank

    result = operations.bom(session, {"package": "//", "object": "blank", "json": True})

    assert asked == [blank]
    assert result["assembly"] == "//:blank"
    assert result["items"] == [
        {"name": "//:sheet", "kind": "stock", "count": 1, "desc": "A sheet", "vendor": "acme", "sku": "S-1"}
    ]
    assert result["total"] == 1


def test_bom_applies_the_build_vs_buy_choices_of_the_object_it_resolves(monkeypatch):
    """'pc bom' sends every object's choices, and the ones of the name the daemon resolved apply.

    What the choices make built is worked out from the Build vs Buy tree
    ('build_plan.chosen_builds_async') and handed to the walk: a line chosen
    to be built is procured as what it is made of.
    """
    asked = []

    async def chosen_builds_async(ctx, obj, choices):
        asked.append(("chosen", obj, choices))
        return frozenset(name for name, value in choices.items() if value == "build")

    async def part_bom_detailed_async(ctx, part, build=frozenset()):
        asked.append(("bom", part, build))
        return {}

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.assembly": {"part_bom_detailed_async": part_bom_detailed_async},
            "partcad.build_plan": {"chosen_builds_async": chosen_builds_async},
        },
    )
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("spacer"))
    spacer = FakeObject("spacer", project_name="//")
    session.partcad_ctx.shapes[("part", "//:spacer")] = spacer
    bvb = {
        "//:spacer": {"//:spacer": "build", "//:sheet": "buy"},
        "//:other": {"//:other": "build"},
    }

    operations.bom(session, {"package": "//", "object": "spacer", "json": True, "bvb": bvb})

    assert asked == [
        ("chosen", spacer, {"//:spacer": "build", "//:sheet": "buy"}),
        ("bom", spacer, frozenset({"//:spacer"})),
    ]


def test_bom_with_nothing_chosen_to_be_built_works_out_no_tree(monkeypatch):
    """Choices that only say "buy" change nothing, so they cost nothing either."""
    asked = []

    async def part_bom_detailed_async(ctx, part, build=frozenset()):
        asked.append(build)
        return {}

    # No 'partcad.build_plan' at all: asking for it would fail the request.
    install_fake_partcad_modules(
        monkeypatch, {"partcad.assembly": {"part_bom_detailed_async": part_bom_detailed_async}}
    )
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("spacer"))
    session.partcad_ctx.shapes[("part", "//:spacer")] = FakeObject("spacer", project_name="//")

    operations.bom(
        session, {"package": "//", "object": "spacer", "json": True, "bvb": {"//:spacer": {"//:spacer": "buy"}}}
    )

    assert asked == [frozenset()]


def test_bom_names_the_scene_it_could_not_find():
    # The other half of the same rule: a name the package declares as a scene is
    # looked for as a scene, so a scene is what the refusal has to name.
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("scenes", FakeObject("world"))

    assert operations.bom(session, {"package": "//", "object": "world"}) is None
    assert session.partcad.logging.messages("error") == ["Scene //:world is not found"]


def test_bom_of_an_instance_of_a_part_is_that_part_s(monkeypatch):
    """'pc bom "blank;width=3"' and 'pc bom blank -p width=3' are the BoM of a part.

    Which kind an object is comes from its declaration, and nothing declares
    'blank;width=3': the name was looked for as written, missed, and the part
    was taken for an assembly that is not found.
    """
    asked = []

    async def part_bom_detailed_async(ctx, part, build=frozenset()):
        asked.append(part)
        return {}

    install_fake_partcad_modules(
        monkeypatch, {"partcad.assembly": {"part_bom_detailed_async": part_bom_detailed_async}}
    )
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("blank"))
    blank = FakeObject("blank;width=3", project_name="//")
    session.partcad_ctx.shapes[("part", "//:blank;width=3")] = blank

    by_name = operations.bom(session, {"package": "//", "object": "blank;width=3", "json": True})
    by_value = operations.bom(session, {"package": "//", "object": "blank", "params": ["width=3"], "json": True})

    assert session.partcad.logging.messages("error") == []
    assert asked == [blank, blank]
    assert by_name["assembly"] == by_value["assembly"] == "//:blank;width=3"


# ---- '-p'/'--param': the values a request assigns to its object --------------


@pytest.mark.parametrize("assigned", [["length=10"], {"length": 10}])
def test_assigned_values_are_written_into_the_name_of_the_object(assigned):
    """Both shapes 'params' arrives in: 'pc' sends a list, the editor and an agent a mapping."""
    assert operations._request({"object": "bolt", "params": assigned}) == (".", "bolt;length=10", False)


def test_an_assigned_value_wins_over_the_one_the_name_carries():
    assert operations._request({"object": "bolt;length=10", "params": ["length=12"]})[1] == "bolt;length=12"


def test_assigned_values_reach_every_object_of_a_walk():
    assert operations._request({"object": "...:bolt", "params": ["length=10"]}) == (".", "bolt;length=10", True)


def test_values_with_no_object_to_give_them_to_are_refused():
    """Not dropped: 'pc render -p length=10' with no object would render the whole package as it is."""
    with pytest.raises(JsonRpcError) as e:
        operations._request({"package": "//", "params": ["length=10"]})
    assert e.value.code == operations.USAGE_ERROR


def test_an_editor_request_naming_its_object_as_name_is_not_refused():
    """'inspect.part' and the rest name the object as 'name' and hand the values over themselves."""
    assert operations._request({"package": "//", "name": "bolt", "params": {"length": 10}}) == ("//", None, False)


def test_a_value_with_no_name_is_refused():
    with pytest.raises(JsonRpcError) as e:
        operations._request({"object": "bolt", "params": ["length"]})
    assert e.value.code == operations.USAGE_ERROR
    assert "'length' is not '<name>=<value>'" in e.value.message


@pytest.mark.parametrize("assigned", [["width=3"], {"width": "3"}])
def test_an_editor_request_takes_either_shape_of_values(assigned):
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:foo")] = FakeShape()

    operations.inspect_part(session, {"package": "//", "name": "foo", "params": assigned})

    assert session.partcad_ctx.requested == [("part", "//:foo", {"width": "3"})]


def test_an_editor_request_names_the_instance_the_command_line_would():
    """'{"flat": true}' is 'flat=true', as '-p flat=true' is: one instance, one name.

    A list stays a list, which is what a factory reading an array parameter
    takes; the FreeCAD addon sends one.
    """
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:foo")] = FakeShape()

    operations.inspect_part(
        session, {"package": "//", "name": "foo", "params": {"flat": True, "size": 4, "include": ["A", "B"]}}
    )

    assert session.partcad_ctx.requested == [("part", "//:foo", {"flat": "true", "size": "4", "include": ["A", "B"]})]


def test_info_shows_the_instance_the_values_name():
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:widget;width=3")] = FakeObject("widget;width=3", config={"w": 3})

    operations.info_object(session, {"package": "//", "object": "widget", "params": ["width=3"]})

    assert session.partcad.logging.messages("error") == []
    assert session.partcad.logging.messages("info")[0] == "CONFIGURATION: {'w': 3}"


def test_a_walk_with_values_renders_that_instance_where_the_object_is(monkeypatch):
    _fake_render_module(monkeypatch, lambda view, origin, up, turn=None: {})
    session, _ = make_session()
    session.partcad.output = types.SimpleNamespace(
        all_formats=lambda ctx: ["svg"],
        NON_WRAPPER_FORMATS=set(),
        SECTIONS=("export", "render"),
        format_names=lambda section: [],
        split_format=lambda project_name, fmt: (fmt, None),
    )
    ctx = session.partcad_ctx
    has_it = FakeProject(name="//sub").add("parts", FakeObject("widget"))
    has_not = FakeProject(name="//bare").add("parts", FakeObject("other"))
    ctx.projects["//sub"] = has_it
    ctx.projects["//bare"] = has_not

    operations.render_objects(session, {"format": "svg", "object": "...:widget", "params": ["width=3"]})

    assert [request["parts"] for request in has_it.render_requests] == [["widget;width=3"]]
    assert has_not.render_requests == []


def open_tools_of(projects):
    """What 'open.tools' reports for a workspace holding these packages."""
    session, _ = make_session()
    session.partcad.output = types.SimpleNamespace(
        OPEN="open",
        BUILTIN_PACKAGES={"open": "//builtin/open"},
    )
    ctx = FakeContext()
    for name, config_obj in projects.items():
        ctx.projects[name] = FakeProject(name=name, config_obj=config_obj)
    session.partcad_ctx = ctx
    return operations.open_tools(session, {"package": "//"})


def test_open_tools_reports_the_applications_a_package_declares():
    """Which is the only half of 'pc ide open' that needs the package graph.

    A plugin package declares no objects at all, so the default "keep only
    packages holding something" filter is exactly the one that would drop it;
    'open_tools' asks with 'has_stuff=False' for that reason.
    """
    declared = open_tools_of({"//plugin": {"open": {"gazebo": {"displayName": "Gazebo", "sceneType": "world"}}}})

    assert declared == {
        "tools": {"gazebo": {"displayName": "Gazebo", "sceneType": "world"}},
        # Which package declared it: the one that writes a scene in its format.
        "packages": {"gazebo": "//plugin"},
    }


def test_open_tools_does_not_send_the_built_in_table_over_the_wire():
    """The client reads those out of the wheel it is running from.

    Sending them too would mean a client whose daemon is a different release
    quietly gets that release's table, for applications it already knows about.
    """
    declared = open_tools_of(
        {
            "//builtin/open": {"open": {"freecad": {"displayName": "FreeCAD"}}},
            "//plugin": {"open": {"mujoco": {"displayName": "MuJoCo"}}},
        }
    )

    assert list(declared["tools"]) == ["mujoco"]


def test_a_package_with_no_open_section_contributes_nothing():
    assert open_tools_of({"//other": {"parts": {"cube": {"type": "step"}}}}) == {"tools": {}, "packages": {}}


# ---- object.source -------------------------------------------------------------


def test_object_source_says_which_object_a_name_is_and_the_file_it_is_read_from():
    """What `pc ide open <object>` asks: the package graph's half of opening it, and no more."""
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:cube")] = FakeObject(
        "cube", config={"type": "step"}, path="/w/my parts/my cube.step"
    )

    found = operations.object_source(session, {"object": "cube"})

    assert found == {
        "object": "//:cube",
        "package": "//",
        "name": "cube",
        "kind": "part",
        "type": "step",
        # Absolute on the daemon's machine: on Windows, on its current drive.
        "path": os.path.abspath("/w/my parts/my cube.step"),
        "parameters": False,
    }


def test_object_source_of_an_object_read_from_no_file_says_so():
    session, _ = make_session()
    session.partcad_ctx.shapes[("assembly", "//:pair")] = FakeObject("pair", config={"type": "alias"})

    found = operations.object_source(session, {"object": "pair", "assembly": True})

    assert (found["kind"], found["type"], found["path"]) == ("assembly", "alias", None)


def test_object_source_says_the_name_assigns_values():
    """No file holds them, so the client has the package write a copy instead."""
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:cube;size=3")] = FakeObject("cube", config={"type": "cadquery"})

    found = operations.object_source(session, {"object": "cube", "params": ["size=3"]})

    assert found["object"] == "//:cube;size=3"
    assert found["parameters"] is True


@pytest.mark.parametrize(
    "declared, said",
    [({"origin": "drawing"}, "drawing"), ({"origin": "page"}, "page"), ({}, None), ({"origin": "corner"}, None)],
)
def test_object_source_says_where_a_sketch_s_origin_is_as_declared(declared, said):
    """What its SVG is converted for an application with, and an edit back into it."""
    session, _ = make_session()
    session.partcad_ctx.shapes[("sketch", "//:outline")] = FakeObject(
        "outline", config={"type": "svg", **declared}, path="/w/outline.svg"
    )

    found = operations.object_source(session, {"object": "outline", "sketch": True})

    assert found.get("origin") == said
    assert ("origin" in found) == (said is not None)


def test_object_source_says_no_origin_for_what_is_not_a_sketch():
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:cube")] = FakeObject(
        "cube", config={"type": "step", "origin": "drawing"}, path="/w/cube.step"
    )
    assert "origin" not in operations.object_source(session, {"object": "cube"})


@pytest.mark.parametrize("params", [{"object": "port", "interface": True}, {"object": "port", "kind": "interface"}])
def test_object_source_refuses_what_is_not_written_to_a_file(params):
    session, _ = make_session()
    with pytest.raises(operations.JsonRpcError) as caught:
        operations.object_source(session, params)
    assert caught.value.code == operations.USAGE_ERROR
    assert "'interface' is none of them" in caught.value.message


def test_object_source_of_a_name_that_is_nothing_says_it_is_not_found():
    session, _ = make_session()
    with pytest.raises(operations.JsonRpcError) as caught:
        operations.object_source(session, {"object": "nothing"})
    assert caught.value.message == "Part //:nothing is not found"


def test_object_source_is_registered_and_opens_nothing():
    """There is still no method that opens anything: the registry has a question about a name, not an opening."""
    from partcad_service_json_rpc.rpc.methods import build_registry

    registry = build_registry()
    assert "object.source" in registry
    assert not [method for method in registry if method.split(".")[-1] == "open"]


def fake_output_module(builtin=("svg",)):
    """A stand-in for 'partcad.output', answering what the validation asks of it."""
    from partcad import output as output_module

    return types.SimpleNamespace(
        all_formats=lambda ctx: list(builtin),
        NON_WRAPPER_FORMATS=set(),
        SECTIONS=("export", "render"),
        format_names=lambda section: list(section or {}),
        split_format=lambda project_name, fmt: (
            (fmt, None) if ":" not in fmt else (fmt.split(":", 1)[1], fmt.split(":", 1)[0])
        ),
        WARNINGS_KEY="warnings",
        messages=output_module.messages,
        # A package that gives the type a 'path' of its own implements it.
        implements=lambda ctx, project, fmt: any(
            isinstance((project.config_obj.get(section) or {}).get(fmt), dict)
            and bool(project.config_obj[section][fmt].get("path"))
            for section in ("export", "render")
        ),
    )


def validate_format(fmt, packages=(), projects=None):
    """Call the file-type check the way 'render_objects' does."""
    session, _ = make_session()
    session.partcad.output = fake_output_module()
    ctx = FakeContext()
    for name, config_obj in (projects or {}).items():
        ctx.projects[name] = FakeProject(name=name, config_obj=config_obj)
    operations._validate_output_format(session.partcad, ctx, fmt, list(packages))


def test_a_file_type_nothing_implements_is_refused_with_the_list():
    with pytest.raises(operations.JsonRpcError) as caught:
        validate_format("nosuchtype")
    assert caught.value.code == operations.USAGE_ERROR
    assert "Known types: svg" in caught.value.message


def test_a_file_type_named_by_its_package_is_checked_against_that_package():
    """Not against the list: "which types can I write" is what a path answers.

    Nothing in '//builtin/export' writes an engine's own scene format, so the
    list is exactly where such a name is not, and checking it there refused the
    one spelling that works.
    """
    validate_format("//plugin:world", projects={"//plugin": {"export": {"world": {"path": "w.py"}}}})


def test_a_package_that_is_not_in_the_graph_is_reported_as_the_package():
    with pytest.raises(operations.JsonRpcError) as caught:
        validate_format("//plugin:world")
    assert "//plugin" in caught.value.message
    assert "imported by this workspace" in caught.value.message


def test_a_package_that_declares_no_such_file_type_says_what_it_declares():
    with pytest.raises(operations.JsonRpcError) as caught:
        validate_format("//plugin:world", projects={"//plugin": {"export": {"mjcf": {"path": "m.py"}}}})
    assert "declares no 'world' file type" in caught.value.message
    assert "It declares: mjcf" in caught.value.message


def test_render_hands_the_resolved_viewport_to_the_context(monkeypatch):
    resolved = {"viewport_origin": [0, -100, 0], "viewport_up": [0, 0, 1]}
    _fake_render_module(monkeypatch, lambda view, origin, up, turn=None: dict(resolved))

    session, _ = make_session()
    session.partcad.output = types.SimpleNamespace(
        all_formats=lambda ctx: ["svg"],
        NON_WRAPPER_FORMATS=set(),
        SECTIONS=("export", "render"),
        format_names=lambda section: [],
        # A file type may name the package that implements it, and the real
        # module is what splits the two apart. This stands in for the module, so
        # it answers for everything the code under test asks of it.
        split_format=lambda project_name, fmt: (fmt, None) if ":" not in fmt else tuple(fmt.split(":", 1)[::-1]),
    )
    rendered = []

    async def _render_async(**kwargs):
        rendered.append(kwargs)

    session.partcad_ctx.render_async = _render_async

    operations.render_objects(session, {"package": "//", "format": "svg", "view": "front"})

    assert rendered and rendered[0]["render_opts"] == resolved


@pytest.mark.parametrize("given, sent", [(True, True), ("false", False)])
def test_render_hands_reproducible_to_the_context(monkeypatch, given, sent):
    """'pc render --reproducible' lands beside the viewport, over what the file type declares."""
    _fake_render_module(monkeypatch, lambda view, origin, up, turn=None: {})

    session, _ = make_session()
    session.partcad.output = types.SimpleNamespace(
        all_formats=lambda ctx: ["svg"],
        NON_WRAPPER_FORMATS=set(),
        SECTIONS=("export", "render"),
        format_names=lambda section: [],
        split_format=lambda project_name, fmt: (fmt, None),
        REPRODUCIBLE_KEY="reproducible",
        CREDIT_KEY="credit",
        as_flag=_flag,
    )
    rendered = []

    async def _render_async(**kwargs):
        rendered.append(kwargs)

    session.partcad_ctx.render_async = _render_async

    operations.render_objects(session, {"package": "//", "format": "svg", "reproducible": given})

    assert rendered and rendered[0]["render_opts"] == {"reproducible": sent}


def test_render_refuses_a_viewport_it_cannot_make_sense_of(monkeypatch):
    """Nothing is rendered, rather than something aimed somewhere else.

    The CLI rejects a typo of its own accord, but it is not the only client:
    the editor extensions speak this protocol directly.
    """

    def _refuse(view, origin, up, turn=None):
        raise ValueError("Unknown view 'isometric'. Known views: front, back")

    _fake_render_module(monkeypatch, _refuse)

    session, _ = make_session()
    rendered = []
    session.partcad_ctx.render = lambda **kwargs: rendered.append(kwargs)

    with pytest.raises(operations.JsonRpcError) as excinfo:
        operations.render_objects(session, {"package": "//", "format": "svg", "view": "isometric"})

    assert excinfo.value.code == operations.USAGE_ERROR
    assert "Unknown view" in excinfo.value.message
    assert rendered == []


def _render_session(monkeypatch):
    """A session whose output files are recorded rather than written."""
    _fake_render_module(monkeypatch, lambda view, origin, up, turn=None: {})
    session, _ = make_session()
    session.partcad.output = types.SimpleNamespace(
        all_formats=lambda ctx: ["step"],
        NON_WRAPPER_FORMATS=set(),
        SECTIONS=("export", "render"),
        format_names=lambda section: [],
        split_format=lambda project_name, fmt: (fmt, None),
    )
    rendered = []

    async def _render_async(**kwargs):
        rendered.append(kwargs)

    session.partcad_ctx.render_async = _render_async
    session.partcad_ctx.projects["//"].render_async = _render_async
    return session, rendered


def test_one_named_assembly_asks_for_its_subassemblies_first(monkeypatch):
    """One named assembly: its shape has to exist before any file comes out of it.

    This is where `pc export -a` and `pc render -a` both arrive today, and what
    is staged is neither of those -- it is the instantiation both need first.
    """
    session, rendered = _render_session(monkeypatch)
    _assembly_with(session, "//:top", uncached=[("//sub", "unit")])

    with pytest.raises(JsonRpcError) as caught:
        operations.render_objects(session, {"package": "//", "format": "step", "object": "top", "assembly": True})

    assert _retry_error(caught) == [{"package": "//sub", "name": "unit", "kind": "assembly"}]
    assert rendered == []


def test_a_whole_package_is_not_staged(monkeypatch):
    """Its unit is a package: what it would have to name is everything."""
    session, rendered = _render_session(monkeypatch)
    _assembly_with(session, "//:top", uncached=[("//sub", "unit")])

    operations.render_objects(session, {"package": "//", "format": "step"})

    assert rendered, "the package was not rendered"


def test_a_named_part_is_not_staged(monkeypatch):
    """A part is built out of its own files, whatever the package holds."""
    session, rendered = _render_session(monkeypatch)
    _assembly_with(session, "//:top", uncached=[("//sub", "unit")])
    session.partcad_ctx.shapes[("part", "//:widget")] = FakeShape(name="widget")

    operations.render_objects(session, {"package": "//", "format": "step", "object": "widget"})

    assert rendered, "the part was not rendered"


def test_an_unknown_file_type_is_refused_before_anything_is_built(monkeypatch):
    """Staging costs an assembly build; a typo must not buy one first."""
    session, _ = _render_session(monkeypatch)
    _assembly_with(session, "//:top", uncached=[("//sub", "unit")])

    with pytest.raises(JsonRpcError) as caught:
        operations.render_objects(session, {"package": "//", "format": "nosuchtype", "object": "top", "assembly": True})

    assert caught.value.code == operations.USAGE_ERROR


# ---- ad-hoc render ---------------------------------------------------------
#
# `pc adhoc render` is the sibling of `pc adhoc convert` for the other thing an
# output file can be. The glue is the same shape -- infer what was left unsaid,
# call through, report -- with two differences worth pinning: the *output* type
# comes from the projections rather than the part/sketch types, and a viewport
# rides along, because with no `partcad.yaml` there is nowhere else to say it.


class FakeRenderer:
    def __init__(self, error=None, written=None):
        self.calls = []
        self.error = error
        self.written = written

    def __call__(self, input_filename, input_type, output_filename, output_type, **options):
        self.calls.append((input_filename, input_type, output_filename, output_type, options))
        if self.error is not None:
            raise self.error
        return self.written


def install_fake_render(monkeypatch, part=None, sketch=None, resolve_viewport=None):
    part = part if part is not None else FakeRenderer()
    sketch = sketch if sketch is not None else FakeRenderer()
    if resolve_viewport is None:

        def resolve_viewport(view, origin, up, turn=None):
            return {"viewport_origin": [0, -100, 0], "viewport_up": [0, 0, 1]} if view else {}

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.adhoc.render": {"render_cad_file": part, "render_sketch_file": sketch},
            "partcad.render": {"resolve_viewport": resolve_viewport},
            # Mirrors partcad.shape. RENDER_EXTENSION_MAPPING is the set of
            # built-in projections, which is what the output type is inferred
            # from -- a part or sketch type never names one.
            "partcad.shape": {
                "PART_EXTENSION_MAPPING": {"step": "step", "stl": "stl", "scad": "scad"},
                "SKETCH_EXTENSION_MAPPING": {"svg": "svg", "dxf": "dxf"},
                "RENDER_EXTENSION_MAPPING": {"svg": "svg", "png": "png", "jpeg": "jpg", "dxf": "dxf"},
            },
        },
    )
    return part, sketch


def test_adhoc_render_renders_a_part_and_reports_progress(monkeypatch, tmp_path):
    part, sketch = install_fake_render(monkeypatch)
    session, _ = make_session()
    source, target = tmp_path / "bracket.step", tmp_path / "bracket.png"

    operations.adhoc_render(
        session,
        {
            "kind": "part",
            "input_filename": str(source),
            "output_filename": str(target),
            "view": "front",
        },
    )

    assert part.calls == [
        (str(source), "step", str(target), "png", {"viewport_origin": [0, -100, 0], "viewport_up": [0, 0, 1]})
    ]
    assert sketch.calls == []
    assert session.partcad.logging.messages("info") == [
        "Rendering %s (step) to %s..." % (source, target),
        "Render complete: %s" % target,
    ]


def test_adhoc_render_without_a_viewport_passes_none(monkeypatch, tmp_path):
    """A plain `pc adhoc render` leaves the implementation's own default alone."""
    part, _ = install_fake_render(monkeypatch)
    session, _ = make_session()

    operations.adhoc_render(
        session,
        {
            "kind": "part",
            "input_filename": str(tmp_path / "bracket.step"),
            "output_filename": str(tmp_path / "bracket.png"),
        },
    )

    assert part.calls[0][4] == {}


def test_adhoc_render_leaves_naming_the_output_to_the_render(monkeypatch, tmp_path):
    """With no output file named, the render names it -- in the input's directory unless one is given.

    The render is what knows the extension: 'jpeg' is the format's name but
    '.jpg' is the file's, and a file type a package implements says its own.
    """
    part, _ = install_fake_render(monkeypatch, part=FakeRenderer(written=str(tmp_path / "bracket.jpg")))
    session, _ = make_session()
    source = tmp_path / "bracket.step"

    operations.adhoc_render(
        session,
        {"kind": "part", "input_filename": str(source), "output_filename": None, "output_type": "jpeg"},
    )

    assert part.calls[0][2:4] == (None, "jpeg")
    assert part.calls[0][4]["output_dir"] == str(tmp_path)
    assert session.partcad.logging.messages("info")[-1] == "Render complete: %s" % (tmp_path / "bracket.jpg")


def test_adhoc_render_infers_jpeg_from_either_spelling(monkeypatch, tmp_path):
    """A file already named '.jpeg' is as clearly a JPEG as one named '.jpg'."""
    part, _ = install_fake_render(monkeypatch)
    session, _ = make_session()

    for name in ("a.jpg", "b.jpeg"):
        operations.adhoc_render(
            session,
            {
                "kind": "part",
                "input_filename": str(tmp_path / "bracket.step"),
                "output_filename": str(tmp_path / name),
            },
        )

    assert [call[3] for call in part.calls] == ["jpeg", "jpeg"]


def test_adhoc_render_reports_an_output_type_it_cannot_infer(monkeypatch, tmp_path):
    """A part type is not a projection: '.stl' names nothing this can write."""
    part, sketch = install_fake_render(monkeypatch)
    session, _ = make_session()

    operations.adhoc_render(
        session,
        {
            "kind": "part",
            "input_filename": str(tmp_path / "bracket.step"),
            "output_filename": str(tmp_path / "bracket.stl"),
        },
    )

    assert session.partcad.logging.messages("error") == [
        "Cannot infer the projection to render. Please specify --output explicitly."
    ]
    assert part.calls == [] and sketch.calls == []


def test_adhoc_render_refuses_a_kind_it_cannot_render(monkeypatch, tmp_path):
    """An assembly is exactly what an ad-hoc render has no package for.

    The CLI offers 'part' and 'sketch' as two subcommands and nothing else, so
    this can only arrive from a client speaking the protocol directly -- and
    answering it with a sketch of the file would be answering a different
    question than the one asked.
    """
    part, sketch = install_fake_render(monkeypatch)
    session, _ = make_session()

    with pytest.raises(operations.JsonRpcError) as excinfo:
        operations.adhoc_render(
            session,
            {
                "kind": "assembly",
                "input_filename": str(tmp_path / "robot.svg"),
                "output_filename": str(tmp_path / "robot.png"),
            },
        )

    assert excinfo.value.code == operations.USAGE_ERROR
    assert "part, sketch" in str(excinfo.value)
    assert part.calls == [] and sketch.calls == []


def test_adhoc_render_refuses_a_projection_it_does_not_write(monkeypatch, tmp_path):
    """Named outright rather than inferred, and with no output file to name it.

    Without the check this reaches the extension lookup that derives the
    default output path, where an unknown type is a KeyError -- a bad request
    reported as an internal failure.
    """
    part, sketch = install_fake_render(monkeypatch)
    session, _ = make_session()

    with pytest.raises(operations.JsonRpcError) as excinfo:
        operations.adhoc_render(
            session,
            {
                "kind": "part",
                "input_filename": str(tmp_path / "bracket.step"),
                "output_type": "tiff",
            },
        )

    assert excinfo.value.code == operations.USAGE_ERROR
    assert "tiff" in str(excinfo.value)
    assert part.calls == [] and sketch.calls == []


def _flag(value):
    """'output.as_flag', for the fakes: a boolean, or a boolean's name."""
    if isinstance(value, bool):
        return value
    if str(value).lower() in ("true", "false"):
        return str(value).lower() == "true"
    raise ValueError("'reproducible' has to be true or false, not %r" % (value,))


def _with_output(session):
    session.partcad.output = types.SimpleNamespace(REPRODUCIBLE_KEY="reproducible", CREDIT_KEY="credit", as_flag=_flag)
    return session


def adhoc_request(tmp_path, **extra):
    return {
        "kind": "part",
        "input_filename": str(tmp_path / "bracket.py"),
        "input_type": "build123d",
        "output_filename": str(tmp_path / "bracket.svg"),
        **extra,
    }


@pytest.mark.parametrize("given, sent", [(True, True), (False, False), ("false", False)])
def test_adhoc_render_hands_reproducible_to_the_projection(monkeypatch, tmp_path, given, sent):
    """'--reproducible' is the file type's 'reproducible', for one run: "false" from a client is false."""
    part, _ = install_fake_render(monkeypatch)
    session = _with_output(make_session()[0])

    operations.adhoc_render(session, adhoc_request(tmp_path, reproducible=given))

    assert part.calls[0][4] == {"reproducible": sent}


def test_adhoc_render_hands_the_picture_options_to_the_projection(monkeypatch, tmp_path):
    """'--style shaded' and the rest mean to a picture of a bare file what they mean to an object's."""
    part, _ = install_fake_render(monkeypatch)
    session = _with_output(make_session()[0])
    picture = {"style": "shaded", "size": "square", "background": "#102030", "quality": 80}

    operations.adhoc_render(
        session,
        adhoc_request(tmp_path, output_filename=str(tmp_path / "bracket.png"), **picture),
    )

    assert part.calls[0][4] == picture


def test_adhoc_render_refuses_a_reproducible_that_is_not_a_flag(monkeypatch, tmp_path):
    part, _ = install_fake_render(monkeypatch)
    session = _with_output(make_session()[0])

    with pytest.raises(operations.JsonRpcError) as excinfo:
        operations.adhoc_render(session, adhoc_request(tmp_path, reproducible="sometimes"))

    assert excinfo.value.code == operations.USAGE_ERROR
    assert part.calls == []


@pytest.mark.parametrize("params", [["depth=12", "label=M4"], {"depth": "12", "label": "M4"}])
def test_adhoc_render_hands_the_values_to_the_input(monkeypatch, tmp_path, params):
    """Either shape a client sends them in: what the throwaway package declares them from."""
    part, _ = install_fake_render(monkeypatch)
    session, _ = make_session()

    operations.adhoc_render(session, adhoc_request(tmp_path, params=params))

    assert part.calls[0][4] == {"parameters": {"depth": "12", "label": "M4"}}


def test_adhoc_render_takes_a_file_type_the_options_package_declares(monkeypatch, tmp_path):
    """Not one of the built-in projections, and still not refused: the render checks it once the package is read."""
    part, _ = install_fake_render(monkeypatch)
    session, _ = make_session()

    operations.adhoc_render(
        session, adhoc_request(tmp_path, output_type="svg-thin", options_package=str(tmp_path / "opts"))
    )

    assert part.calls[0][3] == "svg-thin"
    assert part.calls[0][4] == {"options_package": str(tmp_path / "opts")}


def test_adhoc_render_writes_into_the_directory_it_is_given(monkeypatch, tmp_path):
    part, _ = install_fake_render(monkeypatch)
    session, _ = make_session()
    out = tmp_path / "out"

    operations.adhoc_render(
        session, adhoc_request(tmp_path, output_filename=None, output_dir=str(out), output_type="svg")
    )

    assert part.calls[0][2] is None
    assert part.calls[0][4] == {"output_dir": str(out)}


def test_adhoc_render_refuses_an_output_file_and_a_directory_both(monkeypatch, tmp_path):
    part, _ = install_fake_render(monkeypatch)
    session, _ = make_session()

    with pytest.raises(operations.JsonRpcError) as excinfo:
        operations.adhoc_render(session, adhoc_request(tmp_path, output_dir=str(tmp_path)))

    assert excinfo.value.code == operations.USAGE_ERROR
    assert part.calls == []


def test_adhoc_render_reports_what_the_render_refused_as_a_usage_error(monkeypatch, tmp_path):
    """A package it cannot reach, or a file type the package does not declare: nothing was attempted."""
    refusal = ValueError("No 'nosuch' file type is declared by /opts. It declares: svg-thin")
    install_fake_render(monkeypatch, part=FakeRenderer(error=refusal))
    session, _ = make_session()

    with pytest.raises(operations.JsonRpcError) as excinfo:
        operations.adhoc_render(session, adhoc_request(tmp_path, output_type="nosuch", options_package="/opts"))

    assert excinfo.value.code == operations.USAGE_ERROR
    assert "No 'nosuch' file type is declared" in str(excinfo.value)


def test_adhoc_render_refuses_a_viewport_it_cannot_make_sense_of(monkeypatch, tmp_path):
    """Nothing is rendered, rather than something aimed somewhere else."""

    def _refuse(view, origin, up, turn=None):
        raise ValueError("Unknown view 'isometric'. Known views: front, back")

    part, _ = install_fake_render(monkeypatch, resolve_viewport=_refuse)
    session, _ = make_session()

    with pytest.raises(operations.JsonRpcError) as excinfo:
        operations.adhoc_render(
            session,
            {
                "kind": "part",
                "input_filename": str(tmp_path / "bracket.step"),
                "output_filename": str(tmp_path / "bracket.png"),
                "view": "isometric",
            },
        )

    assert excinfo.value.code == operations.USAGE_ERROR
    assert part.calls == []


def test_adhoc_render_reports_a_failed_render(monkeypatch, tmp_path):
    install_fake_render(monkeypatch, part=FakeRenderer(error=RuntimeError("shape is empty")))
    session, _ = make_session()

    result = operations.adhoc_render(
        session,
        {
            "kind": "part",
            "input_filename": str(tmp_path / "bracket.step"),
            "output_filename": str(tmp_path / "bracket.png"),
        },
    )

    assert result is None
    log = session.partcad.logging
    assert log.messages("error") == ["Failed to render: shape is empty"]
    assert not any(m.startswith("Render complete") for m in log.messages("info"))


# ---- requirements.check ------------------------------------------------------
#
# The method behind the IDE's Requirements tab. What a requirement means and
# whether the model meets it is 'partcad.requirements', tested beside it; what is
# pinned here is which object is asked, whether the model is, and what a refusal
# reads as.


# The kinds of requirement and the section each is in, as 'requirements_edit.KINDS' has them.
_REQUIREMENT_KINDS = {
    "feature": "features",
    "param": "parameters",
    "port": "ports",
    "interface": "interfaces",
    "physics": "physics",
    "match": "match",
    "price": "price",
    "has": "has",
}


def _requirements_session(monkeypatch, kind="part", name="plate", physics=(), match=()):
    """A session whose 'partcad.requirements' records what it is asked, declaring the physics and match requirements
    given.
    """
    asked = []

    class Report:
        def __init__(self, shape, verify):
            self.shape = shape
            self.verify = verify
            # What 'qual.basic.requirements.verdict_of' reads: nothing required.
            self.checks = []
            self.failed = []
            self.ensured = {}
            self.complete = verify

        def to_dict(self):
            return {"object": "//:%s" % self.shape.name, "verified": self.verify}

    async def check_async(ctx, shape, verify=True, run=True, only=None):
        asked.append((shape, verify))
        return Report(shape, verify)

    def of_shape(shape):
        """A declaration with the physics and match requirements the session was set up with."""
        return types.SimpleNamespace(
            physics=list(physics),
            match=[types.SimpleNamespace(reference=reference) for reference in match],
        )

    async def matched_object_async(ctx, shape, reference):
        """The part or assembly a reference names among the session's shapes."""
        package, name = FakeUtils.resolve_resource_path(shape.project_name, reference)
        for kind in ("part", "assembly"):
            found = ctx.shapes.get((kind, "%s:%s" % (package, name)))
            if found is not None:
                return found, None
        return None, "there is no object"

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.qual.receipt": fake_receipt_module(),
            "partcad.qual.basic.requirements": {
                "NAME": "requirements",
                "verdict_of": lambda report: "not-applicable" if not report.checks else "passed",
            },
            "partcad.requirements": {
                "check_async": check_async,
                "of_shape": of_shape,
                "matched_object_async": matched_object_async,
                # The parameters a form for a parameter requirement offers.
                "declared_parameters": lambda obj: dict((getattr(obj, "config", None) or {}).get("parameters") or {}),
                # What a kind of object may require ('REQUIRED_OF'): every section, here.
                "required_of": lambda kind: types.SimpleNamespace(sections=tuple(_REQUIREMENT_KINDS.values())),
                "physics_fields_of": lambda kind: {},
                "has_names_of": lambda kind: [],
                "DIMENSIONS": "dimensions",
            },
            # What the answer says besides the report: the section as written,
            # and whether 'requirements.add' could change it.
            "partcad.requirements_edit": {
                "section_as_data": lambda section: section,
                "structured": lambda section: section,
                "physics_fields": lambda: {},
                "has_names": lambda: [],
                "offered_names": lambda package, config, name: {},
                "KINDS": _REQUIREMENT_KINDS,
            },
            "partcad.scenario_conditions": {"fields": lambda: {}},
            "partcad.shape_config": {"final_config": lambda obj: getattr(obj, "config", None) or {}},
            "partcad.reference": {"REFERENCE_TYPES": frozenset({"alias", "enrich", "compound"})},
            "partcad.project": {"OBJECT_KIND_SECTIONS": {"part": "parts", "assembly": "assemblies"}},
        },
    )
    session, _ = make_session()
    shape = FakeObject(name, project_name="//")
    session.partcad_ctx.shapes[(kind, "//:" + name)] = shape
    return session, shape, asked


def test_requirements_check_reads_the_declaration_unless_asked_to_verify(monkeypatch):
    session, plate, asked = _requirements_session(monkeypatch)
    RECEIPTS_WRITTEN.clear()

    declared = operations.requirements_check(session, {"package": "//", "object": "plate", "kind": "part"})
    verified = operations.requirements_check(
        session, {"package": "//", "object": "plate", "kind": "part", "verify": True}
    )

    assert asked == [(plate, False), (plate, True)]
    # Only a check that verified anything is a verdict, and it is recorded as the 'requirements' test's.
    assert [recorder.noted for recorder in RECEIPTS_WRITTEN] == [
        [("record", (plate, "requirements", "not-applicable"))]
    ]
    assert {key: declared[key] for key in ("object", "verified")} == {"object": "//:plate", "verified": False}
    assert {key: verified[key] for key in ("object", "verified")} == {"object": "//:plate", "verified": True}
    # And what is written, which the fake package does not declare, so that it cannot be changed either.
    assert declared["section"] is None
    assert declared["editable"].startswith("it is not declared in its package")


@pytest.mark.parametrize("kind", ["assembly", "scene", "sketch"])
def test_requirements_check_asks_the_kind_it_was_told(monkeypatch, kind):
    session, shape, asked = _requirements_session(monkeypatch, kind=kind, name="thing")

    operations.requirements_check(session, {"package": "//", "object": "thing", "kind": kind, "verify": True})

    assert asked == [(shape, True)]
    assert session.partcad_ctx.requested[-1][:2] == (kind, "//:thing")


def test_requirements_check_builds_an_assembly_s_sub_assemblies_first_to_weigh_it(monkeypatch):
    """Phase one of an assembly build: what it weighs is worked out from the tree it is built as."""
    session, _, asked = _requirements_session(monkeypatch, kind="assembly", name="robot", physics=["mass"])
    _assembly_with(session, "//:robot", uncached=[("//", "arm")])

    with pytest.raises(JsonRpcError) as caught:
        operations.requirements_check(session, {"package": "//", "object": "robot", "kind": "assembly", "verify": True})

    assert [entry["name"] for entry in _retry_error(caught)] == ["arm"]
    assert asked == []


def test_requirements_check_builds_nothing_it_does_not_need(monkeypatch):
    """No physics required, or nothing verified: the ports are read off a tree that needs no build."""
    session, _, asked = _requirements_session(monkeypatch, kind="assembly", name="robot")
    robot = _assembly_with(session, "//:robot", uncached=[("//", "arm")])
    operations.requirements_check(session, {"package": "//", "object": "robot", "kind": "assembly", "verify": True})

    session, _, asked_declared = _requirements_session(monkeypatch, kind="assembly", name="robot", physics=["mass"])
    _assembly_with(session, "//:robot", uncached=[("//", "arm")])
    operations.requirements_check(session, {"package": "//", "object": "robot", "kind": "assembly"})

    assert [verify for _, verify in asked] == [True]
    assert asked[0][0] is robot
    assert [verify for _, verify in asked_declared] == [False]


def test_requirements_check_builds_an_assembly_a_match_names_first_to_weigh_it(monkeypatch):
    """A 'match:' requirement weighs the other object too, so an assembly named there is staged as well."""
    session, _, asked = _requirements_session(monkeypatch, name="bracket", match=[":frame", ":frame"])
    _assembly_with(session, "//:frame", uncached=[("//", "rail")])

    with pytest.raises(JsonRpcError) as caught:
        operations.requirements_check(session, {"package": "//", "object": "bracket", "kind": "part", "verify": True})

    assert [entry["name"] for entry in _retry_error(caught)] == ["rail"]
    assert asked == []


def test_requirements_check_reports_a_match_whose_object_cannot_be_looked_up_rather_than_failing(monkeypatch):
    """Staging is an optimisation: a lookup that raises is left to the check, which reports it as one failure."""
    session, bracket, asked = _requirements_session(monkeypatch, name="bracket", match=[":frame"])

    async def broken(ctx, shape, reference):
        raise RuntimeError("the repository did not answer")

    monkeypatch.setattr(sys.modules["partcad.requirements"], "matched_object_async", broken)

    report = operations.requirements_check(
        session, {"package": "//", "object": "bracket", "kind": "part", "verify": True}
    )

    assert {key: report[key] for key in ("object", "verified")} == {"object": "//:bracket", "verified": True}
    assert asked == [(bracket, True)]


def test_requirements_check_refuses_what_declares_none(monkeypatch):
    session, _, asked = _requirements_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.requirements_check(session, {"package": "//", "object": "m3", "kind": "interface"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "'interface'" in str(caught.value)
    assert asked == []


def test_requirements_check_names_what_it_could_not_find(monkeypatch):
    session, _, asked = _requirements_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.requirements_check(session, {"package": "//", "object": "ghost", "kind": "assembly"})

    assert "Assembly //:ghost is not found" in str(caught.value)
    assert asked == []


# ---- test.report -------------------------------------------------------------
#
# The method behind the IDE's Test tab. What each check decides is the checks'
# own, tested beside them, and how what they say becomes a report is
# 'partcad.qual.report', tested beside it; what is pinned here is which object
# is asked, whether anything is run, and what a refusal reads as.


def _report_session(monkeypatch, kind="part", name="plate"):
    asked = []

    async def run_async(ctx, shape, verify=True, subtypes=None):
        asked.append((shape, verify))
        return ["results of %s" % shape.name]

    def to_dict(object_name, kind, results, verified, subtypes=None):
        return {"object": object_name, "kind": kind, "tests": results, "verified": verified}

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.qual.report": {"run_async": run_async, "to_dict": to_dict},
            "partcad.qual.receipt": fake_receipt_module(),
        },
    )
    session, _ = make_session()
    shape = FakeObject(name, project_name="//")
    session.partcad_ctx.shapes[(kind, "//:" + name)] = shape
    return session, shape, asked


def test_test_report_lists_the_checks_unless_asked_to_run_them(monkeypatch):
    session, plate, asked = _report_session(monkeypatch)

    listed = operations.qual_report(session, {"package": "//", "object": "plate", "kind": "part"})
    run = operations.qual_report(session, {"package": "//", "object": "plate", "kind": "part", "verify": True})

    assert asked == [(plate, False), (plate, True)]
    assert listed == {"object": "//:plate", "kind": "part", "tests": ["results of plate"], "verified": False}
    assert run["verified"] is True


@pytest.mark.parametrize("kind", ["assembly", "scene", "sketch", "interface"])
def test_test_report_asks_the_kind_it_was_told(monkeypatch, kind):
    session, shape, asked = _report_session(monkeypatch, kind=kind, name="thing")

    operations.qual_report(session, {"package": "//", "object": "thing", "kind": kind})

    assert asked == [(shape, False)]
    assert session.partcad_ctx.requested[-1][:2] == (kind, "//:thing")


def test_test_report_builds_an_assembly_s_sub_assemblies_first_when_it_runs_the_checks(monkeypatch):
    """The checks build the assembly, so phase one comes first, as for every request that ends in one."""
    session, _, asked = _report_session(monkeypatch, kind="assembly", name="robot")
    _assembly_with(session, "//:robot", uncached=[("//", "arm")])

    operations.qual_report(session, {"package": "//", "object": "robot", "kind": "assembly"})
    assert [verify for _, verify in asked] == [False]

    with pytest.raises(JsonRpcError) as caught:
        operations.qual_report(session, {"package": "//", "object": "robot", "kind": "assembly", "verify": True})
    assert [entry["name"] for entry in _retry_error(caught)] == ["arm"]
    assert [verify for _, verify in asked] == [False]


def test_test_report_refuses_what_pc_test_does_not_test(monkeypatch):
    session, _, asked = _report_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.qual_report(session, {"package": "//", "object": "box", "kind": "package"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "'package'" in str(caught.value)
    assert asked == []


def test_test_report_names_what_it_could_not_find(monkeypatch):
    session, _, asked = _report_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.qual_report(session, {"package": "//", "object": "missing", "kind": "part"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "//:missing" in str(caught.value)
    assert asked == []


# ---- cae.analyze / cae.list / cae.defaults ---------------------------------
#
# The methods behind `pc cae <analysis>` and the IDE's analysis tabs. What is
# pinned here is the operation glue: which shape is asked, which of its
# scenarios, what a refusal reads as, and the things a client gets that the
# analysis itself does not produce -- the inlined bytes a webview needs, and the
# printed report a terminal shows. Nothing here runs a solver: how a scenario is
# read is the real 'partcad.cae', which imports nothing heavy.


class FakeSandboxUnavailable(Exception):
    """Stands in for 'partcad.runtime.SandboxUnavailable'."""


class FakeCae:
    """The subset of ``partcad.cae`` these operations reach for: the real readers, a fake report."""

    from partcad import cae as _real

    ANALYSES = _real.ANALYSES
    FEA = "fea"
    CFD = "cfd"
    WARPAGE = "warpage"
    CaeConfigError = _real.CaeConfigError
    CaeFailed = _real.CaeFailed
    NO_RUNTIME_REMEDY = _real.NO_RUNTIME_REMEDY
    of_shape = staticmethod(_real.of_shape)
    choose = staticmethod(_real.choose)
    titled = staticmethod(_real.titled)
    dysfunction_report = staticmethod(_real.dysfunction_report)
    client_model_async = staticmethod(_real.client_model_async)
    VALIDATION = _real.VALIDATION
    MEASUREMENTS_KEY = _real.MEASUREMENTS_KEY
    MEASUREMENTS = _real.MEASUREMENTS
    judge = staticmethod(_real.judge)
    validation_finding = staticmethod(_real.validation_finding)
    validation_report = staticmethod(_real.validation_report)
    cae_remesh = _real.cae_remesh

    @staticmethod
    def findings_report(path, analysis, findings, scenario=None, validated=False, unreported=0):
        return "%s %s%s: %d finding(s)" % (path, analysis, "" if scenario is None else " " + scenario, len(findings))


# What the fixture part declares unless a test says otherwise: one scenario of
# FEA and one of CFD, in the unnamed form a section had before scenarios.
UNNAMED = {"fea": {"fix": ["m3"]}, "cfd": {"load": {"inlet": "1 N"}}}


class FakeAnalysablePart(FakeObject):
    """A part that answers `analyze_async` with whatever a test decided, per scenario if it likes."""

    def __init__(self, name, result=None, error=None, config=None, results=None, errors=None):
        super().__init__(name, config=copy.deepcopy(config if config is not None else UNNAMED))
        self.project_name = "//"
        self.result = result if result is not None else {"findings": [], "filepath": "/w/bracket.fea.glb"}
        self.results = results or {}
        self.error = error
        self.errors = errors or {}
        self.calls = []

    async def analyze_async(self, ctx, analysis, implementation=None, output_dir=None, scenario=None, **kwargs):
        self.calls.append(
            {
                "analysis": analysis,
                "implementation": implementation,
                "output_dir": output_dir,
                "scenario": scenario,
                **kwargs,
            }
        )
        error = self.errors.get(scenario, self.error)
        if error is not None:
            raise error
        return dict(self.results.get(scenario, self.result))


def make_cae_session(part=None):
    """A session whose `//` package holds one analysable part called `bracket`."""
    session, seen = make_session()
    session.partcad.cae = FakeCae()
    session.partcad.runtime = types.SimpleNamespace(SandboxUnavailable=FakeSandboxUnavailable)
    session.partcad_ctx.user_config.cae_implementation = lambda analysis: "//pub/feature/cae/calculix:" + analysis
    session.partcad.user_config.cae_implementation = session.partcad_ctx.user_config.cae_implementation
    part = part if part is not None else FakeAnalysablePart("bracket")
    session.partcad_ctx.projects["//"].add("parts", part)
    session.partcad_ctx.shapes[("part", "//:bracket")] = part
    return session, part


# Two scenarios of one analysis, which is what most of what follows is about.
TWO = {
    "fea": {
        "loaded": {"desc": "A full shelf", "feature": "shelf", "fix": ["m3"], "load": {"hook": "5 kg"}},
        "dropped": {"implementation": "//pkg:fea", "fix": ["m3"]},
    }
}


def test_cae_analyze_runs_the_analysis_it_was_asked_for():
    session, part = make_cae_session()

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    assert result["findings"] == []
    assert result["ok"] is True
    assert (result["total"], result["failed"]) == (1, 0)
    assert part.calls == [{"analysis": "fea", "implementation": None, "output_dir": None, "scenario": "default"}]


def test_cae_analyze_passes_the_per_run_overrides_through():
    session, part = make_cae_session()

    operations.cae_analyze(
        session,
        {
            "package": "//",
            "object": "bracket",
            "analysis": "cfd",
            "implementation": "//pkg:cfd",
            "output_dir": "/w/out",
        },
    )

    assert part.calls == [
        {"analysis": "cfd", "implementation": "//pkg:cfd", "output_dir": "/w/out", "scenario": "default"}
    ]


def test_cae_analyze_runs_every_scenario_one_after_another():
    """'pc cae fea :bracket' is every scenario, as 'pc qual test --simulation' is every simulation."""
    session, part = make_cae_session(
        FakeAnalysablePart(
            "bracket",
            config=TWO,
            results={
                "loaded": {"findings": [{"message": "too thin"}], "filepath": "/w/bracket.fea.loaded.glb"},
                "dropped": {"findings": [], "filepath": "/w/bracket.fea.dropped.glb"},
            },
        )
    )

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    assert [call["scenario"] for call in part.calls] == ["loaded", "dropped"]
    assert [entry["scenario"] for entry in result["analyses"]] == ["loaded", "dropped"]
    assert [entry["filepath"] for entry in result["analyses"]] == [
        "/w/bracket.fea.loaded.glb",
        "/w/bracket.fea.dropped.glb",
    ]
    assert result["analyses"][0]["desc"] == "A full shelf"
    # Every finding, tagged with the scenario it is of: what '--json' prints.
    assert result["findings"] == [{"message": "too thin", "scenario": "loaded"}]
    assert (result["total"], result["failed"], result["ok"]) == (2, 0, False)
    # Several ran, so nothing is promoted to the top for an older client.
    assert "filepath" not in result


def _validated(expression, measurements):
    """What 'Shape.analyze_async' answers for a scenario stating 'validation:', judged by the real rule."""
    from partcad import cae

    return {
        "findings": [],
        "filepath": "/w/bracket.fea.loaded.glb",
        "measurements": measurements,
        "validation": cae.validate("fea", expression, measurements, "//:bracket", "//pkg:fea", "loaded"),
    }


def test_cae_analyze_judges_a_scenario_by_its_validation_and_lists_one_that_does_not_hold():
    """'ok' is each scenario's verdict by the rule 'pc qual test' judges by, so no client works it out itself."""
    held = _validated("peak_von_mises <= 200", {"peak_von_mises": 180.0})
    # A finding of the implementation's own threshold, which a validation that holds does not fail over.
    held["findings"] = [{"message": "The part does not reach the safety factor of 1.50", "limit": "safety_factor"}]
    broken = _validated("peak_von_mises <= 120", {"peak_von_mises": 180.0})
    broken["filepath"] = "/w/bracket.fea.dropped.glb"
    session, part = make_cae_session(
        FakeAnalysablePart("bracket", config=TWO, results={"loaded": held, "dropped": broken})
    )

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    loaded, dropped = result["analyses"]
    assert (loaded["ok"], dropped["ok"]) == (True, False)
    assert loaded["measurements"] == {"peak_von_mises": 180.0}
    assert loaded["validation"]["holds"] is True
    # The one that does not hold is among the findings, where '--json' and the IDE's tab look.
    assert dropped["findings"] == [
        {
            "severity": "error",
            "message": "The 'validation' does not hold: peak_von_mises <= 120",
            "where": "validation",
        }
    ]
    assert [finding["scenario"] for finding in result["findings"]] == ["loaded", "dropped"]
    assert (result["total"], result["failed"], result["ok"]) == (2, 0, False)


def test_cae_analyze_passes_a_validation_that_holds_over_the_implementation_s_findings():
    held = _validated("peak_von_mises <= 200", {"peak_von_mises": 180.0})
    held["findings"] = [{"message": "The part does not reach the safety factor of 1.50", "limit": "safety_factor"}]
    session, part = make_cae_session(FakeAnalysablePart("bracket", config=TWO, results={"dropped": held}))

    result = operations.cae_analyze(
        session, {"package": "//", "object": "bracket", "analysis": "fea", "scenario": "dropped"}
    )

    assert result["ok"] is True
    # Said, and not the verdict: what '--json' prints, with the exit status 0.
    assert [finding["message"] for finding in result["findings"]] == [
        "The part does not reach the safety factor of 1.50"
    ]
    # The one it ran is where a client written before scenarios looks for it.
    assert result["validation"]["holds"] is True
    assert result["measurements"] == {"peak_von_mises": 180.0}


def test_cae_analyze_answers_with_the_rows_the_numbers_are_shown_in():
    """What the IDE draws above the model as 'Key: value unit': every entry's, and the one it ran at the top."""
    from partcad import cae

    held = _validated("peak_von_mises <= 200", {"peak_von_mises": 180.0})
    held["results"] = cae.results("fea", held["measurements"])
    session, part = make_cae_session(FakeAnalysablePart("bracket", config=TWO, results={"dropped": held}))

    result = operations.cae_analyze(
        session, {"package": "//", "object": "bracket", "analysis": "fea", "scenario": "dropped"}
    )

    (entry,) = result["analyses"]
    assert [(row["label"], row["value"], row["unit"]) for row in entry["results"]] == [
        ("Peak von Mises stress", 180.0, "MPa")
    ]
    assert result["results"] == entry["results"]


def test_cae_analyze_fails_a_validation_that_holds_over_a_finding_that_is_not_a_threshold_s():
    """A port that reached nothing, or a flow that did not settle: numbers no limit can be held against."""
    held = _validated("peak_von_mises <= 200", {"peak_von_mises": 180.0})
    held["findings"] = [{"message": "The flow did not settle in 50 iterations"}]
    session, part = make_cae_session(FakeAnalysablePart("bracket", config=TWO, results={"dropped": held}))

    result = operations.cae_analyze(
        session, {"package": "//", "object": "bracket", "analysis": "fea", "scenario": "dropped"}
    )

    assert result["ok"] is False
    assert result["validation"]["holds"] is True


def test_a_scenario_that_did_not_run_is_not_ok():
    session, part = make_cae_session(
        FakeAnalysablePart("bracket", config=TWO, errors={"loaded": FakeCae.CaeFailed("no solver")})
    )
    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})
    assert [entry["ok"] for entry in result["analyses"]] == [False, True]
    assert result["ok"] is False


def test_cae_analyze_runs_the_scenario_it_is_asked_for():
    """'pc cae fea -f dropped' and the IDE's tab, one scenario at a time."""
    session, part = make_cae_session(FakeAnalysablePart("bracket", config=TWO))

    result = operations.cae_analyze(
        session, {"package": "//", "object": "bracket", "analysis": "fea", "scenario": "dropped"}
    )

    assert [call["scenario"] for call in part.calls] == ["dropped"]
    assert result["scenario"] == "dropped"
    # The one it ran is where a client written before scenarios looks for it.
    assert result["filepath"] == "/w/bracket.fea.glb"
    # And who was asked is the scenario's own choice, when the run made none.
    assert result["analyses"][0]["implementation"] == "//pkg:fea"


def test_a_scenario_the_part_does_not_declare_is_refused_naming_those_it_does():
    session, part = make_cae_session(FakeAnalysablePart("bracket", config=TWO))

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "scenario": "x"})
    assert raised.value.code == operations.USAGE_ERROR
    assert "declares no FEA scenario 'x'. It declares: loaded, dropped" in str(raised.value)
    assert part.calls == []


def test_cae_analyze_refuses_an_analysis_partcad_does_not_run():
    # Naming the ones it does run: the client asked for something, and "no" on
    # its own leaves the reader guessing at the spelling.
    session, _ = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "acoustics"})
    assert "acoustics" in str(raised.value)
    assert "fea, dynamic, thermal, cfd" in str(raised.value)


def test_cae_analyze_says_which_part_it_could_not_find():
    # Only a part is analysed, so a name that is not one is "not found" as a
    # part rather than as an object of some unstated kind.
    session, _ = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(session, {"package": "//", "object": "nope", "analysis": "fea"})
    assert "Part //:nope is not found" in str(raised.value)


def test_a_part_that_declares_nothing_is_told_so():
    session, part = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "thermal"})
    assert raised.value.code == operations.USAGE_ERROR
    assert "//:bracket declares no 'thermal:' section" in str(raised.value)
    assert part.calls == []


def test_a_section_that_cannot_be_read_is_the_answer_rather_than_a_crash():
    # What the command prints, verbatim: a part whose section is not a map of
    # scenarios has asked nothing that can be run.
    session, _ = make_cae_session(FakeAnalysablePart("bracket", config={"fea": "nonsense"}))

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})
    assert raised.value.code == operations.USAGE_ERROR
    assert "'fea:' is not a map of scenario names" in str(raised.value)


def test_a_malformed_scenario_is_its_own_entry_and_the_rest_still_run():
    # What the IDE prints in the scenario's tab, verbatim, and what the log
    # says: one scenario's mistake does not cost the others their answers.
    session, part = make_cae_session(
        FakeAnalysablePart(
            "bracket",
            config=TWO,
            errors={"loaded": FakeCae.CaeConfigError("'fea: loaded:' declares neither 'fix:' nor 'load:'")},
        )
    )

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    assert [call["scenario"] for call in part.calls] == ["loaded", "dropped"]
    loaded, dropped = result["analyses"]
    assert loaded["error"] == "'fea: loaded:' declares neither 'fix:' nor 'load:'"
    assert dropped["error"] is None
    assert (result["total"], result["failed"], result["ok"]) == (2, 1, False)
    assert "'fea: loaded:' declares neither 'fix:' nor 'load:'" in session.partcad.logging.messages("error")


def test_an_implementation_that_did_not_deliver_is_reported_as_it_said():
    report = "//:bracket: FEA 'dropped' could not be run by //pkg:fea\n\tno ccx"
    session, _ = make_cae_session(
        FakeAnalysablePart("bracket", config=TWO, errors={"dropped": FakeCae.CaeFailed(report)})
    )

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    assert result["analyses"][1]["error"] == report
    assert report in session.partcad.logging.messages("error")


def test_no_sandbox_is_reported_with_both_remedies():
    session, _ = make_cae_session(
        FakeAnalysablePart("bracket", config=TWO, errors={"dropped": FakeSandboxUnavailable("no docker")})
    )

    result = operations.cae_analyze(
        session, {"package": "//", "object": "bracket", "analysis": "fea", "scenario": "dropped"}
    )

    error = result["analyses"][0]["error"]
    assert error.startswith("//:bracket: FEA 'dropped' could not be run by //pkg:fea")
    assert FakeCae.NO_RUNTIME_REMEDY in error


def test_an_implementation_that_does_not_resolve_is_that_scenario_s_error():
    session, _ = make_cae_session(
        FakeAnalysablePart("bracket", config=TWO, errors={"loaded": Exception("//nowhere is not found")})
    )

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    assert result["analyses"][0]["error"] == (
        "//:bracket: the FEA 'loaded' implementation could not be resolved: //nowhere is not found"
    )
    assert result["analyses"][1]["error"] is None


def test_inline_hands_the_model_back_as_bytes(tmp_path, in_process_drawing):
    # A webview has no file system in reach, so a model it cannot be handed is a
    # model it cannot draw.
    model = tmp_path / "bracket.fea.glb"
    model.write_bytes(b"glTF-ish")
    session, _ = make_cae_session(FakeAnalysablePart("bracket", result={"findings": [], "filepath": str(model)}))
    session.partcad.records = _records()

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "inline": True})

    # Handed out from the file the drawing process wrote, never read by the
    # daemon (review N1): an attachment, read here as a client in this process
    # reads one.
    assert isinstance(result["analyses"][0]["content"], framing.FileAttachment)
    assert framing.as_bytes(result["analyses"][0]["content"]) == b"glTF-ish"
    # The one object at both places, so that a client reading attachments is
    # sent the model once; one that reads none gets the base64 twice, as before.
    assert result["content"] is result["analyses"][0]["content"]
    stream = io.BytesIO()
    framing.write_message(stream, result, attachments=True)
    header = stream.getvalue().split(b"\r\n\r\n", 1)[0]
    assert b"Attachment-Lengths: 8\r\n" in header + b"\r\n"
    stream.seek(0)
    assert framing.read_message(stream)["content"] == b"glTF-ish"
    stream = io.BytesIO()
    framing.write_message(stream, result)
    legacy = json.loads(stream.getvalue().split(b"\r\n\r\n", 1)[1])
    assert legacy["content"] == legacy["analyses"][0]["content"] == base64.b64encode(b"glTF-ish").decode()


def test_a_worker_hands_the_model_back_and_leaves_no_file(tmp_path, in_process_drawing):
    """Behind a server an inline analysis is a viewer's, so nothing of it is written beside the package.

    Its answer names no file either, the one kept to cut sections from included, and that one is still found: the
    directory made for one answer is no part of what was asked.
    """
    from partcad_utils.server_policy import ServerPolicy

    class Writes(FakeAnalysablePart):
        async def analyze_async(self, ctx, analysis, output_dir=None, **kwargs):
            answer = await super().analyze_async(ctx, analysis, output_dir=output_dir, **kwargs)
            path = os.path.join(str(output_dir), "bracket.fea.glb")
            with open(path, "wb") as f:
                f.write(b"glTF-ish")
            return {**answer, "filepath": path}

    session, part = make_cae_session(Writes("bracket"))
    session.partcad.records = _records()
    session.policy = ServerPolicy(str(tmp_path))

    asked = {"package": "//", "object": "bracket", "analysis": "fea", "inline": True}
    result = operations.cae_analyze(session, asked)

    assert framing.as_bytes(result["content"]) == b"glTF-ish"
    assert result["filepath"] is None and result["analyses"][0]["filepath"] is None
    assert not os.path.exists(part.calls[0]["output_dir"])
    assert os.listdir(tmp_path) == []
    ((kept, _model),) = session.cae_results.values()
    assert kept["filepath"] is None
    operations.cae_analyze(session, asked)
    assert len(session.cae_results) == 1


def _cube_result(volume=True):
    """A result of a 10 mm cube as 'cae_support' writes one: with its volume, cut solid, or without, cut hollow."""
    import itertools

    import partcad as pc

    wrappers = os.path.join(os.path.dirname(pc.__file__), "wrappers")
    if wrappers not in sys.path:
        sys.path.append(wrappers)
    import cae_support

    points = [((i - 1) * 0.005, (j - 1) * 0.005, (k - 1) * 0.005) for i, j, k in itertools.product(range(3), repeat=3)]
    at = {p: n for n, p in enumerate(itertools.product(range(3), repeat=3))}
    cells = [
        [at[i, j, k], at[i + 1, j, k], at[i + 1, j + 1, k], at[i, j + 1, k]]
        + [at[i, j, k + 1], at[i + 1, j, k + 1], at[i + 1, j + 1, k + 1], at[i, j + 1, k + 1]]
        for i, j, k in itertools.product(range(2), repeat=3)
    ]
    values = [1000.0 * (x + y + z) for x, y, z in points]
    surface = cae_support.outer_triangles(cells, 8)
    return cae_support.glb_bytes(points, surface if volume else list(surface), values)


def _records():
    from partcad import records

    return records


@pytest.fixture
def in_process_drawing(monkeypatch):
    """The drawing process a model a client is sent is made by ('result_prepare.py'), run here: what it was asked.

    In place of 'partcad.cae.prepare_result_async', which runs it in the
    sandbox; the request is the one it builds, and the answer is held as the
    daemon holds every drawing process's ('cae.held_prepared'). The daemon
    reads nothing of the model: it hands out the file this writes.
    """
    import partcad as pc

    for directory in ("wrappers", os.path.join("builtin", "render")):
        directory = os.path.join(os.path.dirname(pc.__file__), directory)
        if directory not in sys.path:
            sys.path.append(directory)
    import result_prepare

    asked = []

    async def prepare(ctx, shape, operation, source, path, **wanted):
        request = {key: value for key, value in wanted.items() if value is not None}
        request["prepare"] = operation
        request["model" if operation == "client" else "result"] = str(source)
        asked.append(request)
        return pc.cae.held_prepared({"success": True, "prepared": result_prepare._process(str(path), request)})

    monkeypatch.setattr(pc.cae, "prepare_result_async", prepare)
    return asked


@pytest.fixture
def no_cuts_kept(in_process_drawing):
    """A test that cuts has its cuts made by the drawing process, here: what each was asked."""
    return in_process_drawing


def _cut_session(tmp_path, data):
    model = tmp_path / "bracket.fea.glb"
    model.write_bytes(data)
    part = FakeAnalysablePart("bracket", result={"findings": [], "filepath": str(model), "extension": "glb"})
    session, _ = make_cae_session(part)
    session.partcad.records = _records()
    return session, model


def _content(entry):
    """The model an entry hands out, as a client reads it: an attachment read whole, or None."""
    content = entry.get("content")
    return None if content is None else framing.as_bytes(content)


def test_inline_sends_a_whole_result_without_the_volume_it_keeps(tmp_path, no_cuts_kept):
    # The volume is what a section is cut from, on the daemon; a client drawing
    # the whole result has no use for it, and it is most of the file.
    data = _cube_result()
    session, model = _cut_session(tmp_path, data)

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "inline": True})

    entry = result["analyses"][0]
    assert entry["sectionable"] is True
    assert entry["solid"] is True
    assert len(_content(entry)) < len(data)
    assert b'"volume"' not in _content(entry)
    assert "section" not in entry
    # The file 'pc cae' names keeps it.
    assert model.read_bytes() == data


def test_a_section_sends_the_result_cut_to_it(tmp_path, no_cuts_kept):
    session, model = _cut_session(tmp_path, _cube_result())

    result = operations.cae_analyze(
        session,
        {"package": "//", "object": "bracket", "analysis": "fea", "inline": True, "section": {"x": [-2, 3], "y": None}},
    )

    entry = result["analyses"][0]
    # Normalized, as every other section is: floats, and only the axes that cut.
    assert entry["section"] == {"x": [-2.0, 3.0]}
    assert entry["sectionable"] is True
    assert entry["solid"] is True
    assert b'"section":{"x":[-2.0,3.0]}' in _content(entry)
    assert result["section"] == entry["section"]
    assert "section_error" not in entry


def test_a_section_is_cut_by_the_drawing_process_from_the_model_held_and_nothing_is_kept_but_its_path(
    tmp_path, no_cuts_kept
):
    """N1: the cut is made where the model is read - a drawing process - from a copy the session holds by its path;
    no model and no cut is in the daemon's memory."""
    session, model = _cut_session(tmp_path, _cube_result())
    params = {"package": "//", "object": "bracket", "analysis": "fea", "inline": True, "section": {"z": [0, 4]}}

    first = operations.cae_analyze(session, params)
    again = operations.cae_analyze(session, params)

    assert _content(again) == _content(first)
    cuts = [request for request in no_cuts_kept if request.get("section")]
    assert [request["section"] for request in cuts] == [{"z": [0.0, 4.0]}] * 2
    # Cut from the copy held, not from the file beside the package.
    assert all(request["model"] != str(model) for request in cuts)
    [(entry, held)] = list(session.cae_results.values())
    assert not isinstance(held, (bytes, bytearray)) and os.path.isfile(held)
    assert open(held, "rb").read() == model.read_bytes()
    # Let go of, the copy is gone.
    operations._forget_cae_result(session, next(iter(session.cae_results)))
    assert not os.path.exists(held)


def test_the_models_a_session_holds_go_as_the_process_ends(tmp_path, no_cuts_kept):
    """A copy on disk outlives the daemon where the bytes did not: what the process does as it exits removes them."""
    session, _model = _cut_session(tmp_path, _cube_result())
    operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "inline": True})
    [(_entry, held)] = list(session.cae_results.values())
    assert os.path.isfile(held)
    operations.let_go_of_held_models()
    assert not os.path.exists(held) and not session.cae_results


def test_a_section_is_cut_from_the_result_the_run_sent_back_and_runs_nothing(tmp_path, no_cuts_kept):
    # Where the artifact cache cannot read a result back - 'cache: false', a
    # cache turned off or emptied - running the scenario for a section would
    # solve it again for every slider let go, and need not be the same result.
    session, model = _cut_session(tmp_path, _cube_result())
    part = session.partcad_ctx.shapes[("part", "//:bracket")]
    whole = {"package": "//", "object": "bracket", "analysis": "fea", "inline": True}
    operations.cae_analyze(session, whole)
    assert len(part.calls) == 1
    # What another run left at the path since is not what is on screen.
    model.write_bytes(b"not this run's")

    for z in ([0, 4], [1, 4]):
        result = operations.cae_analyze(session, dict(whole, section={"z": z}))
        assert result["section"] == {"z": [float(z[0]), 4.0]}
        assert "section_error" not in result
    assert len(part.calls) == 1

    # Run afresh, the result is that run's.
    model.write_bytes(_cube_result(volume=False))
    operations.cae_analyze(session, whole)
    assert len(part.calls) == 2
    assert operations.cae_analyze(session, dict(whole, section={"z": [0, 4]}))["solid"] is False
    assert len(part.calls) == 2


def test_a_section_is_not_cut_from_a_run_with_other_implementation_parameters(tmp_path, no_cuts_kept):
    """'-I mesh_size=0.02' solves another mesh: its section is not one of the run without it."""
    session, _ = _cut_session(tmp_path, _cube_result())
    part = session.partcad_ctx.shapes[("part", "//:bracket")]
    whole = {"package": "//", "object": "bracket", "analysis": "fea", "inline": True}
    operations.cae_analyze(session, whole)
    assert len(part.calls) == 1

    finer = dict(whole, impl_params=["mesh_size=0.02"], section={"z": [0, 4]})
    operations.cae_analyze(session, finer)
    assert len(part.calls) == 2
    assert part.calls[1]["impl_params"] == {"mesh_size": "0.02"}
    # And the finer run's own result is what its next section is cut from.
    operations.cae_analyze(session, dict(finer, section={"z": [1, 4]}))
    assert len(part.calls) == 2


def test_a_section_of_a_run_not_kept_runs_it_and_a_session_keeps_the_last_few(tmp_path, no_cuts_kept):
    session, _ = _cut_session(tmp_path, _cube_result())
    part = session.partcad_ctx.shapes[("part", "//:bracket")]
    params = {"package": "//", "object": "bracket", "analysis": "fea", "inline": True}

    operations.cae_analyze(session, dict(params, section={"z": [0, 4]}))
    assert len(part.calls) == 1
    for k in range(operations.CAE_RESULTS_KEPT):
        operations.cae_analyze(session, dict(params, output_dir=str(tmp_path / str(k))))
    assert len(session.cae_results) == operations.CAE_RESULTS_KEPT
    # The first is no longer kept, and is run again.
    operations.cae_analyze(session, dict(params, section={"z": [1, 4]}))
    assert len(part.calls) == 2 + operations.CAE_RESULTS_KEPT


def test_a_run_whose_model_cannot_be_read_back_leaves_none_kept_from_before(tmp_path, no_cuts_kept):
    session, model = _cut_session(tmp_path, _cube_result())
    part = session.partcad_ctx.shapes[("part", "//:bracket")]
    whole = {"package": "//", "object": "bracket", "analysis": "fea", "inline": True}
    operations.cae_analyze(session, whole)
    assert len(session.cae_results) == 1

    model.unlink()
    assert operations.cae_analyze(session, whole)["content"] is None
    # What is on screen is no longer the run before: its model is not cut for it.
    assert len(session.cae_results) == 0
    operations.cae_analyze(session, dict(whole, section={"z": [0, 4]}))
    assert len(part.calls) == 3


def test_a_section_of_a_result_with_no_volume_is_its_surface_cut_hollow(tmp_path, no_cuts_kept):
    data = _cube_result(volume=False)
    session, _ = _cut_session(tmp_path, data)

    whole = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "inline": True})
    assert whole["sectionable"] is True
    assert whole["solid"] is False
    assert _content(whole) == data

    result = operations.cae_analyze(
        session, {"package": "//", "object": "bracket", "analysis": "fea", "inline": True, "section": {"z": [0, 1]}}
    )

    entry = result["analyses"][0]
    assert entry["section"] == {"z": [0.0, 1.0]}
    assert entry["solid"] is False
    assert _content(entry) != data
    assert b'"section":{"z":[0.0,1.0]}' in _content(entry)
    assert "section_error" not in entry


@pytest.mark.parametrize("section", [None, {"z": [0, 1]}])
def test_a_model_that_cannot_be_cut_says_why_and_is_sent_whole(tmp_path, no_cuts_kept, section):
    session, _ = _cut_session(tmp_path, b"glTF-ish")
    params = {"package": "//", "object": "bracket", "analysis": "fea", "inline": True}
    if section is not None:
        params["section"] = section

    entry = operations.cae_analyze(session, params)["analyses"][0]

    assert entry["sectionable"] is False
    assert entry["solid"] is False
    assert _content(entry) == b"glTF-ish"
    assert "not a binary glTF" in entry["section_error"]
    assert "section" not in entry


def test_a_section_that_keeps_nothing_says_so(tmp_path, no_cuts_kept):
    session, _ = _cut_session(tmp_path, _cube_result())

    result = operations.cae_analyze(
        session, {"package": "//", "object": "bracket", "analysis": "fea", "inline": True, "section": {"z": [40, 50]}}
    )

    assert "Nothing of the result" in result["analyses"][0]["section_error"]


def test_a_section_is_refused_without_inline():
    # The file beside the package is the whole result: a cut is only ever sent back.
    session, part = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(
            session, {"package": "//", "object": "bracket", "analysis": "fea", "section": {"x": [0, 1]}}
        )
    assert "inline" in str(raised.value)
    assert part.calls == []


def test_a_section_that_is_not_one_is_refused_before_anything_runs():
    session, part = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(
            session,
            {"package": "//", "object": "bracket", "analysis": "fea", "inline": True, "section": {"w": [0, 1]}},
        )
    assert "not an axis" in str(raised.value)
    assert part.calls == []


def test_a_model_that_is_not_where_it_said_still_returns_the_findings(tmp_path):
    # The findings are the more important half of the answer: an implementation
    # that reported them and then lost its file has still answered.
    session, _ = make_cae_session(
        FakeAnalysablePart(
            "bracket",
            result={"findings": [{"message": "too thin"}], "filepath": str(tmp_path / "gone.glb")},
        )
    )

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "inline": True})

    assert result["content"] is None
    assert result["analyses"][0]["findings"] == [{"message": "too thin"}]
    assert result["findings"] == [{"message": "too thin", "scenario": "default"}]
    assert any("Failed to read the FEA model back" in m for m in session.partcad.logging.messages("warning"))


def test_the_findings_are_printed_by_the_daemon_not_the_client():
    # So that what a user sees does not depend on which client asked.
    session, _ = make_cae_session(
        FakeAnalysablePart("bracket", result={"findings": [{"message": "too thin"}], "filepath": "/w/b.glb"})
    )

    operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    printed = session.partcad.logging.messages("info")
    assert "//:bracket fea: 1 finding(s)" in printed
    assert "FEA model: /w/b.glb" in printed


def test_the_report_names_the_scenario_it_is_of():
    session, _ = make_cae_session(FakeAnalysablePart("bracket", config=TWO))

    operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea"})

    printed = session.partcad.logging.messages("info")
    assert "//:bracket fea loaded: 0 finding(s)" in printed
    assert "FEA 'dropped' model: /w/bracket.fea.glb" in printed


def test_json_keeps_the_report_off_the_stream_the_client_parses():
    # `--json` puts a machine-readable array on the client's stdout; a table
    # printed beside it would be in the way of whatever reads it.
    session, _ = make_cae_session()

    operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "json": True})

    assert session.partcad.logging.messages("info") == []


def test_cae_list_says_what_each_analysis_declares_without_running_any():
    session, part = make_cae_session(FakeAnalysablePart("bracket", config=dict(TWO, thermal=[1, 2])))

    listed = operations.cae_list(session, {"package": "//", "object": "bracket"})

    assert part.calls == []
    assert listed["object"] == "//:bracket"
    assert listed["kind"] == "part"
    assert [scenario["name"] for scenario in listed["analyses"]["fea"]] == ["loaded", "dropped"]
    assert listed["analyses"]["fea"][0] == {
        "name": "loaded",
        "desc": "A full shelf",
        "implementation": None,
        "features": ["shelf"],
        "legacy": False,
        "implied": False,
        "validation": None,
        "remesh": None,
        "domain": None,
    }
    assert listed["analyses"]["fea"][1]["implementation"] == "//pkg:fea"
    # Nothing declared is nothing listed, and not an error.
    assert listed["analyses"]["dynamic"] == [] and listed["analyses"]["cfd"] == []
    # A section that cannot be read lists nothing, and says why.
    assert listed["analyses"]["thermal"] == []
    assert "'thermal:' is not a map of scenario names" in listed["errors"]["thermal"]
    assert set(listed["errors"]) == {"thermal"}


def test_cae_list_lists_the_unnamed_form_as_the_scenario_it_is_read_as():
    session, _ = make_cae_session()

    listed = operations.cae_list(session, {"package": "//", "object": "bracket"})

    assert [(scenario["name"], scenario["legacy"]) for scenario in listed["analyses"]["fea"]] == [("default", True)]


def test_cae_list_says_which_part_it_could_not_find():
    session, _ = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_list(session, {"package": "//", "object": "nope"})
    assert "Part //:nope is not found" in str(raised.value)


def test_cae_defaults_answers_for_every_analysis():
    # The IDE pre-fills its field from this, so an analysis missing from the
    # answer is a tab with an empty box and nothing to type.
    session, _ = make_cae_session()

    assert operations.cae_defaults(session, {}) == {
        "fea": "//pub/feature/cae/calculix:fea",
        "dynamic": "//pub/feature/cae/calculix:dynamic",
        "thermal": "//pub/feature/cae/calculix:thermal",
        "cfd": "//pub/feature/cae/calculix:cfd",
        "multibody": "//pub/feature/cae/calculix:multibody",
        "warpage": "//pub/feature/cae/calculix:warpage",
    }


# How a part that is printed says so, as 'partcad.warpage' reads it off one.
PROCESS = [
    {"name": "bedTemperature", "label": "Bed", "value": "60 C"},
    {"name": "chamberTemperature", "label": "Chamber", "value": None},
]


def _printed(monkeypatch, missing=()):
    """A session whose bracket is printed on a filament printer, and declares nothing for it.

    What makes a part one is 'tests/partcad/unit/test_warpage.py''s: here it only is.
    """
    from partcad import cae, warpage

    entry = cae.Scenario(cae.WARPAGE, "default", {}, implied=True)
    monkeypatch.setattr(warpage, "locked", lambda shape: None)
    monkeypatch.setattr(warpage, "of_shape", lambda shape, config: [entry])
    monkeypatch.setattr(warpage, "process_rows", lambda ctx, shape: copy.deepcopy(PROCESS))
    monkeypatch.setattr(warpage, "inputs", lambda ctx, shape: types.SimpleNamespace(missing=list(missing)))
    return make_cae_session(FakeAnalysablePart("bracket", config={}))


OUT_OF_TOLERANCE = {
    "findings": [{"severity": "error", "message": "Edge 7: 0.26 mm, tolerance 0.20 mm", "where": "edge:7"}],
    "filepath": "/w/bracket.warpage.glb",
    "features": [
        {"feature": "edge:7", "kind": "edge", "label": "Edge 7", "deviation": 0.26, "tolerance": 0.2, "within": False}
    ],
    "tolerance": 0.2,
    "summary": "1 of 1 faces and edges is out of tolerance",
    "process": PROCESS,
}


def test_cae_list_says_how_a_printed_part_is_printed_and_why_any_other_is_not_analysed_for_warpage(monkeypatch):
    # Not a filament print: the tab is closed, and says why.
    session, _ = make_cae_session()
    listed = operations.cae_list(session, {"package": "//", "object": "bracket"})
    assert listed["analyses"]["warpage"] == []
    assert set(listed["locked"]) == {"warpage"} and listed["locked"]["warpage"]
    assert listed["process"] == []

    session, part = _printed(monkeypatch)
    listed = operations.cae_list(session, {"package": "//", "object": "bracket"})
    assert part.calls == []
    assert [(entry["name"], entry["implied"]) for entry in listed["analyses"]["warpage"]] == [("default", True)]
    assert listed["locked"] == {} and listed["errors"] == {}
    assert listed["process"] == PROCESS


def test_cae_analyze_answers_with_each_face_and_edge_and_fails_on_one_out_of_tolerance(monkeypatch):
    session, part = _printed(monkeypatch)
    part.result = dict(OUT_OF_TOLERANCE)

    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "warpage"})

    assert part.calls == [{"analysis": "warpage", "implementation": None, "output_dir": None, "scenario": "default"}]
    assert result["ok"] is False
    for key in ("features", "tolerance", "summary", "process"):
        assert result[key] == result["analyses"][0][key] == OUT_OF_TOLERANCE[key]
    logged = "\n".join(session.partcad.logging.messages("info"))
    assert "Edge 7: 0.26 mm, tolerance 0.20 mm: FAILED" in logged


def test_cae_analyze_asked_for_what_it_last_answered_says_there_is_nothing_without_failing(monkeypatch):
    from partcad import warpage

    session, part = _printed(monkeypatch)
    part.error = warpage.NotRun()
    request = {"package": "//", "object": "bracket", "analysis": "warpage", "stored": True, "inline": True}

    result = operations.cae_analyze(session, request)

    assert part.calls[0]["stored"] is True
    assert result["not_run"] is True and result["analyses"][0]["not_run"] is True
    assert result["analyses"][0]["error"] is None and result["findings"] == []

    # What has been run is answered as the run was.
    part.error, part.result = None, dict(OUT_OF_TOLERANCE)
    assert "not_run" not in operations.cae_analyze(session, dict(request, inline=False))


def test_cae_analyze_runs_no_other_analysis_only_as_far_as_it_was_run():
    session, part = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "stored": True})
    assert "Only the 'warpage' analysis" in str(raised.value)
    assert part.calls == []


def test_a_picture_with_no_analysis_named_starts_no_warpage_analysis(monkeypatch):
    """Every filament print has one, declared or not, and it is hours of solving: it is had by asking for it."""
    session, part = _printed(monkeypatch)
    pc = session.partcad

    with pytest.raises(JsonRpcError) as raised:
        operations._requested_analyses(pc, part, "//:bracket", {}, doing="render")
    assert "//:bracket declares no analysis, so there is nothing to render" in str(raised.value)
    assert "'--warpage'" in str(raised.value)
    assert operations._requested_analyses(pc, part, "//:bracket", {"analyses": ["warpage"]}) == ["warpage"]

    # A part that is to be checked for it has said so.
    entry = pc.cae.of_shape(part, "warpage")[0]
    monkeypatch.setattr(entry, "implied", False)
    assert operations._requested_analyses(pc, part, "//:bracket", {}) == ["warpage"]


def test_a_picture_of_the_warpage_of_what_is_not_printed_says_why_there_is_none():
    session, part = make_cae_session(FakeAnalysablePart("bracket", config={}))

    with pytest.raises(JsonRpcError) as raised:
        operations._requested_analyses(session.partcad, part, "//:bracket", {"analyses": ["warpage"]})
    assert "//:bracket cannot be analysed for warpage: " in str(raised.value)
    assert part.calls == []


def test_only_a_warpage_analysis_is_drawn_from_what_it_last_answered():
    """The controls beside it ask for that, and moving one starts no solver: of any other, it would be left unsaid."""
    session, part = make_cae_session()
    for analyses in (["fea"], ["fea", "warpage"], []):
        request = {"package": "//", "object": "bracket", "format": "glb", "analyses": analyses, "stored": True}
        with pytest.raises(JsonRpcError) as raised:
            operations.cae_render(session, request)
        assert "Only the 'warpage' analysis" in str(raised.value)
    assert part.calls == []


def _tolerance_legend(monkeypatch, deviations, tolerance=0.2):
    """The rows of the legend of a warpage analysis whose features are this far out, the furthest first."""
    from partcad import cae, warpage

    _session, part = _printed(monkeypatch)
    features = [
        {"feature": "edge:%d" % k, "kind": "edge", "label": "Edge %d" % k, "deviation": d, "tolerance": tolerance}
        for k, d in enumerate(deviations, 1)
    ]
    features = [{**one, "within": one["deviation"] <= tolerance} for one in features]
    findings = [
        {"severity": "error", "message": "%s: %.2f mm" % (one["label"], one["deviation"]), "kind": "deviation"}
        for one in features
        if not one["within"]
    ]
    limit = {"field": "deviation", "threshold": tolerance, "peak": max(deviations), "unit": "mm"}
    limit.update(name="general tolerance", held=not findings)
    scale = {"field": "deviation", "quantity": "deviation from the design", "unit": "mm", "limits": [limit]}
    entry = {"findings": findings, "summary": warpage.summary(features), "error": None}
    scenario = cae.Scenario(cae.WARPAGE, cae.LEGACY_SCENARIO, {}, legacy=True, implied=True)
    return operations.result_legend(
        types.SimpleNamespace(cae=cae), None, part, "//:bracket", "warpage", scenario, entry, "//solver:warpage", scale
    )


def test_the_legend_of_a_warped_print_counts_what_is_out_and_names_the_furthest(monkeypatch):
    rows = _tolerance_legend(monkeypatch, [0.32, 0.31, 0.3, 0.25, 0.1])
    said = [(row["role"], row["text"]) for row in rows]
    assert ("title", "//:bracket - WARPAGE") in said
    assert ("failed", "Failed: 4 of 5 faces and edges are out of tolerance") in said
    limits = [text for role, text in said if "general tolerance" in text]
    assert limits == ["Failed: deviation from the design peaks at 0.32 mm, past its general tolerance of 0.2 mm"]
    # Which ones, the furthest first, as many as a legend lists, and where the rest are.
    assert [text for _, text in said if text.startswith("Edge")] == [
        "Edge %d: %.2f mm" % (k, d) for k, d in enumerate([0.32, 0.31, 0.3], 1)
    ]
    assert said[-1] == ("note", "and 1 more: 'pc cae warpage' lists every one")


def test_the_legend_of_a_print_within_its_tolerance_says_so_of_every_face_and_edge(monkeypatch):
    rows = _tolerance_legend(monkeypatch, [0.14, 0.1])
    said = [(row["role"], row["text"]) for row in rows]
    assert ("passed", "Passed: none of 2 faces and edges are out of tolerance") in said
    assert any(text.startswith("Held: deviation from the design peaks at 0.14 mm") for _, text in said)


def test_cae_analyze_says_why_a_part_is_not_analysed_for_warpage():
    session, part = make_cae_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "warpage"})
    assert "//:bracket cannot be analysed for warpage: " in str(raised.value)
    assert part.calls == []


def test_rendering_a_package_that_does_not_resolve_names_it():
    """A render aimed at a package that is not there, reported as what it is.

    The way in is an object name that carries a package of its own: the render
    cuts the package out of it, so a name that was mistyped - or mangled by a
    shell that does not quote the way the writer expected - arrives here rather
    than being rejected earlier. Reporting it as a usage error names the
    package; calling 'render_async' on what the lookup returned raised
    "'NoneType' object has no attribute 'render_async'" and named nothing.
    """
    import asyncio

    pc_stub = types.SimpleNamespace(
        output=types.SimpleNamespace(all_formats=lambda ctx: None),
        utils=pc_utils,
    )
    ctx = types.SimpleNamespace(get_project=lambda name: None)

    with pytest.raises(JsonRpcError) as caught:
        asyncio.run(
            operations._render_packages_async(
                pc_stub,
                ctx,
                {"sketch": True},
                ["//nosuch"],
                "svg",
                "./",
                ":panel",
                None,
                False,
            )
        )
    assert "//nosuch" in str(caught.value)


def test_supply_totals_count_a_set_once():
    """The items of one set were each quoted for whole sets: the set is paid for once"""

    def line(name, price, vendor=None, sku=None, item_in_sku=None, currency="USD", supplier="store"):
        return {
            "name": name,
            "vendor": vendor,
            "sku": sku,
            "item_in_sku": item_in_sku,
            "suppliers": [{"name": supplier, "price": price, "currency": currency}],
        }

    items = [
        # Two shafts and two clips: each quote is for two sets
        line("//:shaft", 10.0, "acme", "SET", "shaft"),
        line("//:clip", 10.0, "acme", "SET", "clip"),
        # A third spacer needs a third set
        line("//:spacer", 15.0, "acme", "SET", "spacer"),
        # Lines of a SKU of one kind still add up
        line("//:nut", 1.0, "acme", "NUT"),
        line("//:bolt", 2.0, "acme", "BOLT"),
    ]
    assert operations._supply_totals(items) == [{"currency": "USD", "price": 18.0}]


def test_supply_totals_price_a_set_by_one_supplier():
    """A set is bought from one supplier, so its price is not assembled from several"""

    def line(name, quotes):
        return {
            "name": name,
            "vendor": "acme",
            "sku": "SET",
            "item_in_sku": name,
            # cheapest first, the way the listing sorts them
            "suppliers": sorted(
                ({"name": supplier, "price": price, "currency": "USD"} for supplier, price in quotes),
                key=lambda option: option["price"],
            ),
        }

    # 'a' asks 30 for the set, 'b' asks 40: the cheapest of each item (10 and
    # 12) would add up to a set price of 12, which nobody offers
    items = [line("shaft", [("a", 10.0), ("b", 40.0)]), line("clip", [("a", 30.0), ("b", 12.0)])]
    assert operations._supply_totals(items) == [{"currency": "USD", "price": 30.0}]

    # Nobody quoted the whole set: it is not priced
    items = [line("shaft", [("a", 10.0)]), line("clip", [("b", 12.0)])]
    assert operations._supply_totals(items) == []


# 'render.inline' and 'render.formats': the IDE's 2D and Draft tabs. One object
# rendered to one file that comes back as bytes, since the daemon may be on
# another machine; and the file types a drawing package declares.


class FakeRenderable(FakeShape):
    """A shape whose render writes a file, as 'Shape.render_async()' does."""

    def __init__(
        self, name, project_name="//", kind="part", filename=None, content=b"picture", uncached=(), answer=None
    ):
        super().__init__(name=name, project_name=project_name, uncached=uncached, kind=kind)
        self.filename = filename
        self.content = content
        self.render_calls = []
        self.render_kwargs = []
        # What the implementation answered, as 'Shape.render_async()' returns it.
        self.answer = answer

    async def render_async(self, ctx, format_name, output_dir=None, options_package=None, **kwargs):
        self.render_calls.append((format_name, options_package))
        self.render_kwargs.append(kwargs)
        if self.filename is not None:
            # Into a directory of its own when the name says so, as a name with a
            # '/' in it does ('output.name_to_path').
            path = os.path.join(output_dir, self.filename)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(self.content)
        return {format_name: self.answer} if self.answer is not None else {}


def _inline_session(builtin=("png", "svg"), projects=None):
    session, _ = make_session()
    session.partcad.output = fake_output_module(builtin=builtin)
    session.partcad.output.RENDER = "render"
    for name, config_obj in (projects or {}).items():
        session.partcad_ctx.projects[name] = FakeProject(name=name, config_obj=config_obj)
    return session


def test_render_inline_returns_the_file_it_rendered():
    session = _inline_session()
    part = FakeRenderable("cube", filename="cube.png", content=b"\x89PNG")
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    result = operations.render_inline(session, {"package": "//", "object": "cube", "kind": "part", "format": "png"})

    assert result == {
        "object": "//:cube",
        "format": "png",
        "filename": "cube.png",
        "extension": "png",
        "content": b"\x89PNG",
        "viewport": None,
        "section": None,
    }
    assert part.render_calls == [("png", None)]
    # On the wire: the bytes after the message for a client that reads them, and
    # for any other the base64 this always sent.
    assert framing.encode_message(result, attachments=True)[2:] == [b"\x89PNG"]
    assert json.loads(framing.encode_message(result)[1])["content"] == "iVBORw=="
    # Nothing aimed, nothing cut: the configuration's picture of the whole object.
    assert part.render_kwargs[0]["section"] is None
    assert "viewport_origin" not in part.render_kwargs[0]


class FakeModelWithMeshes(FakeRenderable):
    """A scene whose file type writes a model and the meshes it names beside it, as MJCF does."""

    async def render_async(self, ctx, format_name, output_dir=None, options_package=None, **kwargs):
        self.render_calls.append((format_name, options_package))
        os.makedirs(os.path.join(output_dir, "meshes"))
        for name, content, when in (("meshes/arm.stl", b"solid arm", 1000), ("stack.xml", b"<mujoco/>", 2000)):
            path = os.path.join(output_dir, *name.split("/"))
            with open(path, "wb") as f:
                f.write(content)
            os.utime(path, (when, when))
        return {}


def test_render_inline_returns_every_file_when_it_wrote_several():
    """The meshes a model refers to are no use left behind in a directory that is about to be removed."""
    session = _inline_session(builtin=("mjcf",))
    session.partcad_ctx.shapes[("scene", "//:stack")] = FakeModelWithMeshes("stack", kind="scene")

    result = operations.render_inline(session, {"package": "//", "object": "stack", "kind": "scene", "format": "mjcf"})

    # The object it is about, and not one of the files it wrote...
    assert result["object"] == "//:stack"
    # ...the one file it always answered with, for a client that reads one...
    assert (result["filename"], result["content"]) == ("stack.xml", b"<mujoco/>")
    # ...and all of them, by where they are relative to each other.
    assert result["files"] == [
        {"name": "meshes/arm.stl", "content": b"solid arm"},
        {"name": "stack.xml", "content": b"<mujoco/>"},
    ]
    # One segment per file on the wire, not one more for the file named twice.
    assert len(framing.encode_message(result, attachments=True)[2:]) == 2


def test_render_inline_aims_and_cuts_the_picture_it_is_asked_for():
    """The 2D tab's view panel: the viewpoint its gizmo says, and the box its section sliders say."""
    session = _inline_session()
    drawn_from = {"viewport_origin": [0.0, 0.0, 100.0], "viewport_up": [0.0, 1.0, 0.0]}
    part = FakeRenderable("cube", filename="cube.png", answer={"success": True, "viewport": drawn_from})
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    result = operations.render_inline(
        session,
        {
            "package": "//",
            "object": "cube",
            "format": "png",
            "viewport_origin": [0, 0, 100],
            "viewport_up": [0, 1, 0],
            "section": {"x": [0, 5], "y": None},
        },
    )

    kwargs = part.render_kwargs[0]
    assert kwargs["viewport_origin"] == [0.0, 0.0, 100.0]
    assert kwargs["viewport_up"] == [0.0, 1.0, 0.0]
    assert kwargs["section"] == {"x": [0.0, 5.0]}
    # What it was drawn from is what the implementation said, and the section is
    # the one it was cut to, as PartCAD reads it.
    assert result["viewport"] == drawn_from
    assert result["section"] == {"x": [0.0, 5.0]}


@pytest.mark.parametrize(
    "visuals, passed",
    [(None, None), (True, None), ("true", None), (False, False), ("false", False)],
)
def test_render_inline_draws_parts_as_themselves_when_the_draft_tab_says_so(visuals, passed):
    """'visuals: false' is the Draft tab: never a part's 'visual:'. Anything else leaves it to the file type."""
    from partcad import output

    session = _inline_session()
    session.partcad.output.as_flag = output.as_flag
    part = FakeRenderable("cube", filename="cube.png")
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    params = {"package": "//", "object": "cube", "format": "png"}
    if visuals is not None:
        params["visuals"] = visuals
    operations.render_inline(session, params)

    assert part.render_kwargs[0]["visuals"] is passed


def test_render_inline_refuses_a_visuals_that_is_not_a_boolean():
    from partcad import output

    session = _inline_session()
    session.partcad.output.as_flag = output.as_flag
    part = FakeRenderable("cube", filename="cube.png")
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "cube", "format": "png", "visuals": "maybe"})
    assert caught.value.code == operations.USAGE_ERROR
    assert part.render_calls == []


@pytest.mark.parametrize(
    "extra",
    [
        {"section": {"x": [5, 1]}},
        {"section": {"w": [0, 1]}},
        {"viewport_origin": [0, 0, 0]},
        {"viewport_origin": [0, 0, 1], "viewport_up": [0, 0, 2]},
    ],
)
def test_render_inline_refuses_a_section_or_a_viewpoint_that_is_not_one(extra):
    session = _inline_session()
    part = FakeRenderable("cube", filename="cube.png")
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "cube", "format": "png", **extra})

    assert caught.value.code == operations.USAGE_ERROR
    assert part.render_calls == []


def test_render_inline_names_the_extension_the_implementation_wrote():
    """'jpeg' is the file type and '.jpg' the file: the extension is read off the file, not guessed."""
    session = _inline_session(builtin=("jpeg",))
    session.partcad_ctx.shapes[("part", "//:cube")] = FakeRenderable("cube", filename="cube.jpg")

    result = operations.render_inline(session, {"package": "//", "object": "cube", "format": "jpeg"})

    assert (result["filename"], result["extension"]) == ("cube.jpg", "jpg")


def test_render_inline_finds_a_file_written_under_a_directory():
    session = _inline_session()
    session.partcad_ctx.shapes[("part", "//:a/b")] = FakeRenderable("a/b", filename="a/b.svg")

    result = operations.render_inline(session, {"package": "//", "object": "a/b", "format": "svg"})

    assert result["filename"] == "b.svg"


def test_render_inline_draws_what_a_package_s_type_excludes_from_a_run():
    """Review M1, finding 5: the 2D tab refused a sketch of a package whose 'svg' excludes sketches; devel drew it.

    A type's 'exclude' says which objects a run over the package writes; a tab
    shows the object it is asked to show."""
    session = _inline_session()
    session.partcad_ctx.projects["//"].excluded = {("part", "png")}
    part = FakeRenderable("cube", filename="cube.png", content=b"\x89PNG")
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    result = operations.render_inline(session, {"package": "//", "object": "cube", "kind": "part", "format": "png"})

    assert result["content"] == b"\x89PNG" and part.render_calls == [("png", None)]


def test_render_inline_answers_with_what_the_drawing_said():
    """A sheet's 'N more sizes of hole' reaches the client in the answer, whatever its daemon's log passes on."""
    session = _inline_session(builtin=(), projects={"//draw": {"render": {"svg": {"path": "draw.py"}}}})
    said = "2 more sizes of hole are not dimensioned, as the sheet says: ⌀4.5, ⌀4, past the 12 largest"
    part = FakeRenderable("cube", filename="cube.svg", answer={"success": True, "warnings": [said]})
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    result = operations.render_inline(
        session, {"package": "//", "object": "cube", "format": "svg", "options_package": "//draw"}
    )
    assert result["warnings"] == [said]
    quiet = FakeRenderable("cube", filename="cube.svg")
    session.partcad_ctx.shapes[("part", "//:cube")] = quiet
    assert "warnings" not in operations.render_inline(
        session, {"package": "//", "object": "cube", "format": "svg", "options_package": "//draw"}
    )


def test_render_inline_draws_with_the_package_it_is_given():
    """'pc render -e': the file type is the drawing package's, not PartCAD's own."""
    session = _inline_session(builtin=(), projects={"//draw": {"render": {"pdf": {"path": "draw.py"}}}})
    part = FakeRenderable("cube", filename="cube.pdf")
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    result = operations.render_inline(
        session, {"package": "//", "object": "cube", "format": "pdf", "options_package": "//draw"}
    )

    assert result["extension"] == "pdf"
    assert part.render_calls == [("pdf", "//draw")]


def test_render_inline_refuses_a_drawing_package_that_is_not_there():
    session = _inline_session()
    session.partcad_ctx.shapes[("part", "//:cube")] = FakeRenderable("cube", filename="cube.svg")

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(
            session, {"package": "//", "object": "cube", "format": "svg", "options_package": "//nowhere"}
        )

    assert caught.value.code == operations.USAGE_ERROR
    assert "//nowhere" in caught.value.message
    assert "imported by this workspace" in caught.value.message


def test_render_inline_refuses_a_file_type_nothing_implements():
    session = _inline_session()
    part = FakeRenderable("cube", filename="cube.png")
    session.partcad_ctx.shapes[("part", "//:cube")] = part

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "cube", "format": "nosuchtype"})

    assert "Known types" in caught.value.message
    assert part.render_calls == []


def test_render_inline_refuses_an_interface():
    session = _inline_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "port", "kind": "interface", "format": "png"})

    assert caught.value.message == (
        "Only parts, assemblies, scenes and sketches can be rendered to a file; 'interface' is none of them"
    )


def test_render_inline_says_when_nothing_was_written():
    """The implementation said why in the log; this says only that there is no file."""
    session = _inline_session()
    session.partcad_ctx.shapes[("part", "//:cube")] = FakeRenderable("cube", filename=None)

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "cube", "format": "png"})

    assert caught.value.message == "No png file was produced for //:cube; the log says why."


def test_render_inline_reports_an_object_that_is_not_there():
    session = _inline_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "ghost", "format": "png"})

    assert caught.value.message == "Part //:ghost is not found"


def test_render_inline_leaves_no_file_behind(monkeypatch, tmp_path):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session = _inline_session()
    session.partcad_ctx.shapes[("part", "//:cube")] = FakeRenderable("cube", filename="cube.png")

    operations.render_inline(session, {"package": "//", "object": "cube", "format": "png"})

    assert list(tmp_path.iterdir()) == []


def test_render_inline_asks_for_an_assemblys_subassemblies_first():
    session = _inline_session()
    top = FakeRenderable(
        "top", kind="assembly", filename="top.png", uncached=[FakeShape(name="unit", project_name="//sub")]
    )
    session.partcad_ctx.shapes[("assembly", "//:top")] = top

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "top", "kind": "assembly", "format": "png"})

    assert _retry_error(caught) == [{"package": "//sub", "name": "unit", "kind": "assembly"}]
    assert top.render_calls == []


def test_render_formats_lists_what_a_package_renders_to():
    session = _inline_session(
        projects={
            "//draw": {
                "render": {
                    "pdf": {"desc": "A drawing, as PDF.", "extension": "pdf"},
                    "svg": {"desc": "A drawing, as SVG."},
                    "readme": None,
                }
            }
        }
    )

    assert operations.render_formats(session, {"package": "//draw"}) == {
        "package": "//draw",
        "formats": [
            {"name": "pdf", "desc": "A drawing, as PDF.", "extension": "pdf"},
            {"name": "svg", "desc": "A drawing, as SVG.", "extension": "svg"},
            {"name": "readme", "desc": None, "extension": "readme"},
        ],
    }


def test_render_formats_of_a_package_that_is_not_there():
    session = _inline_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.render_formats(session, {"package": "//pub/feature/render/draftwright"})

    assert "//pub/feature/render/draftwright" in caught.value.message
    assert "imported by this workspace" in caught.value.message


def test_render_formats_of_a_package_that_renders_nothing():
    session = _inline_session(projects={"//plain": {"parts": {}}})

    assert operations.render_formats(session, {"package": "//plain"}) == {"package": "//plain", "formats": []}


# 'render.readme': the IDE's Contents tab of a package. The package document
# 'pc render' leaves, returned rather than written, with its pictures as bytes:
# the daemon may be on another machine, and the tab is a webview on no file
# system at all.


class FakeDocumentedProject(FakeProject):
    """A package whose document is one picture in the package and one rendered for the page."""

    def __init__(self, name, path):
        super().__init__(name=name, path=path)
        self.pages_asked = []

    async def readme_page_async(self, scratch_dir, render_missing=True, checkpoint=None):
        self.pages_asked.append({"scratch": scratch_dir, "render_missing": render_missing})
        checkpoint()
        rendered = os.path.join(scratch_dir, "images", "new.svg")
        os.makedirs(os.path.dirname(rendered))
        with open(rendered, "wb") as f:
            f.write(b"<svg>new</svg>")
        return {
            "path": os.path.join(self.config_dir, "README.md"),
            "lines": [
                "# //pkg",
                "",
                "### old",
                '<img src="./images/old.png">',
                "### new",
                '<img src="./images/new.svg">',
            ],
            "images": {
                "./images/old.png": os.path.join(self.config_dir, "images", "old.png"),
                "./images/new.svg": rendered,
            },
            "packages": {"./child/README.md": "//pkg/child"},
        }


def _readme_session(tmp_path):
    from partcad import output as pc_output

    package = tmp_path / "pkg"
    (package / "images").mkdir(parents=True)
    (package / "images" / "old.png").write_bytes(b"\x89PNG")
    session = _inline_session()
    session.partcad.output.as_flag = pc_output.as_flag
    project = FakeDocumentedProject("//pkg", str(package))
    session.partcad_ctx.projects["//pkg"] = project
    return session, project


def test_render_readme_returns_the_document_and_its_pictures_as_bytes(tmp_path):
    session, project = _readme_session(tmp_path)

    result = operations.render_readme(session, {"package": "//pkg"})

    assert result["package"] == "//pkg"
    assert result["markdown"].splitlines()[0] == "# //pkg"
    assert result["markdown"].endswith('<img src="./images/new.svg">\n')
    # Where its relative links - a source file, a sub-package - are relative to.
    assert result["directory"] == str(tmp_path / "pkg")
    assert result["packages"] == {"./child/README.md": "//pkg/child"}
    assert result["images"] == [
        {"src": "./images/old.png", "type": "image/png", "content": b"\x89PNG"},
        {"src": "./images/new.svg", "type": "image/svg+xml", "content": b"<svg>new</svg>"},
    ]
    # Each picture after the message for a client that reads attachments.
    assert framing.encode_message(result, attachments=True)[2:] == [b"\x89PNG", b"<svg>new</svg>"]
    # What was rendered for the page is not kept: the cache is what keeps it.
    (asked,) = project.pages_asked
    assert asked["render_missing"] is True
    assert not os.path.exists(asked["scratch"])


def test_render_readme_renders_nothing_when_asked_not_to(tmp_path):
    session, project = _readme_session(tmp_path)

    operations.render_readme(session, {"package": "//pkg", "render_missing": "false"})

    assert project.pages_asked[0]["render_missing"] is False


def test_render_readme_of_a_package_that_is_not_there():
    session = _inline_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.render_readme(session, {"package": "//nowhere"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "//nowhere" in caught.value.message


# ---- --fast-only -------------------------------------------------------------
#
# An assembly that declares 'timeout:' is one its package says is slow, and a
# command run with '--fast-only' passes over it (see 'partcad.fast_only'). What
# is pinned here is that every operation offering the flag hands it on, and
# leaves out what it names itself.


def _slow(name, **kwargs):
    obj = FakeObject(name, config={"desc": "takes a while", "timeout": 1800}, **kwargs)
    obj.timeout = 1800.0
    return obj


def test_a_listing_with_fast_only_leaves_out_what_declares_a_timeout():
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("assemblies", FakeObject("quick", desc="a moment"))
    root.add("assemblies", _slow("slow"))

    operations.list_objects(session, {"kind": "assemblies", "package": "//", "fast_only": True})

    output = session.partcad.logging.only("info")
    assert row_for(output, "quick")
    assert "slow" not in output
    assert lines_of(output)[-1] == "Total: 1"


def test_a_listing_without_it_lists_everything():
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("assemblies", FakeObject("quick", desc="a moment"))
    root.add("assemblies", _slow("slow"))

    operations.list_objects(session, {"kind": "assemblies", "package": "//"})

    assert lines_of(session.partcad.logging.only("info"))[-1] == "Total: 2"


def test_a_search_with_fast_only_leaves_out_what_declares_a_timeout(monkeypatch):
    install_fake_search(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("assemblies", FakeObject("quick", desc="a cube tower", project_name="//"))
    root.add("assemblies", _slow("slow", desc="a cube skyscraper", project_name="//"))

    operations.search_objects(session, {"kind": "assemblies", "keyword": "cube", "package": "//", "fast_only": True})

    output = lines_of(session.partcad.logging.only("info"))
    assert output[1].startswith("\t// quick")
    assert output[-1] == "Matches: 1"


def test_a_whole_package_test_run_hands_fast_only_on(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))

    operations.qual_run(session, {"fast_only": True})

    assert root.tested_whole_package
    assert root.tested_fast_only is True


def test_a_qual_run_hands_the_subtypes_it_was_asked_for_on(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))

    operations.qual_run(session, {"subtypes": ["other", "topology"]})

    # In presentation order, whatever order they were asked in.
    assert root.tested_subtypes == ("topology", "other")


def test_a_qual_run_of_no_subtype_is_every_subtype(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))

    operations.qual_run(session, {})

    assert root.tested_subtypes is None


def test_a_qual_run_tests_with_the_build_vs_buy_choices_it_was_handed(monkeypatch):
    """What a part made to order is bought as is the client's choice, sent with the request."""
    install_fake_tests(monkeypatch)
    monkeypatch.setattr(sys.modules[__name__], "BVB_CALLS", [])
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("parts", FakeObject("widget"))
    bvb = {"//:kit": {"//:kit/0": "build"}}

    operations.qual_run(session, {"bvb": bvb})

    # Used for the run, and put back after it.
    assert BVB_CALLS == [("use", bvb), ("reset", 1)]


def test_a_qual_run_of_an_unknown_subtype_is_a_usage_error(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.qual_run(session, {"subtypes": ["validation"]})
    assert caught.value.code == operations.USAGE_ERROR
    assert "is not a subtype of qualification" in str(caught.value)


def test_a_named_slow_assembly_is_not_tested_with_fast_only(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("assemblies", _slow("slow", project_name="//"))

    operations.qual_run(session, {"object": "slow", "assembly": True, "fast_only": True})

    log = session.partcad.logging
    assert "Skipping '//:slow'" in log.messages("info")
    assert log.messages("error") == []


def test_a_render_hands_fast_only_on(monkeypatch):
    session, rendered = _render_session(monkeypatch)

    operations.render_objects(session, {"package": "//", "format": "step", "fast_only": True})

    assert rendered and rendered[0]["fast_only"] is True


def test_a_named_slow_assembly_is_not_staged_with_fast_only(monkeypatch):
    """Staging builds what it places, which is exactly what was asked not to be."""
    session, rendered = _render_session(monkeypatch)
    top = _assembly_with(session, "//:top", uncached=[("//sub", "unit")])
    top.timeout = 1800.0

    operations.render_objects(
        session, {"package": "//", "format": "step", "object": "top", "assembly": True, "fast_only": True}
    )

    # No retry error: nothing was asked to be built first. The render itself is
    # what passes over the assembly, and it was told to.
    assert rendered and rendered[0]["fast_only"] is True


def test_a_named_slow_assembly_is_still_staged_without_it(monkeypatch):
    session, rendered = _render_session(monkeypatch)
    top = _assembly_with(session, "//:top", uncached=[("//sub", "unit")])
    top.timeout = 1800.0

    with pytest.raises(JsonRpcError) as caught:
        operations.render_objects(session, {"package": "//", "format": "step", "object": "top", "assembly": True})

    assert _retry_error(caught) == [{"package": "//sub", "name": "unit", "kind": "assembly"}]


# ---- converting an object --------------------------------------------------
#
# `pc convert`, and the editor extension's Details drawer, whose part type is a list
# of the formats a part can be converted into. What is pinned is that the
# package written is read again before anything asks about it -- the drawer
# shows the part as it now is straight after the answer -- and that an object
# with nothing to convert is refused rather than reported as an internal error.


def _convert_session(monkeypatch, error=None):
    """A session whose part conversion is recorded rather than run, and whose reloads are counted."""
    calls = []

    def convert_part_action(project, object_name, target_format=None, output_dir=None, dry_run=False):
        calls.append((project.name, object_name, target_format, dry_run))
        if error is not None:
            raise error

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.actions.part": {"convert_part_action": convert_part_action},
            "partcad.actions.sketch": {"convert_sketch_action": lambda *args, **kwargs: None},
        },
    )
    session, _ = make_session()
    reloaded = []
    session.partcad_ctx.reload_packages = lambda packages: reloaded.append(list(packages))
    return session, calls, reloaded


def test_convert_object_reloads_the_package_it_wrote(monkeypatch):
    session, calls, reloaded = _convert_session(monkeypatch)

    operations.convert_object(
        session, {"kind": "part", "object_name": "cube", "target_format": "step", "package": "//"}
    )

    assert calls == [("//", "cube", "step", False)]
    assert reloaded == [["//"]]


@pytest.mark.parametrize("kind", ["part", "sketch"])
def test_convert_object_reloads_the_package_a_qualified_object_names(monkeypatch, kind):
    """'//lib:cube' asked of '//app' is converted in '//lib', and '//lib' is what was written.

    Every conversion action goes to the package the object names before it
    writes. Reloading the package the request was made from left '//lib',
    beside it rather than under it, holding the declaration it read before.
    """
    session, calls, reloaded = _convert_session(monkeypatch)
    session.partcad_ctx.projects["//app"] = FakeProject(name="//app")

    operations.convert_object(
        session, {"kind": kind, "object_name": "//lib:cube", "target_format": "step", "package": "//app"}
    )

    assert reloaded == [["//lib"]]


def test_convert_object_reloads_nothing_on_a_dry_run(monkeypatch):
    session, calls, reloaded = _convert_session(monkeypatch)

    operations.convert_object(
        session, {"kind": "part", "object_name": "cube", "target_format": "step", "package": "//", "dry_run": True}
    )

    assert calls == [("//", "cube", "step", True)]
    assert reloaded == []


@pytest.mark.parametrize(
    "error",
    [
        ValueError("Part 'nosuch' not found in project '//'"),
        # What a 'basic' part, or an alias of one, ends in: it has no file.
        FileNotFoundError("Source file '/w/box.basic' does not exist for conversion."),
    ],
)
def test_convert_object_refuses_what_has_nothing_to_convert_and_still_reloads(monkeypatch, error):
    # Reloaded all the same: the declaration may already have been rewritten
    # by the time the conversion failed.
    session, _, reloaded = _convert_session(monkeypatch, error=error)

    with pytest.raises(JsonRpcError) as caught:
        operations.convert_object(
            session, {"kind": "part", "object_name": "box", "target_format": "step", "package": "//"}
        )

    assert caught.value.code == operations.USAGE_ERROR
    assert str(error) in caught.value.message
    assert reloaded == [["//"]]


# ---- the link filter -------------------------------------------------------
#
# `pc filter`, and the `--filter` that `pc render`/`pc export` and the IDE's 2D
# and Draft tabs take. What arrives here is the mask as *data*: a client resolves
# its `<filter-file|filter-expression>` argument on its own machine, because that
# is where the file is (see `partcad_cli.click.link_filter`). What is pinned is
# that the daemon reads it the same way whichever request carries it, and that it
# refuses the requests a filter cannot be asked of.


def _filter_session(monkeypatch, result=None, error=None):
    """A session whose 'pc filter' action is recorded rather than run."""
    calls = []

    def filter_object_action(project, filter_data, source, target, kind=None, dry_run=False):
        calls.append(
            {
                "project": project.name,
                "filter": filter_data,
                "source": source,
                "target": target,
                "kind": kind,
                "dry_run": dry_run,
            }
        )
        if error is not None:
            raise error
        return result if result is not None else {"kind": "assembly", "source": source, "target": target}

    install_fake_partcad_modules(monkeypatch, {"partcad.actions": {"filter_object_action": filter_object_action}})
    session, _ = make_session()
    return session, calls


def test_filter_object_hands_the_action_the_mask_it_was_given(monkeypatch):
    session, calls = _filter_session(monkeypatch)

    result = operations.filter_object(
        session,
        {"package": "//", "object": "widget", "target": "widget_top", "filter": {"base": None}},
    )

    assert len(calls) == 1
    assert calls[0]["source"] == "widget"
    assert calls[0]["target"] == "widget_top"
    assert calls[0]["dry_run"] is False
    # The mask itself, read by 'assy_filter': the names it keeps.
    assert calls[0]["filter"].names() == ["base"]
    assert result["target"] == "widget_top"


def test_filter_object_reads_a_mask_sent_as_text(monkeypatch):
    # A client that sent the expression rather than resolving it. Read as an
    # expression and never as a path: the daemon is not where the user's files
    # are.
    session, calls = _filter_session(monkeypatch)

    operations.filter_object(session, {"package": "//", "object": "widget", "target": "top", "filter": "{base: null}"})

    assert calls[0]["filter"].names() == ["base"]


def test_filter_object_leaves_the_kind_to_the_source(monkeypatch):
    """A filtered scene is a scene without the user saying so twice."""
    session, calls = _filter_session(monkeypatch)

    operations.filter_object(session, {"package": "//", "object": "w", "target": "t", "filter": ["a"]})
    assert calls[0]["kind"] is None

    operations.filter_object(session, {"package": "//", "object": "w", "target": "t", "filter": ["a"], "scene": True})
    assert calls[-1]["kind"] == "scene"


@pytest.mark.parametrize(
    "params, expected",
    [
        ({"target": "t", "filter": ["a"]}, "source"),
        ({"object": "w", "filter": ["a"]}, "target"),
        ({"object": "w", "target": "t"}, "filter"),
    ],
)
def test_filter_object_needs_all_three_of_its_arguments(monkeypatch, params, expected):
    session, calls = _filter_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.filter_object(session, dict({"package": "//"}, **params))

    assert caught.value.code == operations.USAGE_ERROR
    assert expected in caught.value.message
    assert calls == []


def test_filter_object_refuses_a_subtree(monkeypatch):
    """One object in, one object out: there is nothing for '...' to mean."""
    session, calls = _filter_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.filter_object(session, {"package": "//...", "object": "widget", "target": "top", "filter": ["a"]})

    assert caught.value.code == operations.USAGE_ERROR
    assert calls == []


def test_filter_object_refuses_a_mask_it_cannot_read(monkeypatch):
    # A bare word is what an unreadable filter *file* parses to, so reading it as
    # one link name would turn a typo into a filtered object nobody asked for.
    session, calls = _filter_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.filter_object(
            session, {"package": "//", "object": "widget", "target": "top", "filter": "nosuch.yaml"}
        )

    assert caught.value.code == operations.USAGE_ERROR
    assert "nosuch.yaml" in caught.value.message
    assert calls == []


def test_filter_object_reports_what_the_action_refused(monkeypatch):
    session, _ = _filter_session(monkeypatch, error=ValueError("the assembly 'w' is of type 'step'"))

    with pytest.raises(JsonRpcError) as caught:
        operations.filter_object(session, {"package": "//", "object": "w", "target": "t", "filter": ["a"]})

    assert caught.value.code == operations.USAGE_ERROR
    assert "type 'step'" in caught.value.message


def test_a_filtered_render_passes_the_mask_to_the_package(monkeypatch):
    session, rendered = _render_session(monkeypatch)
    session.partcad_ctx.shapes[("assembly", "//:top")] = FakeShape(name="top", kind="assembly")

    operations.render_objects(
        session,
        {
            "package": "//",
            "format": "step",
            "object": "top",
            "assembly": True,
            "filter": {"base": None},
        },
    )

    assert len(rendered) == 1
    assert rendered[0]["link_filter"].names() == ["base"]


def test_an_unfiltered_render_passes_no_mask(monkeypatch):
    session, rendered = _render_session(monkeypatch)
    session.partcad_ctx.shapes[("assembly", "//:top")] = FakeShape(name="top", kind="assembly")

    operations.render_objects(session, {"package": "//", "format": "step", "object": "top", "assembly": True})

    assert rendered[0]["link_filter"] is None


@pytest.mark.parametrize(
    "params, expected",
    [
        # A whole package: a filter selects the links of one object.
        ({"format": "step"}, "name that object"),
        # A subtree, which is the same objection.
        ({"format": "step", "object": "top", "assembly": True, "recursive": True}, "name that object"),
        # A part has no links -- and nothing called 'cube' is anything else.
        ({"format": "step", "object": "cube"}, "'cube' is neither"),
    ],
)
def test_a_filter_is_refused_where_it_has_no_meaning(monkeypatch, params, expected):
    session, rendered = _render_session(monkeypatch)

    with pytest.raises(JsonRpcError) as caught:
        operations.render_objects(session, dict({"package": "//", "filter": ["base"]}, **params))

    assert caught.value.code == operations.USAGE_ERROR
    assert expected in caught.value.message
    assert rendered == []


def test_render_inline_filters_what_it_draws():
    session = _inline_session()
    top = FakeRenderable("top", kind="assembly", filename="top.png")
    session.partcad_ctx.shapes[("assembly", "//:top")] = top

    # The view is built by 'partcad.assembly_filter', which is not imported in
    # this test run; the refusal above it is what is being pinned here, so the
    # mask is left out and only the overlay flags go through.
    result = operations.render_inline(
        session,
        {"package": "//", "object": "top", "kind": "assembly", "format": "png", "with_all": True},
    )

    assert result["filename"] == "top.png"
    assert top.render_calls == [("png", None)]


def test_render_inline_refuses_a_filter_on_a_part():
    session = _inline_session()
    session.partcad_ctx.shapes[("part", "//:cube")] = FakeRenderable("cube", filename="cube.png")

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "cube", "format": "png", "filter": {"a": None}})

    assert caught.value.code == operations.USAGE_ERROR
    assert "has none" in caught.value.message


def test_the_overlay_reader_takes_the_flags_and_the_ports(monkeypatch):
    """One reader, so the two render methods cannot disagree about the names."""
    overlay_calls = []

    class FakeOverlay:
        @staticmethod
        def of(**kwargs):
            overlay_calls.append(kwargs)
            return "overlay" if any(kwargs[flag] for flag in ("ports", "interfaces", "all")) else None

    install_fake_partcad_modules(monkeypatch, {"partcad.render_overlay": {"Overlay": FakeOverlay}})
    session, _ = make_session()

    assert operations._overlay(session, {}) is None
    prices = overlay_calls[-1].pop("prices")
    assert overlay_calls[-1] == {
        "ports": False,
        "interfaces": False,
        "all": False,
        "internals": False,
        "select": None,
        "component_names": False,
        "component_prices": False,
        # The names are written unless a request says not to.
        "port_names": True,
        "interface_names": True,
        "materials": False,
    }
    # Where the prices come from travels with every overlay, and is asked only
    # by a picture that shows them.
    assert callable(prices)

    operations._overlay(session, {"with_ports": True, "ports": ["a", "b"], "with_internals": True})
    assert overlay_calls[-1]["select"] == ["a", "b"]
    assert overlay_calls[-1]["internals"] is True

    # One name is a name: a client that sends a string rather than a list of one
    # is asking for that port, not for each of its characters.
    operations._overlay(session, {"with_ports": True, "ports": "only"})
    assert overlay_calls[-1]["select"] == ["only"]

    operations._overlay(
        session,
        {
            "with_component_names": True,
            "with_component_prices": True,
            "with_port_names": False,
            "with_interface_names": False,
        },
    )
    asked = overlay_calls[-1]
    assert (asked["component_names"], asked["component_prices"]) == (True, True)
    assert (asked["port_names"], asked["interface_names"]) == (False, False)

    operations._overlay(session, {"with_materials": True})
    assert overlay_calls[-1]["materials"] is True


# ---- simulate.list and the snapshots of simulate.run ------------------------
#
# What the IDE's Validation tab is enabled by (what an object declares under
# 'qual: sim:') and what its Multibody tab shows (a run's two pictures, as
# bytes: the daemon may be on another machine).


def install_fake_simulation(monkeypatch, declared):
    def of_shape(shape):
        return declared.get(shape.name, [])

    def engine_of(ctx, simulation):
        return simulation.simulation, True

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.simulation": {
                "of_shape": of_shape,
                "engine_of": engine_of,
                "SimulationConfigError": type("SimulationConfigError", (Exception,), {}),
            }
        },
    )


def declared_simulation(name, **config):
    return types.SimpleNamespace(
        name=name,
        desc=config.get("desc"),
        scene=config.get("scene", "//builtin/scene:subject"),
        simulation=config.get("simulation"),
        validation=config.get("validation"),
    )


def test_simulate_list_names_what_an_assembly_declares_without_running_it(monkeypatch):
    install_fake_simulation(
        monkeypatch,
        {"stack": [declared_simulation("stands", desc="Nothing moves", simulation="sim-mujoco:mujoco")]},
    )
    session, _ = make_session()
    stack = FakeObject("stack")
    session.partcad_ctx.shapes[("assembly", "//:stack")] = stack

    result = operations.qual_simulations(session, {"package": "//", "object": "stack", "kind": "assembly"})

    assert result["object"] == "//:stack"
    assert result["kind"] == "assembly"
    assert result["simulations"] == [
        {
            "name": "stands",
            "desc": "Nothing moves",
            "scene": "//builtin/scene:subject",
            "simulation": "sim-mujoco:mujoco",
            "validation": None,
        }
    ]


def test_simulate_list_names_what_a_scene_declares(monkeypatch):
    """A stack of blocks is a scene, and the Validation tab lists its claims as it lists a part's."""
    install_fake_simulation(monkeypatch, {"pile": [declared_simulation("stands", simulation="sim-mujoco:mujoco")]})
    session, _ = make_session()
    session.partcad_ctx.shapes[("scene", "//:pile")] = FakeObject("pile")

    result = operations.qual_simulations(session, {"package": "//", "object": "pile", "kind": "scene"})

    assert (result["object"], result["kind"]) == ("//:pile", "scene")
    assert [entry["name"] for entry in result["simulations"]] == ["stands"]


def test_simulate_list_of_an_object_that_declares_nothing_is_empty_rather_than_an_error(monkeypatch):
    install_fake_simulation(monkeypatch, {})
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:block")] = FakeObject("block")

    result = operations.qual_simulations(session, {"package": "//", "object": "block"})

    assert result["kind"] == "part"
    assert result["simulations"] == []


def test_simulate_list_says_which_object_it_could_not_find(monkeypatch):
    install_fake_simulation(monkeypatch, {})
    session, _ = make_session()

    with pytest.raises(JsonRpcError) as raised:
        operations.qual_simulations(session, {"package": "//", "object": "nope", "kind": "assembly"})
    assert "Assembly //:nope is not found" in str(raised.value)


def test_the_thumbnails_of_a_build_vs_buy_table_come_back_as_bytes(monkeypatch):
    # Forty of them to a request: as attachments, one copy each and nothing to
    # encode; as base64 for a client that reads none, which is what it always got.
    class Measured:
        async def get_measurements_async(self, ctx):
            return {"bbox": [0, 0, 0, 1, 2, 3], "volume": 6.0}

    async def svg_thumbnail_async(ctx, obj, width, height):
        return b"<svg>%dx%d</svg>" % (width, height)

    async def part_mass_async(ctx, obj):
        return None

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.thumbnail": {"svg_thumbnail_async": svg_thumbnail_async},
            "partcad.physics": {"part_mass_async": part_mass_async},
            "partcad.sandbox_lock": {"process_slots": types.SimpleNamespace(count=2)},
        },
    )
    session, _ = make_session()
    session.partcad_ctx.shapes[("part", "//:bolt")] = Measured()

    result = operations.manufacturing_details(
        session, {"objects": [{"name": "//:bolt", "kind": "part"}, {"name": "//:nut", "kind": "part"}], "width": 32}
    )

    bolt, nut = result["items"]
    assert bolt["thumbnail"] == b"<svg>32x32</svg>"
    assert bolt["size"] == [1, 2, 3]
    assert nut["thumbnail"] is None and nut["error"] == "//:nut is not found"
    assert json.loads(framing.encode_message(result)[1])["items"][0]["thumbnail"] == base64.b64encode(
        b"<svg>32x32</svg>"
    ).decode("ascii")


def _held_run(tmp_path, session):
    """A run directory as the run holds it open ('records.Opened'), and PartCAD's records on the fake to read it."""
    from partcad import records

    session.partcad.records = records
    return records.opened(str(tmp_path / "state" / "simulate" / "0123"))


def test_the_snapshots_of_a_run_come_back_as_bytes_when_asked(tmp_path):
    session, _ = make_session()

    # Read back through the run's directory as it holds it (S1), never by the path.
    with _held_run(tmp_path, session) as record:
        (tmp_path / "state" / "simulate" / "0123" / "snapshot-before.png").write_bytes(b"\x89PNG before")
        images = handed_out.read(
            operations._inline_snapshots(
                session.partcad,
                record,
                {"before": os.path.join(record, "snapshot-before.png"), "after": os.path.join(record, "gone.png")},
            )
        )

    # The one that is there, named and typed; the one that is not is left out
    # rather than failing the run it belongs to.
    assert set(images) == {"before"}
    assert images["before"]["filename"] == "snapshot-before.png"
    assert images["before"]["extension"] == "png"
    assert images["before"]["content"] == b"\x89PNG before"


def test_the_video_of_a_run_comes_back_as_bytes_when_asked_and_its_path_is_said(tmp_path, monkeypatch):
    """What the IDE's Multibody tab plays, and 'pc qual test --simulation --video' saves: the daemon may be on another machine."""
    session, _ = make_session()
    session.partcad_ctx.projects["//"] = FakeObject("//")
    held = _held_run(tmp_path, session)
    record = held.__enter__()
    video = os.path.join(record, "video.webm")
    with open(video, "wb") as f:
        f.write(b"\x1a\x45\xdf\xa3 webm")

    class Run:
        object_name = "//:stack"
        name = "falls"
        error = None
        passed = True
        failed = False
        snapshots = {}

        def to_dict(self):
            return {"object": self.object_name, "simulation": self.name, "snapshots": {}, "video": self.video}

    Run.video = video
    Run.record = record

    async def simulate(*_args, **_kwargs):
        return [Run()]

    monkeypatch.setattr(operations, "_simulate_async", simulate)

    try:
        plain = handed_out.read(operations.qual_simulate(session, {"package": "//", "object": "stack"}))
        inline = handed_out.read(
            operations.qual_simulate(session, {"package": "//", "object": "stack", "inline": True})
        )
    finally:
        held.__exit__(None, None, None)

    assert plain["simulations"][0]["video"] == video
    assert "recording" not in plain["simulations"][0]
    recording = inline["simulations"][0]["recording"]
    assert (recording["filename"], recording["extension"]) == ("video.webm", "webm")
    assert recording["content"] == b"\x1a\x45\xdf\xa3 webm"
    assert any("video: %s" % video in m for m in session.partcad.logging.messages("info"))


def test_a_video_that_cannot_be_read_back_is_left_out_rather_than_failing_the_run(tmp_path):
    session, _ = make_session()

    with _held_run(tmp_path, session) as record:
        assert (
            handed_out.read(
                operations._inline_file(session.partcad, record, os.path.join(record, "gone.webm"), "video")
            )
            is None
        )
    # And a run whose directory is not held any more has nothing read back at all.
    assert (
        handed_out.read(operations._inline_file(session.partcad, None, str(tmp_path / "video.webm"), "video")) is None
    )
    warnings = session.partcad.logging.messages("warning")
    assert sum("Failed to read the video back" in m for m in warnings) == 2


def test_a_file_of_a_run_past_the_request_s_budget_is_left_out_and_said(tmp_path):
    """One budget for everything a method hands out: 'qual.simulate' inline is held to it too."""
    session, _ = make_session()
    budget = operations._ExportBudget(10)

    with _held_run(tmp_path, session) as record:
        (tmp_path / "state" / "simulate" / "0123" / "snapshot-before.png").write_bytes(b"12345678")
        (tmp_path / "state" / "simulate" / "0123" / "snapshot-after.png").write_bytes(b"12345678")
        images = handed_out.read(
            operations._inline_snapshots(
                session.partcad,
                record,
                {
                    "before": os.path.join(record, "snapshot-before.png"),
                    "after": os.path.join(record, "snapshot-after.png"),
                },
                budget,
            )
        )

    assert set(images) == {"before"} and budget.used == 8
    (warning,) = [m for m in session.partcad.logging.messages("warning") if "is not handed out" in m]
    assert "'after' snapshot" in warning and "8 bytes, more than the 2 bytes left" in warning


# ---- what an object is, looked up from its name ----------------------------
#
# A name is one object of its package whatever its kind, so a request that does
# not say what its object is has it looked up ('operations._kind_of'), and a
# kind flag only skips that. The fakes answer 'object_kind' from their own
# declarations and record that they were asked, which is how these tell a
# lookup from a flag taken at its word.


def test_a_render_with_no_flag_renders_the_kind_the_package_says(monkeypatch):
    session, rendered = _render_session(monkeypatch)
    root = session.partcad_ctx.projects["//"]
    root.add("assemblies", FakeObject("top"))

    operations.render_objects(session, {"package": "//", "format": "step", "object": "top"})

    assert len(rendered) == 1
    assert rendered[0]["assemblies"] == ["top"]
    assert rendered[0]["parts"] == []
    # Looked up -- once to stage it, once to render it; the second finds what
    # the first left memoized.
    assert set(root.kind_lookups) == {"top"}


def test_a_kind_flag_is_taken_at_its_word_and_nothing_is_looked_up(monkeypatch):
    """What the flags are kept for: a caller who knows, and would rather not pay for asking."""
    session, rendered = _render_session(monkeypatch)
    root = session.partcad_ctx.projects["//"]
    root.add("assemblies", FakeObject("top"))

    operations.render_objects(session, {"package": "//", "format": "step", "object": "top", "sketch": True})

    assert rendered[0]["sketches"] == ["top"]
    assert getattr(root, "kind_lookups", []) == []


def test_a_name_that_is_nothing_is_rendered_as_the_part_it_is_not(monkeypatch):
    """The miss is reported by the part getter, by the "not found" it always said."""
    session, rendered = _render_session(monkeypatch)

    operations.render_objects(session, {"package": "//", "format": "step", "object": "ghost"})

    assert rendered[0]["parts"] == ["ghost"]


def test_a_walk_over_one_name_takes_each_package_s_own_kind(monkeypatch):
    """'...:bolt' is a part in one package and an assembly in the next, and both are asked for."""
    session, _ = _render_session(monkeypatch)
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("bolt"))
    sub = FakeProject(name="//sub").add("assemblies", FakeObject("bolt"))
    session.partcad_ctx.projects["//sub"] = sub
    bare = FakeProject(name="//bare")
    session.partcad_ctx.projects["//bare"] = bare
    session.partcad_ctx.get_all_packages = lambda **_: [{"name": "//"}, {"name": "//sub"}, {"name": "//bare"}]

    operations.render_objects(session, {"package": "//", "format": "step", "object": "...:bolt"})

    assert [(r["parts"], r["assemblies"]) for r in root.render_requests] == []
    assert [(r["parts"], r["assemblies"]) for r in sub.render_requests] == [([], ["bolt"])]
    assert bare.render_requests == []


def test_a_filtered_render_needs_no_flag_for_an_assembly(monkeypatch):
    session, rendered = _render_session(monkeypatch)
    session.partcad_ctx.projects["//"].add("assemblies", FakeObject("top"))

    operations.render_objects(session, {"package": "//", "format": "step", "object": "top", "filter": {"base": None}})

    assert rendered[0]["assemblies"] == ["top"]
    assert rendered[0]["link_filter"].names() == ["base"]


def test_targets_carry_the_kind_of_each_package_s_object():
    session, _ = make_session()
    ctx = session.partcad_ctx
    ctx.projects["//"].add("parts", FakeObject("bolt"))
    ctx.projects["//sub"] = FakeProject(name="//sub").add("scenes", FakeObject("bolt"))

    targets = operations._targets(ctx, session.partcad, ["//", "//sub"], "bolt")

    assert targets == [("//", "bolt", "part"), ("//sub", "bolt", "scene")]
    # Narrowed to what the operation does anything with, a scene is nothing.
    assert operations._targets(ctx, session.partcad, ["//", "//sub"], "bolt", kinds=("part",)) == [
        ("//", "bolt", "part")
    ]
    # Said, it is looked for as that and nothing else.
    assert operations._targets(ctx, session.partcad, ["//", "//sub"], "bolt", said="scene") == [
        ("//sub", "bolt", "scene")
    ]


def test_info_with_no_flag_finds_software(monkeypatch):
    session, _ = make_session()
    firmware = FakeObject("firmware", config={"type": "raw"})
    root = session.partcad_ctx.projects["//"]
    root.add("software", firmware)
    root.get_software = lambda name: root.software.get(name)

    operations.info_object(session, {"package": "//", "object": "firmware"})

    assert "CONFIGURATION: {'type': 'raw'}" in session.partcad.logging.messages("info")


def test_a_test_run_with_no_flag_tests_the_kind_the_package_says(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    stack = FakeObject("stack")
    stack.finalized = True
    root.add("assemblies", stack)

    operations.qual_run(session, {"object": "stack"})

    # Not asked for as a part, which is what it would have been before.
    assert root.parts_requested == []
    assert root.kind_lookups == ["stack"]
    assert session.partcad.logging.messages("error") == []


def test_simulate_list_with_no_kind_finds_a_scene(monkeypatch):
    install_fake_simulation(monkeypatch, {"pile": [declared_simulation("stands", simulation="sim-mujoco:mujoco")]})
    session, _ = make_session()
    session.partcad_ctx.projects["//"].add("scenes", FakeObject("pile"))
    session.partcad_ctx.shapes[("scene", "//:pile")] = FakeObject("pile")

    result = operations.qual_simulations(session, {"package": "//", "object": "pile"})

    assert (result["object"], result["kind"]) == ("//:pile", "scene")


def test_render_inline_with_no_kind_finds_a_sketch():
    session = _inline_session()
    session.partcad_ctx.projects["//"].add("sketches", FakeObject("outline"))
    sketch = FakeRenderable("outline", kind="sketch", filename="outline.png")
    session.partcad_ctx.shapes[("sketch", "//:outline")] = sketch

    result = operations.render_inline(session, {"package": "//", "object": "outline", "format": "png"})

    assert result["filename"] == "outline.png"
    assert sketch.render_calls


def test_render_inline_refuses_an_interface_it_looked_up():
    """Looked up, an interface is refused in the words a said one is."""
    session = _inline_session()
    session.partcad_ctx.projects["//"].add("interfaces", FakeObject("port"))

    with pytest.raises(JsonRpcError) as caught:
        operations.render_inline(session, {"package": "//", "object": "port", "format": "png"})

    assert caught.value.message == (
        "Only parts, assemblies, scenes and sketches can be rendered to a file; 'interface' is none of them"
    )


# ---- safe points ------------------------------------------------------------
#
# A request whose client has cancelled it stops at the next of these, never
# inside a unit of work (see 'core.cancellation'). Outside a request they do
# nothing, which is why every test above runs without one.


def _serving_cancelled():
    token = cancellation.CancelToken()
    token.start()
    token.cancel()
    return cancellation.serving(token)


def test_a_cancelled_request_stops_before_it_builds_the_object_it_names():
    session, seen = make_session()
    assembly = FakeShape()
    session.partcad_ctx.shapes[("assembly", "//:top")] = assembly

    with _serving_cancelled(), pytest.raises(cancellation.RequestCancelled):
        operations.inspect_assembly(session, {"package": "//", "name": "top"})

    assert assembly.shown is False
    # Not reported as shown: the extension's inspection counts this request out by its error.
    assert (events.SHOW_PART_DONE, None) not in seen


def test_a_request_cancelled_while_its_subassemblies_are_looked_at_stops_before_the_build():
    session, _ = make_session()
    token = cancellation.CancelToken()
    token.start()

    class CancelledWhileLooking(FakeShape):
        async def get_uncached_subassemblies_async(self, ctx):
            token.cancel()
            return []

    assembly = CancelledWhileLooking()
    session.partcad_ctx.shapes[("assembly", "//:top")] = assembly

    with cancellation.serving(token), pytest.raises(cancellation.RequestCancelled):
        operations.instantiate_assembly(session, {"package": "//", "name": "top"})

    assert assembly.instantiated is False
    assert assembly not in session.staged


def test_a_cancelled_table_stops_at_the_next_row_rather_than_failing_every_row(monkeypatch):
    token = cancellation.CancelToken()
    token.start()
    drawn = []

    class Measured:
        async def get_measurements_async(self, ctx):
            return {}

    async def svg_thumbnail_async(ctx, obj, width, height):
        drawn.append(obj)
        # The client moves on while the first row is being drawn.
        token.cancel()
        return b"<svg/>"

    async def part_mass_async(ctx, obj):
        return None

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.thumbnail": {"svg_thumbnail_async": svg_thumbnail_async},
            "partcad.physics": {"part_mass_async": part_mass_async},
            # One row at a time, so the others are still waiting for their turn.
            "partcad.sandbox_lock": {"process_slots": types.SimpleNamespace(count=1)},
        },
    )
    session, _ = make_session()
    rows = []
    for n in range(5):
        session.partcad_ctx.shapes[("part", "//:p%d" % n)] = Measured()
        rows.append({"name": "//:p%d" % n, "kind": "part"})

    with cancellation.serving(token), pytest.raises(cancellation.RequestCancelled):
        operations.manufacturing_details(session, {"objects": rows})

    assert len(drawn) == 1


def test_a_cancelled_recursive_render_starts_no_package_it_has_not_started(monkeypatch):
    session, rendered = _render_session(monkeypatch)
    for name in ("//a", "//b", "//c"):
        session.partcad_ctx.projects[name] = FakeProject(name=name)

    with _serving_cancelled(), pytest.raises(cancellation.RequestCancelled):
        asyncio.run(
            operations._render_packages_async(
                session.partcad,
                session.partcad_ctx,
                {},
                ["//a", "//b", "//c"],
                "step",
                None,
                None,
                None,
                False,
            )
        )

    assert rendered == []


# ---- plugin.login ------------------------------------------------------------


class FakeLoginPlugin:
    """A plugin whose 'login' wants the browser once, then takes what it brought."""

    def __init__(self):
        self.asked = []

    async def login(self, browser=(), check=False, non_interactive=False, values=None):
        self.asked.append((list(browser), check, non_interactive, dict(values or {})))
        if values:
            return {"parameters": {"token": values["t"]}, "message": "Logged in as ann"}
        if not browser:
            spec = {"url": "https://example.com/login", "capture": [{"name": "t"}]}
            return {"instructions": spec} if non_interactive else {"browser": spec}
        return {"parameters": {"token": browser[0]["t"]}, "message": "Logged in as ann"}


class FakeLoginUnsupported(Exception):
    pass


def _login_session(monkeypatch, kind="repository"):
    install_fake_partcad_modules(monkeypatch, {"partcad.plugin": {"LoginUnsupported": FakeLoginUnsupported}})
    session, _ = make_session()
    project = session.partcad_ctx.projects["//"]
    plugin = FakeLoginPlugin()
    configs = {"repository": {}, "provider": {}}
    configs[kind]["auth"] = {"type": "basic"}
    project.get_repository_config = lambda name: configs["repository"].get(name)
    project.get_provider_config = lambda name: configs["provider"].get(name)
    project.get_repository = lambda name: plugin
    project.get_provider = lambda name: plugin
    return session, plugin


@pytest.mark.parametrize("kind", ["repository", "provider"])
def test_a_login_step_that_needs_the_browser_says_what_it_is_to_do(monkeypatch, kind):
    session, plugin = _login_session(monkeypatch, kind)
    step = operations.plugin_login(session, {"plugin": "//:auth"})
    assert step == {
        "plugin": "//:auth",
        "status": "browser",
        "spec": {"url": "https://example.com/login", "capture": [{"name": "t"}]},
    }


def test_the_next_step_hands_the_plugin_what_the_browser_brought(monkeypatch):
    session, plugin = _login_session(monkeypatch)
    step = operations.plugin_login(session, {"plugin": ":auth", "browser": [{"t": "abc"}]})
    assert step == {
        "plugin": "//:auth",
        "status": "done",
        "parameters": {"token": "abc"},
        "message": "Logged in as ann",
    }
    assert plugin.asked == [([{"t": "abc"}], False, False, {})]


def test_with_nobody_to_use_a_browser_the_step_is_instructions(monkeypatch):
    session, plugin = _login_session(monkeypatch)
    step = operations.plugin_login(session, {"plugin": "//:auth", "non_interactive": True})
    assert step == {
        "plugin": "//:auth",
        "status": "instructions",
        "spec": {"url": "https://example.com/login", "capture": [{"name": "t"}]},
    }
    assert plugin.asked == [([], False, True, {})]


def test_values_handed_over_reach_the_plugin_and_a_check_says_so(monkeypatch):
    session, plugin = _login_session(monkeypatch)
    step = operations.plugin_login(
        session, {"plugin": "//:auth", "non_interactive": True, "check": True, "values": {"t": "xyz"}}
    )
    assert step["status"] == "done" and step["parameters"] == {"token": "xyz"}
    assert plugin.asked == [([], True, True, {"t": "xyz"})]
    with pytest.raises(JsonRpcError, match="'values' must map"):
        operations.plugin_login(session, {"plugin": "//:auth", "values": ["t=1"]})


def test_a_login_names_a_plugin_the_package_declares(monkeypatch):
    session, _ = _login_session(monkeypatch)
    with pytest.raises(JsonRpcError, match="declares no repository or provider 'nope'"):
        operations.plugin_login(session, {"plugin": "//:nope"})
    with pytest.raises(JsonRpcError, match="as '<package>:<plugin>'"):
        operations.plugin_login(session, {"plugin": "auth"})


def test_a_plugin_with_no_login_is_a_failed_step_not_an_error(monkeypatch):
    session, plugin = _login_session(monkeypatch)

    async def unsupported(browser=(), check=False, non_interactive=False, values=None):
        raise FakeLoginUnsupported("//:auth has no login method")

    plugin.login = unsupported
    assert operations.plugin_login(session, {"plugin": "//:auth"}) == {
        "plugin": "//:auth",
        "status": "failed",
        "message": "//:auth has no login method",
    }


# ---- compare.objects ---------------------------------------------------------
#
# 'pc compare <reference> <current>'. What the comparison finds is
# 'partcad.compare', tested beside it; what is pinned here is which two objects
# are read against each other and in which order, what is refused before
# anything is built, and that the report is printed unless JSON was asked for.


def _percent_limit(raw):
    """'partcad.compare.percent_limit', as far as these tests need it."""
    try:
        value = float(str(raw).strip().rstrip("%"))
    except ValueError:
        return None
    return value if value >= 0 else None


def _compare_session(answer=None, fails=None):
    """A session with the parts 'old' and 'new' and a sketch, whose 'partcad.compare' records each comparison asked for."""
    session, _ = make_session()
    asked = []

    async def compare_async(ctx, reference, current, spacing=None, limits=None, worst=10, displacement=False):
        """Record the comparison, and answer with 'answer' or raise 'fails'."""
        asked.append(
            {
                "reference": reference,
                "current": current,
                "spacing": spacing,
                "limits": limits,
                "worst": worst,
                "displacement": displacement,
            }
        )
        if fails is not None:
            raise fails
        return dict(answer or {"passed": None})

    session.partcad.compare = types.SimpleNamespace(
        KINDS=("part", "assembly"),
        WORST=10,
        percent_limit=_percent_limit,
        compare_async=compare_async,
        format_report=lambda report: ["reference: ...", "the current object passes"],
    )
    project = session.partcad_ctx.projects["//"]
    for name in ("old", "new"):
        project.parts[name] = FakeObject(name, project_name="//")
        session.partcad_ctx.shapes[("part", "//:" + name)] = project.parts[name]
    project.sketches["outline"] = FakeObject("outline", project_name="//")
    return session, asked


def test_compare_reads_the_current_object_against_the_reference():
    """The two objects in the order named, the options as given, and the report printed."""
    session, asked = _compare_session({"passed": False})

    report = operations.compare_objects(
        session,
        {
            "object": "old",
            "current": "new",
            "surface_distance": 0.5,
            "displacement": True,
            "max_volume_difference": "5%",
            "max_displacement_difference": 1,
            "max_mass_difference": 2,
            "worst": 3,
        },
    )

    assert report == {"passed": False}
    ((call,),) = [asked]
    assert call["reference"].name == "old"
    assert call["current"].name == "new"
    assert call["spacing"] == 0.5
    assert call["limits"] == {"volume": 5.0, "displacement": 1.0, "mass": 2.0}
    assert call["worst"] == 3
    assert call["displacement"] is True
    infos = [message for level, message in session.partcad.logging.records if level == "info"]
    assert infos == ["reference: ...", "the current object passes"]


def test_compare_prints_nothing_when_asked_for_json():
    """With 'json' the report is only returned, for the client to print."""
    session, asked = _compare_session()
    operations.compare_objects(session, {"object": "old", "current": "new", "json": True})
    assert len(asked) == 1
    assert asked[0]["spacing"] is None
    assert asked[0]["limits"] == {}
    assert asked[0]["displacement"] is False
    assert [record for record in session.partcad.logging.records if record[0] == "info"] == []


@pytest.mark.parametrize(
    "params, words",
    [
        ({"object": "old"}, "No current object is given"),
        ({"current": "new"}, "No reference object is given"),
        ({"object": "old", "current": "gone"}, "The current object //:gone is not found"),
        ({"object": "outline", "current": "new"}, "the reference object //:outline is a sketch"),
        ({"object": "...:old", "current": "new"}, "Name the reference object without the '...'"),
        ({"object": "old", "current": "new", "surface_distance": 0}, "has to be more than 0"),
        ({"object": "old", "current": "new", "surface_distance": "far"}, "has to be a number"),
        ({"object": "old", "current": "new", "max_mass_difference": "-1"}, "The mass limit has to be"),
        ({"object": "old", "current": "new", "max_displacement_difference": "x"}, "The displacement limit has to be"),
        ({"object": "old", "current": "new", "worst": -1}, "'worst' has to be a whole number"),
    ],
)
def test_compare_refuses_what_it_cannot_read_before_anything_is_built(params, words):
    """Every request it cannot read is a usage error, before anything is compared."""
    session, asked = _compare_session()
    with pytest.raises(JsonRpcError) as caught:
        operations.compare_objects(session, params)
    assert caught.value.code == operations.USAGE_ERROR
    assert words in str(caught.value)
    assert asked == []


def test_compare_builds_an_assembly_s_sub_assemblies_first():
    """An assembly is staged first, as for every request that builds one."""
    session, asked = _compare_session()
    session.partcad_ctx.projects["//"].assemblies["frame"] = FakeObject("frame", project_name="//")
    _assembly_with(session, "//:frame", uncached=[("//", "rail")])

    with pytest.raises(JsonRpcError) as caught:
        operations.compare_objects(session, {"object": "old", "current": "frame"})

    assert [entry["name"] for entry in _retry_error(caught)] == ["rail"]
    assert asked == []


def test_compare_says_what_the_sandbox_refused_to_measure_as_a_usage_error():
    """The sandbox's refusal to measure is a usage error that keeps its message."""
    session, _ = _compare_session(fails=ValueError("measure them at least 0.5 mm apart"))
    with pytest.raises(JsonRpcError) as caught:
        operations.compare_objects(session, {"object": "old", "current": "new", "surface_distance": 0.01})
    assert caught.value.code == operations.USAGE_ERROR
    assert "at least 0.5 mm apart" in str(caught.value)


def test_compare_reloads_the_package_of_either_object():
    """A hand-edited 'partcad.yaml' of either object's package is read again."""
    session, _ = _compare_session()
    targets, recursive = operations._config_check_targets(
        session.partcad_ctx, {"object": "//a:old", "current": "//b:new"}
    )
    assert targets == ["//a", "//b"]
    assert recursive is False


def test_a_request_reloads_the_packages_of_the_shops_tools():
    """A printer is in the shop's package, which the object's need not declare: an edit to it is read by the next request."""
    session, _ = _compare_session()
    targets, _recursive = operations._config_check_targets(
        session.partcad_ctx,
        {
            "object": "//a:old",
            "tools": {"3d-printer": "//shop/printers:mini", "driver": "//a:screwdriver", "cnc": None},
        },
    )
    assert targets == ["//a", "//shop/printers"]


# ---- the compound ------------------------------------------------------------
#
# `pc export --compound` (and the MCP `export` tool, through `render.inline`), `pc
# import assembly --compound` and `pc adhoc convert part --compound`: an assembly
# or a scene handed out as one part, its compound (see `partcad.assembly_compound`).
# What is pinned is that every request that takes it hands it on, that one that
# does not ask hands on nothing, and that a value that is not a flag is refused.


def test_a_render_hands_compound_on(monkeypatch):
    session, rendered = _render_session(monkeypatch)

    operations.render_objects(session, {"package": "//", "format": "step", "compound": True})

    assert rendered and rendered[0]["compound"] is True


def test_a_render_of_one_assembly_hands_compound_on(monkeypatch):
    session, rendered = _render_session(monkeypatch)
    session.partcad_ctx.shapes[("assembly", "//:top")] = FakeShape(name="top", kind="assembly")

    operations.render_objects(
        session, {"package": "//", "format": "step", "object": "top", "assembly": True, "compound": True}
    )

    assert len(rendered) == 1
    assert rendered[0]["compound"] is True


def test_a_render_that_does_not_ask_for_the_compound_asks_for_none(monkeypatch):
    session, rendered = _render_session(monkeypatch)

    operations.render_objects(session, {"package": "//", "format": "step"})

    assert rendered[0]["compound"] is False


def test_a_compound_that_is_not_a_flag_is_a_usage_error(monkeypatch):
    session, rendered = _render_session(monkeypatch)

    def as_flag(value, name):
        raise ValueError("'%s' must be true or false, got: %r" % (name, value))

    session.partcad.output.as_flag = as_flag

    with pytest.raises(JsonRpcError) as caught:
        operations.render_objects(session, {"package": "//", "format": "step", "compound": "sometimes"})

    assert caught.value.code == operations.USAGE_ERROR
    assert "'compound' must be true or false" in caught.value.message
    assert rendered == []


class _CompoundConverter(FakeConverter):
    """A ``convert_cad_file`` that takes the compound, as the real one does."""

    def __call__(self, input_filename, input_type, output_filename, output_type, compound=False):
        super().__call__(input_filename, input_type, output_filename, output_type)
        self.calls[-1] = self.calls[-1] + (compound,)


def test_adhoc_convert_hands_compound_on(monkeypatch, tmp_path):
    part = _CompoundConverter()
    install_fake_convert(monkeypatch, part=part)
    session, _ = make_session()
    source = tmp_path / "robot.step"

    operations.adhoc_convert(
        session,
        {"kind": "part", "input_filename": str(source), "output_type": "stl", "compound": True},
    )

    assert part.calls == [(str(source), "step", str(tmp_path / "robot.stl"), "stl", True)]


def test_adhoc_convert_asks_a_sketch_for_no_compound(monkeypatch, tmp_path):
    install_fake_convert(monkeypatch)
    session, _ = make_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.adhoc_convert(
            session,
            {"kind": "sketch", "input_filename": str(tmp_path / "a.svg"), "output_type": "dxf", "compound": True},
        )

    assert caught.value.code == operations.USAGE_ERROR


def test_an_assembly_imported_as_its_compound_is_said_to_be_a_part(monkeypatch, tmp_path):
    imported = []

    def import_assy_action(project, assembly_type, source, config, compound=False, replace=False):
        imported.append((assembly_type, source, compound))
        return "robot"

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.actions.assembly": {"import_assy_action": import_assy_action},
            # What 'import_object' catches a refusal as, imported before it
            # dispatches: without it this test needs the real one loaded first.
            "partcad.exception": {"AlreadyDeclared": _AlreadyDeclared},
        },
    )
    session, _ = make_session()
    source = tmp_path / "robot.urdf"
    source.write_text("<robot name='robot'/>")

    answer = operations.import_object(
        session,
        {"obj_kind": "assembly", "source": str(source), "assembly_type": "urdf", "package": "//", "compound": True},
    )

    assert imported == [("urdf", str(source), True)]
    assert answer == {"name": "robot", "kind": "part"}


class _AssemblyNotPart(ValueError):
    """Stands in for 'partcad.assembly_file.AssemblyNotPart'."""


class _AlreadyDeclared(ValueError):
    """Stands in for 'partcad.exception.AlreadyDeclared'."""


def _part_import(monkeypatch, tmp_path, error=None):
    imported = []

    def import_part_action(project, part_type, name, source, config, target_format=None, compound=False, replace=False):
        imported.append((part_type, name, target_format, compound))
        if error is not None:
            raise error

    install_fake_partcad_modules(
        monkeypatch,
        {
            "partcad.actions.part": {"import_part_action": import_part_action},
            "partcad.assembly_file": {"AssemblyNotPart": _AssemblyNotPart},
            "partcad.exception": {"AlreadyDeclared": _AlreadyDeclared},
        },
    )
    source = tmp_path / "AeroAssembly.step"
    source.write_text("ISO-10303-21;")
    return imported, source


def test_a_part_import_hands_compound_on(monkeypatch, tmp_path):
    imported, source = _part_import(monkeypatch, tmp_path)
    session, _ = make_session()

    answer = operations.import_object(
        session, {"obj_kind": "part", "source": str(source), "part_type": "step", "package": "//", "compound": True}
    )

    assert imported == [("step", "AeroAssembly", None, True)]
    assert answer == {"name": "AeroAssembly"}


def test_an_assembly_refused_as_a_part_is_a_usage_error_and_no_failure(monkeypatch, tmp_path):
    """Nothing was imported and the message says what to do: no traceback in the log for it."""
    refusal = _AssemblyNotPart("'AeroAssembly.step' holds an assembly (...), not a part. Import it with '--compound'")
    imported, source = _part_import(monkeypatch, tmp_path, error=refusal)
    session, _ = make_session()

    with pytest.raises(JsonRpcError) as caught:
        operations.import_object(
            session, {"obj_kind": "part", "source": str(source), "part_type": "step", "package": "//"}
        )

    assert imported == [("step", "AeroAssembly", None, False)]
    assert caught.value.code == operations.USAGE_ERROR
    assert caught.value.message == str(refusal)
    assert session.partcad.logging.messages("exception") == []


def test_cae_analyze_hands_the_runs_implementation_parameters_for_its_analysis():
    """'-I': what is for this analysis, as written; checking it against the declaration is the shape's."""
    session, part = make_cae_session()

    operations.cae_analyze(
        session,
        {
            "package": "//",
            "object": "bracket",
            "analysis": "fea",
            "impl_params": ["mesh_size=0.1", "fea.mesh_size=0.02", "self_weight=false"],
        },
    )

    assert part.calls[0]["impl_params"] == {"mesh_size": "0.02", "self_weight": "false"}


def test_cae_analyze_without_implementation_parameters_asks_as_it_always_did():
    session, part = make_cae_session()
    operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "impl_params": []})
    assert "impl_params" not in part.calls[0]


def test_cae_analyze_hands_on_the_runs_remesh_and_only_when_it_gives_one():
    """A plugin's full name, '{plugin, with}', or false for none; absent or null, the scenario decides."""
    quadwild = "//pub/feature/remesh/quadwild-bimdf:quadmesh"
    asked = {"package": "//", "object": "bracket", "analysis": "fea"}
    for remesh, expected in (
        (quadwild + ";quadSize=2", quadwild + ";quadSize=2"),
        ({"plugin": quadwild, "with": {"quadSize": 2}}, {"plugin": quadwild, "with": {"quadSize": 2}}),
        (False, False),
        ("", ""),
    ):
        session, part = make_cae_session()
        operations.cae_analyze(session, dict(asked, remesh=remesh))
        assert part.calls[0]["remesh"] == expected
    for given in ({}, {"remesh": None}):
        session, part = make_cae_session()
        operations.cae_analyze(session, dict(asked, **given))
        assert "remesh" not in part.calls[0]


def test_cae_analyze_says_what_each_scenario_is_remeshed_with_by_its_own_say():
    quadwild = "//pub/feature/remesh/quadwild-bimdf:quadmesh"
    config = {"fea": {"loaded": {"fix": ["m3"], "remesh": {"plugin": quadwild, "with": {"quadSize": 2}}}}}
    session, _part = make_cae_session(FakeAnalysablePart("bracket", config=config))
    result = operations.cae_analyze(session, {"package": "//", "object": "bracket", "analysis": "fea", "json": True})
    assert result["analyses"][0]["remesh"] == quadwild + ";quadSize=2"


def test_a_run_that_fails_says_the_remesh_it_was_asked_for_not_the_scenario_s():
    """'false' over a scenario that remeshes is none, and a run's own name is that one, whatever then failed."""
    quadwild = "//pub/feature/remesh/quadwild-bimdf:quadmesh"
    config = {"fea": {"loaded": {"fix": ["m3"], "remesh": quadwild + ";quadSize=2"}}}
    asked = {"package": "//", "object": "bracket", "analysis": "fea", "json": True}
    for given, said in (
        ({}, quadwild + ";quadSize=2"),
        ({"remesh": False}, None),
        ({"remesh": ""}, None),
        ({"remesh": {"plugin": quadwild, "with": {"quadSize": 1}}}, quadwild + ";quadSize=1"),
        ({"remesh": "quadwild"}, "quadwild"),
        # A mapping that cannot be read is said as written, not as none.
        ({"remesh": {"plugin": "", "with": {"quadSize": 1}}}, '{"plugin": "", "with": {"quadSize": 1}}'),
    ):
        part = FakeAnalysablePart("bracket", config=config, error=Exception("the solver died"))
        session, _part = make_cae_session(part)
        result = operations.cae_analyze(session, dict(asked, **given))
        (entry,) = result["analyses"]
        assert entry["error"], given
        assert entry["remesh"] == said, given


def test_cae_analyze_keeps_a_result_per_remesh():
    """A section of a result remeshed one way is not a section of one remeshed another."""
    ctx = FakeContext()
    plain = operations._cae_run_key(ctx, "//:bracket", "fea", "loaded", {})
    remeshed = operations._cae_run_key(ctx, "//:bracket", "fea", "loaded", {"remesh": "//x:quadmesh"})
    none = operations._cae_run_key(ctx, "//:bracket", "fea", "loaded", {"remesh": False})
    assert len({plain, remeshed, none}) == 3


def test_cae_analyze_refuses_a_parameter_for_another_analysis():
    session, part = make_cae_session()
    with pytest.raises(JsonRpcError) as caught:
        operations.cae_analyze(
            session, {"package": "//", "object": "bracket", "analysis": "fea", "impl_params": ["cfd.viscosity=1"]}
        )
    assert caught.value.code == operations.USAGE_ERROR
    assert "is for the 'cfd' analysis" in str(caught.value)
    assert part.calls == []


def test_a_whole_package_test_run_hands_the_implementation_parameters_on(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))

    operations.qual_run(session, {"impl_params": ["fea.mesh_size=0.02"]})

    assert root.tested_kwargs["test_ctx"]["impl_params"] == {"fea.mesh_size": "0.02"}
    # And the receipt says what each check was asked with.
    assert root.tested_kwargs["recorder"].given == {"impl_params": {"fea.mesh_size": "0.02"}}


def test_a_qual_run_without_implementation_parameters_hands_on_no_context(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))

    operations.qual_run(session, {})

    # What it is handed besides is where to note each verdict for the receipt.
    assert set(root.tested_kwargs) == {"recorder"}


def test_a_qual_run_refuses_an_implementation_parameter_that_is_not_an_assignment(monkeypatch):
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    with pytest.raises(JsonRpcError) as caught:
        operations.qual_run(session, {"impl_params": ["mesh_size"]})
    assert caught.value.code == operations.USAGE_ERROR


# ---- cae.parameters / the implementations 'pc info' lists -------------------

SOLVER = {
    "cae": {
        "fea": {
            "path": "solve.py",
            "extension": "glb",
            "mesh_size": 0.05,
            "parameters": {"order": {"type": "int", "default": 2, "min": 1, "max": 2, "desc": "Element order"}},
        }
    }
}


def _solver_session():
    session, _ = make_cae_session()
    # A copy all the way down: a test that adds a file type must not add it for the next.
    session.partcad_ctx.projects["//solver"] = FakeProject(name="//solver", config_obj=copy.deepcopy(SOLVER))
    return session


def test_cae_params_lists_what_the_implementation_named_declares():
    session = _solver_session()

    result = operations.cae_params(session, {"analysis": "fea", "implementation": "//solver:fea", "json": True})

    assert result["implementation"] == "//solver:fea"
    assert [row["name"] for row in result["parameters"]] == ["order", "mesh_size", "timeout"]
    assert result["parameters"][0] == {
        "name": "order",
        "type": "int",
        "default": 2,
        "min": 1,
        "max": 2,
        "desc": "Element order",
    }
    # '--json' prints nothing through the log; the table is what the plain run prints.
    assert session.partcad.logging.messages("info") == []


def test_cae_params_of_a_package_alone_reads_the_file_type_named_after_the_analysis_and_prints_the_table():
    session = _solver_session()

    operations.cae_params(session, {"analysis": "fea", "implementation": "//solver"})

    (table,) = session.partcad.logging.messages("info")
    assert table.startswith("//solver:fea: 3 parameter(s):")
    assert "\torder\tint\t2\tmin 1; max 2\tElement order" in table.splitlines()


def test_cae_params_without_an_implementation_reads_the_configured_default():
    session = _solver_session()
    session.partcad_ctx.user_config.cae_implementation = lambda analysis: "//solver:" + analysis
    assert operations.cae_params(session, {"analysis": "fea", "json": True})["implementation"] == "//solver:fea"


@pytest.mark.parametrize(
    "request_, words",
    [
        ({"analysis": "acoustic"}, "Unknown analysis 'acoustic'"),
        ({"analysis": "fea", "implementation": "//nowhere:fea"}, "is not found: //nowhere"),
        ({"analysis": "cfd", "implementation": "//solver:cfd"}, "declares no 'cfd' analysis"),
    ],
)
def test_cae_params_refuses_what_leaves_nothing_to_list(request_, words):
    session = _solver_session()
    with pytest.raises(JsonRpcError) as caught:
        operations.cae_params(session, request_)
    assert caught.value.code == operations.USAGE_ERROR
    assert words in str(caught.value)


def test_info_of_a_package_that_implements_an_analysis_lists_its_parameters():
    """'pc info -P //pub/feature/cae/calculix' says what can be tuned, not only what the package is."""
    session = _solver_session()

    operations.info_object(session, {"package": "//solver"})

    tables = [m for m in session.partcad.logging.messages("info") if m.startswith("INFO: analysis: ")]
    assert len(tables) == 1
    assert tables[0].startswith("INFO: analysis: //solver:fea: 3 parameter(s):")
    assert "\tmesh_size\tfloat\t0.05" in tables[0].splitlines()


# ---- cae.info / sim.info / sim.params / params.object ------------------------


def test_cae_info_says_who_runs_the_analysis_and_why_and_what_it_is():
    session = _solver_session()
    session.partcad_ctx.projects["//solver"].config_obj["desc"] = "A solver"

    result = operations.cae_info(session, {"analysis": "fea", "implementation": "//solver:fea", "json": True})

    assert result["implementation"] == "//solver:fea"
    assert result["source"] == "'-i'"
    described = result["described"]
    assert (described["package_desc"], described["path"], described["extension"]) == ("A solver", "solve.py", "glb")
    assert [row["name"] for row in described["parameters"]] == ["order", "mesh_size", "timeout"]
    assert result["object"] is None and result["scenarios"] is None
    # The names a scenario's 'validation:' reads, whoever implements the analysis.
    assert result["measurements"]["peak_von_mises"] == {
        "unit": "MPa",
        "desc": "the highest von Mises stress anywhere in the part",
    }
    assert list(result["measurements"]) == ["peak_von_mises", "peak_displacement", "reaction"]


def test_cae_info_of_the_default_names_the_option_it_came_from_and_logs_the_description():
    session = _solver_session()
    session.partcad_ctx.user_config.cae_implementation = lambda analysis: "//solver:" + analysis

    result = operations.cae_info(session, {"analysis": "fea"})

    assert result["source"] == "the user configuration's 'caeFeaImplementation'"
    logged = session.partcad.logging.messages("info")
    assert logged[0] == ("INFO: Analysis: fea, run by //solver:fea (the user configuration's 'caeFeaImplementation')")
    assert "INFO: Extension: glb" in logged
    assert any(line.startswith("INFO: Parameters: //solver:fea: 3 parameter(s):") for line in logged)
    assert (
        "INFO: Measurement a 'validation:' reads: reaction, in N: "
        + ("the magnitude of the total force the fixtures hold the part with")
        in logged
    )


def test_cae_info_of_a_printed_part_lists_what_is_stated_and_what_is_still_to_be(monkeypatch):
    session, part = _printed(
        monkeypatch, missing=["the chamber temperature: 'manufacturing: fff: chamberTemperature:'"]
    )
    config = copy.deepcopy(SOLVER)
    config["cae"]["warpage"] = {"path": "solve.py", "extension": "npz"}
    config["cae"]["warpage"]["parameters"] = {"license_key": {"type": "string", "default": ""}}
    session.partcad_ctx.projects["//solver"] = FakeProject(name="//solver", config_obj=config)
    key = "a-licence-key-of-somebody"
    given = {"//solver:warpage": {"license_key": key}}
    session.partcad_ctx.user_config.parameter_config = types.SimpleNamespace(to_dict=lambda: given)
    solver = session.partcad_ctx.projects["//solver"]
    part._analysis_implementation = lambda *args, **kwargs: (solver, "warpage")
    part._output_getopts = lambda *args, **kwargs: (config["cae"]["warpage"], None)
    request = {"analysis": "warpage", "implementation": "//solver:warpage", "package": "//", "object": "bracket"}

    result = operations.cae_info(session, request)

    assert result["process"] == PROCESS
    assert result["missing"] == ["the chamber temperature: 'manufacturing: fff: chamberTemperature:'"]
    logged = "\n".join(session.partcad.logging.messages("info"))
    assert "INFO: Bed: 60 C" in logged
    assert "INFO: Chamber: not stated ('chamberTemperature:')" in logged
    assert "INFO: Missing: the chamber temperature" in logged
    # The key is said to be given, and is nowhere in what is answered or logged.
    assert key not in logged and key not in json.dumps(result)
    row = [row for row in result["described"]["parameters"] if row["name"] == "license_key"][0]
    assert "<scrubbed>" in json.dumps(row)


ENGINE = {
    "desc": "Physics",
    "simulation": {
        "mujoco": {
            "path": "simulate.py",
            "format": "mjcf",
            "duration": 10.0,
            "parameters": {"samples": {"type": "int", "default": 0, "min": 0, "desc": "Frames kept"}},
        }
    },
}


def _engine_session():
    session, _ = make_session()
    session.partcad_ctx.projects["//engine"] = FakeProject(name="//engine", config_obj=ENGINE)
    return session


def test_sim_params_lists_what_the_engine_declares():
    session = _engine_session()

    result = operations.sim_params(session, {"engine": "//engine:mujoco", "json": True})

    assert result["engine"] == "//engine:mujoco"
    assert [row["name"] for row in result["parameters"]] == ["samples", "duration", "timeout"]
    assert result["parameters"][0]["desc"] == "Frames kept"


def test_sim_info_describes_the_engine_and_its_format():
    session = _engine_session()

    result = operations.sim_info(session, {"engine": "//engine:mujoco"})

    assert result["described"]["format"] == "mjcf"
    assert result["source"] == "'-e'"
    logged = session.partcad.logging.messages("info")
    assert logged[0] == "INFO: Engine: //engine:mujoco ('-e')"
    assert "INFO: Format: mjcf" in logged


@pytest.mark.parametrize(
    "request_, words",
    [
        ({}, "Name a simulation engine"),
        ({"engine": "//engine:gazebo"}, "declares no simulation 'gazebo'"),
        ({"engine": "//nowhere:mujoco"}, "is not found"),
    ],
)
def test_sim_params_refuses_what_names_no_engine(request_, words):
    session = _engine_session()
    with pytest.raises(JsonRpcError) as caught:
        operations.sim_params(session, request_)
    assert caught.value.code == operations.USAGE_ERROR
    assert words in str(caught.value)


def test_sim_info_of_an_object_reads_the_engine_its_simulation_names_and_lists_them_all():
    session = _engine_session()
    simulations = {
        "stands": {"path": "//engine:mujoco", "desc": "Stays up", "params": {"duration": 3}},
        "falls": {"path": "//engine:mujoco"},
    }
    stack = FakeObject("stack", config={"qual": {"sim": simulations}})
    stack.project_name = "//"
    session.partcad_ctx.projects["//"].add("parts", stack)
    session.partcad_ctx.shapes[("part", "//:stack")] = stack

    result = operations.sim_info(session, {"package": "//", "object": "stack", "simulation": "falls", "json": True})

    assert result["source"] == "the 'path:' of the simulation 'falls'"
    assert [entry["name"] for entry in result["simulations"]] == ["stands", "falls"]
    assert result["simulations"][0]["params"] == {"duration": 3}
    assert result["simulations"][0]["desc"] == "Stays up"


def test_params_object_lists_the_parameters_an_object_declares():
    session, _ = make_session()
    bolt = FakeObject(
        "bolt",
        config={
            "parameters": {
                "length": {"type": "float", "default": 10, "min": 1, "desc": "Shank length"},
                "size": "M4",
            }
        },
    )
    session.partcad_ctx.projects["//"].add("parts", bolt)
    session.partcad_ctx.shapes[("part", "//:bolt")] = bolt

    result = operations.params_object(session, {"package": "//", "object": "bolt", "json": True})

    assert (result["object"], result["kind"]) == ("//:bolt", "part")
    assert result["parameters"] == [
        {"name": "length", "type": "float", "default": 10, "min": 1, "desc": "Shank length"},
        {"name": "size", "type": "string", "default": "M4"},
    ]
    # Read, never rewritten: the short form stays as the package wrote it.
    assert bolt.config["parameters"]["size"] == "M4"


def test_params_object_refuses_what_is_not_there():
    session, _ = make_session()
    with pytest.raises(JsonRpcError) as caught:
        operations.params_object(session, {"package": "//", "object": "nothing"})
    assert caught.value.code == operations.USAGE_ERROR


def test_a_qual_run_takes_implementation_parameters_as_a_mapping_too(monkeypatch):
    """What an agent sends, typed; 'pc' sends the same as a list."""
    install_fake_tests(monkeypatch)
    session, _ = make_session()
    root = session.partcad_ctx.projects["//"]
    root.add("parts", FakeObject("widget"))

    operations.qual_run(session, {"impl_params": {"fea.mesh_size": 0.02}})

    assert root.tested_kwargs["test_ctx"]["impl_params"] == {"fea.mesh_size": 0.02}


@pytest.mark.parametrize("operation", ["cae_info", "cae_params"])
def test_an_analysis_with_part_values_and_no_part_is_refused(operation):
    session = _solver_session()
    with pytest.raises(JsonRpcError) as caught:
        getattr(operations, operation)(
            session, {"analysis": "fea", "implementation": "//solver:fea", "params": ["length=3"]}
        )
    assert "no object to give them to" in str(caught.value)


def test_an_engine_with_object_values_and_no_object_is_refused():
    session = _engine_session()
    with pytest.raises(JsonRpcError) as caught:
        operations.sim_params(session, {"engine": "//engine:mujoco", "params": ["length=3"]})
    assert "no object to give them to" in str(caught.value)


def test_info_of_a_package_names_the_whole_command_that_says_the_rest():
    session = _solver_session()
    session.partcad_ctx.projects["//solver"].config_obj["cae"]["plot"] = {"path": "plot.py", "extension": "png"}

    operations.info_object(session, {"package": "//solver"})

    tables = [m for m in session.partcad.logging.messages("info") if m.startswith("INFO: analysis: ")]
    assert "('pc cae info fea -i //solver:fea' says the rest)" in tables[0]
    # A file type named after no analysis runs whichever is asked of it.
    assert "('pc cae info <analysis> -i //solver:plot' says the rest)" in tables[1]


def test_params_object_of_an_interface_lists_what_it_is_built_with_and_not_how_it_moves():
    session, _ = make_session()
    rail = FakeObject(
        "rail",
        config={"parameters": {"width": {"type": "float", "default": 20}, "moveX": None, "turnZ": [0, 90]}},
    )
    session.partcad_ctx.projects["//"].add("interfaces", rail)
    session.partcad_ctx.shapes[("interface", "//:rail")] = rail

    result = operations.params_object(session, {"package": "//", "object": "rail", "interface": True, "json": True})

    assert result["kind"] == "interface"
    assert result["parameters"] == [{"name": "width", "type": "float", "default": 20}]


def test_params_object_of_an_alias_lists_what_it_resolves_to():
    """'-p length=20' on 'fastener' sets the bolt's 'length', so that is what is listed."""
    session, _ = make_session()
    fastener = FakeObject("fastener", config={"type": "alias", "source": ":bolt"})
    fastener.get_final_config = lambda: {"parameters": {"length": {"type": "float", "default": 10}}}
    session.partcad_ctx.projects["//"].add("parts", fastener)
    session.partcad_ctx.shapes[("part", "//:fastener")] = fastener

    result = operations.params_object(session, {"package": "//", "object": "fastener", "json": True})

    assert result["parameters"] == [{"name": "length", "type": "float", "default": 10}]


def test_cae_params_refuses_a_blank_implementation_as_the_run_does():
    session = _solver_session()
    session.partcad_ctx.user_config.cae_implementation = lambda analysis: "   "
    with pytest.raises(JsonRpcError) as caught:
        operations.cae_params(session, {"analysis": "fea"})
    assert caught.value.code == operations.USAGE_ERROR
    assert "No 'fea' implementation is configured: set 'caeFeaImplementation'" in str(caught.value)


def test_a_simulation_asked_for_exactly_is_that_one_and_by_prefix_every_one_it_starts():
    """'-f' is a prefix; the Multibody tab asks for the one selected ('exact'), not 'dropped_in_gazebo' with 'dropped'."""
    assert operations._simulation_selected("dropped", None)
    assert operations._simulation_selected("dropped_in_gazebo", "dropped")
    assert operations._simulation_selected("dropped", "dropped", exact=True)
    assert not operations._simulation_selected("dropped_in_gazebo", "dropped", exact=True)
    assert operations._simulation_selected("anything", "", exact=True)


def test_qual_simulate_hands_exact_on(monkeypatch):
    session, _ = make_session()
    session.partcad_ctx.projects["//"] = FakeObject("//")
    seen = []

    async def simulate(*_args, **kwargs):
        seen.append(kwargs.get("exact"))
        return []

    monkeypatch.setattr(operations, "_simulate_async", simulate)
    operations.qual_simulate(session, {"package": "//", "object": "stack", "filter": "dropped", "exact": True})
    operations.qual_simulate(session, {"package": "//", "object": "stack", "filter": "dropped"})
    assert seen == [True, False]


def test_a_simulation_matching_nothing_is_said_as_it_was_asked_and_no_flag_as_a_name(monkeypatch):
    """Review T13 of stage 8 B1: the 'scene' flag the editor sends as a boolean was said as 'True'."""
    session, _ = make_session()
    session.partcad_ctx.projects["//"] = FakeObject("//")

    async def simulate(*_args, **_kwargs):
        return []

    monkeypatch.setattr(operations, "_simulate_async", simulate)
    operations.qual_simulate(
        session, {"package": "//", "object": "stable", "scene": True, "filter": "nosuch", "exact": True}
    )
    operations.qual_simulate(session, {"package": "//", "object": "stable", "filter": "nos"})
    said = [text for level, text in session.partcad.logging.records if "declares a simulation" in text]
    assert said == [
        "Nothing here declares a simulation ('multibody:') named 'nosuch' on 'stable'",
        "Nothing here declares a simulation ('multibody:') whose name starts with 'nos' on 'stable'",
    ]
    assert operations._simulation_asked({"assembly": "arm"}, None) == "on 'arm'"
