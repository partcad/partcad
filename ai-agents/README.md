# AI agent skills

Skills for AI coding agents that work on PartCAD projects. The skills themselves
are vendor-neutral [Agent Skills](https://code.claude.com/docs/en/skills)
(`SKILL.md` folders) so any `SKILL.md`-aware agent can consume them; the Claude
plugin is a thin wrapper that ships the same files to Claude Code.

**These files are also in the `partcad` wheel**, through two symlinks under
[`src/partcad/ai_agents`](../src/partcad/ai_agents/). The wheel is what a user of
PartCAD has, and `pc init` installs the skills out of it into the repository it
just created a package in — so the agent already open in the editor knows how to
drive PartCAD without anyone first finding this repository, a marketplace, or an
install command. See *Installed by `pc init`* below. This directory stays the
one place the skills are edited; nothing is copied.

## Install

```text
/plugin marketplace add partcad/partcad@plugin-dist
/plugin install pc@partcad
```

There is no hosted catalog to search: a marketplace is a git repository with a
`.claude-plugin/marketplace.json` in it, and this repository is one.
`plugin-dist` is a branch every PartCAD release republishes — the same plugin
with the `skills` symlink dereferenced into real files, so that it installs
identically where git does not create symlinks.

Two alternatives. `/plugin marketplace add partcad/partcad` reads the catalog
straight out of the source tree, which needs a checkout where that symlink
exists (see *Windows contributors* below). And every
[release](https://github.com/partcad/partcad/releases) carries a
`pc-<version>.zip` that `claude --plugin-url <url>` loads for one session, to
try a version without installing it.

## Layout

```
ai-agents/
├── common/
│   └── skills/                     # source of truth: one SKILL.md folder per skill
│       └── init/SKILL.md           #   → usable by any agent that reads SKILL.md
├── claude/                         # the Claude plugin (name: pc)
│   ├── .claude-plugin/plugin.json  # version: the repository's, bumped with it
│   ├── .mcp.json                   # the MCP server, `pc mcp`, for the project the session is in
│   └── skills -> ../common/skills  # symlink: no duplication
└── scripts/
    ├── materialize.sh              # publish-time: deref the symlink into real files
    └── gemini_extension.py         #   ...and write the Gemini CLI extension beside the plugin
```

And, so that the same files reach a user through the wheel:

```
src/partcad/ai_agents/
├── __init__.py                                              # what `pc init` calls
├── skills      -> ../../../ai-agents/common/skills          # symlink
└── plugin.json -> ../../../ai-agents/claude/.claude-plugin/plugin.json
```

Two symlinks and no copies. `setuptools` resolves a symlink that is a path
*component* and stores what it finds as an ordinary file, so the wheel and the
sdist carry real files and contain no symlinks at all —
`[tool.setuptools.package-data]` in `pyproject.toml` says which patterns, and
`dev-tools/pyinstaller/partcad.spec` names the same files again (from
`ai-agents/`, since a frozen bundle does not read `package-data` and should not
depend on a symlink having been materialized). The manifest lands flat, as
`plugin.json`, so that the wheel carries no dot-directory; `pc init` writes it
back into a `.claude-plugin/` when it installs.

What this buys is that the plugin and the wheel cannot ship different skills,
and that a skill is edited in exactly one place: here.

Two more files outside these directories tie it together:

- `../.claude-plugin/marketplace.json` — top-level catalog (for discoverability),
  lists `pc` with `source: ./ai-agents/claude`.
- `../.claude/skills/pc -> ../../ai-agents/claude` — makes Claude auto-discover
  the plugin as `pc@skills-dir` when this repo is opened as the workspace, so
  `/pc:sys-init` is available with no install step.

## Installed by `pc init`

`pc init` creates a package and then installs these skills into the repository
holding it — the same root it writes `.vscode/launch.json` into, because that is
what an editor opens as its workspace. `pc init --no-skills` skips it, and
`pc init --skills-only` does this and nothing else, which is how a repository
that already has a package gets them (or gets a newer PartCAD's).
`src/partcad/ai_agents/__init__.py` is the whole of it, and it reads the files
out of the *installed* PartCAD, not out of a checkout. The agents do **not** all
get the same thing:

- **Claude Code** gets the *plugin*: `.claude/skills/pc/`, a manifest plus every
  skill under it. A directory there holding a `.claude-plugin/plugin.json` is
  loaded as a plugin, which is what puts the skills in one namespace —
  `/pc:sys-init`, not `/init` — and it is the same `pc` a marketplace install
  produces, so a project with both does not end up with two spellings of one
  skill. The `SKILL.md` files are copied byte for byte.
- **Cursor** gets loose skills, because it has no plugin to namespace anything:
  `.cursor/skills/pc-sys-init/`, `pc-des-gen/`, `pc-des-render/` and so on. Shipped as they
  are, PartCAD would be claiming `init`, `gen`, `render`, `search` and `export`
  in a user's skills directory. So the prefix is applied to the directory *and*
  to the `name` in the front matter (which has to match it), and the
  `pc:<skill>` cross-references in the text are rewritten to match — a skill
  that tells the agent to run `/pc:sys-setup` where that resolves to nothing is
  worse than one that says nothing. Only names that are actually shipped are
  rewritten, so the `pc design render` and `pc adhoc convert` command lines these files
  are full of are left alone.

- **Every other agent** gets the Cursor treatment — `pc-` prefixed, renamed,
  stamped — in the directory it reads. Most of them have converged on one:
  GitHub Copilot, Codex, Gemini CLI, Zed, OpenCode and Devin Desktop (Windsurf)
  all read `.agents/skills/`, so one copy there serves all six, and it is
  written once however many of them are asked for. Kiro reads `.kiro/skills/`.
  The rule for the renaming is `partcad_utils.agent_skills`, which `pc mcp`
  reads too (below).

`--agents` chooses which of them to install for — `default`, `all`, or a
comma-separated list (`windsurf` is accepted for `devin`). `default` is Claude
Code, Cursor and `.agents/skills`, plus every other agent the repository already
has a marker of (`.kiro`, `.codex`, `.gemini` or `GEMINI.md`, `.zed`, `.devin`
or `.windsurf`, `opencode.json`): a `pc init` that wrote a directory for every
agent there is into every new repository would be littering it. An agent
PartCAD does not know is an error rather than a quiet no-op: a typo that
installs nothing looks exactly like an agent that is not supported yet. Adding
an agent is an entry in `AGENT_SPECS` in `src/partcad/ai_agents/__init__.py`
saying which directory it reads (a new one is an entry in `SKILL_TARGETS`), and
one in `MCP_CONFIGS` or `MCP_NOT_WRITTEN` — the skills themselves are
vendor-neutral and are not copied per agent.

### AGENTS.md

`pc init` also writes a PartCAD section into the repository's `AGENTS.md`, which
nearly every agent reads before anything else (`--no-instructions` skips it):
what the package is and where, how to run `pc` so its output can be read, how to
check a change, that an object's requirements are not the agent's to change
(see *The requirements are not the skills' to change* below), and which skills
there are and where they were installed. Only
the text between `<!-- BEGIN partcad <version>: ... -->` and `<!-- END partcad
-->` is PartCAD's; a re-run replaces it and keeps the rest of the file byte for
byte, and `pc healthcheck` reads the version in the marker. Two agents need a
nudge to read it: Claude Code reads `AGENTS.md` only where there is no
`CLAUDE.md`, so an existing `CLAUDE.md` gets the one line `@AGENTS.md`; and
Gemini CLI reads `GEMINI.md` unless told otherwise, so `AGENTS.md` is added to
`context.fileName` in its `.gemini/settings.json`.

Neither destination is written through a symlink, and this repository is why:
`.claude/skills/pc` here points at `ai-agents/claude`, so following it would
have `pc init` overwrite the working tree with a copy of the installed PartCAD.

### The MCP server

The skills say how to drive PartCAD; `pc mcp` is what an agent drives it
through without a shell (see `docs/source/ai_agents/mcp.rst`). It serves the
skills too — each as a prompt, `pc-<skill>`, through a `skill` tool, and as a
`partcad://skills/<name>` resource — read out of the running PartCAD with
`partcad_utils.agent_skills`, so an agent that reads no `SKILL.md` files still
has them, and never an older copy. The marketplace plugin
declares it in `claude/.mcp.json`, run as `pc -p ${CLAUDE_PROJECT_DIR} mcp`, so
`/plugin install pc@partcad` brings it with the skills, and the plugin workflow's
smoke install fails if the installed plugin does not report it.

`pc init` does not copy that file into `.claude/skills/pc/`. It writes an entry
per PartCAD root into each agent's own project configuration instead — `.mcp.json`
for Claude Code, `.cursor/mcp.json`, `.codex/config.toml` (TOML, edited as text
so its comments survive), `.gemini/settings.json`, `.zed/settings.json`,
`.kiro/settings/mcp.json`, `.devin/mcp_config.json` and `opencode.json` (in
OpenCode 2's `mcp.servers` shape, moving an entry of ours out of the deprecated
flat one) — in the folder an editor opens (the repository's root, unless
`--editor-folder` or the editor extension's `PARTCAD_WORKSPACE_FOLDER` says
otherwise), naming the root relative to that folder: `-p ${workspaceFolder}/<path>`
for Cursor, `pc mcp --root <path>` for the rest, which the server resolves
against the folder of the file naming it. That is the one thing a plugin cannot
know in a repository whose packages are in subdirectories. The first root's entry
is `partcad`, every other's `partcad-<path>`; a re-run updates the entry serving
the root under the name it has, and every other server in those files is left
alone. A file it cannot merge into without losing
something (JSON with comments, a server of that name written inline) is left as
it is, with a warning. GitHub Copilot gets none, because the VS Code extension
registers the server already; see `MCP_NOT_WRITTEN`. `--no-mcp` leaves every file untouched.

### What a re-run does

Installing again updates what is there, and **removes what PartCAD has stopped
shipping**. A retired skill left behind goes on describing a CLI that has moved,
which is worse than having no skill at all: the agent follows it, and it looks
like a working one.

Only PartCAD's own go. The whole `.claude/skills/pc/` directory is the plugin,
so there it is anything not currently shipped. Under `.cursor/skills` the `pc-`
prefix is not proof of authorship, so the Cursor copies carry a stamp:

```yaml
metadata:
  partcad: 0.8.69
```

A `pc-` skill without one is somebody else's — hand-written, or installed by a
PartCAD older than the stamp — and is never touched. The cost is a retired skill
lingering for whoever has not reinstalled since; the alternative is deleting a
file PartCAD did not write.

The same stamp is what `pc healthcheck` reads: it compares the installed skills
against the running PartCAD and reports the ones an older release wrote, since
`pc upgrade` replaces PartCAD and leaves them alone. `--fix` reinstalls them,
for the agents that had them and no others. On the Claude side the plugin
manifest already carries the version, so nothing extra is needed there.

**The version in that stamp is never a literal in the source.** It is
`partcad.__version__`, read at install time. A literal would be one more entry
in `dev-tools/bumpversion.toml` and one more thing to forget on a release —
which is exactly how the plugin manifest sat at `0.1.0` for twenty-three
releases (see *Versioning* below). `__version__` is already bumped and
`tests/partcad_cli/unit/test_versions.py` already fails if it stops moving.

The plugin folder is named `claude`, but the command namespace comes from
`plugin.json`'s `name` field (`pc`), so skills invoke as `/pc:<skill>`.

## Skills

- **`/pc:sys-init`** — initializes a PartCAD package by delegating to the installed
  CLI (`pc init` / `partcad init`). It resolves the command from `PATH` or the
  active Python environment (`python -m partcad_cli.click.command`); if PartCAD
  is missing it points the user at `/pc:sys-setup` instead of hand-writing files.
- **`/pc:sys-setup <mode>`** — makes `pc`/`partcad` available. `executable`
  installs the standalone PyInstaller build from the latest GitHub release via
  the official `install.sh`; `python-module` installs the `partcad` wheel
  into the active Python environment (run as `python -m partcad_cli.click.command`).
  Releases publish bundles for Linux (x86_64, arm64), macOS (Apple silicon and
  Intel) and Windows, and a `platforms.json` the installer reads to pick this
  machine's.
  The same release publishes this plugin, so the plugin's version names the
  PartCAD the skills were written against, and is what `--version` pins if the
  newest one ever behaves differently.

  It then installs the **PartCAD extension** too, but only when the session is
  running in an editor that can host it: `TERM_PROGRAM=vscode` and the editor's
  own command line tool on `PATH` are what say which one, since Visual Studio
  Code, VSCodium and the PartCAD IDE are indistinguishable otherwise. The IDE
  already carries the extension and is left alone. The other two both install
  `PartCAD.partcad-official` — the same command, each resolving it against its own
  gallery: the Visual Studio Marketplace, and Open VSX for VSCodium, which is
  not pointed at the Marketplace because its terms restrict it to Microsoft's
  own products (see *Licensing* in
  [`ide/standalone`](../ide/standalone/README.md)). The release's `.vsix` is the
  fallback when a gallery cannot be reached or a version has to be pinned.

  Not named `install`: `pc install` is PartCAD's `npm install`, which fetches a
  package's imports and needs PartCAD to already be here. This skill is what
  puts it here.
- **`/pc:sys-healthcheck`** — when PartCAD is slow, stuck or failing on this
  machine rather than in the package: runs `pc healthcheck`, reads what failed,
  repairs what `--fix` can, checks that the daemon serving the workspace runs the
  PartCAD installed (`pc version`, `pc daemon status`) and restarts it when it
  does not, and says what `pc daemon reset`, `pc system reset` and
  `pc system prune` would delete before it runs any of them, or `pc upgrade`.
- **`/pc:sys-server`** — sets up, secures and uses a PartCAD server, which does the
  work of `pc` on another machine: its `server.yaml` and `pc server check`, a service
  (`pc server install`), Compose, the chart, the Terraform modules, tokens and roles,
  and `pc remote` on the client's side. It runs nothing that installs or deploys
  without a yes to that command, and has the user, not the agent, handle a token.
- **`/pc:ops-deps-add <source>`** — adds a dependency to the package: a folder
  beside it, a git repository or a tarball, with `pc ops deps add`, pinned to a
  commit and tracking a branch. It fetches it, checks that it loads and that the
  objects the user wants from it resolve, and later moves the pin, lists or
  removes it (`pc ops deps update`, `list`, `remove`).
- **`/pc:des-gen <description>`** — decides whether the request is a part, an
  assembly, a scene, or a 2D sketch and follows the matching flow below.
- **`/pc:des-part-gen <description>`** — generates a single part: the agent picks a
  representation (build123d / cadquery / openscad / sdf), authors the CAD script
  itself, and validates it by rendering **four views** (`front`, `top`, `right`,
  `iso`) and checking each against the description — `pc qual test` only proves the
  geometry instantiates, and one projection hides whatever is behind it.
  Before any of that it settles the part's dimensions on temporary sketches
  (`/pc:des-sketch-gen`, below), so every number in the script is one that was
  measured on a sketch first — and measured again on the part's own SVG
  projections at the end; a part that is a constant profile is an `extrude` of
  the validated sketch, with no script at all.
  Supersedes the legacy `pc add part --ai` pipeline (the agent is the model; no
  provider/API key). It names the material the part is made of and checks the
  mass `pc info` derives from it, so the part is ready to simulate. When an IDE
  is running beside it (`pc ide state` answers), it shows every version that
  builds and renders in the Digital Thread's 3D view (`pc ide view`), so the
  part can be watched taking shape on one continuous turn.
- **`/pc:des-assy-gen <description>`** — generates an assembly: reuses or
  generates the component parts, settles the placements on temporary layout
  sketches (`/pc:des-sketch-gen`), authors the `.assy` (explicit placement or
  interface mates) from them, measures the result against the same layout, and
  validates the same four ways — a component offset along
  the viewing direction sits perfectly in the one view that hides the offset. New
  capability — PartCAD had no AI assembly path. Where the description makes a
  physical claim (it stands, it floats, it holds a load) it also declares that
  claim as a `multibody:`, in a scene with the right gravity and medium, and
  checks it with `pc cae multibody`. Beside an IDE it shows its progress the way
  `/pc:des-part-gen` does: each part as it takes shape, then each version of the
  assembly that builds and renders.
- **`/pc:des-scene-gen <description>`** — generates a scene: an arrangement of
  objects rather than a product (a room, a building inside or out, a workcell,
  a world to simulate in), which says where things are and nothing about
  putting them together. What it has to get right is the surfaces that are seen
  or that something in the scene touches, and its physical conditions; the
  inside of a volume nothing interacts with need not be right. Every object is a
  `basic` cuboid or cylinder at its real size unless more detail can reasonably
  be expected (asked for, in the catalog already, the subject of the scene, or a
  shape something in it interacts with). Every object is placed with
  `location:` and is `fixed: true` unless it is mobile. The scene stands on a
  bottom surface whose underside is at or above z = 0, where every simulator
  writes its ground plane, except in space, which has none and
  `gravity: [0, 0, 0]`. A building whose inside only is wanted stands on floor
  plans, `walls` scenes whose walls are see-through from outside: a single one
  where one outline can hold the space, and a room with doors or windows as the
  same walls placed by hand, since a `walls` scene cuts no openings. A building
  whose outside is modelled too gets solid walls first, each an extrusion of its
  elevation sketch with the doors and windows as holes, placed side by side
  along its outline. `pc qual test` only *warns* about overlaps in a scene, and the
  skill judges each warning by what the overlap touches rather than treating it
  as a defect: walls sharing a corner are left alone, a mobile object inside
  another never is.
- **`/pc:des-landscape-gen <place>`** — generates a landscape: a piece of the real
  world at an address, a point or between two corners, as a package of its own
  to drop objects into and test them. The ground comes from a public elevation
  model (the AWS Terrain Tiles, or Open Topo Data) and is one cubic B-spline
  surface with its poles at the Greville abscissae of its knots, so that X and Y
  are linear in its parameters: its helper, `landscape.py`, evaluates a height
  exactly as OCCT does, and drapes roads, paths, water, fences, walls and hedges
  on it as faces trimmed in the surface's own (u, v) rather than with booleans.
  Buildings and single trees, signs, lamps, benches, bollards and the like come
  from OpenStreetMap; each prop is a `basic` solid drawn through a scaled model
  from the `//pub` collections. `landscape.py place` stands the user's objects
  on the ground in a scene of their own. Nothing is taken from Google, whose
  terms forbid keeping or deriving models from its data. `landscape.py` is
  standard-library Python, and `tests/partcad/unit/test_skill_landscape.py` holds
  it to worked examples.
- **`/pc:des-sketch-gen <description>`** — generates a 2D sketch whose dimensions
  are measured rather than estimated. The input is normalized to 2D first — a
  description is a table of targets, a DXF or SVG is re-rendered, a 3D
  description is a throwaway part projected with `pc adhoc render`, a 3D file is
  projected, a drawing or photo is measured in pixels with its projection
  (orthographic first/third angle, isometric, perspective) taken into account —
  then a candidate is drawn, rendered, measured with the bundled `measure.py`
  (which reads PartCAD's SVG renders as the millimetres they are made of, and
  raster pictures along scan lines), and corrected from the error until every
  dimension is within tolerance. Every size is read off both of PartCAD's
  projections — `reproducible:` true and false, which draw one geometry as
  different shapes and different numbers of them (one arc or several, an arc or
  a run of short lines) — asked for on each render with `--reproducible` and
  `--no-reproducible`, and `measure.py compare` reads the two against each
  other. Its 3D counterpart is `pc compare`, which `/pc:des-part-gen` uses to read a
  part against the 3D file it reproduces: volume, mass, and the surface distance
  along the reference's normals. A 3D description is studied as a bare script with `pc adhoc render`,
  which takes `pc design render`'s options. `/pc:des-part-gen` and `/pc:des-assy-gen` run the
  same loop first, on temporary sketches. `measure.py` is the second helper the
  library ships beside a `SKILL.md`, after `part_loads.py`;
  `tests/partcad/unit/test_skill_measure.py` holds it to hand-worked drawings.
- **`/pc:des-export <object> <format>`** — writes a 3D/CAD file out of an object a
  package declares (`pc design export`) and changes nothing in `partcad.yaml`. This is
  what "export it as STEP" almost always means. It reaches more formats than
  `pc convert` does — `urdf`, plus any file type a package implements itself.
- **`/pc:des-convert <what> <to what>`** — changes what something *is*. For an
  object in a package that is `pc convert`, which writes the file **and**
  rewrites the object's definition to point at it; for a file that belongs to no
  package it is `pc adhoc convert`, which touches no package at all.
- **`/pc:des-render <what> <from where>`** — writes a 2D projection to look at
  (`png`, `jpeg`, `svg`, `dxf`): `pc design render` for an object in a package, so the
  package's own `render:` options apply, and `pc adhoc render` for a bare file.
  The viewing angle is `--view front|top|iso|…`, or `--viewport-origin` /
  `--viewport-up` for an arbitrary one — the same two keys a `render:` file type
  is configured with in `partcad.yaml` — and `--reproducible` /
  `--no-reproducible` its `reproducible`, the hidden-line algorithm. `pc adhoc
  render` takes `pc design render`'s options wherever they mean something for a bare
  file: `-t`, `-O`, `-p` for a script's parameters, and `-e` for a file type a
  package implements. `--with-ports` / `--with-interfaces` /
  `--with-all` draw the connection metadata on top of the projection, which is
  the only way any of it becomes visible.

  All three begin the same way, because the answer to "which command" is the
  same question in each: is there a package, and does what the user named
  resolve to an object in it (by name, or as the file an object is built from)?
  If so the package command is right; if not it is the `adhoc` one, and
  `pc design export` has no `adhoc` form because `pc adhoc convert` already is it.
- **`/pc:des-describe <object>`** — writes a narratable description of an existing
  part, assembly, or sketch, and stores it in the object's `summary:`.
  Reproduces the retired built-in AI shape-summary. It starts from what PartCAD
  measured — `pc info` reports a shape's bounding box, and its volume and solid
  count wherever there are solids to have one, an assembly included; a sketch, a
  shell or a wire has a size but no volume — because a projection is rendered to
  fit its frame and so says nothing about whether the part is 20 mm across or
  200. Then it renders **three views**
  (`front`, `top`, `iso`) rather than one, since a single projection hides
  everything behind it — and it also asks PartCAD's own `//builtin/draft` for a
  dimensioned drawing sheet (and, for a part, `//pub/feature/render/draftwright` for a
  more fully dimensioned one where the index is there), so every number in the
  description is one that was measured or stated rather than estimated from pixels.
- **`/pc:des-interfaces-add <part>`** — adds `interfaces`, ports and `implements:`
  to an existing part so PartCAD can mate it by connection rather than by
  hand-placed coordinates. The agent works the port positions out of the
  geometry and then proves them twice: by drawing them on the part
  (`pc design render --with-all`) and by mating two instances in a throwaway assembly
  and rendering that. The part has to pass `pc qual test` and the validation assembly
  has to come out correctly connected.
- **`/pc:qual-test <object>`** — decides whether an object is what its
  `requirements:` say it has to be. The ports, interfaces and physical
  properties are `pc qual test`'s verdict (its `requirements` check), reported as
  they are; the features are prose, and the agent judges each from evidence it
  gathers and names: every simulation and every engineering analysis scenario
  (a `multibody:` scenario or a scenario of `fea:`, `dynamic:`, `thermal:` or
  `cfd:` says which feature it demonstrates with `feature:`), renders from every angle a feature needs with
  the ports and interfaces drawn, and for an assembly the bill of materials and
  the assembly instructions. A feature nothing shows is "cannot tell", never
  "met". The IDE's Requirements tab says "Needs review" of every feature that
  takes a reader, and points here. `/pc:des-part-gen` and `/pc:des-assy-gen` write the requirements down
  before they model anything.
- **`/pc:cae-fea-from-sim <assembly> <simulation> <part>`** — analyses one part
  of an assembly under what a simulation of the assembly, or a flow around it,
  measured. The agent
  runs the `multibody:` scenario, reads the loads on the body the part is welded
  into at the end of the run, in the part's own frame (`part_loads.py`, beside
  the skill, does that arithmetic), works out by statics which of them pass
  through the part and where they enter and leave it, and adds the part a new
  FEA scenario of directed forces and its apparent gravity, named after the
  simulation and the reading, beside any scenario the part already has -- on a
  reference to it when the part comes from another package. Then it runs that
  scenario (`pc cae fea -f <scenario>`), and in an IDE opens the result on the
  Digital Thread's FEA tab (`pc ide view --analysis-fea-static --scenario
  <scenario>`). `examples/feature_simulate_fea` is one, end to end.
- **`/pc:sys-issue-report`** — when PartCAD itself fails: finds the defect's issue
  on GitHub (`pc system issue`, or `pc mcp`'s `known_issues`), upvotes or files
  it, and applies the maintainers' workaround. `agentIssues` in the user
  configuration: `auto` (default), `ask`, `off`.
- **`/pc:des-search <query>`** — finds existing parts and assemblies in the catalog
  whose name, description, or source matches the query (`pc search parts` /
  `pc search assemblies`), lists the matches, and can inspect or render a chosen
  one. Searches the local package by default; a `...` suffix on the package
  (`-P //...`) widens to every imported package (the public registry and
  dependencies).
- **`/pc:des-import <file>`** — brings an existing CAD file in as an object:
  declares a file already in the package where it lies (`pc add part`,
  `assembly`, `sketch`, `scene`), or copies one in from elsewhere
  (`pc import part`, `assembly`, `scene`), splitting a STEP, glTF or URDF
  assembly into parts and an ASSY file or keeping it whole with `--compound`,
  and then checks that it builds and looks like the file it came from.
- **`/pc:des-params-add <object>`** — exposes an object's dimensions and options
  as `parameters:`, each with its type, default, description and the `min`/`max`
  or `enum` it is valid within, wires them to the script, OpenSCAD model or ASSY
  file that uses them, and builds the object at its defaults and at its
  extremes.
- **`/pc:des-cmf <object>`** — gives an object its colour, material and finish:
  finds a declaration to reuse with `pc list materials`, `colors` and
  `finishes` (the index's catalogue included) or declares one, assigns it to a
  part, an item of an assembly or scene, or a variant, and checks what PartCAD
  now weighs (`pc info`) and draws.
- **`/pc:req-add <object>`** — writes down what an existing object is required to
  be: its features in words, and the ports, interfaces, physical properties and
  matches PartCAD measures, in terms of what the object is for rather than how
  it happens to be modelled (`pc req add`, `pc req list --verify`,
  `pc req test`).
- **`/pc:cae-add <part>`** — adds an engineering-analysis scenario to a part
  (static stress, natural frequencies, heat or flow) from the conditions the user
  states — what holds it, what loads it, the material and the limit — as a named
  entry beside any already there, runs it with `pc cae`, reads the result
  against the limit, and opens it on the Digital Thread's Analysis tab.
- **`/pc:cae-multibody-add <object>`** — turns an expected behaviour ("it does not tip
  over", "the arm reaches the shelf") into a simulation check: a `multibody:`
  scenario added with `pc qual add --multibody`, tied to the requirement it
  demonstrates, whose `validation:` is written from what a first run reports,
  then run with `pc qual test` until it says what it is meant to.
- **`/pc:manuf-add <part>`** — declares how a part or sketch is made: its
  `manufacturing:` method, what it is made from and the machine with its
  settings (a printer's layers, walls and infill; a router's cutter and feeds;
  a laser, a drill, a saw, a mold), chosen for what the part has to do. It
  produces the route with `pc design cam`, looks at what the machine makes in section,
  and compares its weight with the design's.
- **`/pc:manuf-bvb <object>`** — helps decide, line by line, what of an object the
  user will build and what they will buy, from what each line can be (a vendor,
  a `manufacturing:` section, both or neither), who supplies it and at what
  price; it records the user's choices with `pc manuf bvb`, where the IDE's Build vs
  Buy tab, `pc bom`, `pc supply` and `pc instructions` read them, and only once the user has said yes to them.
- **`/pc:manuf-tools <tool>`** — records what the user makes things with: finds or
  writes the `tool:` section of a printer, a screwdriver or a vise, from the
  user's own figures and never from guesses, and puts it in their shop with
  `pc manuf tools`, so that a printed part is routed, checked and analysed for the
  printer it is really printed on.
- **`/pc:manuf-buy <object>`** — works out what has to be procured and what it
  costs: the bill of materials (`pc bom`), who can supply each line
  (`pc supply find`), the quotes (`pc supply quote`, `--cheapest`), and signing
  in to a store that needs the user's own account (`pc login`). It never orders.
- **`/pc:manuf-buy-order <object>`** — turns a quote into an order: quotes again,
  leaves out what the user chose to build, lays out exactly what would be bought
  from each supplier and at what price, and with the user's explicit yes hands
  them that list to place. PartCAD cannot place an order yet (`pc supply order`
  orders nothing), so it never fills in a checkout or a payment, and it keeps no
  inventory.
- **`/pc:manuf-assy-instructions <assembly>`** — writes the assembly instruction
  book with `pc instructions`, reads it page by page and looks at every step's
  picture, checks it against the bill of materials, the Build vs Buy choices and
  the ASSY file, and fixes what reads wrong where it comes from.
- **`/pc:manuf-buy-rfq <object> [quantity] [which lines] [where]`** — writes a
  request for quotation for a shop PartCAD has no provider for: one row per
  line made to order, or built where the user's shop has no tool for it
  (`pc manuf tools list`), in `lines.csv` (from `pc manuf bvb --json`: quantity,
  and from `pc info` method, material, finish, stock, tolerance, size, mass —
  none estimated — with `pc ops hash` and the verdict the package's
  `partcad-qual.yaml` holds for that hash), a STEP, a `//builtin/draft` PDF and
  DXF and, for a printed part, a 3MF of each, the assembly and its
  instructions when the shop assembles it, a `cover.md` for a person to send,
  and a `manifest.json` with the commit and the exact command behind every
  file. It quotes for where the user is (`pc system locale show`): the delivery
  country, state and city, the currency and the language, and the street and
  contact only on the user's word -- never the `location`, which PartCAD tells
  no supplier. A field PartCAD does not know is an *open item*; nothing is sent.
- **`/pc:manuf-cost <object> <quantity>`** — the basis for quoting a customer:
  `costing.csv` with every line from `pc manuf bvb` and `pc bom` sorted into buy,
  stock, make, made to order and assemble, bought lines in whole SKUs and priced only from
  `/pc:manuf-buy`'s quotes or figures the user gave, each made part with its cost
  drivers (`pc info`, and `pc design cam --json`'s cutting length or print
  time), assembly step counts, and `cost-basis.md`, which leaves rates, margins
  and unquoted prices blank and claims no total.
- **`/pc:ops-comments <object>`** — works through the review comments on an
  object or a package (`pc comment list --json`): what each thread is about, a
  face, an edge, a selection or a link of an assembly, and its attachments. It
  makes the change each clear request asks for, checks it, and answers the
  thread with what was changed (`pc comment add --reply`), saying an agent made
  it.
- **`/pc:ops-impact <object>`** — finds what a change reaches: before it, what
  uses the object (`pc ops used-by`); after it, what changed and what everything
  that uses it now risks (`pc ops impact`, measured with `--measure` and tested
  with `--test`). It re-tests what the change reached, says which of it the
  change breaks, and makes a revision (`pc ops rev new`) only when asked.
- **`/pc:ops-impact-ecn <revision> [objects]`** — writes a change up as a draft
  engineering change notice for the people who did not make it: `pc ops impact
  --since <rev> --load --measure --test --json` for what changed and what it
  reaches, the commit messages for why, a BOM delta of each affected assembly
  (`pc bom --json <package>@<rev>:<assembly>` against now, a Build vs Buy choice
  told apart from a change), before and after pictures, and what is out of
  date — drawings, instructions, and any `/pc:manuf-buy-rfq` or `/pc:manuf-cost`
  folder whose recorded hashes moved — and who is told. Disposition and
  effectivity are left for a person.

`/pc:manuf-buy-rfq`, `/pc:manuf-cost` and `/pc:ops-impact-ecn` are what [Claude for
Manufacturing](https://claude.com/resources/articles/claude-for-manufacturing)
reads from PartCAD; `docs/source/ai_agents/claude_for_manufacturing.rst` is the
guide.

### The requirements are not the skills' to change

An object's `requirements:` are the requirements *for* its design — what
whoever asked for it needs — and not a description of what was designed. So no
skill changes a requirement it did not introduce itself in the task at hand, of
any kind: a generating skill writes down what the description asks for beside
whatever the object requires already, and leaves every other requirement as it
is written. A requirement the design does not meet is a finding — the design
changes, or the agent reports it — and never a reason to relax the requirement
until `pc qual test` passes.

The wording is written once, in
[`src/partcad_utils/agent_requirements.md`](../src/partcad_utils/agent_requirements.md),
and goes three places: the `AGENTS.md` section `pc init` writes, the
instructions `pc mcp` gives an agent, and a section headed **"The requirements
are not yours to change"** in every skill, carrying the text word for word,
with a note after it on what that skill writes. `test_ai_agent_skills.py` holds
every skill to it, except those named in its `CHANGES_NO_DECLARATION`, each
with the reason it never touches an object's declaration. **A new skill gets
the section too**, or goes on that list with its reason; editing the text means
editing that file and the skills together, and the test says which skill was
missed.

## Gemini CLI

PartCAD is a Gemini CLI extension as well as a Claude Code plugin, published two
ways by the same build. `materialize.sh` ends by running
`scripts/gemini_extension.py`, which writes `gemini-extension.json`, `GEMINI.md`
and `skills/pc-<skill>/` at the root of the marketplace tree — the root, because
Gemini CLI reads an extension's manifest nowhere else — and then the same three
as release archives:

- **On every release**, as `linux.`, `darwin.` and `win32.partcad-gemini-extension-<version>.tar.gz`.
  `gemini extensions install https://github.com/partcad/partcad` installs from
  the latest release, and takes the asset whose name starts with its platform;
  an unprefixed one it would take only if it were the release's only asset, and
  a PartCAD release has dozens. So the one extension is three identical
  archives. Without one for its platform it would unpack the source tarball,
  which has no extension at its root. `gemini extensions update` follows the
  releases from then on.
- **On `plugin-dist`**, where `--ref plugin-dist` finds it (after Gemini CLI has
  looked for a release of that name and asked to clone the branch instead).

The version is read from `plugin.json`, so there is nothing more to bump.
`plugin.yml` installs the extension with a pinned Gemini CLI, checks that it
loaded every skill and the MCP server, and validates each archive;
`deploy.yml` refuses to publish a release without the three archives or a
`plugin-dist` without the manifest; and `tests/dev_tools/test_gemini_extension.py`
runs the script on every commit.

## Local use (Claude)

Open the repo root as the workspace and accept the trust prompt. Claude loads
`pc@skills-dir`; run `/pc:sys-init`. Notes:

- Launch Claude from the **repo root** — project-scope skills-dir plugins do not
  walk up from a subdirectory.
- After editing a `SKILL.md`, changes are live; structural changes need
  `/reload-plugins`.

## Versioning

The plugin has no version of its own.
`ai-agents/claude/.claude-plugin/plugin.json` is listed in
[`dev-tools/bumpversion.toml`](../dev-tools/bumpversion.toml), so it moves with
the wheel, the VS Code extension, the FreeCAD addon and everything else the
moment a release is cut — `pc` the plugin and `pc` the command line tool it
drives state the same version when they came from the same release.

It used to carry a version of its own, and that is precisely why it sat at
`0.1.0` for twenty-three releases: publishing it meant remembering to push a
`pc--v<version>` tag, and nobody ever did.
`tests/partcad_cli/unit/test_versions.py` fails now if the manifest falls out of
step, or if it stops being declared.

## How it is published

Nothing to do by hand — the release publishes the plugin.

[`.github/workflows/plugin.yml`](../.github/workflows/plugin.yml) builds it:
materialize, validate both manifests, install the result and check that every
skill in the library is in the installed inventory, and then unpack the archive
on Windows to prove the files survived a filesystem with no symlinks.
`build.yml` calls it on every pull request. `deploy.yml` calls it for a release,
and then

- attaches `pc-<version>.zip` to the GitHub release, beside the wheels and the
  `.vsix`, and
- force-pushes the materialized marketplace to the `plugin-dist` branch — last,
  so that the "latest" pointer only moves once the release it names exists.

Installs on macOS and Linux dereference the `skills` symlink by themselves, but
**Windows git checkouts may not preserve symlinks**, which would ship an empty
plugin. That is what the materialized artifact is for, and why both published
forms are symlink-free.

### Where people find it

What the release does by itself:

- **The MCP Registry** gets `io.github.partcad/partcad` (`server.json`) after
  every PyPI upload. The registry is meant to be read by downstream catalogues,
  which poll it; PulseMCP, for one, says it picks servers up from there.
- **Gemini CLI's extension gallery** crawls GitHub daily for public
  repositories with the topic `gemini-cli-extension` and an extension at the
  root of the repository *or of a release archive*, which every release now
  carries. The topic is a repository setting; it is not set from here.
- **skills.sh** lists what people install with `npx skills add <owner>/<repo>`,
  ranked by installs, with no publishing step. Which of this repository's
  directories it scans for skills has not been checked from here.

And what needs a maintainer once, after which the release keeps it current:

- **Anthropic's plugin directory**: a submission at claude.ai/directory/manage
  that tracks `plugin-dist`, path `pc`. The directory refuses a plugin without a
  README or a license, which is why `materialize.sh` validates with
  `--profile directory` — what `plugin-dist` carries is what would be
  submitted. Its listing icon is `claude/.claude-plugin/icon.png`, the
  PartCAD logo at 512 px, which it reads once, at the first submission. It is
  one of the `.png`s held out of LFS in `.gitattributes`: no workflow checks LFS
  out, and a pointer file there would be a plugin listed with no icon.
- **GitHub's MCP registry** (github.com/mcp, which Visual Studio Code's MCP
  gallery reads) onboards a server by hand; once onboarded, versions follow the
  MCP Registry.
- **Docker's MCP catalog** takes a pull request with a `server.yaml`, and an
  image to run.

To rebuild the artifacts without cutting a release, run the `Plugin` workflow
from the Actions tab. To republish `plugin-dist` alone, re-run the `Deployment`
run of the release it should carry.

The publish is a force-push, so it is guarded twice against moving the branch
backwards. Concurrent releases are serialized by a concurrency group on that job
alone, and — because a re-run of an older release is not concurrent with
anything — the job reads the version `plugin-dist` currently carries and refuses
to publish an older one over it. Republishing an *earlier* release therefore
fails on purpose, with the version it found; delete the branch if that is really
what you want.

### Build the artifact locally

```bash
ai-agents/scripts/materialize.sh          # writes ai-agents/.build/marketplace
```

Produces a self-contained `pc/` plugin (real `skills/` files), a
`marketplace.json` pointing at it, and `pc-<version>.zip`. Two prerequisites,
both of which the script checks rather than working around: the Claude Code CLI
on `PATH`, because it validates both manifests, and `zip`, because the archive
is what the release attaches — it is a required output, so a machine without
`zip` gets an error here rather than a partial artifact and a puzzling failure
later.

Note: because the `skills` symlink escapes the plugin directory into `common/`, a
lightweight `git-subdir` marketplace source will **not** work (the sparse clone
misses `common/`); use the materialized artifact or a full-repo `github` source.

## CI

`plugin.yml` is the whole of it, and it uses **no credentials**:
`claude plugin validate`, the materialization and the install smoke test all run
offline against a directory on the runner. It must never reference
`ANTHROPIC_API_KEY`, a login, or any repository secret.

`tests/partcad_cli/unit/test_ai_agent_skills.py` covers what validation cannot
see. Run against `ai-agents/claude`, `claude plugin validate` warns that `skills`
is a symlink, reads nothing through it, and passes — so a `SKILL.md` with no
front matter, or with a `name` that does not match its directory, would get as
far as whoever installed the plugin. The pytest run reads every one of them for
real, on commit.

It also covers the half no plugin tooling can see: that the symlinks under
`src/partcad/ai_agents` still point here, and that every file in the library
matches a `package-data` pattern. A pattern that misses one produces a wheel
where `pc init` installs a skill that is not there — and nothing else would
notice, since a test run from a checkout finds every file on disk whether it was
packaged or not. `tests/partcad/unit/test_ai_agents.py` covers the installation
itself.

## Windows contributors

If local discovery or a build produces a `skills` file containing the text
`../common/skills` instead of a directory, git did not materialize the symlink.
Enable symlinks and re-checkout:

```bash
git config core.symlinks true
git checkout -- .
```

The same goes for the two under `src/partcad/ai_agents`, and **there the build
refuses rather than producing a short wheel**: `pyproject.toml` names an in-tree
backend, [`dev-tools/build-backend`](../dev-tools/build-backend/), which checks
before packaging that the skills are real files and stops with that `git config`
if they are not. It has to, because nothing downstream would notice — a wheel
built from such a checkout installs, imports, and runs `pc version`; it simply
has no skills in it, and `pc init` then installs nothing on every machine it
reaches. Not a Windows-only hole, either: a GitHub source *zip* drops symlinks
on every platform, so `pip install <that zip>` went the same way.

The frozen bundles do not care — `partcad.spec` names the files under
`ai-agents/` directly — and neither does an editable install, which reads the
working tree live and is deliberately left unguarded so that `poetry install`
still works.

CI turns `core.symlinks` on before the checkout of the job that builds the
wheel, so the Windows leg of that matrix builds a complete one.
