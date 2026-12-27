# One framework for analyses and simulations, and the tests of things in a fluid: design

This is the design record for making PartCAD one framework for pluggable analysis and simulation of parts and of
complex assemblies: every question asked of a design - does it hold, how does it ring, how hot does it get, what does
the air or the water do to it, what does it then do - is a **scenario** of one model, run by a pluggable
**implementation**, judged by **criteria**, and tied to the **requirement** it ensures. It starts from what the code
does at 0.10.134 (`cab63ee`), read and not run, and ends in a roadmap of stages that each leave `devel` working.

Status words, as in [`export-and-render.md`](export-and-render.md): **built** is on `devel`; **decided** was settled by
the owner and is not built; **proposed** is written here and not agreed yet; **open** is not decided at all.
*Unverified* marks a claim not confirmed from a primary source. Everything in sections 4 to 12 is **decided** unless
it says otherwise: the owner asked for it in so many words, and [section 2](#2-what-the-owner-decided) quotes what
was asked. Whoever implements a stage changes its row in [section 14](#14-roadmap) to **built**, with the pull request,
and records here what turned out differently from what is written, as the other records do.

## Contents

1. [Goal](#1-goal)
2. [What the owner decided](#2-what-the-owner-decided)
3. [What PartCAD does today](#3-what-partcad-does-today)
4. [The model: kinds, subjects, scenarios](#4-the-model-kinds-subjects-scenarios)
5. [Criteria: what a validation is made of](#5-criteria-what-a-validation-is-made-of)
6. [Requirements state conditions, and a scenario ensures each](#6-requirements-state-conditions-and-a-scenario-ensures-each)
7. [Multibody: a simulation is an analysis](#7-multibody-a-simulation-is-an-analysis)
8. [CFD: three domains, parts and assemblies](#8-cfd-three-domains-parts-and-assemblies)
9. [The world: what a scene says](#9-the-world-what-a-scene-says)
10. [The Digital Thread](#10-the-digital-thread)
11. [Implementations: who answers what](#11-implementations-who-answers-what)
12. [The tests, by category, and their tutorials](#12-the-tests-by-category-and-their-tutorials)
13. [Compatibility](#13-compatibility)
14. [Roadmap](#14-roadmap)
15. [Open questions](#15-open-questions)

## 1. Goal

A designer states what a product has to withstand and do, in the conditions it has to do it in; PartCAD finds the
scenarios that show it, runs them with whichever solver or engine is plugged in, and says of every requirement
whether something ensures it. Four things are in the way today:

- an analysis and a simulation are two frameworks: two declaration places, two plugin sections, two command groups,
  two sets of tabs, with one shared evaluator between them;
- an analysis is asked of a part only, so nothing can be asked of a chair, a car or a drone, which are assemblies;
- the one flow analysis is flow *through* a part; nothing flows *around* anything;
- a requirement is a sentence, and whether anything shows it is left to a reader.

## 2. What the owner decided

Quoted or paraphrased closely from the owner's instructions of 2026-12-13 and 2026-12-24, so that a later reader can
tell a decision from an inference. Where this record goes beyond them it says **proposed**.

| # | Decision |
|---|---|
| D1 | Every kind of user matters: structures and loose items in wind, vehicles, multirotors, aircraft, and boats and submarines. |
| D2 | The plugin contract may change, and so may how plugins are used. |
| D3 | Analyses must apply to assemblies, and may use scenes to test parts and assemblies in. |
| D4 | A scenario is judged by expressions. They take the object's parameters as inputs, with the `%...%` syntax. The same expressions may be stated again in `requirements:`. |
| D5 | Requirements state conditions, and the requirements test checks that at least one scenario ensures each requirement. |
| D6 | "In schema, UI and everywhere": **FEA is for parts only; CFD is for parts and assemblies.** |
| D7 | Simulation scenarios are refactored to be `cae` scenarios. In the UI a **Dynamics** tab is added under **Analysis**: the left pane as FEA's and CFD's; in the centre the scenario's description, a button that runs or reruns it with a chosen engine, the glb playback where there is one, or else the video with the "before" and "after" pictures on its title screen; and **Before** and **After** panels along the bottom. |
| D8 | The **Simulation** tab under **Qualification** is renamed **Dynamics**, with two sub-tabs in its centre, **2D** (the default) and **3D**. 2D: the scenario's description, the "after" picture, and the "after" state pretty-printed with the rows that meet the criteria green and those that do not red. 3D: the scenario's scene posed as the "after" state says, the objects that fail at least one criterion red and those that pass all of them green. |
| D9 | Implementations are designed for every aerodynamic and other test of the proposal ([section 12](#12-the-tests-by-category-and-their-tutorials)), with a tutorial for each category - except tests that need software installed on the simulated target, or that need it controlled during the run. |
| D10 | Beyond the above: whatever makes PartCAD a better framework for pluggable analysis and simulation of parts and complex assemblies. |

Decisions of 2026-12-24, on what stages 1 to 8 had built:

| # | Decision |
|---|---|
| D11 | **Names.** A tab of Analysis is a **discipline**, and inside it is a strip of **studies**: FEA - Static (`fea`), Dynamic (`dynamic`), Thermal (`thermal`); CFD - Internal (`cfd` with `domain: self` or `inside`), External (`domain: around`); Multibody; Warpage. What D7 and D8 call Dynamics is **Multibody**, and the kind is `multibody` everywhere: the section, the command, the options, the skill. No alias of the name this branch had. Every released name stays exactly as it is. `dynamic` keeps its name, which closes O1. The tabs' ids are free to change, and none of the former ones is kept. |
| D12 | **`%%`** in a criterion is the remainder of a division. A single `%` still starts or ends an expression over the parameters. |
| D13 | The work is reviewed as **draft pull requests**, one for each repository, which nobody merges before the owner says so; what depends on a release waits for it on a branch of its own. |
| D14 | **A missing feature is built, not described as missing**: the wind's profile over height as part of what a scene states, wind in MuJoCo, `inside` for an assembly and `flow:` for `self` are work of the stages, not notes of them. |

Decisions of 2026-12-27, which close what was left of [section 15](#15-open-questions):

| # | Decision |
|---|---|
| D15 | **A prose feature does not fail** a manufacturable object (O2). Whether it ever should is for later, and `partcad.requirements` has a TODO that says so. |
| D16 | **An engine is declared under `analysis:`** (O3), as a solver is: that is the section now. `cae:` is a silent alias of it, for packages that have it, and `simulation:` is retired. [Section 7.6](#76-one-section-for-solvers-and-engines). |
| D17 | **The medium of `domain: around` must be named** (O4). |
| D18 | **The screening, AeroSandbox and Capytaine packages get repositories of their own** (O5): `partcad/partcad-cae-screening`, `partcad/partcad-cae-aerosandbox`, `partcad/partcad-cae-capytaine`. |
| D19 | **A criterion reads its own scenario's measurements** and no other's (O6). |
| D20 | **A solve stops with its client** (O8): one that is not there to wait is no reason to go on computing. |
| D21 | **What a member bears that had not settled is warned of, and fails whoever reads it.** The supervisor's decision of 27 December, after CodeRabbit's finding on `partcad-cae-openfoam` #4, and the owner's to overrule. A solve goes on until every load it reports stands still. The whole object's force or moment that does not is a finding with no `limit`. A member's is settled to within `settled` of itself, or of a tenth of what the whole object bears, whichever is more; one that is not is a warning, and the scenario's verdict rests on what its criteria read (D19). It is marked where its number is, `bodies.<member>.unsettled`, and what reads that number is not let turn on it: sections [4.6](#46-one-scenarios-answer-feeding-another), [7.4](#74-what-a-world-does-to-a-body-wind-and-a-force-model) and [8.3](#83-what-around-measures). |

## 3. What PartCAD does today

Read at `cab63ee`. The file and line of every claim is in the code; the ones that matter most are named here.

### 3.1 Analyses

- Five kinds, `cae.ANALYSES = (fea, dynamic, thermal, cfd, warpage)` (`src/partcad/cae.py`). A kind is at once a
  `cae:` file type an implementing package declares, a section a part states its scenarios in, and a `pc cae`
  subcommand. `dynamic` is a *modal* analysis: the frequencies a part rings at.
- A scenario states `desc`, `feature`, `implementation`, `params`, `render`, `remesh`, `validation` and its
  conditions, which name interfaces: `fix`, `load`, `gravity` (fea), `fix` (dynamic), `temperature`, `heat`,
  `convection` (thermal), `fix`, `load`, `outlet` (cfd). `warpage` has one implied scenario and no conditions.
- **`validation:` is built** (#1046): one Python expression over the implementation's **measurements**, by PartCAD's
  names and units (`MEASUREMENTS`), evaluated by `partcad.validation` with a fixed set of builtins. It is never sent
  to the implementation and is in no cached answer. A finding the implementation made by a threshold of its own names
  it (`limit`) and does not decide a scenario that states a validation.
- An implementation declares `path`, a sandbox, `extension`, `reads: [force, gravity]`, `result: values`, `keeps:`,
  `gpu:`, its parameters, and nested `render:` and `export:`. It answers `success`, `findings`, `measurements`,
  `units`, `notes`, `warnings`, `files`.
- **A part only.** `Shape.analyze_async`, `cae.of_shape` and the walk that finds ports are not restricted to parts; the
  restriction is stated policy ("an assembly is a set of parts that each carry their own boundary conditions") and is
  held in the layers around the core: `CaeTest.inapplicable`, four `ctx.get_part` sites of the daemon, the schema (only
  a part has the sections), the CLI (no `-a`), the IDE (`isAnalysed`), the MCP tools' descriptions, the catalog.
- `cfd` is the part **as the fluid**. The default implementation, `partcad-cae-openfoam`, is steady, laminar and
  incompressible, meshes the part with gmsh, and finds a flow "too fast to be laminar". Nothing has an enclosing
  domain.
- Adding a kind today touches about thirty tables, loops and literals across the core, the user configuration, the
  qualification checks, the CLI, the daemon, the MCP server, the IDE client's protocol, the extension, the schema and
  the docs. `warpage` shows the other way: it rides the shared rails (records, renders, exports, the check, the
  implementation's resolution) with a module of its own and three branch points.

### 3.2 Simulations

- Declared under `qual: sim:` by a part, an assembly or a scene (`simulate:` is an older spelling still read):
  `path` (the plugin; no default), `scene`, `offset`, `params`, `validation`, `desc`, `feature`, `render`.
- A plugin is a `simulation: <name>:` type of its package: `path`, `format`, `feed: poses|mesh`, `keeps`, `gpu`. It is
  handed the scene written in its format, `snapshot` and `video` (or `feed`), and `world` (`gravity`, and `medium` as
  a material with its density and viscosity). It answers `before` and `after` - whose inside is "the plugin's
  vocabulary, which PartCAD does not read", though every maintained plugin writes `bodies.<name>.{pos, quat, mass,
  com, loads, ...}` and `joints.<name>.{type, pos, vel, effort}`.
- **`validation:` is one opaque expression** over `before`, `after` and `result`. There is no per-criterion and no
  per-body verdict anywhere, which D8 needs.
- The index's `devel` pins six engines (`gazebo`, `isaac`, `mujoco`, `physx`, `pybullet`, `webots`) and six solver
  packages (`calculix`, `code_aster`, `code_saturne`, `elmer`, `moose`, `openfoam`); `partcad-cae-dawn` and
  `partcad-render-vdmc` are in `incubator/`. The docs in this repository still name two engines.
- A scene states `gravity:` and `medium:` (a material reference, never a mapping). Wind and current, a free surface,
  the ground, lift and added mass are *planned* in [`simulation.md`](simulation.md) section 6.2 and built nowhere.
- Commands: `pc qual test --simulation`, `pc qual sim export|render`, `pc sim info|params`, `pc qual add
  --simulation`. There is deliberately no `pc qual sim run`.

### 3.3 Records, exports and renders

Built in #1078 and #1101 ([`export-and-render.md`](export-and-render.md)). A run of either kind leaves a **record**, a
directory and a manifest cached whole under the run's key; `pc cae export|render` and `pc qual sim export|render` write
out of it without running the producer again. A simulation that hands over a `poses` feed plays as an animated glTF
PartCAD draws; any run has a WebM. `record_render.DOMAINS = (cae, simulation)` are the two sets of layers.

### 3.4 Requirements

`requirements:` holds `features` (a name and a sentence each; prose, never verified), `parameters`, `ports`,
`interfaces`, `physics`, `match`, `price` and the `has_*` facts. Values are constants or comparisons, and may be
`%...%` constraints over the object's parameters (#1042). A scenario's or a simulation's `feature:` names a feature;
the `requirements` check fails a name that is not declared, and that is all it verifies: a feature nothing shows is
not a failure, and a scenario's verdict does not reach the requirement. No requirement states conditions.

### 3.5 The Digital Thread

- **Analysis** holds `fea` (one tab whose left tree has a group each for Static, Dynamic and Thermal), `cfd` and
  `warpage`. `AnalysisView extends RunsPane`: a `ScenarioList` on the left; a toolbar ("Analysed by", "Remeshed with",
  "Analyse", "Save"); the description; the results as data; the model; the findings.
- **Qualification** holds `basic`, `topology`, `simulation`, `other`. `SimulationView extends RunsPane`: the list, a
  toolbar ("Simulated by", "Simulate", "Save"), the description, a Video / 3D / Pictures switch, and a bottom strip
  Criteria / Before / After, each a `<pre>` of pretty-printed JSON.
- Built already and reused below: `simulation3d.ts` plays a daemon-baked animated glb on a stage of its own;
  `videoPlayer.ts` composes the before and after pictures into the video's poster (`drawStill`).
- Not there: tinting or posing a body in the 3D view (`placeItems` translates top-level items only), and any link
  from the Requirements tab's chips to the tab of the scenario they name.
- Tab ids are one flat namespace shared with `partcad_ide_client.protocol`, and `dynamic` is already an alias for the
  FEA tab's Dynamic group.

## 4. The model: kinds, subjects, scenarios

### 4.1 One table of kinds

`partcad_utils.cae_kinds` (new; in `partcad_utils` because both ends read it, the reason `object_names` and
`part_kinds` are there) is the single statement of what kinds there are:

| Kind | Label | Subjects | Scenario module | Default implementation | Analysis tab → study |
|---|---|---|---|---|---|
| `fea` | Static FEA | part | `partcad.cae` | `//pub/feature/cae/calculix:fea` | FEA → Static |
| `dynamic` | Dynamic FEA | part | `partcad.cae` | `//pub/feature/cae/elmer:dynamic` | FEA → Dynamic |
| `thermal` | Thermal FEA | part | `partcad.cae` | `//pub/feature/cae/elmer:thermal` | FEA → Thermal |
| `cfd` | CFD | part, assembly | `partcad.cae` | `//pub/feature/cae/openfoam:cfd` | CFD → Internal, External (by `domain:`) |
| `multibody` | Multibody | part, assembly, scene | `partcad.simulation` | `//pub/feature/simulate/mujoco:mujoco` | Multibody |
| `warpage` | Warpage | part | `partcad.warpage` | `//pub/feature/cae/dawn:warpage` | Warpage |

Each row also says: the section it is declared in, the legacy sections read for it, whether its scenarios are placed
in a scene, the section its implementations are read from once a package is loaded (`cae:` or `simulation:`, section 7.6), and the name of its
qualification check. `cae.ANALYSES`, `LABELS`, `DEFAULT_CAE_IMPLEMENTATIONS`, `impl_params.ANALYSES`, the daemon's
loops, the CLI's flags, `protocol.SCENARIO_TABS` and the MCP server's `Analysis` literal are derived from it or held to
it by a test, as `tests/partcad_ide_client/unit/test_protocol.py` holds the tab tables today. The extension's copy
(`ide/vscode/src/webview/messages.ts`) stays a hand-written TypeScript table, held to this one by a test that reads
both - TypeScript cannot import it, and a generated file is one more build step to forget.

**A tab is a discipline and a sub-tab a study** (D11). `cae_kinds` says both of every kind: FEA holds Static (`fea`),
Dynamic (`dynamic`) and Thermal (`thermal`); CFD holds Internal and External, one kind told apart by the scenario's
`domain:`; Multibody and Warpage are a discipline and a question each. A study's own name - "Static FEA", "External
CFD" - is what a requirement, a check and a tooltip call it.

`multibody` was called `dynamics` while this was built, one letter from `dynamic`, and the CLI, the core and the lint
guarded the pair. The owner renamed it before any release had it (D11), so the guard is gone, and there is no alias:
nothing outside this branch was ever written with the old name.

### 4.2 Subjects

Which objects may declare a kind is a column of that table and is read from it everywhere - "in schema, UI and
everywhere" (D6):

- **core**: `cae.declared`/`cae.of_shape` refuse a section on a subject its kind does not take, as a
  `CaeConfigError` naming the kind's subjects ("`fea:` is declared by a part; an assembly is analysed part by part");
- **schema**: `cfd` and `multibody` on both assembly branches, `multibody` on both scene branches, and
  `"fea": false, "dynamic": false, "thermal": false, "warpage": false` on every assembly, scene and sketch branch -
  the plugin-typed ones included, whose `additionalProperties: true` would otherwise pass them unread;
- **lint**: schema-driven, so the above is what `pc lint` and the editor say;
- **qualification**: `CaeTest.inapplicable` and the catalog's "Applies to" read the table;
- **daemon**: one resolver, `_cae_subject(ctx, path, kind, analysis)`, replaces the four `ctx.get_part` sites and
  `cae_list`'s hard-coded `"kind": "part"`; a request without `kind` means a part, which is what every released client
  sends;
- **CLI**: `-a` on `pc cae cfd`, `-a` and `-S` on `pc cae multibody`, and both on `pc cae export|render|info|params`
  where the kind takes them; an option the kind does not take is refused by name;
- **MCP**: `kind` on the `cae_*` tools, described from the table;
- **IDE**: `isAnalysed(kind, tab)`; a tab is disabled with the kind's own sentence ("Only a part is analysed by FEA").

The policy sentence in `qual/basic/cae.py` stays true of FEA and is restated: a *structural* load on an assembly says
nothing about which member bears it, so FEA stays a part's - while a fluid meets an assembly as one body, and a world
moves one as one.

### 4.3 What every scenario has

One grammar, whatever the kind:

| Key | Meaning |
|---|---|
| `desc` | For whoever reads the report. |
| `feature` | The requirement, or requirements, this scenario ensures ([section 6](#6-requirements-state-conditions-and-a-scenario-ensures-each)). |
| `implementation` | Who runs it: `<package>:<type>`. `-i`, then this, then the user's `cae<Kind>Implementation`. |
| `params` | The implementation's parameters for this scenario. |
| `validation` | The criteria ([section 5](#5-criteria-what-a-validation-is-made-of)). |
| `render` | File types and viewpoint for the run's pictures. |
| `scene`, `offset` | The world the subject is placed in, for a kind that places it (`multibody`, and `cfd` in `domain: around`). |
| `remesh` | As today, for a kind that meshes a solid. |
| conditions | The kind's own. |

`partcad.cae.Scenario` is the one class; `partcad.simulation.SimulationDeclaration` becomes a scenario of kind
`multibody` (section 7), and `partcad.warpage` keeps its implied one.

### 4.4 What an implementation says of itself

The contract may change (D2), and three additions make a plugin something PartCAD can reason about before it runs it:

- **`reads:`** grows from `[force, gravity]` to every optional thing a scenario may state: `domain.inside`,
  `domain.around`, `sweep`, `ground.moving`, `disk`, `surface`, `wind`, `aero`. `cae.unread_by` already refuses a
  scenario that states what its implementation does not read rather than have it answered wrongly; that rule is now
  how a laminar pipe solver declines a car. A simulation plugin's `caps` answer and this are one mechanism: a
  engine may say `reads:` too, and `caps` is asked only where the answer depends on the installed engine.
- **`measures:`** - the names it measures, each with a unit, a description, and whether it is one of PartCAD's names.
  A validation, or a requirement's `expect:`, that reads a name its implementation does not measure is refused
  *before* the solve (today it fails after one, as `missing`). `pc cae info` lists them; an implementation that
  declares none is asked afterwards, as today.
- **`cost:`** (proposed) - `seconds`, `minutes` or `hours`, what a run takes on a workstation. A client shows it
  beside the run button, and `--fast-only` leaves out `hours`, as it leaves out an assembly that declares `timeout:`.

An answer gains **`quality`**, beside `measurements`: what says whether the numbers can be trusted, by PartCAD's
names where there are any (`cells`, `cell_size`, `iterations`, `residual`, `blockage`, `force_drift`, `force_swing`, `y_plus`, `beyond_wall_function`, `mesh_sensitivity`). A client shows
it under the results, and an implementation still says "do not trust this" as a finding with no `limit`, which fails the
scenario.

**A number too coarse a mesh gave looks like any other**: it converges, and nothing it reports is out of order (11.7). So
a solver that meshes says it itself, as such findings: too few cells across what is thin or narrow, cells past where a
wall function is one, equations left unsolved, a force that still moves or swings. And it takes the
parameter **`mesh_study`**: the scenario is solved on a mesh twice as coarse as well, how far the answer moved between the
two is `quality.mesh_sensitivity`, in per cent, and past a stated share of it that is a finding too. On unless a scenario
says `params: {mesh_study: false}`: the coarser mesh takes a part of the time the other does, and no threshold on one mesh
alone caught the case that asked for it. The name is the framework's, so that a scenario says it to every solver that
meshes.

### 4.5 Sweeps

A condition that takes a list where it takes a value is a **sweep** (`stream: {yaw: [0, 45, 90]}`), for a kind and an
implementation that say they read one. Each point is a run of its own - its own record, its own cache key, so adding
a point solves one more and no more - and the scenario's measurements are lists in the order of the points, with
`points` naming them. A validation reads them as lists (`max(cd) <= 0.4`). A client lists the points under the
scenario, and the result table has a row per point. More than one swept condition is the product of them; more than
64 points is refused.

### 4.6 One scenario's answer feeding another

A condition may be read from another scenario's measurements instead of stated, which `/pc:cae-fea-from-sim` and its
`part_loads.py` did by hand:

```yaml
load:
  post-head:
    from: cfd/storm                               # <analysis>/<scenario>
    of: ":carport"                                # the object it is of; this one if left out
    at: yaw=45                                    # which point of a sweep
    take: '[f / 4 for f in bodies["roof"]["force"]]'  # over what a validation of it reads; quoted, or it is a list of YAML's
    in: post-high-left                            # the member whose own frame a vector is wanted in
```

and an engine's force model as a whole, `aero: {from: cfd/polar}` (section 7.4). What was decided as it was built
(`src/partcad/cae_from.py`, stage 12):

- **The other scenario is asked first, and what it comes to is put in the place of the mapping** before anything else reads
  the condition. So an implementation is handed numbers, as ever, and what is solved is keyed on the numbers and not on the
  producer's run: solved again exactly when the producer's *answer* changed, and not when it was asked again or with another
  comment in its script. The numbers are cut to nine figures, since the last ones of a solve are its arithmetic's.
- **`take:` is a criterion's expression**, by the same evaluator and over the same names, and what it comes to is in the
  condition's own unit. With `/` and `[...]` in it, nothing more is needed to share a load out; what the sharing is worth is
  the author's.
- **A cycle is refused when it is asked, and not as the package is loaded.** `of:` names an object of any package, so a cycle
  is only seen by loading them all.
- **A sweep has to be told which point**: no point is the obvious one, and the worst for the producer need not be the worst
  for this.
- **The verdict of a scenario with one is not remembered**: the other object is in no key of it. Both answers are, so asking
  again is two reads.
- **A force with a direction is turned into the frame of what it loads.** A flow around an object answers in its scene's
  frame; the part, or the member `in:` names, stands in that by the scene, by the scenario's `offset:` and by the assembly, and the three are
  taken back. Of an assembly that is not the object itself, `in:` has to be said. It names one of the assembly's own
  children, and no member of a member. **It is no help with a `multibody` producer**, whose bodies move: a force of one has no one frame,
  so three numbers of it are refused, `in:` or not, and what a run does to a part goes through `part_loads.py` as before.
- **What can be refused is refused before anything is solved**: this scenario's implementation, its `-I`, its criteria and
  whether it reads what it is asked; that the other exists; that a sweep is told its point.
- **The other is asked as it is declared**, by the implementation it names or the configuration's: `-i` and `-I` are of
  the run they are said for. Carried through, one `-I mesh_size=...` would be of two solvers.
- **The other's failure is the other's**: a `ProducerFailed` names who was asked, and what excuses a check here - no
  container runtime for an implementation that needs one - is read off that implementation.
- **The answer says what it was made of**: `made_of`, a list of which scenario of which object, by whom, a digest of what it
  measured, and the value it came to; and a note of each, so that a report has it.
- **An instance or a port may be called `from`**, as it could before: `{from: 5 N, to: 3 N}` is two instances. A reference is told by
  its `from:` being a name, where every amount begins with a digit, a sign or a point.
- **A requirement's `conditions:` on such a value ask for it**, once in a check, as they ask for the scenario itself. Where nothing may be
  run it is "not run yet", naming what it is made of; where the producer could not run here, "not known".
- **A producer with error findings is used all the same, with a warning.** Refusing would leave no way to look at the
  consumer until every mesh is fine enough.
- **A load that had not settled fails the scenario it is read into** (D21). The producer only warned of it, its verdict being of
  the whole object, and this one was solved with that very number: so it has a finding of its own with no `limit`, and
  `made_of` says which load of which member. What `take:` read is known as it is of a criterion (section 5.4), so a sum over all
  the members is as bad as the one, and a neighbour that had settled is no worse.
- **Any amount of a condition may be one** (`load`, `disk`, `temperature`, `heat`, `convection`), of an instance as well as
  of an interface. A `fix:` or a `gravity:` is none.

### 4.7 As built

`partcad_utils.cae_kinds`, and `tests/partcad_utils/test_cae_kinds.py`, which holds to it every list that cannot be
derived from it. Where the record was silent or wrong:

- **The table has no `multibody` row until stage 3**, which is what builds it: a kind in the table is a kind every end
  offers. Its columns are the ones something reads - name, label, subjects, implementation, discipline and
  studies (one tab each until D11), module, and since stage 3 the plugin section. **The legacy sections and the check's older name are in no column**, though 4.1 lists
  them: one kind has any, and what reads them is `partcad.qual.config` (`ENGINE_KEYS`, `recorded_name`), which would
  have been their one reader through the table too.
- **`-a` is optional.** A request that says no `kind` is not taken to mean a part but is looked up by its name, as every
  other command's is: a name is one object of its package, so a released client's request still names the part it
  named, and `pc cae cfd chair` finds the chair. A flag for an object the analysis is not asked of is refused with the
  reason, and is in no `--help`.
- **`domain: around` takes no other condition yet**, and refuses `load:`, `outlet:` and `fix:`. An assembly is handed
  to its implementation whole (`wrapped`) and as its tree (`shape_tree`): both worked with no change to the core,
  tried with an implementation written for it (2026-12-24).
- **An assembly takes an `analysis:` section too** (`cae:`, when it was built), since that is where a package re-tunes an implementation for an object.
- **`reads:` lists all of section 4.4's names now**, so that a package can say what a later stage will ask; nothing
  states them until it does. A simulation plugin's `reads:` comes with the stage that has something for it to read.
- **`measures:` is a list, or a map to `unit:` and `desc:`.** What a criterion reads as `measurements["..."]` is not
  known before the solve and is still found out after it. **`quality`** is answered as it is and as rows
  (`quality_rows`). **`cost:`**, which was *proposed*, is not built.
- **An edited `validation:` solved again**, which section 3.1 and the documentation deny: the analysis sections were
  hashed into the shape's own key, and a run's cached answer is under that key. They no longer are, and nor is `cae:`,
  so the key of every part that declares one moves once.
- `scenario` names the schema reserves now include `render`, which the core reserved already.

## 5. Criteria: what a validation is made of

### 5.1 The forms

```yaml
validation: peak_von_mises <= 120 and peak_displacement <= %thickness / 10%     # one expression, as today

validation:                                    # a list: each a criterion
  - after["bodies"]["block"]["pos"][2] > -1
  - abs(after["bodies"]["block"]["pos"][0] - before["bodies"]["block"]["pos"][0]) < 5

validation:                                    # a map: each criterion named
  stays-up: after["bodies"]["block"]["pos"][2] > -1
  stays-put: abs(after["bodies"]["block"]["pos"][0] - before["bodies"]["block"]["pos"][0]) < 5
```

A scenario holds when every criterion holds. One expression is split into criteria where it is a top-level `and`
(read with `ast`, never by text), so that every validation already written is judged conjunct by conjunct with no
edit; a criterion of a list or of a split expression is named by its number.

### 5.2 Parameters: `%...%`

A `%...%` span in a criterion is worked out first, by `partcad_utils.expr` over the object's parameters for the
instance being judged - exactly what a requirement's value does (`requirements._worked_out`) - and put back as a
literal, and only then is the criterion compiled. So `peak_displacement <= %thickness / 10%` is a limit that follows
the design. Consequences, each to be built and tested:

- a single `%` is no longer Python's modulo inside a validation; `%%` is (D12), and so is `divmod(a, b)[1]`, and the
  refusal of a lone `%` names both;
- `validation` is an expression site (`expression_sites`), so `assy_lint.check_expressions` reports a parameter that
  does not exist on the criterion's own line and column;
- the qualification verdict's key covers the criterion as worked out, since `-p` changes it;
- **a scenario's conditions take one too, where they are a quantity** (`expression_sites.CONDITION_KEYS`: a load, a gravity, a
  temperature, a stream, a rotor's thrust, a flow, an offset, a reference; not a name, and not what is read `from:` another
  scenario). `partcad.scenario_expressions` works them out as an object's scenarios are read, before a sweep is taken apart and before
  anything is keyed, so a run is remembered by the number. A scenario that has none goes on as the very mapping that was
  declared: the 70 scenarios of `examples/` came to the same conditions and the same 44 verdict keys before and after. A scene's own
  world and a `medium:` do not take one;
- a criterion that cannot be worked out fails the scenario, saying which parameter it names.

### 5.3 What a criterion reads

Today's scope stays - the measurements by name and `measurements` for an analysis; `before`, `after` and `result` for
multibody - and gains, for every kind, **what PartCAD knows about the subject**: `mass` (kg), `weight` (N, at the
scene's gravity), `center_of_mass` (mm, in the frame the scenario is run in), `inertia`, `volume`, `bounds`, and
`friction` where a ground is stated. These are the numbers `pc info` reports with where each came from; a value
PartCAD cannot find out (a mass with no density) is absent, and a criterion that reads it fails as "not known".
They are what make "does it tip" an expression over a solve rather than a second solve.

### 5.4 Which values decided, and which bodies

Each criterion is evaluated with its scope wrapped in recording mappings and sequences (`validation.Traced`, standard
library only, subclasses of `dict` and `list` so that every builtin still takes them), and the answer says what it
read:

```json
{"name": "stays-up", "expression": "after[\"bodies\"][\"block\"][\"pos\"][2] > -1", "holds": true,
 "problem": null, "reads": ["after.bodies.block.pos[2]"]}
```

A path is recorded at the deepest subscript reached; a container handed whole to a builtin or iterated is recorded as
itself, and covers everything under it. From `reads`, with no further evaluation:

- a **row** of a pretty-printed state or of a results table is red when a criterion that does not hold read it (or a
  container holding it), green when only criteria that hold did, and uncoloured when none did;
- a **body** is red when a criterion that does not hold read anything under `bodies.<name>` of `before`, `after` or a
  sample - or under a joint that record says it is an end of - green when only criteria that hold did, and left in
  its own colours otherwise.

That is coarse for one case, and says so: a failing `all(... for b in after["bodies"])` read every body, and paints
every body red. Writing a criterion per body, or one over the body that matters, is how a package says which.
(Proposed, later: evaluate a failing `all` or `any` over a generator element by element.)

The verdict's shape, for both kinds: `{expression, holds, problem, missing, criteria: [...]}`, with `criteria` empty
for a scenario that states none. It is in `cae.analyze`'s and `qual.simulate`'s answers, in `--json`, and printed by
the CLI a criterion a line, held or not.

### 5.5 As built

`partcad.validation` (`parse`, `worked_out`, `judge`, `Reads`) and `partcad.subject_facts`. Where the record was
silent or wrong:

- **A scenario that states no criteria has no verdict** - `validation: null`, as before - and not one with an empty
  `criteria`: a released client reads any object there as a claim that did not hold. `expression` is always one text,
  a line a criterion for a list or a map, for the same reason.
- **A simulation's answer gains `verdict`**, of that shape, beside `validation`, which was the expression as a string
  and stays one. `pc cae --json` prints findings alone, so the finding a failed validation is listed as carries
  `criteria` where there are several; `cae.analyze` answers with all of it, held or not.
- **Splitting an `and` loses its short circuit**: in `"b" in after["bodies"] and after["bodies"]["b"]["pos"][2] > 0`
  the second conjunct relies on the first. Each is still judged, but what goes wrong in one after a conjunct that
  does not hold is on that criterion alone - it is not why the whole has no verdict - and it is said to have read
  nothing. An `and` with a `:=` in it is not split.
- **Reading a key that is not there** (`"door" in after["bodies"]`) reads `after.bodies.door`, a path to nothing: it
  colours no row. A name read both as itself and out of `measurements` or `result` has one path, the short one. A key
  that is not letters, digits, `_` and `-` is quoted: `after.bodies["base/leg.1"].pos[2]`.
- **What decided covers only what was come to**: of `a < 1 or b < 1` with `a` small enough, `a` alone.
- **A `%...%` is put back as a Python literal**, floats to twelve significant digits, and as text inside a text
  (`after["bodies"]["leg-%count%"]`). An analysis whose criterion cannot be worked out is refused before the solve; a
  simulation is judged after its run, since its run is also what `pc qual sim export|render` hand out, which judge
  nothing.
- **`%%` is read before the `%...%` are looked for**, so that `a %% b + %x%` and `%x% %% 2` are a remainder and a
  parameter each. It is read inside one too, `%count %% 2%`, as Python's own there. In a text of the expression, or in
  a comment, it is two characters as they are written - as `'50%'` is one - and a criterion is reported with the `%%` it
  was written with, worked out or not. Written with no space, `%x%%%2`, the first two of the three are the operator,
  what is left makes no sense, and the refusal says how a remainder is written. It is so in a feature's `expect:` as well,
  and `pc lint` reads it the same way (`expr.in_criterion`).
- **What the object is, is keyed**: a mass stated under `properties:` is in no shape's hash, so the numbers a criterion
  read are in the verdict's key, and in the verdict as `facts`, since nothing the run reports says them.
- `weight` is under 9.8 m/s² where neither the scene nor the scenario states a gravity: what a `load:` written as a mass
  is weighed at, so that the two compare. `inertia` and `bounds` are in the object's own frame. `center_of_mass` of a
  simulation is not known where the scene takes no `subject_offset`: it says itself where the object goes. A scene
  as a subject weighs nothing PartCAD knows. `friction` waits for the stage that brings a ground (6).
- **No validation in `examples/` or in the index's `devel` itself uses `%` as a remainder** (searched 2026-12-24). The
  repositories the index pins were not read; each is as it is brought into a later stage.

## 6. Requirements state conditions, and a scenario ensures each

### 6.1 A feature that states conditions

`features:` keeps its short form, a sentence, and gains a long one:

```yaml
requirements:
  features:
    quiet: Makes no noise a person would notice              # prose, as today
    stays-put:
      desc: Stays where it is put in a fresh gale from any side
      conditions:                    # what the world is when this has to hold
        kind: cfd                    # the kind of scenario that can show it
        domain: around
        medium: //pub/std/manufacturing/material/fluid:air
        stream:
          speed: ">=%design_wind%"   # m/s; a constraint over the object's parameters
        ground: fixed
      expect: min(tipping_margin) >= 1.5 and min(sliding_margin) >= 1.5
```

`conditions:` is written in the vocabulary of the kind's scenarios (section 8.2 for `cfd`; `fix`, `load`, `gravity`
for `fea`; `scene`, `gravity`, `medium`, `duration` for `multibody`), each value a constant or a comparison in the
grammar every other requirement uses (`ValueSpec`), `%...%` included. `expect:` is a validation (section 5) over the
measurements of whichever scenario ensures the feature - D4's "duplicated in requirements": the requirement is what
was asked for, and a scenario's own `validation:` is what the design claims, which may be stricter.

### 6.2 "Ensures"

A scenario **ensures** a feature when all of these hold:

1. it names the feature (`feature:`);
2. its kind is the one the conditions name, when they name one;
3. every condition the feature states is met by what the scenario states - compared after both are resolved, in the
   kind's own units, a sweep meeting a required value when every point of it does, and a required **list** of values
   when each of them is among its points (6.4);
4. it ran, and passed its own validation;
5. the feature's `expect:` holds over its measurements, when it states one.

`scenario_conditions.conditions_of(ctx, shape, scenario)` gives the flat, resolved conditions a comparison reads, per kind; it is also what the
IDE's Conditions panel and `pc cae info` print, so that the three cannot disagree about what a scenario was run
under.

### 6.3 What the check says

`_declared` in `partcad.requirements` gains, after `_feature_references`, one `Check` per feature that states
conditions - `features: <name>: ensured by a scenario: <found>` - where `<found>` is the scenario that ensures it, or
why none does: "no scenario names it"; "`gale` names it, and its stream speed is 15 m/s where >= 20 m/s is required";
"`gale` names it and did not pass"; "`gale` names it, and did not run: ..."; "`gale` names it, and its expectation does
not hold: ...". Whether a scenario that did not run is a failure is its own check's rule: where that check is skipped -
the implementation runs in a container and there is no runtime here, or needs a GPU and there is none - the feature is
"not known", and the `requirements` check is skipped with a warning, never passed. A scenario that did not run for any
other reason does not ensure the feature, which is then not met.

So the `requirements` check asks each kind's own check for the scenarios a feature with conditions depends on - as
`manufacturability-subtractive` asks `manufacturability` - and is answered by the verdict that check keeps, or by a run
the checks of the object share; and `-f requirements` alone gives every requirement a verdict. `Report.features[...]` gains `conditions`, `expect` and
`ensured: {by, verdict, detail}`, which `pc req list`, the Requirements tab and the receipt read.

**A prose feature is not failed** for having no scenario: every package in the index has some, and a sentence about
looks or noise has no conditions to state. It is reported as it is today (judged by `/pc:qual-test`), and the report
counts features in three groups - ensured, not ensured, and stating no conditions. That last group does not fail a
manufacturable object either (D15), and `partcad.requirements` has a TODO to come back to it.

Also built with this: `feature:` on a `qual: basic|topology|other` entry is read (the schema allows it and nothing
reads it); `pc req add feature` takes `--condition` and `--expect`; `/pc:req-add` asks for the conditions of a feature
that is about behaviour and never invents one.

### 6.4 As built

As decided. Where the record was silent, or was not followed to the letter:

- **`partcad.scenario_conditions` is a module of its own**, and `conditions_of` is async and takes the context: a
  simulation's scene decides its gravity and its medium, and has to be read to say so.
- **The vocabulary is that of today's scenarios** (`KEYS`): `fix`, `load`, `gravity` for `fea`; `fix` for `dynamic`;
  `temperature`, `heat`, `convection` for `thermal`; `fix`, `load`, `outlet`, `domain` for `cfd`, with `scene` and
  `medium` since stage 6; `scene`, `gravity`, `medium`, `duration` for `multibody`. A `warpage` scenario has none.
  `stream`, `ground` and `disk` joined `cfd`'s in stage 7, which gave them to its scenarios.
- **`kind:` is optional**, and so is `conditions:`: a feature with an `expect:` alone is checked as well.
- **A value is read as a scenario's is**, units and all: a bare number of a `load:` is kilograms, as it is there.
- **What a scenario does not state counts as what it comes to, wherever PartCAD can know that**, and is "not stated"
  otherwise. Of a simulation: its `gravity` and its `duration` are the run's (`--impl-param`), then the scenario's
  `params:`, then the scene's (`gravity`), then the default its engine declares; an engine that declares none for a
  gravity nobody states leaves it not stated, and the sentence says so - every engine's is Earth's, but which number
  that is is the engine's own (`scene_world`), and MuJoCo's package declares none on purpose. A scene with no `medium:`
  is a vacuum, which is no material anybody can require. A `gravity` a scenario states as one number is a size,
  whichever way its engine takes it: it meets a required size, and no required direction. One that is not three numbers
  is not a vector, and meets neither.
- **A sweep, settled ahead of the stage that builds it** (`Sweep`, `Points`). A required value is held to every point
  of a sweep, and constants joined with commas are alternatives there as everywhere else: `"5,10"` is met by points
  each of which is one or the other. A **list** of required values, `[5, 10]`, is the points themselves: each has to be
  among the scenario's, which may have more; so a scenario asked at one value meets a list of one, and never a list of
  two. Read as alternatives, `[0, 45, 90]` would have been met by a run at 0 alone, which is not what whoever wrote it
  asked. Where three values are a vector - a gravity, a load - a list is that vector.
- **A simulation with no `validation:` ensures only a feature with an `expect:`**: it ran, and nothing judged it. An
  analysis with none is judged by its findings, as its own check judges it.
- **Several scenarios may name the feature**, and one that ensures it is enough. Those that could not, going by what
  they declare, are not run, and neither is one listed after the one that does. One that nothing here can run does not
  matter where another ensures the feature.
- **The kinds' own checks are asked** (`ImplementationTest.ask_async`), one scenario at a time. As stage 5 was first
  built, this check ran the scenarios itself, through the runs' cache: a kind's check that had kept a verdict replayed
  it, while an answer with no key was solved again beside it; a scenario two features name was run twice where nothing
  could cache it; `--impl-param` did not reach it; and what did not run was "not known" whatever the reason. Now each
  scenario's outcome, and what an analysis measured, is kept with the verdict of its kind's check, an older verdict
  without it is answered by a run as before; the checks of one object share the runs of one command (`Runs`, on
  `test_ctx`), so each is made once; and `--impl-param` is handed on, and is in this check's hash. A simulation's final
  state is not small, and is not kept with the verdict: an `expect:` over one reads the run back from the cache.
- **An object tested only for what another is made of is not simulated for it**: the check leaves these features out
  there, as the `multibody` check already does.
- **The receipt's `features:`** are of the `requirements` check: handed to whoever writes the receipt with its verdict,
  and dropped with it. `ensured`, `by` which scenario, or `not-ensured`; one that is not known is left out, since what
  a machine could not say is nothing to record of the object, and the check is `skipped` beside it. The check's hash
  covers the features, the parameters, and what each kind's own check is hashed by.
- **A package's features take neither key**: a package is not analysed. The schema, `requirements.add` and the package's
  own check refuse one that states them alike.
- **A feature with conditions is written under `features:`.** `requirements: {holds: {conditions: ...}}`, with that
  level left out, is refused saying where it belongs: a heading of the free-form section is a sentence, and it would
  have been read as one.
- **Replacing a feature's sentence keeps what it is held to** (`pc req add feature ... --replace`): a key that is not
  given is left alone, and one given empty is taken out.
- **A run is not started for being shown.** `requirements.check` takes `run` - true, false, or the features scenarios
  may be run for - and `only`, the features to answer for; `pc req list --verify --no-run` asks without. The
  Requirements tab draws everything that takes no run first, then asks for one feature after another; one whose
  scenario declares a `timeout:` above the ordinary five minutes says "not run yet", with a button. The receipt is
  written once nothing is left out.
- **The Requirements tab has no LLM banner on such a feature**: whether it is met is not a reader's to say. A banner of
  a simulation opens Qualification's Multibody, where it is judged, not Analysis's.
- **The IDE's Conditions panel** shows the ports an analysis's conditions landed on, each as it is drawn on the model;
  what `conditions_of` gives is in `cae.info` (`asked_under`) and on the Requirements tab, and - since stage 7 - in the
  panel for a flow around an object, whose conditions land on no port.
- **An object's `requirements:` are in no key of its geometry** (2026-12-25), as its scenarios are not. They were, and T2's carport
  showed what that costs: raising a margin it is held to had its storm solved again, ten hours for numbers no solver had
  been asked otherwise. Nothing that makes an object reads them. What moves for it, once: an object that declares any is built
  again and its analyses are asked again, on the first run of the release that has this. The requirements check has them in its own hash.

## 7. Multibody: a simulation is an analysis

### 7.1 The declaration

```yaml
assemblies:
  stack:
    type: assy
    path: stack.assy
    multibody:
      stands:
        desc: Left alone for ten seconds, nothing moves
        feature: stays-stacked
        scene: :tilted
        implementation: //pub/feature/simulate/mujoco:mujoco      # was 'path:'
        params: {duration: 10}
        validation:
          - max(abs(after["bodies"][b]["pos"][0] - before["bodies"][b]["pos"][0]) for b in before["bodies"]) < 5
```

`multibody:` is a top-level section of a part, an assembly or a scene, a map of scenarios, as `fea:` is of a part.
`qual: sim:` and `simulate:` are read as the same scenarios (`path:` and `simulation:` as `implementation:`), with the
deprecation said once per package, by the machinery that reads `simulate:` today; a name stated in two of them is an
error. `implementation:` may be left out, and is then `caeMultibodyImplementation` (`PC_CAE_MULTIBODY_IMPLEMENTATION`),
MuJoCo by default - a kind with no default is the one thing a simulation was that no analysis is.

An engine package declares its type under `analysis:`, with `kind: multibody` (D16, section 7.6). It was to go on
declaring it under `simulation:`, which six released packages do.

### 7.2 The core

`partcad.simulation` stays the module that knows how a world is written, run and read back. What changes is who calls
it and what it is called:

- `cae.of_shape(shape, "multibody")` and `cae.declared` answer its scenarios, so `requirements`, the daemon's
  `cae.list` and the CLI enumerate one way;
- `Shape.analyze_async(analysis="multibody")` runs one through `simulation.run_async` and answers in the analysis's
  shape - `scenario`, `desc`, `validation` with its criteria, `implementation`, `record`, `kept` - plus `before`,
  `after`, `result` and the pictures, which are its measurements;
- the **state** - `time`, `bodies.<name>.{pos, quat, mass, com, loads}`, `joints.<name>.{type, pos, vel, effort}`,
  in millimetres and PartCAD's names - becomes a contract of the core, documented in
  `docs/source/plugins/simulations.rst` and checked when a run comes back (a warning for what is missing, never a
  failure: an engine may know less). The 3D sub-tab, the body verdicts and a load read by another scenario all read
  it, which is why it can no longer be "the plugin's vocabulary";
- the check is `multibody` (`pc qual test -f multibody`), and `sim` goes on naming it; the qualification subtype is
  shown as **Multibody** and still spelled `sim` where it is a key (`qual: sim:`, the receipt's `simulations:`).

### 7.3 Commands

| New | Was, and stays as a shim |
|---|---|
| `pc cae multibody [-f] [-i] [-a\|-S] OBJECT` | `pc qual test --simulation` (which also stays the check's own filter, with `--multibody` beside it) |
| `pc cae export --multibody`, `pc cae render --multibody` | `pc qual sim export`, `pc qual sim render` |
| `pc cae info multibody`, `pc cae params multibody` | `pc sim info`, `pc sim params` |
| `pc qual add --multibody` | `pc qual add --simulation` |

The daemon's `cae.list`, `cae.analyze`, `cae.export`, `cae.render`, `cae.info`, `cae.params` take `analysis:
multibody` and call what `qual.simulations`, `qual.simulate`, `qual.sim.*` and `sim.*` call; those methods stay, for
every client released before this. `pc qual sim` having no `run` was decided when a simulation was not an analysis;
`pc cae multibody` is the run, as `pc cae fea` is.

### 7.4 What a world does to a body: wind, and a force model

- **Wind and current** are the scene's (section 9): an engine that says it reads `wind` is handed the medium's
  velocity (MuJoCo's `<option wind>`); one that does not is refused a scene that states one.
- **A force model**: `aero: {from: cfd/<scenario>}` hands an engine that reads `aero` the coefficient table a swept
  `domain: around` scenario measured, and the engine applies force and moment to the body each step from the body's
  velocity relative to the medium. This is what lets a chair tumble in a gust and a glider glide, with no software on
  the target. An engine's own fluid model (MuJoCo's ellipsoids) is what it uses otherwise, and its plugin says so.

Built in stage 12, in PartCAD and in `partcad-sim-mujoco`. Where this was silent, or was not followed to the letter:

- **The table is over the pressure of the stream and in the object's own frame**: m² and m³ for a direction each, which is
  what `cd` times an area is without an area to agree on. `placement` says where the object is in the scene as the run
  starts, since the frame of an engine's body is the engine's.
- **What reads the table between two sides is PartCAD's** (`wrappers/aero_table.py`), importable by an engine's script, so
  that two engines mean the same by it: a straight line between the two of a sweep of one angle, and a plane between the four of
  one of two - the mean of the two ways there are to draw three of four, since either alone pushes a thing that is the
  same on both sides to one of them. The table says which sides are next to each other (`between`), because PartCAD knows the sweep and a
  list of directions does not say it. Weighing the nearest few by how near they are was tried first, and is flat about every
  side that was asked: a glider had no stability at the very attitude it was trimmed for.
- **What is put together is drag with drag and lift with lift.** A force that is known for one side is turned with the stream to the one that is
  asked for first. Mixed as they stand, two lifts across streams 4 degrees apart have a part along the one between them, which took
  6 % off a glider's drag.
- **Outside of what was swept there is no answer.** The table says how far outside a stream is, and MuJoCo's engine stops the run past 2 degrees with a
  finding, which fails the scenario whatever its criteria say; `aero_outside: hold` goes on with what is at the edge, with a warning. A
  polar is not mirrored: half of one knows half, and says so the moment the body turns to the other. For this an engine's
  answer may carry `findings` as an analysis's does (7.5).
- **A flow that is not of the body in this medium is refused**, before it is solved: one that sweeps `speed:` as well, one with a
  `disk:` (its thrust is in the force), one of a medium another than the run's (by name, and then by more than a tenth of density or viscosity), one in
  a wind with a `profile`, one over a `ground:` where the run has none.
- **Each member is asked in the stream it meets where it is**, where the flow says what each bears (`bodies`): the table has them as
  `members`, each with the place its force acts at, which is worked out of its forces and its moments. So what a tail or a fin damps
  is in it, as nothing else of 7.4 had it. What a wing does by rolling about its own middle is not, unless its halves are two members.
- **A member's load that had not settled is warned of here and is no finding** (D21): the run is of the whole body, whose force
  and moment are held to standing still, and a member's to within a tenth of them. The warning says of how many sides and of
  which members.
- **`body:`** names which body it pushes; left out it is the only one that is free, and a run with several is refused.
- **An engine that does not say `aero` under `reads:` is refused the scenario**, and so is a scene that is a vacuum, before
  the flow is asked.
- **MuJoCo's own drag of that body is turned off, not taken back off again**: its implicit integrator damps the body by
  it besides, which was 3.5 % of a fall of 20 m. What MuJoCo's box resists the *turning* with is kept, worked out beside
  the table's: a flow around a body that stands still knows nothing of it. It is an order of size.
- **Held to** a fall under a drag, a lift, a moment about a centre of mass, and a weathervane whose tail damps it, each with a closed
  form, within 0.2 to 6 %. Those tests are `test_aero.py` of `partcad-sim-mujoco`, on its branch
  `claude/analysis-framework`, and are run by hand and by that repository: **nothing in PartCAD's own CI runs them**. What PartCAD's CI has is the
  table itself against values (`test_wrapper_aero_table.py`) and what an engine is handed (`test_simulation_aero.py`), by a stub that hands it back. No
  flight was measured.
- **MuJoCo's wind is `<option wind>`**, the same everywhere; a `profile` is refused by name.

### 7.5 As built

Sections 7.1 to 7.3. Where the record was silent, or was not followed to the letter:

- **The kind had no tab** (`tab=None` in `cae_kinds`) until stage 4 gave it one, so the extension's tables and the
  protocol's left it out.
- **A scenario stated in two spellings** is an error in the log, naming the two as they are written, and the one under
  `multibody:` is run, rather than the object being refused: refusing would take the object's other scenarios with it.
- **Each spelling names its engine by its own key**, in the schema and in the core: `multibody:` takes `implementation:`
  and refuses `path:`, `qual: sim:` the other way round. A new section has no old key to read, and one passed over
  would be run in the default engine instead of the one it names. An older spelling that names none is run by the
  default engine as well, so its schema no longer requires one.
- **The old spelling is said once per package for as long as the daemon runs**, by the name the package wrote, and not
  once a command: the Digital Thread asks on every show.
- **`pc cae export|render` take `multibody` on its own**, not beside another analysis: what it leaves is a run, with
  moments and a stretch of them (`--at`, `--from`, `--to`, `--style`) that a result has not. With no analysis named
  they take it when it is all the object declares - and otherwise the others, which is what they did before it was one.
- **`pc cae multibody --json` prints the runs**, both states and each criterion with what it read, where the other
  analyses print findings: a run's findings are its criteria. It writes **no receipt**, as `pc cae fea` writes none;
  `pc qual test` does.
- **`--impl-param`** reaches the `multibody` check only as `multibody.<name>=` - and `pc qual test --multibody` on its own,
  which runs nothing else, bare as well; such a run is in no receipt. The unscoped ones went to the four
  analyses there were, and a released script that says `-I mesh_size=0.02` to `pc qual test` would otherwise fail every
  simulation for a parameter its engine has not got.
- **An engine may say that its run is not to be trusted** (since stage 12): `findings` in its answer, of severity `error`, fail
  the scenario beside its criteria, as an analysis's do. A finding of any other severity stays the engine's own, which is what
  that key was before.
- **The receipt calls the check `sim`**, as section 7.2 says of the keys, and so does the check's hash
  (`qual.config.recorded_name`): `multibody` is what it is shown, reported and selected by. It was built first with the
  check renamed in both, which dropped every verdict there was, the name being in the hash, and would have had two
  releases rewrite one file back and forth.
- **`-f sim` selects `multibody`**, as it did before the check had another name.
- **`pc qual add`** writes `multibody:` by either name, `--multibody` or `--simulation` and a client's `subtype: sim`: the
  option is an alias, and what it wrote is the spelling that is warned of. `--replace` moves one out of an older
  spelling, and leaves no empty section behind.
- **A scenario that names no engine is answered with the one that runs it**, the configured default, in
  `qual.simulations`, `qual.simulate` and `sim.info`, whose field a released client shows.
- **An assembly that is an alias of another restates that one's analyses**, which it did not: an alias of an assembly
  is configured by itself, and a flow or a simulation declared on it would have been dropped without a word.
- **The state** is checked for `time`, `bodies`, and each body's `pos` and `quat`; the rest of the contract is what an
  engine may not know. It is checked of a run read back from the cache as of a new one, and `pc qual test` says it too -
  in the log, and in no verdict: what a criterion cannot read fails that criterion.
- **Not verified: the eleven Gazebo scenarios** of `examples/feature_simulate_joints`. They were moved to `multibody:`
  with the MuJoCo ones and read back as the same scenarios, and have not been run: that engine needs a container, and
  there was no container runtime where this was built.

### 7.6 One section for solvers and engines

Built on 2026-12-27, as D16 has it:

```yaml
analysis:
  fea: {path: solve_fea.py, extension: glb}
  mujoco: {kind: multibody, path: simulate_mujoco.py, format: mjcf}
  render: {png: {legend: false}}                  # the results of solvers
  multibody: {render: {webm: {quality: 80}}}      # the runs of engines
```

- **An engine says so.** The two are run by different wrappers and handed different things, a part's faces or a scene's
  file, so an entry has to say which it is before it is asked: `kind: multibody`, or the name `multibody`. It is the one
  `kind:` there is; a solver goes on answering whichever analysis names it. It is no parameter of the engine's.
- **The file types of a run are `multibody: render:` and `export:`**, beside those of a result, `render:` and `export:`,
  as `fea: render:` is how the FEA of a package's parts is drawn. `render:` alone did not come to mean both: the two are
  drawn by different scripts from different options.
- **`cae:` is the same section** under its former name, and nothing is said of it. **`simulation:` is retired**: read as
  it was, with a warning to the package the user stands in and to no other, since whoever uses a package cannot move it.
  Both spellings of one entry are one entry where they are alike, which is how a package works with a PartCAD from before;
  where they are not, it is an error and `analysis:` is kept.
- **It is put under `cae:` and `simulation:` as a configuration is loaded** (`partcad.analysis_section`), a package's and
  each object's. Nothing that reads one knows of the spellings, no cached answer moves, and no client sees another
  protocol: `cae.info` goes on saying `section: cae` or `simulation`.
- **The section can stop being read** once the index's engines have moved: section 13.1 has the order.

## 8. CFD: three domains, parts and assemblies

### 8.1 `domain:`

A `cfd:` scenario says where the fluid is:

| `domain:` | The fluid is | Declared by | Conditions |
|---|---|---|---|
| `self` | the solid itself: a bore, a duct, a plenum | a part; the default for one, and what every scenario written so far means | `load`, `outlet`, `fix` |
| `inside` | the cavity the solids enclose, closed at the inlet's and the outlets' port sketches | a part or an assembly | `load`, `outlet`, `fix` |
| `around` | the world around the object | a part or an assembly | `stream`, `ground`, `reference`, `disk`; `scene`, `offset` |

An assembly states `domain:`; there is no default for one. `inside` is the manifold put together from a body, a
valve and two fittings, where no single part is the fluid; PartCAD hands the implementation the solids and the ports,
and the implementation makes the cavity (OpenFOAM's `snappyHexMesh` meshes a region bounded by them from a point
inside, which PartCAD gives as the inlet port's origin stepped inward). `around` is everything in section 12. (Built the other
way: PartCAD makes the cavity, see 8.4.)

This revises what was first proposed (a separate `aero:` kind). The owner's three tabs - FEA, CFD, Multibody - and one
grammar for every scenario removed what a separate kind was for, and a hull in water is the same question as a car in
air, which a section called `aero:` would have had to deny.

### 8.2 `domain: around`: the conditions

```yaml
assemblies:
  chair:
    cfd:
      gale:
        desc: A fresh gale, from five sides
        feature: stays-put
        domain: around
        scene: //builtin/scene:ground-air       # the world: a medium, gravity, a floor
        stream:
          speed: 20 m/s
          yaw: [0, 45, 90, 135, 180]                    # degrees about the world's up; a sweep
        ground: fixed
        reference: {area: frontal, length: 0.9 m}
        validation:
          - min(tipping_margin) >= 1.5
          - min(sliding_margin) >= 1.5
          - min(liftoff_margin) >= 2
```

- **`stream`**: `speed` (m/s; `km/h`, `mph`, `kn` converted), and where the fluid goes: `direction`, a vector in the
  scene's frame (`[1, 0, 0]` by default), turned by `yaw` about the world's up (the opposite of its gravity) and
  tilted by `pitch` (positive: the fluid has an upward component, a positive angle of attack for an object whose nose
  points along `-direction`). The object stands still and the fluid moves; a vehicle at speed is the same flow.
- **the medium** is the scene's, or the scenario's own `medium:`. There is no default: `around` in a vacuum is an
  error that says to name one.
- **`ground`**: `none` (free air, or deep water), `fixed` (a floor the fluid slips past and sticks to: a building, a
  chair), `moving` (a floor moving with the fluid: a road under a car). The floor is the scene's (section 9).
- **`reference`**: what the coefficients are divided by, and the point the moments are about. `area: frontal` is the
  object's projection along the stream, worked out by PartCAD from the geometry and reported; a number is a stated
  area (a wing's planform). `length`, `point` (a port, or coordinates; the centre of mass by default).
- **`disk`**: a value role, as `load:` is: `disk: {prop-mount: 6 N}` is an actuator disk on each such port's sketch
  (a circle: the rotor's swept area) pushing the fluid along the port's axis with that thrust. It is how a rotor is in
  a flow without its blades being resolved.
- **the scene** places the subject (`offset:`, as `multibody` does) among whatever else is there - the house the chair stands
  beside, the second car - which is D3's "scenes to test parts and assemblies in". Everything fixed in the scene is a
  wall of the flow, and only the subject is measured.

### 8.3 What `around` measures

PartCAD's names, SI, in the scene's frame unless said, each a list under a sweep:

| Name | Unit | What |
|---|---|---|
| `drag`, `lift`, `side` | N | The force along the stream, along the world's up, and across. |
| `force`, `moment` | N, N·m | As vectors, the moment about `reference.point`. |
| `cd`, `cl`, `cs`, `cm` | - | The same over `dynamic_pressure × area` (and `× length`). |
| `drag_area` | m² | `cd × area`: what a vehicle is compared by. |
| `frontal_area`, `dynamic_pressure`, `reynolds` | m², Pa, - | What the coefficients were made with. |
| `center_of_pressure` | mm | Where the force acts. |
| `peak_pressure`, `min_pressure`, `peak_speed` | Pa, m/s | Of the field. |
| `bodies` | | `{<link>: {force, moment}}` for an assembly: what each member bears, which is what an FEA of it is loaded with. An implementation whose solve left one of the two moving writes `unsettled: {force: 0.14}` beside them, how far off it was (D21). A criterion that reads that load reaches no verdict and says why. The closed forms, AeroSandbox and Capytaine have nothing that moves, and write none. |

**Worked out by PartCAD, not by the solver** (`partcad.cae_derived`; proposed names), from those and the subject's
physics, wherever a ground is stated and the mass is known - so that every implementation gets them and none can get
them differently:

| Name | What |
|---|---|
| `overturning_moment`, `restoring_moment`, `tipping_margin` | About the downwind edge of the support polygon (the convex hull of where the object touches the floor): the fluid's moment, the weight's, and the second over the first. |
| `sliding_margin` | `friction × (weight − lift) / drag`, with the friction of the object's material on the floor's. |
| `liftoff_margin` | `weight / lift`, where the lift is upward. |
| `tipping_speed`, `sliding_speed`, `liftoff_speed` | The stream speed at which each margin is 1, the coefficients held constant: "stays put up to 23 m/s". |
| `neutral_point`, `static_margin` | For a pitch sweep: where the lift's change acts, and how far ahead of it the centre of mass is, over `reference.length`. |
| `strouhal_frequency` | `0.2 × speed / width` across the stream: the frequency a bluff body sheds at, to hold against `dynamic:`'s `first_frequency`. A screening number, and reported as one. |

### 8.4 What stays of today's `cfd:`

Everything. A part with `cfd:` and no `domain:` is `domain: self` and is solved as it is. Added to it in stage 12, for `self`
and `inside` alike (D14):

- **`flow:` and `speed:`**, how much comes in at an inlet and how fast, where `load:` is what pushes it: two keys, since one key
  whose number is one of two quantities could not be compared by a requirement. Both are maps as `load:` is, `m³/s` and `m/s`
  where no unit is written, and one name under `reads:`, `flow`. PartCAD hands over both of whichever was stated, over the
  area the port covers. An inlet that is driven twice is an error.
- **`inside` is PartCAD's to make** (`wrappers/flow_cavity.py`), and not the implementation's from a point, as 8.1 has it:
  the members' faces and the ports' sketches divide space into cells, exactly, and the fluid is the cell that is in no solid
  and has an inlet or an outlet for a wall. It is handed over as the solid a fluid always was, so an implementation that
  solves `self` solves `inside`, and says so (`domain.inside`). OpenFOAM's does; its mesh is gmsh's, as before, and
  no `snappyHexMesh` is in it. What encloses nothing - a gap between two members, a sketch smaller than its bore - is an error that
  says which it may be, and never a leak that is solved. Whatever else stops the cavity from being made, the kernel's own
  failures included, fails the run as well.
- **What `wrapped` is changed for `inside`**: the fluid, where the documentation of implementations had said the object, whole. The
  members are in `shape_tree` still. No implementation that read `domain.inside` had been released; one written to the
  earlier text would take the cavity of a cavity.
- **Checked**: 1.5625 mL/s let into the example's pipe takes 63.66 Pa back within 2 %, and two halves of a pipe's wall, whose
  bore is nobody's part, pass what the bore does within 2 %, both by OpenFOAM. No manifold was measured.

Still proposed: `reads: turbulence`, which most real ducts need: a flow past a Reynolds number of 2300 is a finding as it was.

### 8.5 As built

Sections 4.5, 8.2 and 8.3, and the CFD tab's part of 10.3 (`cae_flow`, `cae_around`, `cae_derived`). **No solver answers
`around` yet**: what was run is a script that answers with a drag it is told, which shows what PartCAD hands over and
what it makes of the force that comes back, and says nothing about any flow. The first that do are stage 8's. Where the
record was silent, or was not followed to the letter:

- **Lift is across the stream**, upright, and so along the world's up only where the stream is level. 8.3 says the
  world's up; for a stream with a `pitch` that is not what anybody calls lift, and a `cl` read against a published curve
  would have been another number. The margins take the force along the world's up, whatever the stream does. Drag, side
  and lift are right-handed.
- **The edge it goes over is the one it goes over first**, not "the downwind edge": of an object that is not square to
  the stream, or whose weight is not over its middle, another one can be nearer. What slides it is all of the force along
  the ground, the side of it as well as the drag.
- **A margin nothing works against is 1000** (`cae_derived.UNBOUNDED`), and its speed too. An infinity is not JSON, and a
  name left out would have made `min(liftoff_margin) >= 2` over a sweep fail wherever one side of it presses down.
- **Friction** is the lower of the object's and the ground's, and is not known unless both are stated: it is a number of
  the two of them, and the floors of the world package state none (9.1). `sliding_margin` is then not there. The object's is its material's `mu`, as a simulation's is; an assembly's is the lowest of the parts that
  touch the ground, and none where one of those states none. With no mass none of the margins is, and why either is
  missing is said once.
- **Units**: a bare `speed` is m/s and a bare `length` mm, as everywhere; a bare `area` is m², which is what a reference
  area is given in. `length` left out is the object's own along the stream, level, at the first `yaw`, and the same
  for every point: measured along a tilted one, a tall object is longer than it is; `area: frontal` is each point's own.
- **The order of the points** is `speed`, then `pitch`, then `yaw`, the last the fastest. A point is called by what is
  swept, `yaw=45`, or `speed=10, yaw=45`; two of one name are refused.
- **What an implementation has to say it reads** gained `sweep` ("for ... an implementation that say they read one",
  4.5), `ground.moving`, `disk`, and `surroundings`: what else is in the scene is a wall, fixed in it or not, and one
  that does not read it would have answered as if the object stood alone.
- **A sweep's answer** has lists, and `points`, each with its own numbers, findings, `quality` and model. The scenario's
  own `quality` is what is so of every point, and its model the first's. A number some point has none of is `None` in
  its list: none is made up.
- **A `drag` alone is no lift of nought.** An implementation that works out none answers with the drag and the moment,
  and there is then no `lift` and no `liftoff_margin`; tipping and sliding are held to the drag.
- **A picture of one point says neither passed nor failed** where its scenario has criteria: they are over all of the
  points, and the legend says so.
- **`neutral_point` and `static_margin`** are of a sweep of `pitch` alone, worked out from the forces and not from the
  coefficients, whose reference may be each point's own. They are a reading for small angles, the lift across the tilted
  stream on an arm along the level one: good within 10° either way and short of the stall, for something whose lift
  answers to its pitch.
- **A margin of what nothing works against is 1000 to a criterion alone**, and so is its speed. Every place that shows a
  result says it in words, "nothing lifts it", since the number would read as one somebody had measured.
- **What reads one record is about one point**: `pc cae render` and `export` write a file for each, or the one `--point`
  names, and the MCP tools take the same. `pc cae cfd` prints a line a point.
- **The world a check is kept by** has what the scene is made of in it, and what the object weighs and grips with: its
  margins are worked out of those, and no solver's key has them.
- **A requirement** may state `stream` (`speed`, `yaw`, `pitch`), `ground` and `disk` of a flow. A medium's velocity is
  not asked of one: how fast it goes is the stream's to say.
- **In the CFD tab** the points are rows under the scenario, once it has answered, and rows of a table in place of the
  results band; the criteria colour a column, since each is over all of the points. What a flow is asked under is listed
  beside the model (`asked_under`): it lands on no port, so nothing of it is drawn on the object.
- **A list of numbers from an implementation is no sweep**: `frequencies` is one still. It is `points` that says so.

## 9. The world: what a scene says

A scene is the world for both kinds that place a subject. [`simulation.md`](simulation.md) section 6.2 planned what
follows; it is specified here because external flow cannot be asked without it.

```yaml
scenes:
  harbour:
    type: assy
    path: harbour.assy
    gravity: [0, 0, -9.81]
    medium:
      material: //pub/std/manufacturing/material/fluid:seawater
      velocity: [0.5, 0, 0]              # m/s: a current, or a wind
    surface:                             # where the medium ends and another begins
      height: 0                          # mm, along the world's up
      above: //pub/std/manufacturing/material/fluid:air
    ground:
      height: -4000
      material: :seabed                 # a material of this package: what friction is taken against
```

- `medium:` is a material reference, as today, or a mapping that adds `velocity` - and, since D14, the `profile` of it
  over the ground: `profile: {height: 10000, roughness: 50}` or `{height: 10000, exponent: 0.154, minimum: 4572}`. A reference means what
  it meant.
- `surface:` is a free surface: the medium below, `above:` above. A kind or an implementation that does not read
  `surface` is refused such a scene, by name, rather than run with the medium everywhere.
- `ground:` is the floor: its height and the material it is made of. A scene that states none has none, and
  `ground: fixed|moving` on a scenario then says so.
- `scene_world.resolve` answers all of it as resolved facts, which go in a run's key and in `request["world"]` for
  both kinds; `pc info` prints them.

The worlds the tests need come with PartCAD, in `//builtin/scene`: `air` (free air at
15 °C), `ground-air` (a floor and air above), `road` (the same, to be used with `ground: moving`), `water`
(deep fresh water), `sea` (seawater with a surface and air above it). They are scenes with a `subject` parameter, as
`//builtin/scene:subject` is, so any object stands in any of them.

### 9.1 As built

As decided. Where the record was silent, or was not followed to the letter:

- **What a scene states is read before it is resolved**, all of it, and a key it does not take is an error, as a
  `gravity:` that is no vector always was. `surface:` needs a `medium:` to be the surface of; `above:` left out is a
  vacuum; `material:` of the ground may be left out, and its `friction` is that material's `mu`. A `velocity:` of
  nought is a medium at rest, and is the same world, and the same key of a run, as one that states none.
- **Up is the opposite of gravity**, and Z where the scene states no gravity or none at all.
- **The refusal is one rule for both kinds** (`scene_world.needs`, `unread_by`), by the names `wind`, `surface` and
  `ground` under `reads:`. `ground` is new: an engine gives every world a floor of its own, at nought and of its own
  making, and one asked to stand something on a seabed at -4 m would have stood it on that. A flow is refused a
  `surface` it does not read and neither of the others: a stream is what it is asked about, and the floor is its
  scenario's to state (8.2, stage 7). The released engines list nothing, and are asked for every scene they were asked
  for before; no engine reads any of the three yet, and stages 7, 9 and 10 give some of them to somebody.
- **An export is not refused.** A file type that states physics is handed the whole of the world, and one that has no
  place for a wind or a surface leaves it out, as Gazebo's leaves out the medium and says so.
- **`cfd` takes `scene:` and `medium:`, with `domain: around` alone.** The scenario's medium is over the scene's whole:
  another fluid is not blown along at the first one's speed. `around` with neither, or in a scene that is a vacuum, is
  an error. What else stands in the scene is not in the flow until stage 7, which is also the first with an
  implementation that answers one; until then nothing reads `domain.around`, so nothing answers without it.
- **A scenario may still be called `medium` or `scene`**: `cfd: {low: ..., medium: ..., high: ...}` was a valid section,
  and a key a scenario gains does not turn it into the older form with one unnamed set of conditions.
- **The run's key and the verdict's** hold what the world came to, not the names in it, so a density edited in the
  package that catalogues the fluid solves again.
- **A requirement may state a medium's velocity** (`medium: {velocity: ">=5"}`), and `scene:` and `medium:` of a flow:
  the rule of 6.4 holds, so a medium that states no velocity is at rest.
- **The worlds are `//builtin/scene`'s**, beside `subject`. They were first written as a package of the index, which
  asks for the release that reads `surface:` and `ground:`: an example, a tutorial or a test of this repository that
  named one could not have been run by CI before that release, and the package could not have been published before it.
  With PartCAD they are there wherever the scenario that names one can be read. A package of PartCAD's own names
  nothing that has to be downloaded, so the three fluids are its own materials: air at the standard atmosphere's sea
  level, fresh water and seawater at 15 °C, with the numbers and the sources `//pub/std/manufacturing/material/fluid`
  has at that temperature (compared on 2026-12-24). Nothing is left for the index to
  add.
- **A wind's profile is one of two laws, and is the scene's** (D14). Logarithmic over a roughness length, or a power of the
  height: a code states one or the other. The lengths are in millimetres, as every length of a scene is, so EN 1991-1-4's
  0.05 m is 50. It is part of the medium and not of the scenario's `stream:`, because it is a fact of the place; the speed
  a stream states is then the one at the profile's `height`, and so is the pressure that coefficients are made with and
  every speed that is worked out. The one thing that is not of that speed is `strouhal_frequency`, which is a frequency
  and not a coefficient: it is of the wind at the middle of the object's shadow. A profile with no `ground:` to be over is an error, and so is one under `ground: moving`:
  a road that goes with the air makes no wind slower.
- **`profile` is a name under `reads:`**, for both kinds. A simulation is refused by it only where the medium moves; a flow
  always, since its stream is as much of a wind. It is in the key of a run with the rest of the world, `pc info` says it,
  and a requirement may state it (`medium: {profile: {roughness: "<=50"}}`).
- **A wind is held to its `minimum`**: under that height it is no slower than there. It is EN 1991-1-4's `z_min`, by its table
  4.1 for the ground a `roughness` is of, and of a ground between two of the table's the rougher one's. An `exponent` names no
  ground, so it has to be stated beside one. It was first left out, which gave whatever is low less wind than the code
  does: a chair 0.57 of the wind at 10 m where the code has 0.70.
- **The logarithm is taken at `z + z0`**, which is nought at the ground, where EN 1991-1-4 takes it at `z`. Over a roughness length
  of 50 mm that is the same at 10 m, and 0.700 for 0.696 at a metre, both held to 2 m: 0.6 % more, never less.
- **None of their floors names a material**: how well something grips a floor is a number of the two of them, and no such
  number is stated there without a source.

## 10. The Digital Thread

### 10.1 Analysis → Multibody (D7)

A fourth tab of the Analysis group, between CFD and Warpage, enabled for a part, an assembly or a scene that declares
multibody scenarios, with the hint "This <kind> declares no multibody scenarios" otherwise.

- **Left**: the `ScenarioList`, as FEA's and CFD's, each scenario marked with how its last run went.
- **Toolbar**: "Simulated by" (the engines of the index that implement `multibody`, the scenario's own first), a
  button that reads "Simulate" before a run and "Simulate again" after one, and "Save".
- **Centre**: the scenario's description; then the playback - the animated glb on its stage where the run has one
  (`output.formats` lists `glb`: a run that handed over a feed), and otherwise the video, whose title screen is the
  "before" and "after" pictures side by side, captioned (what `videoPlayer.drawStill` draws today); a run with
  neither shows the two pictures.
- **Bottom**: two panels, **Before** and **After**, the state pretty-printed. No Criteria panel: judging is
  Qualification's.

It is a second instance of `SimulationView`, parameterised by where it is shown (`RunsPaneParts.kind` gains the
variant), fed by `cae.list` and `cae.analyze` with `analysis: multibody`. Its tab id is `analysis-multibody` (D11).

### 10.2 Qualification → Multibody (D8)

Its id is `qualification-multibody` (D11): ids are one namespace, and the Analysis group has a Multibody of its own. It was
to keep `simulation`, the id and the flag people's scripts had; the owner chose the plain names over the old flag.

- **Left**: the scenarios with their verdicts, as now.
- **Centre**: a strip of two sub-tabs, **2D** and **3D**, 2D chosen when the tab is first shown and the choice kept
  from scenario to scenario (the `Tabs` class nested, as the group strips are; `SimulationView.switch` and its Video /
  3D / Pictures radio group go).
  - **2D**: the description; the "after" picture; and the "after" state as rows - a line of pretty-printed JSON
    each, foldable by container - green where only criteria that hold read it, red where one that does not did,
    plain otherwise (section 5.4). The criteria are listed above the state, each with its tick or cross, and
    choosing one dims every row it did not read.
  - **3D**: the scenario's scene with every body where the "after" state puts it, drawn on a stage of its own (as
    `simulation3d.ts` is), the bodies that fail a criterion red, those that pass every criterion that reads them
    green, and the rest faded. It is one static glb, a node per body named as the state names it, asked of the daemon
    (`cae.render -t glb --at after` for the scenario; PartCAD holds the geometry of the scene it wrote, so this needs
    no feed) and tinted in the webview by node name - so a criterion edited re-tints with no new model. A run whose
    state names no body's pose has the sub-tab disabled, with why.
- "Run again" stays, as on every Qualification tab; the engine picker and Save are the Analysis tab's.

### 10.3 The rest

- **CFD for an assembly**: the tab's enabling reads the table (section 4.2); `CaeResult` draws an assembly's result,
  and, for `around`, the surface coloured by pressure with the points of a sweep listed under the scenario.
- **Results as data**: a row of the results band is green or red by the criteria that read it, the same rule as a row
  of a state. `quality` is a second, quieter band.
- **Requirements**: a feature's chip says "ensured by `gale`" or why it is not, and is a link to the scenario's tab;
  the long form's conditions and expectation are shown under its sentence.
- **FEA and CFD hold a strip of studies** (D11), built as Qualification's 2D and 3D are: each study a flat list of its
  scenarios, enabled where the object declares any and disabled with the reason otherwise. The tab is enabled while any
  of its studies is, opens on the first that is, and remembers what was last opened for each kind of object.
- **`pc ide view`**: a flag per tab and per study - `--analysis-fea-static`, `-fea-dynamic`, `-fea-thermal`,
  `-cfd-internal`, `-cfd-external`, `--analysis-multibody`, `--analysis-warpage`, `--qualification-multibody` - and
  `--analysis-fea` and `--analysis-cfd` for the first study there is. `protocol.VIEWER_TABS`, `VIEWER_STUDIES` and
  `SCENARIO_TABS` follow, and `pc ide state` reports the tab, the sub-tab and the study.
- **Screenshots**: `dt-analysis-multibody`, `dt-qualification-multibody-2d`, `-3d`, `dt-analysis-cfd-assembly`, the
  renamed `dt-validation-simulation`, and step 5 of the printed stand's tutorial, by `dev-tools/screenshots/shoot.mjs`.

### 10.4 As built

Sections 10.1, 10.2, and 10.3's results rows, `pc ide view` and screenshots. The requirements' chips and conditions are
stage 5's; the CFD tab for an assembly was enabled in stage 2, and its result, `around` and the sweep's points are stage
7's (8.5). Where the record was silent, or was not followed to the letter:

- **Both tabs ask the `qual.*` methods**, not `cae.list` and `cae.analyze` as 10.1 says: `qual.simulations`,
  `qual.simulate` and `qual.sim.render` carry the pictures, the recording and the watch a run is shown by, which
  `cae.analyze` does not, and they reach the same core and the same cache. It also keeps the Qualification tab working
  against a PartCAD from before stage 3. `cae.list` is asked for one thing, whether this PartCAD has the analysis; where
  it has not, the Analysis tab is disabled, saying to use Qualification's or to update.
- **"Simulate" does not become "Simulate again".** The tab runs a scenario as it is selected, so there is no state in
  which it is there to be pressed for the first time.
- **What the Analysis tab shows is the best the run has**, with no switch: 3D, else the video, else the pictures. A
  glTF that could not be drawn says why over the video. The time slider, and pictures drawn from the view panel's
  viewpoint, are therefore there only where the run is not played in 3D.
- **Before and After** are text panels, as they were, less Criteria.
- **The video's title screen after a watch**: a run watched comes with no pictures of its own, so the tab asks for the
  two once the verdict is in, and hands them to the video it is playing already.
- **A live watch is the Analysis tab's.** Qualification waits for the verdict.
- **The still scene** is a third way of drawing the `glb` type: it reads `at` as well, `before` and `after` need no
  feed, a time in seconds needs one, and none goes with `--from` or `--to`, nor with a run that handed over a mesh. So it
  is a command too, `pc cae render --multibody -t glb --at after`.
- **What is red wins.** A row or a body read by a criterion that holds and by one that does not is red. A row that
  holds what was read (a body, of whose position one criterion read a number) is coloured where it is folded, and not
  where it is open. A criterion that read a joint colours the two bodies whose loads name the joint. Where the engine
  reports no loads - Gazebo cannot read them - which bodies those are is not known: the joint's rows are coloured in 2D,
  no body is in 3D, and a line over the 3D stage says so, naming the joint. One chosen
  dims the rows it did not read in 2D, and is the only one the bodies are coloured by in 3D.
- **A verdict from a PartCAD without criteria** is shown as one criterion, and colours nothing.
- **The flags and ids stage 4 had are gone** (D11): `--analysis-dynamic`, `--analysis-thermal` and
  `--qualification-simulation`, which releases had, and what this branch had added beside them. A tab's id is its flag
  where it says its group (`analysis-fea-static`), so what `pc ide state` reports is what `pc ide view` takes. Each of the
  two Multibody tabs reports what it shows (`shows`), and Qualification's the criterion chosen.
- **A section that cannot be read enables the study it is of** - and, for `cfd:`, both, since nothing says where the
  fluid of an unreadable scenario is. A scenario whose `domain:` is none there is, is listed on Internal: its own run says
  what is wrong with it.
- **`--scenario` with `--analysis-fea` or `--analysis-cfd`** opens the first study that lists one of that name.
- **The 3D stage was wrong on a screen of two pixels to one** before this stage: its canvas had no size in the
  stylesheet, so it was shown twice as large, with the run in a corner. Found by the screenshots; there is a test.
- **3D playback depends on a release of `partcad-sim-mujoco` that is not out.** The engine the index pins hands over no
  poses, so out of the box a run of MuJoCo's is played as its video, the pictures before and after its title screen:
  that is `dt-analysis-multibody-video.png`, which the documentation shows first. The release that does is a branch of
  that repository, `claude/zealous-albattani-c76a2i`, which is somebody else's and neither merged nor pinned from here.
  `dt-analysis-multibody.png` was taken with it, from a copy of the examples, and is captioned as needing it; it is to be
  retaken once the index pins that release.
- **The still scene's floor** is what a feed says the engine added, as the playback's is. An engine with no feed adds one
  and does not say so, and its bodies were drawn resting on nothing. So it is found from what they touched: where
  nothing of the scene is itself fixed to the world, their contacts with the world are with the engine's own floor, and
  a level square is drawn at their height - none where those heights differ, or where the engine reports no contacts.
  The stage is framed on what stands on it. Once a scene says its `ground:` (section 9), that is what is drawn.
- **Screenshots**: `dt-validation-simulation` became `sim-example-stable`. `dt-qualification-multibody-*` are of a package
  the script writes, whose run holds one criterion and not the other: no example fails. `dt-analysis-cfd-assembly` waits
  for stage 7, which is when there is an assembly's flow to show.

## 11. Implementations: who answers what

Three tiers, because one solver cannot serve D1's users: a wind engineer's hour-long solve is a waste on a glider,
and a wing's panel method is wrong for a chair.

| Tier | What it is | Takes | Where it lives |
|---|---|---|---|
| 0 | Closed forms and exact geometry: no mesh of the fluid | seconds | `incubator/partcad-cae-screening` (new) |
| 1 | Low-order methods: lifting surfaces, panels on a hull | seconds to minutes | `incubator/partcad-cae-aerosandbox`, `incubator/partcad-cae-capytaine` (new) |
| 2 | The Navier-Stokes equations, averaged: a mesh of the world | minutes to hours | `partcad/partcad-cae-openfoam` (existing) |

Each is a package declaring `cae: cfd:` types, incubated in this repository until it has one of its own, as
`partcad-cae-dawn` is. PartCAD still ships no solver.

### 11.1 `partcad-cae-openfoam`: `around` and `inside`

- Reads `domain.around`, `domain.inside`, `sweep`, `ground.moving`, `disk`.
- **Mesh**: the subject and whatever is fixed in the scene as surfaces (STL per body, so that forces are per body);
  `blockMesh` for the world, sized from the subject's bounds (five lengths upstream, ten down, five to the sides and
  above, the floor at the scene's ground) and refused when the blockage is over 5 %; `snappyHexMesh` to cut it, with
  refinement near the subject and in its wake. It is chosen over meshing a boolean of the world and the solid with
  gmsh because it tolerates what an assembly is: solids that touch, overlap by a thread, and leave gaps.
- **Solve**: `simpleFoam`, k-ω SST, wall functions; the stream on the upstream faces, the reference pressure
  downstream, slip above and to the sides, the floor a wall at rest or moving with the stream. A sweep keeps the mesh
  and turns the stream. `disk` is an `actuationDiskSource` over the port's sketch.
- **Answer**: forces and moments by OpenFOAM's `forces` function object, per body; the coefficients; `quality`
  (`cells`, `iterations`, `residual`, `blockage`, `y_plus`); the result as values on the subject's surface (pressure,
  and the wall shear), which PartCAD draws. Not settling is a finding, as it is today.
- **Later**: `surface` by `interFoam` (a hull's resistance: hours, and a `timeout:`), and `turbulence` for `self`.

### 11.2 `partcad-cae-screening` (tier 0)

Python and NumPy, with the CAD kernel the sandbox carries. Three types:

- **`bluff`** - `around` for a bluff body, as a wind code works it out: the projection along the stream (exact, from
  the geometry), times the dynamic pressure, times a force coefficient - a parameter, with a table by aspect ratio for
  a rectangular prism as its default - acting at the projection's centroid. It reads `sweep`. Its `notes` say what it
  is, its `quality` says `method: screening`, and it measures no lift. It is what makes a tutorial run in seconds and
  in CI, and what a tier-2 answer is held against.
- **`hydrostatics`** - an object in a scene with a `surface`: where it floats (the draught, heel and trim at which
  the displaced medium weighs what it does and its centre of buoyancy is over its centre of mass), `displacement`,
  `freeboard`, `metacentric_height`, and the righting arm over heel (`gz`, with `heel`), by cutting the geometry at
  the surface - which `mass_properties.displacement_of` already does for a body wholly under. No flow, and exact. A
  submerged body is the same with no surface: `net_buoyancy` and the trim moment.
- **`rotor`** - momentum theory for each `disk`: `disk_loading`, `induced_speed`, `ideal_power` and
  `figure_of_merit`-scaled `hover_power`.

### 11.3 `partcad-cae-aerosandbox` (tier 1: lifting surfaces)

[AeroSandbox](https://github.com/peterdsharpe/AeroSandbox) installs with `pip` and carries a vortex lattice method
and a section model (NeuralFoil). The type reads `domain.around`, `sweep`.

- **Geometry**: `params: {surfaces: [wing, tail]}` names the links that are lifting surfaces. Each is sliced across
  its span - the longest axis of its box unless `span_axis` says - at stations, and each section gives a leading and a
  trailing edge, a chord, a twist and a camber line; that is the lattice. A fuselage is not in it, and the notes say
  so. *Unverified*: how well sections are recovered from an arbitrary solid is to be measured on the tutorial's
  glider before anything is promised; a part type that knows its own planform would be the better source.
- **Answer**: `cl`, `cd` (induced, plus the section model's profile drag), `cm`, over the pitch sweep; `lift_slope`;
  `cl_max` (the section model's, lowered by a stated factor for the finite wing); `bodies.<surface>.force`;
  `neutral_point`. PartCAD derives `static_margin` from it and the centre of mass.

### 11.4 `partcad-cae-capytaine` (tier 1: a hull in waves)

[Capytaine](https://github.com/capytaine/capytaine) is a boundary element solver for the linear potential flow
around a floating or submerged body, with `pip` wheels. The type reads `domain.around`, `surface`, `sweep` (over
wave periods and headings).

- **Geometry**: the hull's surface below the scene's surface, at the attitude `hydrostatics` finds or the scene
  places it in.
- **Answer**: `added_mass`, `radiation_damping`, the response per metre of wave in heave, roll and pitch
  (`rao_heave`, ...) over `periods`, and the natural periods (`roll_period`, ...) from them and the hydrostatic
  stiffness.

### 11.5 Engines

- **`partcad-sim-mujoco`** (existing): reads `wind` (`<option wind>`) and, in the last stage, `aero` (a force and a
  moment on the body each step, `xfrc_applied`, from the table). Its `before` and `after` already are the state.
- The other five engines need nothing to stay as they are: one declared under `simulation:` is a `multibody` implementation still, and
  `reads:` is optional. Each is checked against the state contract, and what one does not report is listed in the
  docs' table of engines - which gains the four engines the index pins and the docs do not name.

### 11.6 Held to answers that are known

"Claims must be true" ([`simulation.md`](simulation.md) section 9). `examples/feature_cae_flow` (new) holds each
implementation to references, printed beside what it measured, as `examples/feature_cae` holds a pipe to
Hagen-Poiseuille:

| Case | Reference | Held by |
|---|---|---|
| A cube on the ground and a thin plate in free air, square to the stream | drag coefficients of 1.05, the cube's on a tunnel's floor, and 1.17 (Hoerner, *Fluid-Dynamic Drag*, 1965, p. 3-17) | `bluff`, OpenFOAM |
| The Ahmed body, 25° slant | 0.285 (Ahmed et al., 1984) and 0.299 (Meile et al.), as cited in the example | OpenFOAM (declares `timeout:`) |
| An elliptical wing | lift slope `2π / (1 + 2/AR)`, induced drag `cl² / (π AR)` | AeroSandbox |
| A box barge | draught `mass / (ρ L B)`, metacentric height `B² / (12 T) + T/2 − KG` | `hydrostatics` |
| A floating upright cylinder | heave period `2π √(m / (ρ g A))`, less the added mass Capytaine finds | Capytaine |
| A disk in hover | induced speed `√(T / (2 ρ A))` | `rotor`, OpenFOAM's `disk` |

### 11.7 As built: `bluff` and OpenFOAM's `around`

Stage 8: section 11.2's first type, 11.1 for `around`, and 11.6's first two rows, in `examples/feature_cae_flow`; and what
a review of it changed, which is most of how both answer now. Both were run for real on the machine they were built on; no
container image was. Where the record was silent, or was not followed to the letter:

**`partcad-cae-screening`**

- **It pushes each face square to itself**, and not the object along the stream over its projection, as 11.2 has it. A
  panel at 45 degrees is pushed as hard as one square to the wind - Holmes and others, in Ortiz, Rival and Wood (Energies
  2015, 8, 2438) - so a projection has it pushed over by half of what it is, and that was the chair of T1. On what is no
  plate a face takes the part of the speed that is square to it (Greenwell, ICAS 2008), which gives a cube edge on 0.81
  against a published 0.80. A coefficient the scenario states is still over the projection and along the stream, since
  that is what such a number is made with.
- **The default coefficient is a flat plate's**, `1.10 + 0.02 (a/b + b/a)`, ESDU 70015 as the first of those gives it, and no
  more than Hoerner's 1.98 for one of no end - by the proportions of the *member* a face is of, so that a frame of bars is
  pushed as bars. No table for prisms was found that could be cited. The equation is printed with 1.11, and all eight
  values of it in their table come of 1.10, which is what is used.
- **It is no safe side.** What catches the wind in a corner is pushed harder, and so is a frame that is one solid, which
  the run says of itself where the shadow is less than 60 % of its box.
- **It answers with a `drag` and a `side`**, and no lift, so that nothing takes its silence about lift for a lift of nought
  (8.5). PartCAD holds the object to both.
- **PartCAD's `strouhal_frequency` is 0.2 speeds over a width**, as 8.3 has it. Ortiz, Rival and Wood found about 0.1 for
  plates of up to 9 to 1. A screening number twice too high is not on the safe side of a resonance either, and the
  documentation says so.

**`partcad-cae-openfoam`**, on the branch `claude/analysis-framework` of its repository, neither merged nor pinned

- **Debian's OpenFOAM 1912 runs no function object**: it stops on any with `error in IOstream "sha1"`. So there is no
  `forces` in it, and the forces are added up from the fields, pressure and friction, face by face. What is drawn adds up
  to what is answered, which a test holds.
- **The box is turned to the stream, rather than the stream to the box**: a point of a sweep is a run of its own, so
  there was no mesh to keep. Its cells are of the object's size along the *scene's* axes, so that every point has the same,
  and the points differ by the flow alone. A stream with a `pitch` over a ground is refused.
- **The box is sized from everything in the scene**, and all of it is in the blockage: 11.1 says the subject's bounds, and a
  chair beside a house then had the inlet a metre ahead of the house.
- **The world's cells are the same whatever `mesh_size` is**, and are halved until they are no bigger than it asks. So it is
  a bound, met in steps of two, and a finer setting never gives a coarser anything.
- **The first fifth is solved to first order.** Begun at full accuracy, half of the test's flows grew without end.
- **What cannot be trusted is a finding with no `limit`** (4.4): a force whose mean still moves or that swings, over the
  *force* and not over what the stream presses with, which let a sixth of a slender body's drag pass for a twentieth; an
  unsolved equation; fewer than three cells across the thinnest member or the narrowest gap, which are given finer cells of
  their own first; cells at the wall past where a wall function is one; a gas past Mach 0.3; and an answer that a mesh
  twice as coarse does not give.
- **That last is on by default** (`mesh_study`). No threshold on one mesh caught the case that asked for it: on the default
  mesh the Ahmed body comes to 0.49, converged, with every other check content.
- **`surroundings` are read**, and stand in the flow as walls. `disk` came with stage 10 (11.8); `domain.inside` is not read.
- **The stream is smooth, and uniform unless the scene says otherwise.** With no `profile` (9.1) none grows: the floor
  ahead of the object is in the world's coarse cells, and what stands on the ground is pushed at full speed down to its
  foot, as half of a thing twice as tall. With one, the wind comes in by its law, with the turbulence that goes with it, over
  a floor as rough, and arrives within 1.5 % of the law over all but the lowest cell. `bluff` pushes each place of a face
  with the pressure at its height.
- **The result is handed over as values** (`result: values`), of a flow through a part as well, on a PartCAD that makes a
  record; on an older one it draws its own model, as it did. So the package still needs no newer PartCAD.
- **Its image is as it was**: the applications a flow around something takes are in Debian's package, which the image
  has. They were run here from the same version of it on Ubuntu, and **not in the image**, for want of a container
  runtime.
- **A solver ends with the script that started it.** It used to go on for as long as it had iterations left, with nobody
  to read what it came to.

**The references** (11.6). Every mesh that was run is here; those in italics say of themselves that they are not to be
trusted.

| | Published | `bluff` | OpenFOAM, on ever finer meshes |
|---|---|---|---|
| A cube on the ground, face on | 1.05 | 1.14 | *1.20*, *1.28*, *1.21* |
| The same, edge on | 0.80 | 0.81 | *0.90*, *0.92* |
| A cube in free air | about 1.15 | 1.14 | *1.11*, 1.09, 1.07 |
| A thin square plate in free air | 1.17 | 1.14 | 1.22, 1.22 |
| The Ahmed body, 25° | 0.285, 0.299 | - | 0.49, 0.35, 0.294 |

- **1.05 is of a cube on a tunnel's floor** (Hoerner marks it so), and 11.6 has it for one square to a stream. It is held
  against the one on the ground, which OpenFOAM pushes 15 to 22 % too hard and cannot settle. The free-air figure is
  ESDU 71016's, read off a plot of Greenwell's.
- **The Ahmed body has not converged.** Each halving of the mesh took 28 % and then 16 % off it. That 0.294 is between the
  two published numbers is where it was as the meshes ran out: one of two million cells was not run, for want of time. The
  example allows it the mesh's share it has, and its README says what that is worth.
- **The cube and the plate are held by `bluff` in CI**, which cannot be wrong by itself there: the plate's coefficient is
  the formula's own. The Ahmed body is an assembly, so that it can say `timeout:` and `--fast-only` passes it over: until
  the index pins an OpenFOAM that reads `domain.around`, the scenario is refused, naming what is not read.
- **`examples/feature_cae_flow` takes the screening from `incubator/` by its path**, since the index cannot pin what has
  no repository. That dependency goes when it has one.
- **`dt-analysis-cfd-assembly`** is taken with T1's chair (stage 9), which is the first assembly with a sweep to show.

### 11.8 As built: rotors and wings

Stage 10: `rotor` (11.2), `disk` in OpenFOAM (11.1), and `partcad-cae-aerosandbox` (11.3). All were run for real here,
through PartCAD, on the packages of T4 and T5. Where the record was silent, or was not followed to the letter:

- **A hover is `stream: {speed: 0}`** with a `disk:`. There is then no pressure to make a coefficient with, no speed to tip over
  at and nothing shed, and PartCAD says none of them.
- **A rotor sweeps what its port's sketch draws**, and its port's Z is the way it pushes: down, for what flies. The wrapper hands
  the circle over as `area`, `centroid` and `normal`, and prints it on no surface of the object. A port with no sketch is
  refused, before anything runs.
- **`hover_power` is `rotor_power`**: the same number goes on being asked in a stream. It is what lifts the weight, and what the
  push costs over `figure_of_merit`, 0.6 until it is stated, which is an assumption and is said to be one. No profile power
  is in it, so in fast flight it is most of the way to nothing, which every run says.
- **`rotor` takes the least root of Glauert's.** There is one, but in a fast way down, where the others are the climb's carried on
  to where the stream goes the other way. So a stream from under a frame that flies nose up drives its rotors, and a
  descent at more than twice the hover's induced speed is a windmill's brake. It was first held to the speed that keeps
  the fluid going down, which had 0 W for the one and a climb's power for the other.
- **It refuses to be believed in a slower descent**, where the fluid goes round through the disk and there is no stream
  tube: a finding.
- **OpenFOAM's disk is a force spread over three layers of cells** (`vectorSemiImplicitSource`), and not
  `actuationDiskSource`, which takes a thrust coefficient and a stream to have it in, and so has no hover. In one the box is
  open on every side. Through a 254 mm rotor that pushes 3 N it has 4.88 m/s on two meshes, where the momentum has
  4.92; and going forward at 9.83 m/s, 2.31 against Glauert's 2.39. It was further off until T4 asked it of a frame under four
  rotors and was told of less power than there can be: half of the cells it pushes in were twice as big as the rest, and the
  speed was the mean of the cells' own, which jumps where a force begins. It is what goes through their faces now.
- **The thrust is in nobody's `force`**: that is what the fluid does to the object's surface, a downwash among it.
- **AeroSandbox's `cl_max` is where the wing's first strip stalls**, and not the section's lowered by a factor for a finite
  wing: the lattice knows how the lift lies along the span. A factor is left, for NeuralFoil's own most, which AeroSandbox says
  is 10 to 30 % too high: `section_stall`, 0.83.
- **How well a planform is recovered** (*unverified* in 11.3) was measured: chords within 0.3 %, twist within 0.02 degrees and
  camber and thickness within 0.2 % of the chord, of a tapered, swept, raised and twisted wing. It is carried on to its very
  tips: cut 0.5 % short of each, it dragged 2 % too much for its lift. A cut through two outlines beside each other - an
  aeroplane in one piece - is refused, and two halves that meet are one wing.
- **`lift_slope` is PartCAD's**, of any implementation's `cl` over a sweep of the pitch.
- **The reference for the slope is Helmbold's**, `2π AR / (2 + √(4 + AR²))`, beside Prandtl's that 11.6 has: a lattice has
  a chord, and comes to 4.75 against 4.91 and 5.03 for an elliptical wing of 8, and to 4.78 with four times the panels: 3 % and 5 %
  under them, and why is not known. Its induced drag is 0.00441 against `cl² / (π AR)` = 0.00438.

### 11.9 As built: water

Stage 11: `hydrostatics` (11.2) and `partcad-cae-capytaine` (11.4), run for real here on the package of T6.

- **They are asked with `stream: {speed: 0}`** and no `disk:`, and `reads: still` says that an implementation can be: every other
  one would go looking for a flow. The scenario says it, rather than PartCAD taking no `stream:` for still water.
- **`reads: mass`** has PartCAD hand over the object's mass, its centre and its inertia, in the scene's frame. Only an
  implementation that lists it gets them, so nobody else's key turns on a weight.
- **What is displaced is the outer skin's**, the members made into one first: a hollow is air, and a ballast inside a hull is
  not counted twice. **A boat that is open at the top is closed at the lowest place of its rim** (D14), in both: its skin alone is its planks
  inside and out, so one of wood floated full of water and one of steel sank, and refusing it, as was done first, has a dinghy decked
  to be asked about. What it holds up to there is cut out exactly, by the CAD kernel; where that is, and the ways over the rim all round it, are
  found by looking down on it, which is good to a two-hundredth of its size. `downflooding_angle` and `downflooding_trim` are where the first of
  those ways goes under, and `gz` and `righting_range` end there. A stated `heel_angles` past it is a finding, since a criterion
  that reads that far would read of another boat; the angles nobody stated are left out. One that is open from under, or through
  its side under its rim, is refused still.
- **It heels about its length**, by one rule in both packages: the level direction its skin is longest in, however it is drawn, or `forward`.
  Capytaine's roll was about the scene's X at first, so a hull drawn along Y had its roll and its pitch swapped.
- **It settles downhill**, from how it is drawn, and an object that is only balanced is followed to where it ends up:
  `metacentric_height`, `gz` and `righting_range` are of the first, and `heel`, `draught` and `freeboard` of the second.
- **`hydrostatics` is held to** a barge's draught (0.01 %) and metacentric height (0.1 %), a wall-sided hull's righting arm (0.1 %), a
  barge's angle of loll (0.02 degrees of 12.6), the heel a weight to one side makes (0.2 %) and a ball, of the triangles it is drawn with
  (2 %). **Capytaine** to half of what a half-sunk ball displaces, shaken infinitely fast, and to the energy of the waves a heave
  makes, each within 3 %; and the cylinder of 11.6 to its bounds: 2.14 s, between 2.006 with no water taken along and 2.26 with as much
  as a ball of its radius holds. No hull in a tank was held against either.
- **Each period is of one motion alone**, and every run says how much of it goes into the others.
- **A hull drawn with too many triangles is drawn again with fewer**, corners near each other made one. Where that makes a
  sheet of something thin, both of its sides go: one of them was left at first, a hole in the skin that the water pushed the hull
  through. T6's boat then rolled by 118 degrees for each metre of a long wave, whose own slope is 11.
- **What damps a roll is mostly what is not in it**, viscosity: a part of the critical damping, 0.05 until it is stated, is
  added, and is said to be an assumption.
- **`interFoam` was not begun.**

## 12. The tests, by category, and their tutorials

Every test below is a scenario and its criteria; nothing needs a new concept. **Out of scope by D9**, because each
needs software on the target or a controller in the loop: holding position in a gust, flying on with a motor out,
keeping a depth, steering against a crosswind.

A tutorial is a page of `docs/source/tutorials/`, built as the printed stand's is - one product from an empty
directory to a verdict, each step in the IDE, on the command line and through an agent's skill - with its package
under `examples/` so that CI holds it, rendered with `reproducible: true`, and with `timeout:` on any scenario that
takes more than a few minutes, so that `--fast-only` leaves it to a local run.

| # | Category | The tutorial | Tests it walks through | Implementations |
|---|---|---|---|---|
| T1 | Loose items | **A garden chair in a gale** (`wind_garden_chair`) | Drag and lift from five sides; `tipping_speed`, `sliding_speed`, `liftoff_speed`; the requirement "stays put in a fresh gale" not ensured; a wider base, then ensured. Screening first, then the same scenario with `-i` OpenFOAM, the two compared. | `bluff`, OpenFOAM |
| T2 | Ground constructions | **A carport in a storm** (`wind_carport`) | Wind on a roofed frame from eight sides in `ground-air`; uplift on the roof and the base's overturning moment; what each post bears (`bodies`), written into the post's `fea:` by `/pc:cae-fea-from-sim`'s successor; the sign mast beside it: `strouhal_frequency` against its `dynamic:` `first_frequency`. | `bluff`, OpenFOAM, CalculiX, Elmer |
| T3 | Ground vehicles | **A delivery van's drag** (`drag_van`) | `drag_area` at speed on a `road` with `ground: moving`; lift at each axle; a yaw sweep for the side force and the yawing moment of a crosswind, and the rollover margin (`tipping_margin` with the wheels as the support); the roof's rear edge as a parameter, swept with `-p`. | OpenFOAM (the sweep declares `timeout:`) |
| T4 | Multirotors | **A quadcopter's frame** (`quadcopter_frame`) | Four `disk`s in hover: the thrust the arms take back (the frame's downward `drag` under the disks), so the hover margin `4 × thrust_max − download >= 2 × weight`; `hover_power`; the frame tilted in a stream: `drag`, and the top speed at which the tilted thrust still holds it up, as an expression. | `rotor`, OpenFOAM |
| T5 | Planes | **A glider that flies straight** (`glider`) | A pitch sweep: lift, drag and the glide ratio; `static_margin`, which is negative until the battery moves forward - a requirement not ensured, then ensured; `stall_speed` as an expression over `cl_max`, the mass and the wing area; the wing's lift (`bodies.wing.force`) at 3 g into the spar's `fea:`. | AeroSandbox, CalculiX |
| T6 | Boats and submarines | **A boat that floats upright, and a submersible that hangs level** (`boat_and_submersible`) | The boat in `sea`: `freeboard`, `metacentric_height`, the range of positive `gz`; ballast lowered until it rights from 60°; its `roll_period`. The submersible in `water`: `net_buoyancy` within a few newtons of nothing and no trim moment; its `drag` at speed, the same `around` scenario as the van's with another medium. | `hydrostatics`, Capytaine, OpenFOAM |

Two more tests are designed and have no tutorial of their own, since they need the last stage's force model and
nothing else: a chair tumbling in a gust and a glider's glide, both `multibody` scenarios with `aero: {from: ...}` and
no software. They are a section each of T1 and T5 once that stage is built.

**`timeout:` on a scenario**, which the above asks for, was built with the tutorials: a scenario of any analysis takes it, in seconds, as an
assembly does, for as long as its run may take, and `pc qual test --fast-only` passes that scenario over and holds the object to
the rest. A requirement that only such a scenario ensures is "not run". It is in no key of a run, and a scenario may go on being
called `timeout`. An assembly's own would have kept the quick scenarios of the same object from CI as well.
It is for each point of a sweep, and it is a cliff: the client that waited that long gives up, the daemon stops the solve as it
does after Ctrl-C, and nothing of it is kept but the points answered before it. T3's finer mesh was lost so, 887 iterations of
1000 into it, and was finished by hand from its files, which the page says. The documentation says so where `timeout:` is
described, the tutorials' own are at least half as long again as the longest solve measured here. It
stays so: a solve nobody waits for is not worth computing (D20).

**Skills.** `/pc:cae-add` gains the three domains and asks for a stream, a medium and a ground as it asks for a load
(it still never guesses a condition, and for a design wind speed it asks rather than quoting a code);
`/pc:qual-sim-add` becomes `/pc:cae-multibody-add` (the old name removed by `pc init` as any retired skill is);
`/pc:cae-fea-from-sim` reads a `cfd` scenario's `bodies` as well as a run's `loads`; `/pc:req-add` writes conditions
and an expectation; `/pc:qual-test` reports "ensured by" from the check instead of inferring it, and reads criteria.

### 12.1 As built

Each page says which solver gave each number, and none is there that did not come of a run on the machine they were written
on, or of a source it cites. One, T3's 1171 N, came of a run that was stopped and finished by hand, and the page says so.
Where the record was silent, or was not followed to the letter:

- **The findings a reader will meet are in the pages**, with the scenarios that fail for them: T1's flow from the front did not
  settle, and T3's drag moves by 27 % and 14 % with the mesh, six and three times what the lowered roof saves. On cells half
  the size the lowered roof's settles and passes, and still moves by more (102 N) than the roof saves (60 N): the level one was not
  solved there, seven hours for a difference that would have said as little. No allowance was
  widened to have them green. T3 is written about that, since it is the first thing somebody comparing two shapes has to learn.
- **T3 asks the screening first**, which the table does not have: it answers the two roofs alike, for what one of them is for
  happens behind it, and is refused the moving road. The van's crosswind is then where the two can be compared.
- **T2 blows from five sides, and not eight**: the carport is the same left and right. Solved, its smallest margin is a third of what
  the screening has, with blocks of concrete under it and without: the lift is what the screening leaves out, and says that it does. Its `storm` is red on every side,
  for the 10 mm plates at the ends of the posts, which the mesh is too coarse for; they have 4 N of 925 of the lift. The post is analysed under
  half of what lifts the roof, where the roof's own force and moment put two fifths on it, and is held to a beam worked out by hand.
- **T2's carport goes over by the wind code**, with its blocks: EN 1991-1-4 has a table for such a roof (7.6), and by its -0.7 on the pressure of the
  gusts the margin is 0.96. The solved flow with the same gusts has 1.8. The page says so, says that it is the code a building is held to, says not to build
  it, and works out what blocks or anchors would take; the example is not made heavier, since each change of its shape is ten solves. The gusts are in the criteria, as the 2.79 that the code
  has at 2.5 m, and with them it goes over without its blocks by the solved flow as well.
- **The mast's own frequency is held to a number**, copied from the other scenario by hand: a condition may be read `from:` another
  scenario, and a criterion may not (O6).
- **T4's download is solved, and the rest is momentum.** The frame takes back 0.73 N of 9.3, which moved by 0.8 % with the mesh, and the
  power the solved air is given is 2 % from the momentum's. With that the thrust is 2.53 N a rotor, for the 2.33
  that the weight alone takes, and the hover 76 W for 67. It is a parameter of the assembly, which the package has at the first. Solved again at
  that thrust the frame takes back 0.80 N, by a mesh that moves it by 1.4 %, and the thrust left over is the weight to 0.02 N, which is what the scenario holds. The table's `4 × thrust_max` is not in it, since no motor is named.
- **T5's flight is held to the lattice it is made of.** Settled, it goes 12.8 m for each metre down, and the lattice asked at the
  attitude the flight has says 12.7. Where the lattice alone would balance it is 13.1; the attitude is 0.2 degrees from there. The
  spar is held to a beam worked out by hand, which is how it was found that CalculiX's package holds and loads a twentieth of a
  part's length round a port unless `port_radius` says otherwise.
- **T6's boat is open**, and what ends its righting is water over the rim, not its shape: ballast does nothing for that, and side
  decks do. So the table's "range of positive `gz`" is a range that ends where the boat fills, and "ballast lowered until it rights from
  60°" is not there: no ballast does it, which the page shows before it says what does.
- **T6's submersible at speed has no answer to rely on, and the page says so.** On the mesh this machine could solve, its force had not
  settled and moved by 91 % with the mesh, and a round tube going straight ahead is said to be pushed sideways by a third of its drag. By
  the two meshes' own rate it takes cells of about 3 mm, some forty times as many. What the page can say is the friction of its skin by the ITTC's
  1957 line, 3.0 N, which is under what the solver says, 6.0.

## 13. Compatibility

Additive throughout, in the order `docs/source/contributing.rst` gives for anything the index's packages can feel:

- `qual: sim:`, `simulate:`, `path:` and every `pc qual sim`, `pc sim` and `pc qual test --simulation` spelling keep
  working, and so does every JSON-RPC method a released client calls. The deprecation is said once per package.
- A package's `simulation:` section is retired (D16): read for now, and the one thing here that is to stop being. Its
  `cae:` is not: it is an alias of `analysis:` for good.
- A `cfd:` with no `domain:` is `self`. A `validation:` that is one string is judged as it was, conjunct by conjunct.
- A request with no `kind` means a part.
- **What an owner's decision retired** (D11): `pc ide view`'s `--analysis-dynamic`, `--analysis-thermal` and
  `--qualification-simulation`, and the tab ids a show may name (`fea`, `simulation`, ...). A client and an extension of
  two releases show the object and stay on the tab they were on, or the client is refused, saying the ids there are.
- A `%` in a validation that was a modulo is the one thing that breaks: it is written `%%` now. None is known in the index or the examples;
  the stage that builds it searches both first, and says in its pull request what it found.
- A feature that states no conditions is reported as before.
- `feature:` on a plugin's check under `qual: basic|topology|other` was accepted by the schema and read by nothing until
  stage 5. One that names a feature nobody declares is a **warning**, where the same of an analysis or a simulation is
  a failure. It is the one thing here that is to become an error, in a later release and after the index's packages have
  been looked through for it.
- Cache keys of qualification verdicts move once, where a criterion is worked out over parameters.
- `examples/` moves to the new spellings in the stage that introduces each, and its checked-in renders with it.

### 13.1 Before this is released

The documentation and the examples say, where they have to, that a package is on an unmerged branch or still under `incubator/`.
Each of these is right today and wrong the day that changes. `tests/partcad/unit/test_tutorial_packages.py` holds the
list to the tree: a file that names either and is not here fails it, and so does one here that names neither any more.

| Once | These change |
|---|---|
| `partcad-cae-openfoam`'s `claude/analysis-framework` is merged and pinned by the index | `docs/source/tutorials/garden_chair.rst`, `docs/source/tutorials/carport.rst`, `docs/source/tutorials/delivery_van.rst`, `docs/source/tutorials/boat.rst`, `examples/drag_van/partcad.yaml`, `examples/wind_carport/partcad.yaml`, `examples/quadcopter_frame/partcad.yaml`, `examples/boat_and_submersible/partcad.yaml`, `examples/feature_cae_flow/README.md`: they tell a reader to take the branch, or that the index's package refuses the scenario |
| `partcad-sim-mujoco`'s `claude/analysis-framework` is merged and pinned | `docs/source/tutorials/garden_chair.rst`, `docs/source/tutorials/glider.rst`, `examples/wind_garden_chair/partcad.yaml`, `examples/glider/partcad.yaml`: the same, for `aero:`. Until then `let-go` and `glides`, as they are checked in, are refused wherever `--fast-only` is not said |
| `partcad-cae-screening`, `-aerosandbox` and `-capytaine` have repositories, and the index pins them | The `dependencies:` of `examples/wind_garden_chair/partcad.yaml`, `examples/drag_van/partcad.yaml`, `examples/wind_carport/partcad.yaml`, `examples/quadcopter_frame/partcad.yaml`, `examples/glider/partcad.yaml`, `examples/boat_and_submersible/partcad.yaml` and `examples/feature_cae_flow/partcad.yaml`, which take them by their path, and `examples/feature_cae_flow/README.md`; the `relPath:` of `docs/source/tutorials/garden_chair.rst` and what `docs/source/tutorials/boat.rst` says of them; the links of `docs/source/digital_thread/lifecycle/analysis_cfd.rst`; `ai-agents/common/skills/cae-add/SKILL.md` |

And once a release has `analysis:` (section 7.6), in the order the contributor's guide gives for a change like it:

1. `partcad-cae-dawn` and `partcad-render-vdmc` in `incubator/`, which name an older PartCAD in their `partcad:` and so keep
   `cae:` and `simulation:` until they can name that release.
2. The index's six engines move their `simulation:` to `analysis:`, each naming that release in its `partcad:`, or stating both.
   Its solvers may move their `cae:` and need not.
3. A later release stops reading `simulation:`.

The `README.md` of each example but `feature_cae_flow` is generated from its `partcad.yaml`, and follows it.

## 14. Roadmap

Each stage is a pull request's worth: it leaves the suite green, updates the docs, the schema, the skills and the
`AGENTS.md` files it makes wrong, and changes its row here to **built**. Stages 1 to 6 are what D4 to D8 ask for and
come first; 7 to 12 are D1, D3 and D9.

| # | Stage | Contents | Status |
|---|---|---|---|
| 1 | **Criteria** | Section 5: the list and map forms, the split of `and`, `%...%`, the subject's physics in scope, `Traced` and `reads`, the verdict's `criteria`, CLI and `--json`, schema, the expression site and its lint, docs. No UI. What came out differently is in [section 5.5](#55-as-built). | **built** |
| 2 | **Kinds and subjects** | Sections 4.1, 4.2, 4.4 (`reads:` grown, `measures:`, `quality`): `cae_kinds`; every enumeration derived from it or held to it; CFD for assemblies and FEA for parts only, in the core, schema, lint, qualification, daemon, CLI, MCP and the IDE's enabling; `domain:` parsed, with `self` the default and `inside`/`around` refused by an implementation that does not read them. What came out differently is in [section 4.7](#47-as-built). | **built** |
| 3 | **Multibody as a kind** | Section 7.1 to 7.3: `multibody:` and its aliases, `caeMultibodyImplementation`, `Shape.analyze_async` and the daemon's `cae.*` for it, `pc cae multibody` and the shims, the state contract, the check's name, the engines' table in the docs, `examples/feature_simulate*` moved. What came out differently is in [section 7.5](#75-as-built). | **built** |
| 4 | **The two Multibody tabs** | Section 10.1, 10.2 and 10.3's results rows: the Analysis tab, the Qualification tab's 2D and 3D, the posed glb, `pc ide view`, the extension's tests, the screenshots. What came out differently is in [section 10.4](#104-as-built). | **built** |
| 5 | **Requirements that state conditions** | Section 6: the long form, `cae.conditions_of`, "ensures", the check running what it depends on, `Report`, `pc req`, the Requirements tab, the receipt, `/pc:req-add` and `/pc:qual-test`. What came out differently is in [section 6.4](#64-as-built). | **built** |
| 6 | **The world** | Section 9: `medium:` as a mapping, `surface:`, `ground:`, `scene_world`, both kinds' requests, `pc info`; the `world` package, on a branch of the index (9.1). | **built** |
| 7 | **Flow around** | Sections 4.5, 8.2, 8.3: `stream`, `ground`, `reference`, `disk`, sweeps, the measurements' names, `cae_derived`, the result of an assembly in the CFD tab. What came out differently is in [section 8.5](#85-as-built). | **built** |
| 8 | **Tier 0 and tier 2** | Sections 11.1, 11.2 (`bluff`), 11.6's first two cases: `incubator/partcad-cae-screening`; `around` in `partcad-cae-openfoam`, on a branch of its repository. What came out differently is in [section 11.7](#117-as-built-bluff-and-openfoams-around). | **built** |
| 8b | **Names, and `%%`** | D11 and D12: `multibody`, the disciplines and studies in `cae_kinds` and in the tabs, the flags and ids; the remainder. Sections 4.1, 5.2, 7, 10, 13. | **built** |
| 9 | **Tutorials T1 to T3** | Section 12, with their examples and screenshots; `/pc:cae-add`, `/pc:cae-fea-from-sim`. What came out differently is in [section 12.1](#121-as-built). | **built** |
| 10 | **Lifting surfaces and rotors** | Sections 11.2 (`rotor`), 11.3, `disk` in OpenFOAM; tutorials T4 and T5. What came out differently is in [section 11.8](#118-as-built-rotors-and-wings). | **built** |
| 11 | **Water** | Sections 11.2 (`hydrostatics`), 11.4; tutorial T6. `interFoam` only if time allows, and behind a `timeout:`. What came out differently is in [section 11.9](#119-as-built-water). | **built** |
| 12 | **One answer feeding another** | Sections 4.6 and 7.4: `from:`, wind in MuJoCo, the force model; the two `multibody` tests of section 12. `inside` for an assembly and `flow:` for `self` (section 8.4), and the wind's profile where stage 9 leaves any of it (D14). What came out differently is in sections [4.6](#46-one-scenarios-answer-feeding-another) and [7.4](#74-what-a-world-does-to-a-body-wind-and-a-force-model). | **built**, but that wind in MuJoCo is on `partcad-sim-mujoco`'s branch `claude/analysis-framework`, with no pull request until the owner says so |

## 15. Open questions

For the owner, who has answered all of them: none is open.

| # | Question | Answer |
|---|---|---|
| O1 | *Closed by D11.* Should the modal analysis be renamed `modal:`? | No: `dynamic` stays, and what was one letter away from it is `multibody`. |
| O2 | *Closed by D15.* Should a prose feature that states no conditions eventually fail a manufacturable object's `requirements` check? | No. It is reported in a group of its own and not failed (section 6.3); a TODO keeps the question. |
| O3 | *Closed by D16.* Should engines be allowed to declare under `cae: multibody:` as well as `simulation:`, and the latter be retired? | Yes, under `analysis:`, which is what `cae:` is called now; `simulation:` is retired (section 7.6). |
| O4 | *Closed by D17.* Is a default medium acceptable for `domain: around` (air), or must one always be named? | It must be named (section 8.2). |
| O5 | *Closed by D18.* Should the tier-0 and tier-1 packages get repositories of their own and be pinned by the index, and when? | Yes. Until they exist they are incubated here (section 13.1). |
| O6 | *Closed by D19.* Should a criterion read another scenario's measurement, as a condition does with `from:`? T2's mast is held to a frequency copied by hand from the flow's. It takes a place to write it (a name for the value, with `from:`, `of:`, `at:` and `take:`, beside the criteria), the producer being asked first as `cae_from` asks it, and the verdict not being remembered, as that of a scenario with `from:` is not. | It reads its own scenario's alone, and the example says where the number is from. |
| O7 | *Closed (2026-12-25).* Should a condition read the object's parameters, `disk: {rotor: "%thrust%"}`? A requirement's conditions and a `validation:` did. | It does: section 5.2. |
| O8 | *Closed by D20.* Should a long solve survive the client that asked for it, or be taken up again from what it wrote? Today it is stopped when its client goes - after Ctrl-C, which is meant to, and after its `timeout:`, which is not - and hours of work go with it. **Surviving** takes an answer that is finished and cached with nobody waiting (the cache is there): a Ctrl-C says that it cancels, and a client that gave up or died only closes its connection, so the two can be told apart; then a way to list and stop what goes on by itself (`pc daemon status`, `pc cae stop`), since nobody would know of it otherwise; and the second asker waiting on the first one's solve instead of starting its own. **Resuming** takes a place of the plugin's own that outlives a stopped run, keyed as the answer is and bounded as the cache is; a word in the implementation's declaration that it can (`resumes: true`); and the plugin's part: OpenFOAM's already stops and goes on from its files every fortieth of its iterations, so its part is small. The first alone would have saved T3's. | No. It is stopped and lost, and the documentation says so. |
