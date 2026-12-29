# Simulation and physics

Multibody runs, the scenes they happen in, and the physics of a part. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **A `walls` scene is the one scene that reads geometry to know what its links are.** It is
  `SceneFactoryAssy` with the file replaced: `read_assy` returns the links `_links_async` worked out from the
  sketch, in a sandbox (`wrappers/wrapper_outline.py`'s `plan`: lines and arcs on XY, told apart by geometry
  alone -- an outline, a face or a closed wire inside no other, is a room, walked clockwise so that the inside
  is on every wall's right, which is its front (`wall-<n>`, numbered on across rooms, so a one-room scene keeps
  the names it always had); a hole, or a closed wire inside an outline, is a closed space walked anticlockwise,
  its walls looking out and its thickness inside (`enclosure-<k>-<n>`); a wire closing nothing is a standalone
  wall walked as drawn, its thickness to the left (`partition-<k>-<n>`); both of those are built of
  `interiorWall`, by default `interior-wall`, which is drawn solid, and only a room's walls of `wall`, one-sided;
  two loops that touch, and a loop inside a closed space, refused
  with the reason). `corner_extensions` closes the corners of all three, with `closed=False` along a standalone
  wall, whose ends meet nothing. `prepare_async`,
  `subassemblies_async` and `instantiate_async` each make sure that has happened first -- so preparing such a
  scene costs a sandbox, which no other scene does. Not under an `asyncio.Lock`: the scene is reached from
  more than one event loop (`AssemblyFactoryAssy.instantiate` runs its own). The sketch's key is folded into
  the scene's in `prepare_async`, and each wall is keyed as an ASSY link is. The numbers each wall is asked
  for are rounded to a millionth of a millimetre, because they are in its instance name and so its identity;
  and `wrapper_wall` snaps a length within `TOLERANCE` of a full circle to exactly one, or a round room's
  wall closes with two edges a fraction of a micron apart that no boolean, and no drawing, can cut cleanly.

