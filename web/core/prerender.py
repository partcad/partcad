#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Render a PartCAD package tree into the static files the `@partcad/*` npm packages show.

    python prerender.py --package //pub --index src/assets/partcad.json --output public/partcad

What it writes:

* `--index`, one JSON file: the tree of packages, and of each object what a list
  of objects shows (its description and its picture). The website bundles it.
* `--output`, a directory the website serves: per object, `<name>.<kind>.json`
  (what the tabs show), `<name>.<kind>.tree.json` (the nodes the 3D view draws)
  and its picture; and in `geometry/`, one binary glTF per *distinct* shape,
  named by its digest. A screw placed by forty assemblies is one file.

**External repositories are described and never opened.** A dependency of `type:
external` is a catalogue served by a repository plugin - a store, a model site -
which may hold millions of parts, or refuse to list any. It is written down from
the declaration alone: `Context.get_all_packages()` cannot be used here, because
it asks every such repository to enumerate itself. An object of an ordinary
package may still be *made of* one part of an external repository; that one part
is then fetched, as `pc render` would fetch it.

An object that fails to render is recorded with its error and does not stop the
others. The exit status is 1 if there was any, after everything else is written.
"""

import argparse
import asyncio
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import traceback
from typing import Any

try:
    import partcad as pc
    from partcad import (
        build_plan,
        cae,
        cam_view,
        cmf,
        fast_only,
        logging,
        object_hash,
        requirements,
        revision,
        shape_envelope,
        simulation,
        usage,
    )
    from partcad.assembly import Assembly, part_bom_detailed_async
    from partcad.context import _dependency_package_name as dependency_package_name
    from partcad.qual import catalog, receipt, registry
    from partcad_utils.config_report import is_credential_parameter
    from partcad_utils.object_names import SECTIONS
    from partcad_utils.utils import get_child_project_path, resolve_resource_path
except ImportError as e:
    # An older PartCAD has less to import, and none at all has nothing.
    sys.exit("%s\nThis needs a Python with PartCAD of the version of @partcad/core: pip install -U partcad" % e)

# The layout of what is written. The component refuses one it does not know.
FORMAT = 2

# The kinds that are shapes, or are drawn as one, in the order a package lists them.
DRAWN_KINDS = ("assembly", "part", "scene", "sketch", "interface")
# The kinds with a picture of their own: an interface is ports, not a shape.
PICTURED_KINDS = ("assembly", "part", "scene", "sketch")
CMF_SECTIONS = {"color": "colors", "material": "materials", "finish": "finishes"}
KIND_SECTIONS = {**{kind: SECTIONS[kind] for kind in (*DRAWN_KINDS, "software")}, **CMF_SECTIONS}
# What a package adds to PartCAD itself: listed by name, with no page of its own.
PLUGIN_SECTIONS = {"providers": "provider", "repositories": "repository", "partTypes": "part type"}

GEOMETRY_DIR = "geometry"

# What the 3D view reads of a node. Everything else a node carries - metadata,
# joints, physics - is not drawn, and is most of the size of a large assembly.
NODE_KEYS = ("name", "label", "location", "gltfRef", "ports", "interfaces")
NODE_PROPERTIES = ("color", "oneSided")


class Failure(Exception):
    """A request that cannot be met at all: a wrong argument, or a root package that does not load."""


def hide_places(text: str, places, windows: bool = os.name == "nt") -> str:
    """The text with each of these directories called by its name instead, `places` being (path, name) pairs.

    Windows has several spellings of one path - either separator, doubled in the message of an `OSError`, in any
    case - and every one of them names the user. What follows the directory is written with '/', as it is elsewhere.
    """
    for path, name in places:
        if windows:
            spelled = r"[\\/]+".join(re.escape(part) for part in re.split(r"[\\/]+", path))
            text = re.sub(
                spelled + r"""([^"'<>|:*?\r\n]*)""",
                lambda found, name=name: name + re.sub(r"\\+", "/", found.group(1)),
                text,
                flags=re.IGNORECASE,
            )
        else:
            text = text.replace(path, name)
    return text


def cleaner(ctx):
    """A function making any value fit to publish: JSON a browser parses, naming nothing of this machine."""
    places = [
        (getattr(ctx.user_config, "internal_state_dir", None), "<partcad>"),
        (ctx.root_path if os.path.isdir(ctx.root_path) else os.path.dirname(ctx.root_path), "<workspace>"),
        (os.path.expanduser("~"), "~"),
        (tempfile.gettempdir(), "<tmp>"),
    ]
    # Longest first: the state directory is usually below the home directory.
    places = sorted(((os.path.abspath(path), name) for path, name in places if path), key=lambda x: -len(x[0]))
    # The root of a file system, or of a Windows drive, is in every path and tells nothing.
    places = [(path, name) for path, name in places if os.path.dirname(path) != path]

    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            cleaned = {}
            for key, item in value.items():
                if isinstance(item, (bytes, bytearray)):
                    continue
                if isinstance(key, str) and is_credential_parameter(key) and not isinstance(item, (dict, list)):
                    continue
                cleaned[clean(str(key))] = clean(item)
            return cleaned
        if isinstance(value, (list, tuple, set, frozenset)):
            return [clean(item) for item in value if not isinstance(item, (bytes, bytearray))]
        if isinstance(value, bool) or value is None or isinstance(value, int):
            return value
        if isinstance(value, float):
            # 'Infinity' and 'NaN' are what Python writes and no browser reads.
            return value if math.isfinite(value) else str(value)
        return hide_places(str(value), places)

    return clean


def file_name(name: str) -> str:
    """An object's name as a relative path: its own '/' kept, whatever a file system or a URL minds escaped."""
    parts = [re.sub(r"[^A-Za-z0-9._=,+-]", lambda m: "~%02x" % ord(m.group()), part) for part in name.split("/")]
    return "/".join("~2e" * len(part) if part.strip(".") == "" else part for part in parts)


def write_json(path: str, value) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    # Moved into place: a website being served must never read half of one.
    partial = path + ".partial"
    with open(partial, "w", encoding="utf-8") as f:
        json.dump(value, f, sort_keys=True, separators=(",", ":"), allow_nan=False)
        f.write("\n")
    os.replace(partial, path)


def is_external(config) -> bool:
    return isinstance(config, dict) and config.get("type") == "external"


class Exporter:
    def __init__(self, ctx, options):
        self.ctx = ctx
        self.options = options
        self.clean = cleaner(ctx)
        self.root = ctx.resolve_package_path(options.package)
        self.failures = []
        self.externals = []
        # Every object to be made: (project, kind, name, its row of the index).
        self.objects = []
        # '<package>:<name>' -> the details, for what uses what.
        self.details = {}
        self.geometry = set()

    # ---- The tree of packages ------------------------------------------------

    def relative(self, package: str) -> str:
        """A package as the website addresses it: below the exported root, which is '/'."""
        return "/" + package[len(self.root.rstrip("/")) :].strip("/")

    def excluded(self, name: str) -> bool:
        return any(fnmatch.fnmatchcase(name, pattern) for pattern in self.options.exclude)

    def walk(self) -> dict:
        project = self.ctx.get_project(self.root)
        if project is None or project.broken:
            raise Failure("The package %s cannot be loaded" % self.root)
        if not getattr(project, "is_local", True):
            raise Failure("The package %s is served by an external repository, which is not exported" % self.root)
        self.root = project.name
        tree = self.package(project, {self.root})
        tree["format"] = FORMAT
        tree["root"] = self.root
        tree["partcad"] = pc.__version__
        return tree

    def package(self, project, seen: set) -> dict:
        config = project.config_obj or {}
        node = {
            "name": self.relative(project.name),
            "package": project.name,
            "desc": project.desc,
            "url": config.get("url"),
            "children": {},
        }
        declared = project.dependencies() or {}
        for child in project.get_child_project_names(absolute=False) or []:
            # A dependency may be declared by a name of its own anywhere in the
            # tree ('//pub'), which is not a package of this one.
            package = dependency_package_name(project.name, child, declared.get(child))
            below = self.root.rstrip("/") + "/"
            if package in seen or not package.startswith(below) or self.excluded(package):
                continue
            seen.add(package)
            # A folder wins over a dependency of the same name, as it does in PartCAD.
            folder = os.path.isfile(os.path.join(project.config_dir, child, "partcad.yaml"))
            if not folder and is_external(declared.get(child)):
                node["children"][self.relative(package)] = self.external(project, package, declared[child])
                continue
            loaded = self.ctx.get_project(package)
            if loaded is None or loaded.broken:
                self.fail(package, "the package cannot be loaded")
                continue
            if loaded.skipped:
                continue
            node["children"][self.relative(package)] = self.package(loaded, seen)

        for kind, section in KIND_SECTIONS.items():
            rows = {}
            for name in project.object_names(kind):
                if self.excluded("%s:%s" % (project.name, name)):
                    continue
                if self.options.fast_only and fast_only.leaves_out_declared(project, kind, name):
                    continue
                rows[name] = row = {}
                self.objects.append((project, kind, name, row))
            if rows:
                node[section] = rows
        plugins = [
            {"kind": kind, "name": name, "desc": (item or {}).get("desc"), "type": (item or {}).get("type")}
            for section, kind in PLUGIN_SECTIONS.items()
            for name, item in (config.get(section) or {}).items()
            if isinstance(item, dict) or item is None
        ]
        if plugins:
            node["plugins"] = self.clean(plugins)
        node["cover"] = config.get("cover")  # resolved once the pictures are there
        node["requirements"] = config.get("requirements")
        node["revision"] = self.revision(project)
        for key in ("desc", "url", "requirements", "revision"):
            node[key] = self.clean(node[key])
            if not node[key]:
                del node[key]
        return node

    def external(self, project, package: str, config: dict) -> dict:
        """An external repository, from its declaration and its plugin's. Nothing is asked of either."""
        self.externals.append(package)
        plugin = project.normalize(config.get("plugin", ":plugin"))
        owner, name = resolve_resource_path(project.name, plugin)
        # The package declaring the plugin is almost always this one. Another
        # is only read where it is loaded already.
        source = project if owner == project.name else self.ctx.projects.get(owner)
        declaration = ((source.config_obj.get("repositories") or {}) if source else {}).get(name)
        declaration = declaration if isinstance(declaration, dict) else {}
        settings = {
            key: value
            for key, value in (declaration.get("with") or {}).items()
            if not is_credential_parameter(key) and isinstance(value, (str, int, float, bool))
        }
        node = {
            "name": self.relative(package),
            "package": package,
            "external": {
                "plugin": plugin,
                "type": declaration.get("type"),
                "source": declaration.get("source"),
                "settings": settings,
            },
            "desc": config.get("desc") or declaration.get("desc") or project.desc,
            "url": config.get("web") or config.get("url") or project.config_obj.get("url"),
        }
        node["external"] = {key: value for key, value in node["external"].items() if value}
        return self.clean({key: value for key, value in node.items() if value})

    # ---- The objects -----------------------------------------------------------

    def fail(self, what: str, why) -> str:
        why = self.clean(str(why).strip() or type(why).__name__)
        self.failures.append("%s: %s" % (what, why))
        logging.error("%s: %s" % (what, why))
        return why

    async def make(self, project, kind: str, name: str):
        """The object itself, not built; None when its package cannot make it."""
        if kind == "part":
            return await project.get_part_async(name, quiet=True)
        getter = {
            "sketch": project.get_sketch,
            "interface": project.get_interface,
            "assembly": project.get_assembly,
            "scene": project.get_scene,
            "software": project.get_software,
        }[kind]
        return getter(name)

    async def attempt(self, details: dict, what: str, coroutine, seconds=None):
        """What a coroutine answers, or None with the reason noted on the object."""
        try:
            return await asyncio.wait_for(coroutine, seconds)
        except asyncio.TimeoutError:
            why = "it took longer than %g seconds" % seconds
        except Exception as e:  # pylint: disable=broad-except
            logging.debug(traceback.format_exc())
            why = e
        why = self.fail("%s: %s" % (details["object"], what), why)
        details.setdefault("errors", {})[what] = why
        return None

    async def object(self, project, kind: str, name: str, row: dict) -> None:
        full_name = "%s:%s" % (project.name, name)
        config = project.object_config(kind, name)
        config = config if isinstance(config, dict) else {}
        details = {"object": full_name, "package": project.name, "name": name, "kind": kind}
        for key in ("type", "desc", "url", "vendor", "sku", "count_per_sku"):
            if config.get(key) is not None:
                details[key] = config[key]
        parameters = config.get("parameters")
        if isinstance(parameters, dict) and parameters:
            details["parameters"] = {
                key: value if isinstance(value, dict) else {"default": value} for key, value in parameters.items()
            }
        stem = (self.relative(project.name).strip("/") + "/" + file_name(name)).lstrip("/") + "." + kind

        if kind in CMF_SECTIONS:
            await self.attempt(details, "declaration", self.declaration(project, kind, name, details))
        else:
            with logging.Action("Export", project.name, name):
                made = await self.attempt(details, "object", self.make(project, kind, name))
                if made is None and "errors" not in details:
                    details["errors"] = {"object": self.fail(full_name, "it cannot be made")}
                if made is not None:
                    details["desc"] = getattr(made, "desc", None) or details.get("desc")
                    await self.describe(project, kind, name, made, details, row, stem)
        details["revision"] = self.revision(project)
        self.details[full_name + "." + kind] = (stem + ".json", details)

        for key in ("desc", "type"):
            if details.get(key):
                row[key] = self.clean(details[key])
        if details.get("errors"):
            row["error"] = True
        if details.get("display"):
            row["display"] = details["display"]
        row["data"] = self.url(stem + ".json")

    async def declaration(self, project, kind, name, details):
        from partcad_utils.utils import escape_name

        found = project.get_cmf(kind, escape_name(name), quiet=True)
        if found is None:
            raise Failure(project.cmf_failure(kind, escape_name(name)) or "the declaration cannot be read")
        details["declaration"] = cmf.declaration_data(self.ctx, found)
        details["display"] = details["declaration"].get("display")

    async def describe(self, project, kind, name, made, details, row, stem):
        ctx = self.ctx
        if kind in DRAWN_KINDS and not self.options.metadata_only:
            digest = await self.attempt(details, "hash", self.hash(project, kind, name, made))
            await self.draw(kind, made, details, row, stem, digest)
        if kind in PICTURED_KINDS:
            report = await self.attempt(details, "requirements", requirements.check_async(ctx, made, verify=False))
            if report is not None and report.declaration is not None:
                details["requirements"] = report.to_dict()
        if kind == "part":
            await self.attempt(details, "analyses", self.analyses(made, details))
        if kind in ("part", "assembly", "scene"):
            await self.attempt(details, "simulations", self.simulations(made, details))
            if not self.options.metadata_only:
                report = await self.attempt(details, "cmf", cmf.report_async(ctx, made), self.options.timeout)
                if report is not None:
                    details["cmf"] = report
                await self.attempt(
                    details, "manufacturing", self.manufacturing(kind, made, details), self.options.timeout
                )
        await self.attempt(details, "dependencies", self.dependencies(project, kind, name, details))
        await self.attempt(details, "qualification", self.qualification(project, kind, name, made, details))

    async def manufacturing(self, kind, made, details):
        final = made.get_final_config() if hasattr(made, "get_final_config") else made.config
        if isinstance(final.get("manufacturing"), dict):
            details["manufacturing"] = final["manufacturing"]
        for key in ("vendor", "sku", "count_per_sku"):
            if final.get(key) is not None:
                details[key] = final[key]
        if kind == "part":
            items = await part_bom_detailed_async(self.ctx, made)
        else:
            items = await made.get_bom_detailed_async(self.ctx)
        items = [{"name": name, **entry} for name, entry in sorted(items.items())]
        details["bom"] = {
            "items": items,
            "total": sum(item["count"] for item in items if item.get("kind") != "software"),
        }
        if kind != "scene":
            tree, _index = await build_plan.tree_async(self.ctx, made)
            details["build"] = build_plan.plan(tree).to_data()

    async def analyses(self, made, details):
        found = {analysis: [s.to_dict() for s in cae.of_shape(made, analysis)] for analysis in cae.ANALYSES}
        if any(found.values()):
            details["analyses"] = {analysis: scenarios for analysis, scenarios in found.items() if scenarios}

    async def simulations(self, made, details):
        found = [
            {"name": s.name, "desc": s.desc, "simulation": s.simulation, "validation": s.validation}
            for s in simulation.of_shape(made)
        ]
        if found:
            details["simulations"] = found

    async def dependencies(self, project, kind, name, details):
        """What the object names and places.

        Not `usage.object_dependencies()`: that asks each package what kind the
        object is, which for a package of an external repository is a request to
        it. The component looks the kind up in the index instead.
        """
        rows = {}
        raw = (project._object_configs.get(kind) or {}).get(name)
        found = [(package, placed, "placed") for package, placed in usage.placements(project, kind, name, raw)]
        found += usage.references_how(project, kind, raw)
        for package, used, how in found:
            if (package, used) == (project.name, name):
                continue
            row = rows.setdefault((package, used), {"package": package, "name": used, "how": [], "count": 0})
            row["count"] += 1
            if how not in row["how"]:
                row["how"].append(how)
        details["dependencies"] = [rows[key] for key in sorted(rows)]

    def receipt_of(self, project):
        """(the receipt's name, what it holds), or None where the package has none."""
        name = receipt.file_of(project)
        path = os.path.join(project.config_dir, *name.split("/")) if name else None
        if path is None or not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as f:
            return name, receipt.loads(f.read())

    async def qualification(self, project, kind, name, made, details):
        """The verdicts the package's receipt records of the object; nothing at all without a receipt."""
        found = self.receipt_of(project)
        if found is None:
            return
        file, recorded = found
        entry = (recorded.get("objects") or {}).get(name)
        if not isinstance(entry, dict):
            details["qualification"] = {"file": file}
            return
        subtypes = {test: subtype for subtype in ("basic", "topology") for test in registry.builtin_names(subtype)}
        current = await object_hash.of_async(self.ctx, project, kind, name, made)
        tests = []
        for test, value in (entry.get("tests") or {}).items():
            tests.append(
                {
                    "name": test,
                    "verdict": receipt.verdict_in(value),
                    "subtype": subtypes.get(test, "other"),
                    **(catalog.describe(test) or {}),
                }
            )
        details["qualification"] = {
            "file": file,
            "verdict": receipt.object_verdict(entry),
            # A verdict is about the object it was reached on. This says whether that is still this one.
            "current": None if not current or not entry.get("hash") else current == entry["hash"],
            "tests": tests,
            "simulations": {key: receipt.verdict_in(value) for key, value in (entry.get("simulations") or {}).items()},
        }

    def revision(self, project):
        """The commit the package is at; None for one in no repository."""
        try:
            return revision.package_revision(project)
        except Exception as e:  # pylint: disable=broad-except
            logging.debug("%s: no revision: %s" % (project.name, e))
            return None

    # ---- Geometry and pictures ---------------------------------------------------

    def url(self, path: str) -> str:
        return "/".join(part for part in (self.options.url_prefix.strip("/"), path) if part)

    def path(self, path: str) -> str:
        return os.path.join(self.options.output, *path.split("/"))

    def store(self, content: bytes) -> str:
        """Keep one shape's glTF, under the digest of its bytes."""
        digest = hashlib.sha256(content).hexdigest()
        self.geometry.add(digest)
        path = self.path("%s/%s.glb" % (GEOMETRY_DIR, digest))
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            # Named after this write: two objects made of one shape store it at once.
            with tempfile.NamedTemporaryFile(dir=os.path.dirname(path), delete=False) as f:
                f.write(content)
            os.chmod(f.name, 0o644)
            os.replace(f.name, path)
        return digest

    def slim(self, node: dict, digests: dict) -> dict:
        """A node with what the 3D view reads and nothing else, its geometry named by what the files are named."""
        slim = {key: node[key] for key in NODE_KEYS if node.get(key) not in (None, [], {})}
        if "gltfRef" in slim:
            if slim["gltfRef"] in digests:
                slim["gltfRef"] = digests[slim["gltfRef"]]
            else:
                del slim["gltfRef"]
        elif node.get(shape_envelope.KEY_GLTF):
            slim["gltfRef"] = self.store(node[shape_envelope.KEY_GLTF])
        properties = {key: (node.get("properties") or {}).get(key) for key in NODE_PROPERTIES}
        properties = {key: value for key, value in properties.items() if value is not None}
        if properties:
            slim["properties"] = properties
        if node.get("assembly"):
            slim["assembly"] = [self.slim(child, digests) for child in node["assembly"]]
        if node.get("sketches"):
            slim["sketches"] = {key: self.slim(sketch, digests) for key, sketch in node["sketches"].items()}
        return slim

    def reusable(self, stem, key) -> dict | None:
        """What an earlier run wrote of the same object at the same hash, when all of its files are still there."""
        if key is None or self.options.force:
            return None
        try:
            with open(self.path(stem + ".tree.json"), encoding="utf-8") as f:
                tree = json.load(f)
        except (OSError, ValueError):
            return None
        if tree.get("key") != key:
            return None
        files = ["%s/%s.glb" % (GEOMETRY_DIR, digest) for digest in tree["sizes"]]
        files += [tree["cover"]] if tree.get("cover") else []
        return tree if all(os.path.isfile(self.path(file)) for file in files) else None

    def hash(self, project, kind, name, made):
        return object_hash.of_async(self.ctx, project, kind, name, made)

    async def draw(self, kind, made, details, row, stem, digest):
        key = "%s/%s/%s" % (digest, pc.__version__, self.options.cover) if digest else None
        tree = self.reusable(stem, key)
        if tree is not None:
            self.geometry.update(tree["sizes"])
        else:
            tree = {"key": key, "root": None, "sizes": {}}
            root = await self.attempt(details, "geometry", self.representation(kind, made), self.options.timeout)
            if root is not None:
                contents = root.pop(shape_envelope.KEY_GEOMETRY, None) or {}
                digests = {name: self.store(content) for name, content in contents.items()}
                tree["root"] = self.clean(self.slim(root, digests))
            if kind in PICTURED_KINDS:
                picture = self.picture(made, stem)
                tree["cover"] = await self.attempt(details, "picture", picture, self.options.timeout)
            for name in self.referenced(tree["root"]):
                tree["sizes"][name] = os.path.getsize(self.path("%s/%s.glb" % (GEOMETRY_DIR, name)))
            if details.get("errors"):
                tree["key"] = None  # tried again by the next run
            write_json(self.path(stem + ".tree.json"), tree)
        if tree["root"] is not None:
            details["model"] = self.url(stem + ".tree.json")
            details["geometry"] = self.url(GEOMETRY_DIR)
        cover = tree.get("cover")
        if cover:
            row["cover"] = details["cover"] = self.url(cover)

    def referenced(self, node) -> set:
        if not node:
            return set()
        found = {node["gltfRef"]} if node.get("gltfRef") else set()
        for child in (*node.get("assembly", ()), *(node.get("sketches") or {}).values()):
            found |= self.referenced(child)
        return found

    async def representation(self, kind, made):
        """The tree the IDE's 3D view would be sent for this object."""
        if kind == "interface":
            return await made.get_representation(self.ctx, shape_envelope.FORM_GLTF)
        drawn = cam_view.representation(made, detail=self.options.detail)
        root = await made.get_representation(
            self.ctx,
            shape_envelope.FORM_GLTF,
            visuals=drawn.visuals,
            detail=drawn.detail,
            hidden_stripped=drawn.stripped,
        )
        if root is None:
            raise Failure("it did not build")
        return root

    async def picture(self, made, stem) -> str | None:
        """The picture of an object, or None for one that says it is empty: a scene that waits for its subject."""
        if isinstance(made, Assembly):
            # The geometry may have come from the cache, and then nothing has read what is in it.
            await made.do_instantiate()
            if made.declared_empty:
                return None
        # A mesh of many loose faces, a scan or a piece of furniture, is more than
        # the projection an SVG is drawn with can take. A shaded PNG projects nothing.
        attempts = [(self.options.cover, {}), ("png", {"style": "shaded"})]
        for file_type, settings in attempts:
            path = "%s.%s" % (stem, file_type)
            directory = tempfile.mkdtemp(prefix="partcad-prerender-")
            try:
                await made.render_async(self.ctx, file_type, output_dir=directory, **settings)
                written = [os.path.join(root, file) for root, _, files in os.walk(directory) for file in files]
                if written:
                    os.makedirs(os.path.dirname(self.path(path)), exist_ok=True)
                    shutil.move(max(written, key=os.path.getmtime), self.path(path))
                    return path
            finally:
                shutil.rmtree(directory, ignore_errors=True)
        raise Failure("neither an SVG nor a PNG of it was produced")

    # ---- Putting it together --------------------------------------------------------

    def cover(self, node: dict):
        """A package's picture: the one it declares, else that of the only thing in it."""
        for child in node.get("children", {}).values():
            self.cover(child)
        if "external" in node:
            return
        declared = node.pop("cover", None)
        found = None
        if isinstance(declared, str):
            project = self.ctx.projects.get(node["package"])
            source = os.path.realpath(os.path.join(project.config_dir, declared))
            inside = source.startswith(os.path.realpath(project.config_dir) + os.sep)
            if inside and os.path.isfile(source):
                path = (node["name"].strip("/") + "/package" + os.path.splitext(source)[1].lower()).lstrip("/")
                os.makedirs(os.path.dirname(self.path(path)), exist_ok=True)
                shutil.copyfile(source, self.path(path))
                found = self.url(path)
        elif isinstance(declared, dict):
            if "package" in declared:
                child = get_child_project_path(node["package"], str(declared["package"]))
                found = (node["children"].get(self.relative(child)) or {}).get("cover")
            for kind in PICTURED_KINDS:
                if kind in declared:
                    found = found or (node.get(SECTIONS[kind], {}).get(declared[kind]) or {}).get("cover")
        else:
            held = [row for kind in PICTURED_KINDS for row in node.get(SECTIONS[kind], {}).values()]
            held += [child for child in node["children"].values() if "external" not in child]
            if len(held) == 1:
                found = held[0].get("cover")
        if found:
            node["cover"] = found

    def used_by(self):
        """Every reference, read the other way: what of this website uses each object."""
        users = {}
        for _path, details in self.details.values():
            for row in details.get("dependencies", ()):
                user = {key: details[key] for key in ("package", "name", "kind")}
                user.update({"how": row["how"], "count": row["count"]})
                users.setdefault((row["package"], row["name"]), []).append(user)
        for _path, details in self.details.values():
            if details["kind"] not in CMF_SECTIONS:
                details["usedBy"] = users.get((details["package"], details["name"]), [])

    async def render(self):
        slots = asyncio.Semaphore(self.options.jobs)

        async def one(project, kind, name, row):
            async with slots:
                await self.object(project, kind, name, row)

        await asyncio.gather(*(one(*item) for item in self.objects))

    def prune(self):
        """Remove the shapes no exported object is made of any more. Only files this script names are looked at."""
        directory = self.path(GEOMETRY_DIR)
        for file in os.listdir(directory) if os.path.isdir(directory) else ():
            if re.fullmatch(r"[0-9a-f]{64}\.glb", file) and file[:-4] not in self.geometry:
                os.remove(os.path.join(directory, file))

    def run(self):
        with logging.Process("Prerender", self.root):
            tree = self.walk()
            asyncio.run(self.render())
            self.used_by()
            for path, details in self.details.values():
                write_json(self.path(path), self.clean(details))
            self.cover(tree)
            write_json(self.options.index, tree)
            if self.options.prune:
                self.prune()
        print(
            "prerender: %d object(s) exported, %d external repositories described and not opened, %d failure(s)"
            % (len(self.objects), len(self.externals), len(self.failures))
        )


def parse(argv=None):
    parser = argparse.ArgumentParser(
        description="Prerender a PartCAD package tree for a website made with the @partcad/* npm packages."
    )
    add = parser.add_argument
    add("--workspace", default=".", help="the directory whose 'partcad.yaml' reaches the package (default: here)")
    add("--package", default="//pub", help="the package to export, with everything below it (default: //pub)")
    add("--index", default="src/assets/partcad.json", help="the file for the tree of packages")
    add("--output", default="public/partcad", help="the served directory for everything else")
    add("--url-prefix", default="partcad", help="the path that directory is served at (default: partcad)")
    add("--exclude", action="append", default=[], metavar="PATTERN", help="a package or '<package>:<object>' to skip")
    add("--jobs", type=int, default=4, help="how many objects to work on at once (default: 4)")
    add("--timeout", type=float, default=900, help="seconds to wait for each step of an object (default: 900)")
    add("--cover", choices=("svg", "png"), default="svg", help="the file type of the pictures (default: svg)")
    add("--detail", choices=("low", "high"), help="how finely to draw everything (default: as the IDE does)")
    add("--fast-only", action="store_true", help="skip the objects that declare a 'timeout:'")
    add("--metadata-only", action="store_true", help="build nothing: no geometry, pictures, CMF or bill of materials")
    add("--force", action="store_true", help="draw again what has not changed")
    add("--prune", action="store_true", help="remove geometry left in the output that nothing exported now uses")
    options = parser.parse_args(argv)
    if options.jobs < 1:
        parser.error("--jobs is at least 1")
    return options


def main(argv=None) -> int:
    options = parse(argv)
    try:
        exporter = Exporter(pc.Context(os.path.abspath(options.workspace)), options)
        exporter.run()
    except Failure as e:
        print("prerender: %s" % e, file=sys.stderr)
        return 2
    for failure in exporter.failures:
        print("prerender: %s" % failure, file=sys.stderr)
    return 1 if exporter.failures else 0


if __name__ == "__main__":
    sys.exit(main())
