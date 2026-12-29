# File types and the built-in packages

How a file type is declared and found: `export:`, `render:`, `import:`, `open:` and `cam:`, and what PartCAD ships in `builtin/`. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **A file type may name the package that implements it** (`output.split_format`,
  `Shape._output_implementor`): `pc export -t sim-gazebo:world`, the spelling `import:`, `simulation:` and
  `pc cae --implementation` already took. It exists because there are formats PartCAD ships no implementation
  of — an engine's own scene format lives in that engine's plugin package — so the bare name has nothing to
  resolve. The named package goes in as a layer directly *above* `//builtin` rather than replacing the lot,
  unlike `import_declaration()` with the same spelling, because this section also decides where the file
  goes: `output_dir` and `prefix` are the caller's business whoever writes the file.

  Two places filter a format name against a list and both had to learn about it: `Project.render_async()`
  enumerates the file types this package and the built-in ones declare, and a path is in neither, so
  `pc export -t <package>:<type>` reported success and wrote nothing; and the daemon's
  `_validate_output_format()` rejected it before resolving it. Anything else that grows such a list needs the
  same treatment — "which types can I write" is a question a path has already answered.

- **A name with a `/` in it is a file in a sub-directory** (`output.name_to_path`,
  `Context.ensure_dirs_for_file`): the objects another file materializes are named that way -- a STEP
  assembly's components are the parts `<assembly>/<component>`, a URDF's links `<assembly>/<link>`, a Gazebo
  world's `<scene>/<model>/<link>` -- and a package may declare one like that itself
  (`examples/feature_import`). Every output path built from an object's name splits it there and joins the
  pieces with `os.path.join`, so the tree is the same one on Windows as on Linux and macOS: the separator in a
  *name* is always `/`, and no filesystem takes one in a file name.

  The directories are created when the file is written, and so is every directory above them: where the file
  goes is settled by then, and a directory nobody has made yet is the last thing between that decision and the
  file. There used to be a `--create-dirs` flag drawing a line through the middle of one path -- the
  sub-directories the *name* asked for were made, the output directory the *user* named was not -- and it is
  gone. A file the caller named itself (`filepath=`) is still written exactly where it said. `pc export`/`pc render`
  of such a part is also the one lookup in `Project._enumerate_shapes_async()` that has to be awaited
  (`get_part_async`): the part does not exist until the object that produces it has been built.

