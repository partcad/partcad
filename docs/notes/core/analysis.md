# Engineering analysis

`cae.py`, `validation.py`, `warpage.py`: FEA, CFD and what else a solver answers. A simulation is an analysis as well: [simulation.md](./simulation.md). What a solve produced is cached as [cache.md](./cache.md) says. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **Engineering analysis** (`./src/partcad/cae.py`, `Shape.analyze_async()`, `./src/partcad/qual/basic/cae.py`):
  `pc cae fea`/`dynamic`/`thermal`/`cfd` are a third output section, `analysis:`, resolved by the very code that resolves
  `export:` and `render:` -- same `path`/`package`, same sandbox, same meta-wrapper (`wrapper_export.py`), and
  `Shape._run_implementation_async()` is the body all three share. It is deliberately **not** in
  `output.SECTIONS`: that tuple answers "which sections does a file type of `pc export`/`pc render` live in",
  and a `fea` left in there would be offered to `pc render -t` and would fall back to a render implementation.
  It also has no built-in package -- PartCAD ships no solver -- so `output.builtin_project()` answers `None`
  for it and everything downstream has to cope with a missing bottom layer.
  **The section** is written `analysis:`, and holds the engines of simulations too (`kind: multibody`, or an entry
  called `multibody`, whose `render:`/`export:` are the file types of runs). `cae:` is a silent alias of it and
  `simulation:` is retired: read, with a warning to the root package alone, since nobody else can move it.
  `partcad.analysis_section.normalize_package` puts all of it under `cae:` and `simulation:` as a configuration is
  loaded, for a package and for each object in it, so nothing else knows of the spellings, and moving to the new one
  changes no cache key. Code reads `cae:`; what a user is told says `analysis:`.

  `Shape.render_async(as_export=True)` (and `Project`'s and `Context`'s, which pass it on) is what `pc export` and
  the daemon's `export.part|assembly|scene` ask: each type in `output.data_verb`'s verb -- the export of `svg` and
  `dxf`, the one section of any other type -- with `credit: false` over whatever was asked, and
  `output_getopts(placed_as_before=True)` putting the file where the no-verb reading of both sections puts it
  (`prefix`, `output_dir`). Nothing else of a `render:` section crosses. Decided by the owner on 2026-12-15:
  "'pc export' (for DXF and SVG included) must not add any 'rendered by'. Only 'pc render' can if not forbidden
  explicitly."

  What is genuinely new is the two halves either side of the script. Going in, the *part* declares the
  boundary conditions in a section named after the analysis, because they belong to the part and not to
  whoever analyses it -- as a map of named **scenarios**, since a
  part is asked more than one question of each kind. `cae.of_shape()` reads the section into `cae.Scenario`s
  (name, `desc:`, `feature:`, `implementation:`, `params:`) without failing on a malformed one, so a listing --
  `cae.list`, the IDE's tabs, `partcad.requirements`' feature references -- never fails on one scenario's
  mistake; `Scenario.conditions()` parses the conditions and raises, naming the scenario (`'fea: loaded:'`).
  The form a section had before scenarios, the conditions themselves, is still read as one scenario named
  `cae.LEGACY_SCENARIO` and warned about once: it is told apart by its keys, which is why no scenario may be
  named after one. `Shape.analyze_async()` runs **one** scenario (`scenario=`, or the only one) and writes its
  model to `<part>.<analysis>.<scenario>.<ext>` (`cae.model_suffix()`; the unnamed form keeps
  `<part>.<analysis>.<ext>`); every caller that wants several -- `pc cae`, `pc qual test` -- loops, one scenario
  after another, and reports each on its own. The request an implementation is handed is the one scenario's,
  unchanged in shape, so an implementation knows nothing of scenarios. `cae.ROLES` says which keys each analysis reads and how -- a *set* (`fix:`, `outlet:`)
  or a *value* parsed into one stored unit (`load:` in newtons, a bare number being a mass weighed at
  `GRAVITY`; `temperature:` in Celsius; `heat:` in watts; `convection:` in W/(m^2*K)) -- so another analysis
  is a row in that table, a CLI module, a test class and a schema definition, not a new parser.
  `assign_ports()` attaches the conditions to the ports `shape_ports.ports_async()` already knows how to find,
  with the interfaces drawn, so each record carries its port's **sketch** -- and `pc render --with-ports
  --with-internals` draws exactly what a solver was told. In the sandbox, before the script runs,
  `wrappers/cae_support.prepare()` imprints every sketch on the part and puts on each record the faces of the
  part it covers (a sketchless port covers the face it lies on); the same module meshes with gmsh with those
  faces named and writes the result glTF, so the solver-independent half of every implementation lives here
  once. `write_glb` colours per point and first cuts the triangles at every stop of the ramp and at its two
  ends (`split_at_levels`): a viewer blends the corners' colours, which is the value's colour only inside one
  straight stretch of the ramp -- a texture would be exact too, but the IDE's painter draws no textures. Coming back, the implementation reports **findings** beside the file it wrote, a JSON array that
  `pc cae` prints, `pc qual test`'s per-analysis checks fail on, and the IDE lists under the model -- and
  **measurements**, the numbers it worked out by name, under the names and in the units `cae.MEASUREMENTS`
  gives, one row per analysis -- for `fea`: `peak_von_mises` MPa, `peak_displacement` mm, `reaction` N; for
  `dynamic`: `first_frequency` and `frequencies` Hz; for `thermal`: `peak_temperature` and `min_temperature` C;
  for `cfd`: `flow_rate`, `peak_speed`, `mean_speed`, `pressure_drop`, `reynolds` in SI. Each row is what every
  implementation in the index can work out, not what one of them could. A measurement of the implementation's
  own is reported beside them, and its unit in `units` (`cae.UNITS_KEY`). `cae.results()` turns a run's
  measurements into the rows every client shows -- a label, and a value, a range or a list of values, in a
  unit (`MEASUREMENT_LABELS`, `RESULT_RANGES`, `RESULT_COVERED_BY`) -- and `Shape.analyze_async` answers with
  them as `results`: the IDE draws them above the model as *Key: value unit*, and `pc cae --json` prints them.
  The implementation's `notes` (its summary sentence, logged at INFO) are for the log. A scenario's `validation:` is a
  Python expression over those, evaluated by `partcad.validation` (which `multibody:` shares) after the run and
  outside its cached answer, and a scenario that states one is judged by it **and** by every finding it does not
  replace -- a finding made by one of the implementation's thresholds names it as `limit` (`cae.LIMIT_KEY`) and
  does not decide; any other says the numbers are not to be trusted (a port that reached nothing, a flow that
  did not settle) and still fails. `cae.judge()` is that rule, read by the check, by the daemon's `cae.analyze`
  (its per-entry `ok`) and so by `pc cae`'s exit status and the IDE's mark. The validation is never sent to the implementation and is in no
  artifact key, so editing one re-judges without re-solving; it *is* in the check's verdict key. `cae.py` imports
  nothing from `partcad` but `partcad.validation`, which is the standard library alone -- which is what lets
  it be tested without a sandbox.

  **A `validation:` is criteria** (`./src/partcad/validation.py`, whose docstrings are the reference): one
  expression, a list or a map of names, `parse()`d into `Criterion`s before anything is solved. One expression is
  split at a top-level `and`, with `ast`. `judge()` gives the one verdict both kinds answer with -- `expression`
  (always a text, `text_of()`: every released client shows a string), `holds`, `problem`, `missing` and `criteria`,
  each with its `reads` -- and `None` where nothing is stated. A scenario's or a declaration's own `.validation` is
  as declared, any of the three forms: hand a client `text_of()` of it, and a legend `one_line()`. A `%...%` is
  worked out first (`worked_out()`, over `subject_facts.resolver(shape)`), so a verdict's key takes the criteria as
  they come out (`subject_facts.key_async`); a `%` operator is refused. The scope is handed over wrapped
  (`TracedDict`, `TracedList`: real subclasses, so every builtin takes them), which is how `reads` is known: a new
  builtin that reads a list in C without asking its `__iter__` is caught by `Reads.pending`, which records what was
  reached and never seen used. `subject_facts.FACTS` is what a criterion reads of the object itself, worked out only
  where one names it.

  **What analyses there are is one table**, `partcad_utils.cae_kinds`: each kind's name, label, default
  implementation, tab, and `subjects` -- the kinds of object it is asked of. `cae.ANALYSES` and `LABELS`,
  `DEFAULT_CAE_IMPLEMENTATIONS`, `impl_params.ANALYSES`, the CLI's flags and the MCP server's `Analysis` are derived
  from it; the schema, `partcad_ide_client.protocol` and the extension's TypeScript are held to it by
  `tests/partcad_utils/test_cae_kinds.py`. A structural analysis is a part's; `cfd` is a part's or an assembly's, and
  an assembly's scenario states `domain: inside` or `around` (`AnalysisConfig._check_domain`), which only an
  implementation whose `reads:` lists `domain.<it>` is asked. A section on an object its kind is not asked of is a
  `CaeConfigError` (`cae.declared`), a `USAGE_ERROR` (`operations._cae_subject`, the one place an analysis request
  finds its object), and a schema finding (`part-analysis-only`, `no-analysis`); `cae_kinds.not_asked_of` is the
  sentence. Never write `ctx.get_part` for an analysis again, nor "only a part" as a literal.

  **A flow around an object is asked in four modules** (`docs/design/analysis-framework.md`, 8.2, 8.3 and 8.5).
  `cae_flow` reads `stream:`, `ground:`, `reference:` and `offset:` and lists the points of a sweep; `cae_around.Around`
  makes a scenario ready -- the scene, the object where it is in it, its shadow (`measure.silhouettes`,
  `wrappers/flow_shape.py`) -- and its docstring is the request and the answer; `cae_derived` is the arithmetic, of no
  geometry and no solver, and the only place a coefficient or a margin is worked out: an implementation answers with a
  force. `Shape._analysis_points_async` runs each point as a run of its own (its own record, key and model,
  `cae.point_suffix`) and answers with lists, and with each under `points`. What reads one record -- `pc cae render`,
  `export` -- is about one point: `Scenario.at_points()`, whose `point` is in its title and its file's name.

  A `disk:` is a rotor and no surface: `cae_support._sweep` puts what its port's sketch draws on the record as `area`,
  `centroid` and `normal`, and imprints nothing. A stream whose `speed` is nought is a hover with one, and needs `reads:
  still` without one -- what floats. `reads: mass` is the one name that states no condition: it has PartCAD hand over the
  object's mass, its centre and its inertia (`Around.weighed`), and nobody else's request has them, so no other run is keyed
  on a weight.

  **A flow through the object** is `domain: self` or `inside`, and an implementation is handed the solid of the fluid for
  both: `cae_support.prepare` has `wrappers/flow_cavity.py` make it for `inside`, out of the solids and the sketches of the ports
  the fluid passes, and a cavity that is none fails the run before the implementation is started (`ToolFailed`). `flow:`
  and `speed:` say how much comes in where `load:` says what pushes it; the record has both of whichever was stated.

  **One scenario's answer as another's condition** is `cae_from` (section 4.6 of the record): any amount of a condition may be
  `{from: <analysis>/<scenario>, of, at, take, in}`, and `Shape.analyze_async` has `resolved_async` put the number in
  its place before anything reads it, so implementations and keys see numbers. Refuse what can be refused in `_producer_async`,
  before anything is solved; the producer's failure is a `ProducerFailed` carrying *its* implementation, by which a check excuses it.
  A vector is turned out of the scene's frame into the part's or the member's, and one of a `multibody` run is refused. `forces_async` makes the table of an `aero:`, for
  `simulation._with_forces_async`: what a flow around an object does to it from each side, over the pressure of the stream and in
  the object's frame, which an engine that lists `aero` reads with `wrappers/aero_table.py`, with which sides are next to each other
  (`between`): outside of them the table answers with how far outside it is, and an engine stops with a finding of severity `error`
  (`simulation.findings_of`), which fails a run whatever its criteria say. A new condition that takes an amount
  gets its unit in `cae_from.UNITS`. A verdict that rests on one is `NOT_CACHEABLE`: the other object is in no key of it.

  **A scenario may say that it is slow** (`timeout:`, `Scenario.timeout`): the window its run is waited for, and what
  `--fast-only` passes it over for (`ImplementationTest._asked_now`, and `requirements.Asking.fast_only` for what turns on it).
  A package's run hands the flag down as `Qualification.FAST_ONLY`.

  An implementation's `measures:` (`Implementation.measures`) is checked before the solve
  (`cae.unmeasured_by`), and `quality` in its answer is shown and decides nothing. The analysis sections and `analysis:` are
  in `shape._NON_GEOMETRIC_CONFIG_KEYS`: hashed into the shape's key, as they once were, an edited
  `validation:` moved the key its cached answer was under and every edit solved again. `requirements:` is in it for the same
  reason, since an expectation is edited like a claim, and the check that reads it has it in `RequirementsTest.READS`: a
  check that comes to read `requirements:` has to name it there too, as nothing else tells it of an edit.

  **`warpage` is the fifth analysis, and the exception to most of the above** (`./src/partcad/warpage.py`, whose
  docstring is the reference). It is asked of a part printed on a filament printer (`warpage.locked`), under how the
  part is made: the printer's `fff:` temperatures and cooling, and the material's figures (`warpage.inputs`). So it has
  no scenarios, a `warpage:` section holds only who runs it and with what parameters, and nothing in it, in `params:`
  or in `-I` can say what the part is printed at: that would be a test of a print nobody makes. A figure nobody stated
  is an error that names it. Do not add a default for one, and do not guess a cooling coefficient from `fff: fan:`:
  that conversion takes a description of the printer PartCAD does not have, and until it does
  `warpage.cooling_coefficient` refuses it. The implementation gets the program `pc cam` writes, whose nozzle and bed
  have to be as hot as the part says, and its chamber where the program heats one (`check_program`; the fan is not
  compared), and answers with a displacement field; comparing it with the design, face by
  face and edge by edge against the design's general tolerance, is PartCAD's (`wrappers/wrapper_warpage.py`). `pc cae
  warpage` and the IDE run it for any such part, and `pc qual test` only where there is a `warpage:` section, because a
  run can take hours. `stored=True` asks for the last answer and never solves, as it does of every
  analysis (`cae.NotRun` where there is none). Its record is written by PartCAD too,
  from the comparison: the faces and edges with their deviation, the displacement and the tolerance as the limit
  (`wrapper_warpage.solved`), which is what `pc cae render --warpage` and the tab's controls draw. A picture or an
  export with no analysis named leaves out one no `warpage:` section asks for (`Scenario.implied`).

  **An implementation's parameters may be the user's** (`implementation_parameters.user_values`): `parameters:` of the
  user configuration, under `<package>:<file type>`. It is the only place for a credential -- a parameter whose name
  says so, such as a solver's `license_key`. One written in a package is refused, and one handed over is kept out of
  logs, errors, results and cache keys (`credentials_in`, `keyed`, `pc_logging.scrub`): any new path that prints or
  stores a request has to go through those.

  Both checks are gated on the part *declaring* the section -- and then run every scenario of it -- and that
  gate is the whole cost model: a
  `pc qual test -r` over a package tree must not start a solver for every bolt in it, and a bolt with no `fea:` has
  nothing to tell one. Declaring `fea:` is how a user asks for the check, which is why it needs no flag.

  A **missing or misconfigured plugin fails**: the implementation is named `<package>:<file type>` by the
  part's `implementation:` or by the user configuration, and if that package is not a dependency, did not
  load, or declares no such file type, the configuration is wrong on every machine and no install mends it.
  `CaeTest` resolves it separately from running it, so the two are told apart.

  **An analysis that does not run also fails**, and this is deliberately not a skip. A skip says the question
  does not apply here; a plugin that resolved, was asked, and produced no answer has failed -- no mesher, no
  solver, a sandbox that will not build, a crash. `CaeTest` cannot tell those apart and does not try: it
  relays whatever the implementation said, through `cae.dysfunction_report()`, which adds the two things the
  sentence usually omits and the reader always needs -- which implementation was asked, and which machine it
  did not work on. Whether that is a failure or the one excuse -- an implementation that names a `container:`
  or a `dockerImage`, on a machine with no container runtime; one that names neither is never excused -- is
  `ImplementationTest._verdict()` in `./src/partcad/qual/basic/implementation.py`, which the `multibody` check shares:
  one rule for a missing solver and a missing simulator, not one per check.

  This was the other way round until it was found to be hiding things worth failing over: a CFD implementation
  that never converges, and a plugin that cannot be installed on a whole platform. The consequence is the
  point -- declaring `fea:` in a shared package makes `pc qual test` fail for everyone who has not installed what
  the implementation needs, which is what declaring it means. A package that does not want that should not
  declare the section, the same gate that stops `pc qual test -r` starting a solver for every bolt in a tree.

  That failure is the one verdict `pc qual test` does **not** cache, via `Qualification.NOT_CACHEABLE` on the `test_ctx`. A
  cache key describes the question -- the shape's hash, the boundary conditions, the implementation and its
  options -- and nothing in it describes the machine, because a test cannot know what its implementation needs
  installed. Installing CalculiX therefore changes no key, and a remembered failure would go on failing a part
  that now analyses perfectly well. `CaeTest` is the test the flag was made for; `CamTest` sets it for the
  same reason, and so does `SimTest`, for every verdict that was not reached on a keyed run (see below).

  A verdict that *is* cached keeps its reasons. The entry's first byte is the verdict -- all a pass is, and
  all every entry was before -- and a failure carries what `failed()` said while it was reached, as JSON,
  so a cache hit repeats the reason instead of "Failed test result loaded from cache". `failed()` collects
  through a context variable `test_cached()` sets for its own check and shape only, because a check that
  tests other objects on the way (an assembly's manufacturability) logs their failures too, and those are
  theirs to remember. Test entries are outside every tier's size window (`cache_backend.SIZED_KEYS`).
