# Qualification and requirements

`pc qual test`, its reports and receipts, the `requirements:` section, and comparing two objects. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **Every question asked of an object to qualify it is a `Qualification`** (`qual/qualification.py`), and every
  built-in one lives in `qual/basic/`, `qual/topology/` or `qual/sim.py`, by its subtype -- there is no
  `partcad.test` package and no `Test` class any more. A check is of
  one of four subtypes told apart by what it produces and so by how it is shown (`qual/config.py`): `basic`
  (words), `topology` (a place on the object, left behind as geometry), `sim` (a simulation run) and `other` (a
  report of another tool's own). The built-in checks are `qual/registry.py`'s list, each subtype by its class
  (`BasicQualification`, `TopologyQualification`, ...): `defects`, `interference`, `tolerance-surfaces`,
  `tolerance-edges` and `printability` are topology, `multibody` is sim, the rest basic. They are always applied; what an object says
  about them is its `qual:` section -- `<object>.qual.<subtype>.<test>.<param>` is a built-in check's parameter,
  read through `Qualification.params()`, and an entry with `path:` is a check a **plugin** supplies, declared by
  a package's own `qual:` section (`qual/plugin.py`, `wrappers/wrapper_qual.py`) and run only where an object
  declares it (`registry.for_shape()`). `qual` is outside the shape's hash and in the *test's*: every parameter a
  check is given is, without its having to say so (see "A test has a hash of its own" below). What an analysis asks, a simulation's
  `multibody:` among them, is the object's own section and not under `qual:`. The keys
  `qual:` replaced on an object -- `simulate:`, `interference:`, `connectivity:`, `cmf:` -- are still read, as
  what `qual:` says where it says nothing, with a warning naming what to write (`qual_config.LEGACY`): they are
  what the index's packages say until they move, and they go after that, in the order "Branches, releases and
  breaking changes" in the contributing guide gives. Nothing in this repository writes them. A package's own
  `cmf: require:` is not one of them.

- **A test has a hash of its own, beside the object's** (`Qualification.identity_async`): everything a verdict turns
  on but the object. Which check it is; its **`VERSION`**, a number in its class, to raise when what the check finds
  changes -- or, for a check a plugin supplies, the plugin's hash (`output.Implementation.identity_key`) in its
  place; its wrappers' versions; its parameters; whether the object is to be made; the keys of the declaration it
  names in **`READS`** (who sells it, its `properties:`: what the object's hash leaves out because it is not what the
  object is); and `cache_key_suffix()`, for what takes more than that to read. A verdict is kept under the two hashes
  together, and a receipt records both, so *which* of them moved can be told. So a check that starts reading
  something says so in one of those, and never adds what the object's hash has already. The test's hash is
  machine-independent as well: what turns on what this context happens to have loaded goes in `cache_key_loaded()`,
  which is in the cache key alone. One that cannot tell what it reads raises `NoTestHash`, and its verdict is not kept.
  A simulation's is `sim.identity_async`, by its simulator and the run it is judged on -- whose key
  (`simulation.question_key_async`) takes in what everything in the scene is made of and states of its physics
  (`object_hash.described_matter_async`), as `requirements` does of the object and of each one it has to match: a mass
  and a density move no object's hash. **No hash builds an object to find out what it is made of**, so a part that
  names no material is told by the declarations its source's may be converted by (`object_hash.described_material`),
  and a script naming another package's material outright, whose density then changes there, is the one case that is
  not told.

- **One object's qualification as data is `qual/report.py`, and what each check is, `qual/catalog.py`.** The
  report runs the checks `pc qual test <object>` runs -- of the subtypes asked for, then what the object declares
  -- through `test_cached()`, and only listens: every `failed()`, `warned()`, `info()`, `skipped()`,
  `not_applicable()`, `artifact()` and `report()` a check makes is handed to the report collecting for that check
  and that object (`qualification._report`). A check says whether it applies in `inapplicable()` -- from what the
  object is and declares, without building it or reading the cache -- and its `test()` asks the same method, so
  the two cannot disagree. The catalog is the text of every built-in check, read by the IDE's Qualification tabs
  and generated, a section per subtype, into `docs/source/digital_thread/lifecycle/qualification_tests.rst`
  (`python -m partcad.qual.catalog --write`); a test fails when a check has no entry or the page is stale. A
  topology check leaves an assembly behind for each finding, with `focus` naming the link that is the finding,
  which the IDE leaves unfaded: the interference check the two parts and a sub-assembly `interference` of what they
  share (`qual/topology/interference_artifact.py`), the tolerance and `defects` checks the part and a sub-assembly
  `focus` of the faces, or tubes along the edges, the finding is about (`qual/highlight.py`) -- `brep` parts read
  from content-addressed files under `internalStateDir`, registered in memory under names worked out from what
  they are, so they are found by name and cached like any part, and kept with a cached failure so that a verdict
  read back puts them back. An artifact also lists `features`, a point and a label for each of the first dozen
  pieces, which the IDE pins callouts to. **A topology finding is part of the object, never all of it**
  (`highlight.covers_all`): every face of a part that tolerances nothing singles nothing out, so the tolerance
  checks leave that to `manufacturability`, and a finding that is the whole part anyway is said in words with
  nothing drawn. `defects` is the place-on-the-object half of two basic checks that stay whole-part questions:
  `validity` (OCCT will not certify it) and `degenerate` (it is flat) -- the faces and edges OCCT rejects, the free
  edges, and the slivers thinner than `degenerate`'s threshold, reported and never failed. `printability` leaves
  one artifact per kind it finds on a printed part (`<part>/printability/thin-walls`, `.../overhangs`,
  `.../long-bridges`): the layers each is on, as thin prisms the sandbox built from the route's own sections
  (`Shape.printability_async`, `builtin/cam/cam_printability.py`); `print-time` is its basic twin, the route's time
  (`partcad.print_time`), and the one check that keeps what it says on a pass with the cached verdict
  (`Qualification.KEEP_INFO`), because the time is its answer. **Neither has a limit of its own**
  (`partcad.print_limits`): the thinnest wall is the printer's `lineWidth`, the overhang and bridge the material
  holds up are its `fff:`, the overhang area allowed is what the part's router states in its own `cam:`
  declaration (`maxOverhangArea`, reserved there and never handed to the script; `//builtin/cam:gcode` states 0,
  and a package re-tuning it cannot change that -- `Shape.print_router`), the time is planned at the printer's
  `feed`/`travel`/`acceleration`/`jerk`, and the part's `qual:` outranks them all. A part that is to be made and leaves a figure out fails, naming it; one that is
  `manufacturable: false` (unless forced) or bought is not applicable. Every figure read goes into the test's
  hash, because the shape's leaves out `properties` and `vendor`, and what a printer's defaults fill in.

- **What a run of `pc qual test` leaves behind is `qual/receipt.py`: the qualification receipt.** `qual.run` hands
  a `Recorder` to every place a run puts a check to an object of its own accord -- a package's walk
  (`Project._run_test_async`) and an object named on the command line -- and nowhere else (`qual.report` with
  `verify`, the IDE's tabs, records its lines with `record_results`; `requirements.check` with `verify` records
  the `requirements` check's verdict, `qual.basic.requirements.verdict_of`; `qual.simulate` records each run
  under the object's `simulations`, `simulation_verdict`), so a check that asks
  the others of what an object is made of is not recorded as verdicts on those parts. Each verdict is read the way
  the report reads it (`qualification.status_of`, beside the notes it reads, so the file and the IDE's tabs cannot
  read one run two ways), and the receipt of each package of the workspace is written after the last verdict, in
  the same event loop, under a lock per file so that two requests at once cannot lose each other's entries; a
  receipt that cannot be written is an error. An object is recorded at its one hash (`object_hash.described_async`,
  with that of each object `Shape.made_from` and `usage.references_how` say it uses -- less what it names under a key
  its hash leaves out, a `visual:` or a simulation's scene: that moves nothing, and an OpenUSD model has no hash until
  it is built, which made a `pc qual test` of the examples a tenth slower), and each verdict with its
  test's: `{verdict, version | plugin, hash}`, one line each. The `multibody` check is `sim` there and in its own hash
  (`qual.config.recorded_name`), as it was first called: a check renamed in either loses every verdict kept of it. A verdict a run did not ask for is kept only while both
  are what they were (`merge`), which takes asking what those tests are now -- before the file's lock is taken, and
  again if another run added one meanwhile (`_merge_async`). Both hashes are machine-independent because the file is
  committed and read on other machines. The file holds nothing that changes when nothing did, which is why a check's runtime "not
  applicable" is kept with its cached verdict (`RECORD_VERSION`): replayed as a bare pass it made every warm run
  rewrite the receipt. `pc qual test --pre-commit` exits as any run does and prints where each receipt is,
  and the git hook `pc init` installs (`pre_commit_hook.py`) asks git, in shell, whether each one is staged as
  it is on disk: git is the client's, on the client's machine, and the hook is where a commit is.

- **What each kind may require is one table** (`requirements.REQUIRED_OF`, in the pattern of `PACKAGE_SECTIONS`,
  which is now read off it): for a part, an assembly, a scene, a sketch, software and a package, the sections its
  `requirements:` may hold, the physical properties and the yes-or-no requirements. The daemon answers from it,
  `requirements_edit.add(of=...)` refuses by it -- so `pc req add` and `requirements.add` do -- and the IDE offers
  what it lists. It says what is *offered*, never what is read: a section a kind cannot hold that is already
  written goes on failing with its reason when checked (`_verify_match`, `price_async`, `_verify_has`), and for
  the two kinds that are no shape `parse_package` and `parse_software` keep it as a requirement that cannot be
  read. Software's are its features alone (`check_software`), which nothing is built or run for. An object's
  `desc:` and `images:` are `description.py`'s.
- **What an object is required to be is one module** (`requirements.py`): the `requirements:` section of a
  part, an assembly, a scene, a sketch or a software object -- `features` in words (and, of behaviour, the conditions they hold under), `parameters`, `ports`,
  `interfaces`, `physics`
  and `price` where any part of each may be null and the rest is a constant or a comparison (`>0`, `!0`, joined with
  commas). Any such value may be a *constraint*: `%...%` expressions over the object's parameters
  (`ValueSpec.bind`, by `partcad_utils.expr` like every other expression), worked out as the object is checked --
  over the values the instance is built with (`expression_values`), except a parameter's `min`/`max`/`default`,
  which are of the declaration and worked out over its defaults. A value that is no requirement whatever its
  expressions come to is refused as it is read; one that cannot be worked out fails its check, saying why; and
  where they are is in `partcad_utils.expression_sites` (`REQUIREMENT_SECTIONS`), so `pc lint` works them out too.
  `physics: dimensions:` is the size of the bounding box, always measured (`dimensions_async`: a part's recorded
  box, an assembly's tree measured in one trip, since the box it composes for the exploded view is conservative).
  `price:` is keyed by ISO 4217 code and held to the total of the object's supply quote in that currency
  (`supply_quote.total_in`, of `supply_quote.py`, the one quote engine, which the daemon's `supply.quote` wraps too):
  with no exchange rate there is no "cheapest" across currencies, so a total is of one currency, the currencies
  named are alternatives, and each one the object can be bought in holds it to its price. Its
  `check_async()` is what `pc qual test`'s `requirements` check runs *and* what the daemon's `requirements.check`
  answers the IDE's Requirements tab with, so the two cannot disagree; nothing else reads the section. Two rules
  in it are deliberate. A location requirement's middle element is the direction a frame *faces* (its Z axis),
  not the rotation axis a port's location is written with -- "faces down" is what a requirement means, and a
  port facing down is written as half a turn about X (`facing()` is the rule). And a requirement on something
  PartCAD cannot find out fails rather than passes. What a physical property *is* is not decided here at all: it
  is `physics.resolved_async()`, the resolution `pc info` reports (stated, else lent by the material, else worked
  out from the solid, or an assembly's parts combined), so a requirement and `pc info` cannot disagree -- and an
  assembly one of whose parts weighs nothing known has no mass to compare. Which physical properties may be required is
  read off the schema (`requirement-physics`, which a test holds to `physics` less a connection's properties),
  so a field added there needs nothing here. The check is never cached: what it reads -- the requirements, the
  ports and interfaces, which can live in other packages, the material -- is mostly not what a shape's cache key
  is made of. The fifth section, `match`, holds the volume, the displacement and the mass to within a percentage of
  another object's, and reads both by `compare.py`'s rules (`within()`), so `pc qual test` and `pc compare` cannot disagree
  about what "within 5%" means. The yes-or-no `has_` requirements include two about what an object is *built from*
  rather than what it is in: `has_dependencies` and `has_private_dependencies` (a package outside `//pub`), worked
  out by `object_dependencies.py` -- an alias's source, every part of an assembly, the colours, materials and
  finishes recorded with a part's geometry, the interfaces implemented, all the way down; `//builtin` is PartCAD
  and counts as nothing. A required parameter is held to the object's own `parameters:` declaration (of the
  object, not of an instance: `declared_object()`) and to being *used*, which `parameter_use.py` finds out
  statically -- a script's AST, an OpenSCAD or JavaScript model's identifiers, a template's `param_<name>`, a
  `%...%` expression of the declaration, or a parameter the object's type takes and PartCAD acts on itself
  (`factory.accepted_object_type_parameters`). Which reader applies is decided by the factory class a type is
  built by, so a new type built like a CadQuery script is read like one; anything else is "not known".

  A feature that states `conditions:` or `expect:` is checked as well: one of the scenarios naming it has to
  **ensure** it (`_ensured_async`) -- be of the kind named, be asked under everything stated, run, pass its own
  `validation:` and meet the `expect:`. Each scenario is its **own check's** to answer for, never this one's
  (`ImplementationTest.ask_async`): the outcome kept with that check's verdict, or a run every check of the object
  shares (`qualification.Runs`, on `test_ctx`; whoever gathers the checks of one object makes one with
  `Qualification.of_one_object`). So `--impl-param` reaches it, nothing is solved twice, and what did not run costs what
  `_verdict` says: skipped there, the feature is "not known" and this check is skipped; anything else does not ensure it.
  `check_async(run=False)` runs nothing and says 'not-run', which is how a tab is shown. What a scenario is asked under is said once,
  flat and resolved, by `scenario_conditions.conditions_of`: a requirement is compared with it and `pc cae info` prints
  it. `scenario_conditions.KEYS` is the vocabulary, by kind; **a condition a kind of scenario gains is added there**, and
  to the schema's `requirement-conditions`, which a test holds to it. `check_async(scenarios=False)` leaves those
  features out: an object tested only for what another is made of is not simulated for it.

- **Changing the section is one module too** (`requirements_edit.py`), behind `pc req add`/`pc req remove` and the
  Requirements tab's forms (`requirements.add`, `requirements.remove`): one requirement written or taken out by
  kind and name, on the object's own declaration through `Project.edit_object_declaration` (ruamel, so the rest of
  the file is kept as written; a template is refused; the file is replaced only once the new one is written in
  full; and one edit of a file at a time, `edit_lock`, under a lock in PartCAD's state folder -- the daemon serves
  HTTP on a pool of threads, and two edits reading the file at once would lose one with nothing said. Every writer
  of `partcad.yaml` takes it, `Project._editing` or `_one_edit_at_a_time` for a method; a lock one writer skips is a
  lock that writer's edits still race. It excludes writers that share one state folder (`internalStateDir`): a
  process given another one takes another lock. It is held for the read, the change and the write and nothing
  slower -- `add_import` asks the remote first -- and a conversion that writes an object's declaration anew keeps
  the `requirements:` of the one it replaces). It holds an edit to exactly one rule, the reader's: a section that `requirements.parse` reads with a
  problem it did not have before, or that the schema now refuses, is not written -- so there is no validator of
  its own to disagree with the reader. An edit is tried on a copy first, so a refused one leaves nothing behind.
  Adding refuses what is there unless `replace` (so does `pc qual add` now), and removing a feature that a
  simulation or an analysis scenario names is refused unless `with_references` takes those names out too. An alias
  or an enrich is refused: its requirements are read off its source, so what was written on it would never be read. So
  is a section shared with another declaration through a YAML anchor or a `<<:` merge (`_shared_by_alias`): ruamel
  keeps an alias the very object its anchor is. ruamel writes YAML 1.2 and PartCAD reads YAML 1.1, so every string an
  edit writes is quoted where `config_yaml.load` would read it as something else (`_text`: a feature called `off`),
  and the text about to replace the file is read with `config_yaml.load` first (`read_back`): what the edit changed
  in its requirement has to read back as it was edited. Only that -- the `has_weight: yes` beside the `has_mass:` a
  removal takes out, or an amount of the same `match:` it leaves alone, is the author's, and reads as they meant.
  A value typed on the command line or into a form is read by `partcad_utils.config_yaml.scalar` -- as the same
  text in `partcad.yaml` is read, except that what YAML would refuse or misread there (`>0`, `!0`, `>5`) is the text
  itself.

- **Two objects read against each other is one module** (`compare.py`, with `wrappers/wrapper_compare.py` for the
  surface): what `pc compare <reference> <current>` reports -- the volumes and masses (`physics.amounts_async()`,
  the numbers `pc info` reports, in full), the tolerances (`get_tolerance()`) and their sum, the *allowance*,
  optionally the displacements -- what each solid's outer shell encloses, its volume and every void sealed inside
  it (`wrappers/shape_measure.displacement()`, the measure wrapper's `displacement` operation, asked only when a
  comparison or a `match:` names it, never put in the measurements every shape carries) -- and optionally the
  surface distance. That last is measured in the sandbox, one-sided from the reference: points
  no two closer than the spacing asked for -- every vertex, then the edges, then the faces, each candidate kept
  only when a spatial hash finds nothing within the spacing -- and each measured along the reference's normals to
  the current object's surface (OCCT's line/face intersector for faces with a surface, a ray cast through a grid
  of triangles for faces that are only a mesh), or to its nearest point when no normal meets it. A face's
  candidates are points of its triangulation evaluated on the surface at their (u, v), so the triangles only say
  where to look. Nothing moves one object onto the other: they are compared where they are. A comparison
  passes or fails only on what it was held to -- a limit given with a volume or a mass, the allowance whenever
  the surface is measured -- and is a report, `passed: null`, otherwise.