- **There is deliberately no `//builtin/simulate`.** An engine is an entry of `analysis:` with `kind: multibody`,
  resolved exactly like the other two (as `simulation:`, the retired section it is put under: "The section" in [analysis.md](./analysis.md)) — a plugin is an `output.Implementation` like any other — and PartCAD implements none of it.
  A simulator is somebody's program with a release cycle of its own, so PartCAD ships the concept (the
  section, `wrappers/wrapper_simulate.py`, the runner in `simulation.py`) and a package supplies the physics:
  `partcad/partcad-sim-mujoco` is the MuJoCo one and `partcad/partcad-sim-gazebo` the Gazebo one. Each
  declares four things about one format — `import:` to read it, `export:` to write it, `analysis:` to run
  it and `open:` to look at it — because they are one piece of knowledge and a reader and a writer maintained
  apart disagree. A plugin's `format:` therefore resolves in **its own** package as well as the scene's
  (`simulation._export_scene_async` passes the plugin as the options package), which is what lets it name the
  format it implements itself.
  `simulation:` is also **not** in `output.SECTIONS`: everything that reads that tuple is asking which file
  types exist, and a simulation is not one.

  **A simulation is an analysis**, the kind `multibody` of `partcad_utils.cae_kinds`, asked of a part, an assembly or
  a scene in its `multibody:` section. `simulation.SimulationDeclaration` is a `cae.Scenario` of that kind, so
  `cae.of_shape(shape, "multibody")`, `partcad.requirements`, `cae.list` and the CLI enumerate it as they do any
  other, and `Shape.analyze_async("multibody")` answers through `simulation.analyze_async` in an analysis's shape,
  with `before`, `after`, `result` and the pictures instead of a model. **The two older spellings are read as the
  same scenarios** -- `qual: sim:` with `path:`, and `simulate:` with `simulation:` -- by `qual_config.simulations()`,
  which is the one place that merges the three: `multibody:` first, a name stated twice an error and the first kept,
  each taking its own key for its engine and refusing the others', and one warning per package per process. Nothing else reads any of the three keys. A scenario that names no
  engine is run by the user configuration's `caeMultibodyImplementation`. **What an engine reports is a contract**,
  `simulation.STATE`, checked as a run comes back (`missing_of_state`, a warning): criteria, the Digital Thread and
  loads read from a run all depend on it, so a key added to it is added to
  `docs/source/plugins/simulations.rst` with it.

  **`pc qual test` runs it as its `multibody` check** (`./src/partcad/qual/sim.py`; `-f sim` and `--simulation` still
  name it, and `sim` stays the subtype's key), through
  `simulation.run_async()` -- the code `pc cae multibody` runs, so the two cannot come to run a simulation differently.
  Same gate as `fea`/`cfd`/`cam` (a part, an assembly or a scene that declares the section, nothing else), same verdict
  on a run that did not deliver (`ImplementationTest._verdict()`), and `simulation.SimulationConfigError` is
  what keeps a plugin or a scene that cannot be found out of the one excuse. `run_async(report=False)` is how
  the check keeps the lines that are its verdict to itself: `pc` exits non-zero on any `ERROR`, so a run that
  logged one in its own name could not then be *skipped*.

  **Every run is bounded, from both sides of the sandbox.** `simulation.run_budget()` resolves a wall-clock
  budget (`simulation.timeout` / `PC_SIMULATION_TIMEOUT` over `params: {timeout}` over the plugin's `timeout:`
  over `max(300 s, 10 s x duration)`) and hands it to the plugin as `request["timeout"]`. Inside the sandbox
  `wrappers/wrapper_simulate.py` holds the run to it -- it leads a process group, answers `timed_out` and stops
  everything the plugin started (`wrappers/process_tree.py`, stdlib only) -- because in the `docker` sandbox
  PartCAD's own child is a `docker exec` client and killing it reaches nothing in the container. Outside,
  `runtime.communicate` waits the budget plus `TIMEOUT_GRACE` and, on expiry or cancellation, takes the whole
  tree with `runtime.kill_process_tree` (a bounded run starts as a session of its own:
  `runtime.bounded_spawn_options`); a thread of its own does the same `BACKSTOP` seconds later, because on macOS
  a *stopped* child blocks the event loop inside CPython's child watcher and with it every timer. Neither kills
  by number alone: `runtime.process_owner` (pid plus start time) is checked first, because a reaped run's pid
  and group id can belong to somebody else by then. A spent budget is `SimulationTimeout`; a non-zero exit, a signal or an
  answer that is not a JSON object is `SimulationCrash` with the tail of stderr. Both reach `pc qual test` as a
  run that did not deliver -- a failure, with the one excuse -- and neither is cached.

  A declaration with **no `validation:`** is not run: in a walk over a package it is skipped, and asked about
  by name (`Qualification.NAMED`, which `_test_async` sets for an object named without a walk) it fails. `pc cae multibody` still
  runs it and reports that it ran -- there it is how somebody looks at what a plugin reports before writing the
  condition.

  **The verdict is cached** like every check's, keyed by `SimTest.cache_key_suffix()` on the declarations
  (`validation:` included) and on each run's artifact key from `simulation.question_key_async()` -- the very
  key `run_async` looks the run up under, so a verdict cannot outlive the run it was judged on. `multibody` and its older
  spellings are in `shape._NON_GEOMETRIC_CONFIG_KEYS`, so editing a `validation:` changes the verdict key and nothing else,
  and is re-judged from the cached run rather than by rebuilding the object and simulating again. Only a
  verdict reached on keyed runs that came back is stored: a skip, a plugin that did not deliver, a declaration
  that does not resolve and one with no `validation:` are worked out again every time. An object reached through
  a manufacturability walk (`force_manufacturing`) is passed over, and `SimTest.test_cached` keeps that walk away
  from the cache, whose key does not carry the flag.

- **A part's physics is resolved once, in core** (`physics.py`, `material.py`, `wrappers/mass_properties.py`). A
  part states what it states under `properties: physics:`; `physics.resolve()` fills in the rest, in one order
  for every reader: `density` stated, else the material's (`PHYSICS_FROM_MATERIAL` lends `mu` as `friction` and
  `density` as `density`), else — for an export only — the export's `density` parameter, else 2700; `mass` stated,
  else volume × density; `centerOfMass` stated, else the centroid; `inertia` stated, else the solid's scaled to
  that mass. `pc info` shows the result as `MassProperties` with a `source` per value, an assembly's as its
  parts' combined in its own frame; an export with `properties: true` is handed it per shape (`FACTS_KEY`,
  merged *underneath* what each shape states by `wrapper_export.properties_index()`; keyed by
  `kinematics.properties_key()`, and so is an assembly in the index that shares its full name with a part, so that
  the two stay two entries); the IDE's Build vs Buy
  table shows the same mass. No exporter knows materials or densities exist.

  **Every density is kg/m³** — a material's, a part's, an export's — so nothing converts one, and
  `mass_properties.mass_of()` is the one place a volume (mm³) and a density become a mass. A part's volume,
  mass, centre of mass and inertia are cached as one entry (`physics.DERIVED_KEY`) under `_derived_hash()`: the
  part's own cache key plus the density, where it came from, and every stated value that stands in for a
  derived one — because neither a material's density nor a stated mass is in the geometry's hash. So a CAD
  edit, a material density edit and a stated-value edit each invalidate it, and nothing else does. A miss
  derives from the geometry entry's measurements (`shape_measure.distribution()` adds the centroid and the
  unit-density inertia). `_derived_async()` is the only reader and writer; do not cache a derived mass
  beside the geometry (`-props`), whose key would not see a density edit.

  `wrappers/mass_properties.py` is the **one copy of mass-property arithmetic**: placing a part's inertia where
  a shape is placed, adding several shapes up into one body by the parallel-axis theorem, mm → m. The core
  imports it for assembly totals, and every exporter that writes a body's inertia imports it from the sandbox
  path — the URDF one here and the MJCF and SDFormat ones in the `partcad-sim-*` plugins, which require the
  PartCAD release that ships it. Do not give an exporter a copy of its own: three copies is three answers to
  where a robot balances.

  A shape names its material by a *reference* (`:aluminium`), and resolving one needs the package graph — which
  the core has and a sandbox does not. So `physics.physics_by_shape()` resolves every reference in an export
  request against the package of the shape that wrote it, which is what lets the reference be relative.

  Which reference it reads is `properties: material:`, and **a package never writes that by hand**.
  `parameters:` is what is asked of the type that produces the shape; `properties:` is what the shape turned
  out to be, and is filled in by whatever built it. For a type that accepts a `material` parameter — the
  homogeneous ones, `PartFactoryHomogen` — what it turned out to be made of is exactly what was asked for, and
  `PartFactory.record_object_type_properties()` is the instantiation code that writes it down -- with its
  package, whenever the declaration wrote it relative to its own: `:H59 Brass` or `steel` in goBILDA's package
  is recorded as `//pub/robotics/parts/gobilda:H59 Brass`, a child's `metal:al` or a sibling's `../metals:al`
  under the package it names; only a reference from the root is kept as written. An alias or an enrich in
  another package reports the properties of what it points at, and would otherwise look the material up
  relative to its own package and weigh nothing (`part_factory.qualified_reference`). A `step` part
  accepts no such parameter (its file states a material per solid, and says it better), so nothing is promoted
  and the reader that read the file is what fills the property in.