- **Built-in packages** (`./src/partcad/builtin`): PartCAD ships ten packages inside itself, reachable from
  every context as `//builtin/export`, `//builtin/render`, `//builtin/import`, `//builtin/open`,
  `//builtin/cam`, `//builtin/draft`, `//builtin/scene`, `//builtin/color`, `//builtin/building` and `//builtin/tools`
  (loaded on demand by `Context.get_project`, see `output.py`). All but the last four declare implementations — the file
  types `pc export`, `pc render`, `pc import`, `pc ide open` and `pc cam` write — in
  exactly the form a user's package declares one: a `path` to a script, its `pythonRequirements`, and the
  parameters. So adding a
  format, changing its defaults or changing which dependencies it needs is an edit to `builtin/*/partcad.yaml`, not
  to `shape.py`. The scripts run in a sandbox through `wrappers/wrapper_export.py`; they are data files, so
  anything new under `builtin/` has to be listed in `pyproject.toml`'s `package-data` and in the PyInstaller
  spec (see [docs/notes/packaging.md](../packaging.md)). The requirement strings there are the versions
  `sandbox_versions.py` pins, which `tests/partcad/unit/test_output.py` enforces — as does a check that every
  built-in package validates against PartCAD's own configuration schema, since nothing else reads them.

  One field of a file type is not a parameter of any one format but a field of the **protocol**:
  `reproducible` (`output.REPRODUCIBLE_KEY`), a boolean defaulting to `false`. It says whether this file has
  to come out byte-for-byte the same every time it is written from the same object, and
  `Shape._run_implementation_locked()` puts it into *every* request, declared or not — so an implementation
  reads `request["reproducible"]` without asking whether the key exists, and a package that publishes a
  `render:` implementation of its own means by it what `//builtin/render` means. It is not reserved: it has to
  reach the script. What it costs is why it is off by default — the SVG
  projection takes OpenCASCADE's exact hidden-line algorithm over the polygonal one, which is much the slower
  on anything large and is the one that reads past the end of an OCCT allocation. It is a floor and not a
  promise: it settles what PartCAD chooses and leaves the kernel's own arithmetic, on which two architectures
  can disagree along a curved silhouette. (Not to be confused with the `reproducible` of
  `file_factory.unreproducible_reason()` ([packages.md](./packages.md)), which is about whether an object can be *made* twice, not
  whether a file is written twice the same.)

  `//builtin/scene` is the odd one out: it declares *objects* rather than a way of producing one — the
  scene a `multibody:` scenario places its subject in when it names none of its own. It is an ordinary `assy` scene
  whose `.assy` is a Jinja2 template, and the only thing that makes it the default is that
  `simulation.DEFAULT_SCENE` names it. Beside it are the plain worlds a `cfd:` scenario around an object names as its
  `scene:` (`air`, `ground-air`, `road`, `water`, `sea`) with the three fluids they are filled with, materials of the
  package's own: they are here rather than in the public index so that an example, a tutorial and a test can name one
  before the release that reads it. `//builtin/color` is the other: one colour declaration, the
  display-only `rgba` (`//builtin/color:rgba;color=C91A09FF`, `manufacturable: false`). It is PartCAD's because
  PartCAD writes references to it (`cmf.RGBA`) - for a hex or CSS colour, and for a source's colour nothing
  claims - and a reference it writes has to resolve in any context, with or without the public index.

  `//builtin/tools` is objects and nothing else: `screwdriver`, a No. 2 Phillips one read from a STEP file, with the
  interfaces of its tip and of where it is held. It is what a `connect:` names under `how: tool:` where a package has no
  tool of its own, so it depends on no other package and is there without a network.

  `//builtin/building` declares objects too: `wall`, a `type: wall` part whose `length`, `height`, `radius`,
  `openings` and `thickness` (114.3 mm, 4.5 in -- a 2x4 stud and two half-inch drywall boards -- by default) are `%...%` expressions over parameters of the same names -- a
  solid, whose `visual:` is `wall-surface`, the same wall with no thickness, `private: true` --
  `interior-wall`, the same solid with no `visual:`, so drawn as the solid it is (the walls standing in a room,
  around its closed spaces and between its parts) -- and
  `room`, a `type: walls` scene over `sketch`, `height` and `thickness`. A `walls` scene passes `thickness` to its walls
  only when it states one, so a wall part of somebody's own that takes none is asked for with none. At a
  right-angle corner between two straight walls it closes the corner (`scene_factory_walls.corner_extensions`):
  the wall arriving at an outside corner goes on by the thickness (`extendEnd`), and one arriving at an inside
  corner stops short by it, so the ring of walls is the outline grown by the thickness less the outline,
  exactly. The thickness is the scene's or, failing that, the wall part's own, read through
  `part_factory_wall.thickness_of`; a wall part that does not declare both `extendStart` and `extendEnd` is
  placed unextended. The extensions move the solid only: `wall-surface` declares neither, so the visual is
  asked for without them and stays on the outline. The types are PartCAD's (`part_factory_wall.py`, `scene_factory_walls.py`), and
  the package is how a package uses them without declaring anything: `room;sketch=//pkg:plan`. A sketch
  handed to either has to be named in full, because a bare name resolves in `//builtin/building`. It also
  declares one CMF colour, `wall`, display-only, which is the default of the wall's `color` parameter: a wall
  is coloured as any part is, never with `properties: color:`. A `walls` scene passes its own CMF to every
  wall it places, in the link's `params:` (`SceneFactoryWalls._link`) -- further than
  `with_propagated_cmf` goes, which stops at an item that states a colour, and on purpose: the room is its
  walls, and the shipped wall states its grey precisely so that an unpainted room has one.

  **`import:` is the fourth, and the mirror image of `export:`.** It declares who turns somebody else's
  file format *into* a PartCAD object, and it is why there is no `assembly_factory_urdf.py` any more:
  `assembly_factory_imported.py` is one factory for every such type, and the reader it runs is named by the
  declaration. Everything below the reader — sandbox, tree walk, part registration, the report of what was
  dropped — was identical in the three factories that used to exist, so only the reader knows XML and only
  the reader is a plugin. `//builtin/import` ships the assembly types `urdf`, `gltf`, `ifc`, `f3d` and `pvz`;
  `mjcf` and `world` belong to the two engine plugins, beside the exporter, the `open:` entry and the simulator that share their knowledge of
  the format. The wheel carries no copy of either, so `type: world` resolves to nothing and says which
  package to name: the spelling is the full path, `type: sim-gazebo:world`.

  **A type named by its full path is resolved from the package that declared the object, not from the root.**
  `Context.get_project_from()`, not `get_project()`: a package's objects are created as part of loading it,
  so the package doing the asking is not in `ctx.projects` yet and a root-first lookup answers None for a
  dependency that is declared perfectly well. That is not a corner case — it is every object of this kind on
  the way in — and it worked on the second attempt, which is what made it look like a flake.

  Two things about it are easy to get wrong. **`import:` was the old name of `dependencies:`**, and
  `project_config.py` used to migrate it in silence — copy the value across and delete the key — which would
  now eat a reader declaration before anything could read it, then try to fetch it as a package. So the
  migration is gone and the old use is **reported** instead: `Configuration._obsolete_import_entries()`
  looks for a dependency's required `type:` (`git`/`tar`/`local`/`external`) or its transport-only keys
  (`url`, `relPath`, `revision`, `subfolder`, `onlyInRoot`, `includePaths`, `plugin`), none of
  which a reader declaration has. Do not restore the copy: guessing is what made the two ambiguous.

  **How loudly is the one thing that depends on whose package it is**, and both halves were learned the hard
  way on #637. In the *root* package it is an error and the package is broken, the way every other unreadable
  `partcad.yaml` is — that is the file the user can fix. In an *imported* one it is a warning and the package
  stays usable for everything else it declares, because `Context.import_project()` reports a broken import as
  an error of its own: `//pub/universe` in the public index uses the old spelling today, so marking it broken
  failed `pc list all -r` — every command that merely walks past it — over a section the user cannot reach,
  let alone rename. And do not make it raise in either case: an exception escaping a project factory strands
  the name in `Context._projects_being_loaded`, so every later import of it reports a recursion that is not
  happening — naming the innocent package rather than the one that failed. Both of those broke
  `Examples ... via bundle`, in that order. And an
  object type that no built-in factory is registered for is what
  `factory.instantiate()` routes here, which is also how `project.produces_own_parts()` decides, by exclusion,
  which objects materialize parts of their own: PartCAD cannot list the types in a section whose whole point
  is that it does not know what is in it.

  **`open:` is the fifth, and the only one whose implementation is not a script.** It declares the
  third-party applications `pc ide open` launches, as data: binaries per OS, a container image, the arguments
  each front end takes, and what the application can read. The logic is the same for every tool and stays in
  `partcad_client.external`, which now *builds* its `Tool` table from those declarations instead of holding
  five literals. Blender's argument builder was the one callable in that table and is now `fileArgs:`
  templates plus `formats:` — a package cannot ship a Python function into a frozen client. `formats:` is an
  ordered list: an object in none of them is converted to the first one PartCAD can write, and the edit is
  converted back over the source when the source is a file (`WRITABLE_PART_TYPES`), which is why `pc ide open`
  blocks until the application closes. An entry's `container:` goes through `partcad_utils.containers` like
  every other container, so it supports both transfer modes; `{path_repr}` (a path quoted inside a script) is
  the one template upload mode cannot honour, and Blender's own entry uses `{path}` after `--` instead.
  `optionalArgs:` are arguments some releases refuse -- FreeCAD's `--disable-addon Start`, which 1.0 does not
  have -- and an application that exits with an error at once, having changed nothing, is run again without them.

  The subtlety is where the table is read. Opening a file (`pc adhoc ide open`) deliberately needs **no package
  graph** (it is handed a path; the window belongs to whoever ran the command; a daemon can be remote), so the
  built-in entries are read straight off disk out of the wheel — `partcad_client` locates them with
  `importlib.util.find_spec` without importing `partcad`, the same reason `object_types` holds its own copy of
  PartCAD's tables. Only a tool a *package* declares needs the graph, and that is the `open.tools` method (with
  which package declares each, for a scene written in that package's format): the daemon says **which**
  applications exist, and never opens one. `pc ide open <object>` asks the graph one thing more, which object a
  name is (`object.source`), and a copy of one with no file it can hand over (`render.inline`). Do not add a
  method that opens a file.

- **A name a file format cannot hold is transcoded, never renamed in PartCAD** (`./src/partcad/wrappers/naming.py`,
  docs/design/simulation.md section 4.4). Each format declares its own `naming.Rules` beside its exporter -- URDF's
  in `export_urdf.py`, MJCF's and SDFormat's in their plugins -- and writes every name through a `Transcoder`, the
  identity wherever the name is valid. A simulation's exporter writes the mapping as `<file>.names.json`
  (`names_file: true`), so that results come back under PartCAD's names; a scene stays `world` in PartCAD. Do not add
  a central table of formats' rules, and do not rename a PartCAD object to suit one format.