- **A scene's world is a fact a simulation reads too** (`scene_world.py`, `Scene.world_facts()`): a scene
  may state its `gravity:` (a vector in **m/s^2**: physical quantities are SI, only lengths and angles are mm
  and degrees) and the `medium:` it is filled with, which is a *material* reference resolved exactly as a
  part's is. The core resolves it and hands the facts — gravity, the medium's `density` (kg/m^3) and
  `viscosity` (Pa*s) — to every file type declaring `properties: true` as `request["world"]`
  (`output.WORLD_KEY`), where they go into the engine's format unconverted. A body's buoyancy needs what it
  displaces, which is the `volume` (mm^3) `physics` resolves beside each shape's mass and
  `mass_properties.volume_of()` adds up per body, and where it is lifted from, the `centerOfVolume` (mm) that
  `mass_properties.displacement_of()` combines with it. A medium may move (`velocity`, m/s), and a scene may state a
  free `surface:` and a `ground:` (heights in mm along the world's up). An engine that does not say it `reads:` one of
  them (`wind`, `surface`, `ground`) is **refused** the scene (`scene_world.unread_by`), and a `cfd:` scenario with
  `domain: around`, whose world is `AnalysisConfig.world` -- its `scene:`'s with its own `medium:` over it -- is held to
  `surface` the same way. A new thing a scene states about its world goes into `facts`, `needs` and that rule together.
  All of it defaults to *nothing sent*, which is
  what keeps every existing export byte-identical: the engine's own gravity, and vacuum. A bad gravity or a
  medium nothing answers to raises `scene_world.WorldError` (it is a different world, not a less detailed
  one), which `_render_one_async` reports against the scene. It lives in its own module because `shape.py`
  catches it and cannot import `scene.py`, which is an `Assembly`.
