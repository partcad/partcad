# Export and render - of a design, an analysis and a simulation: design

This is the design record for how PartCAD writes things out: an object, an analysis of it and a simulation of it, as
files another tool goes on working with (**export**) and as pictures, drawings, videos and coloured models a person
looks at (**render**). It starts from what the code does today, read and run, and ends in a proposal for one model
behind six commands - `pc design export`, `pc design render`, `pc cae export`, `pc cae render`, `pc qual sim export` and
`pc qual sim render` - with `pc render` and `pc export` kept as shims nobody is shown. How to *use* any of it is the
user documentation's job; this file is for whoever changes it.

Status words, as in [`cmf.md`](cmf.md) and [`additive.md`](additive.md): **built** is on `devel`; **proposed** is
written here and not agreed; **open** is not decided at all. *Unverified* marks a claim that could not be confirmed
from a primary source. **Everything in sections 3 to 9, 11 and 12 is proposed. Nothing in this record is implemented,
and nothing is to be until it is approved.**

## Contents

1. [Goal](#1-goal)
2. [What PartCAD does today](#2-what-partcad-does-today)
3. [The model: two verbs, three subjects](#3-the-model-two-verbs-three-subjects)
4. [Frames: how a video is made](#4-frames-how-a-video-is-made)
5. [The command line](#5-the-command-line)
6. [Configuration](#6-configuration)
7. [The daemon and the MCP server](#7-the-daemon-and-the-mcp-server)
8. [The Digital Thread](#8-the-digital-thread)
9. [Compatibility](#9-compatibility)
10. [Prototypes: what was run and measured](#10-prototypes-what-was-run-and-measured)
11. [Specifications](#11-specifications)
12. [Roadmap](#12-roadmap)
13. [Open questions](#13-open-questions)
14. [Appendix: found on the way](#14-appendix-found-on-the-way)

## 1. Goal

PartCAD produces files in three places that grew apart: `pc export` and `pc render` write an object; `pc cae` writes
one model per analysis scenario, coloured by the solver; and `pc qual test --simulation` writes two pictures and a
video, drawn and encoded by the simulation plugin. Each was built for the project that needed it. What each can do -
choose a viewpoint, cut a section, pick a format, save the file, get the tool's own data out - differs from the next
for no reason a user could guess.

So in PartCAD:

- There are **two verbs** and they mean the same thing everywhere. **Export** writes data the next tool goes on working
  with. **Render** writes a view for a person.
- There are **three subjects**: a design (an object), an analysis of it (`pc cae`), a simulation of it (`pc qual sim`).
  Each verb applies to each subject, which is the six commands.
- **A render never runs the producer again.** A picture of an analysis from another side, or a video of another five
  seconds of a simulation, is drawn from what the run left behind - not by running the solver or the simulator again,
  which is what it costs today.
- **A video is frames, fused.** Whoever knows the state at each moment - PartCAD for an object turning, a solver for a
  mode shape, a simulator for a trajectory - hands over frames, as 3D states or as pictures, and one piece of PartCAD
  turns them into a file: a picture of one moment, a 2D video, or a 3D video (animated glTF; MPEG V-DMC, `.vmesh`).
- **One vocabulary of options.** What `--view`, `--section`, `--size` or `-t` mean is said once, and every command and
  every tab of the Digital Thread that draws something takes the ones that apply to it.

Non-goals:

- **No new solver, simulator or codec in the wheel.** PartCAD ships the concept and the plumbing; a package supplies the
  program (`output.py` gives the reason for `cae:` and `simulation:`, and it holds for a V-DMC encoder).
- **No change to what a package's `export:` and `render:` sections mean.** Every `partcad.yaml` in the index keeps
  working unchanged; everything here is additive (see [section 9](#9-compatibility)).
- **Not a redesign of the Digital Thread.** Section 8 lists what the tabs gain from the model; the command line comes
  first.

## 2. What PartCAD does today

Read from the tree at 0.10.45 and, where it says *run*, run on a checkout
([section 10](#10-prototypes-what-was-run-and-measured)).

### 2.1 One operation, two commands

`pc export` and `pc render` are **one daemon operation**. Both send `render.objects`
(`src/partcad_cli/click/commands/export.py`, `render.py`); the request differs in its `label` ("Export"/"Render"),
which is only what the log line says, and in which options the command offers. `Project.render_async` then writes
every file type asked for, whichever section declares it.

*Run:* `pc export -t svg bolt` wrote `bolt.svg`, and `pc render -t step bolt` wrote `bolt.step`. With no `-t`, in
`examples/feature_render`, the two commands wrote the same nine files (a README, three SVGs, two PNGs, two JPEGs, a
DXF).

What does differ is what each command lets you say:

| | `pc export` | `pc render` |
|---|---|---|
| `--compound` | yes | no |
| `--view`, `--viewport-origin`, `--viewport-up`, `--turn` | no | yes |
| `--style`, `--size`, `--background`, `--quality`, video options | no | yes |
| `--with-ports`, `--with-interfaces`, callouts, `--port` | no | yes |
| `--no-visuals`, `--reproducible`, `--ignore-manufacturability` | no | yes |
| `--filter`, `--exclude`, `-e`, `-p`, `-r`, `--fast-only` | yes | yes |

The split that *is* principled is in the configuration: `export:` declares "geometry another tool can go on working
with", `render:` "an output file, nothing more" (`docs/source/config_output.rst`), each falling back to the other.
The commands do not hold anybody to it.

### 2.2 The same two words mean four things

| Where | "export" | "render" |
|---|---|---|
| `partcad.yaml` | a section: CAD and 3D file types | a section: projections, pictures, videos, documents |
| CLI | a command with few options | the same command with many |
| JSON-RPC | `export.part\|assembly\|scene`: one file, to a **path on the daemon's disk** | `render.objects`: both commands; `render.inline`: one file, returned as **bytes** |
| MCP | a tool: "write any type to a file" (`png` and `mp4` included) | a tool: "return a picture inline" |
| IDE | Explorer menu, ten hard-coded formats, the legacy path method | the 2D and Draft tabs, formats listed by the daemon, bytes, "Save..." |

### 2.3 Analysis: one model, coloured by the solver

`pc cae fea|dynamic|thermal|cfd OBJECT` runs every scenario of a **part** (`cae.analyze`) and writes **one file per
scenario**, `<part>.<analysis>.<scenario>.<extension>`, beside its findings.

- The format is the implementation's ("PartCAD does not convert it"). In practice it is a binary glTF written by
  `wrappers/cae_support.write_glb`: points, triangles and a **colour per point**. The scalar the colours stand for, its
  range and its unit are not in the file. There is no legend.
- So one run is one field at one range, chosen privately by the solver package. Another field, another range, a
  deformed shape or a legend is another run - and the cache would not tell the two apart unless the choice were a
  parameter.
- Nothing native comes out. The deck, the mesh and the solver's own results (`.inp`, `.msh`, `.frd`, `.vtu`, an
  OpenFOAM case) are not tracked, cached or returned: exactly one path is.
- There is no picture, no video and no report of a result from the command line. The only pixels of a 3D result are a
  screenshot of a running IDE (`pc ide state`).
- No steps: `modes: 6` is asked of a modal analysis and one file comes back.

### 2.4 Simulation: two pictures and a video, drawn by the plugin

`pc qual test --simulation` (`qual.simulate`) exports the scene in the plugin's `format:`, runs the plugin, and
collects `before` and `after` - state dictionaries in the plugin's vocabulary.

- Every run is also **asked for two PNGs** (before, after) and **a WebM** (VP9, 25 frames per simulated second, the
  whole run). The plugin draws them from its engine's geometry and encodes the video with the FFmpeg of the
  `imageio-ffmpeg` wheel. Each plugin carries its own rasteriser and encoder.
- The viewpoint is the scene's `render: png:` viewport; the size is `simulation.videoResolution` in the *user's*
  configuration. Both are **in the cache key of the run** (`simulation._artifact_hash`), so a picture from the other
  side, or a video at another size, **runs the physics again**. The IDE's viewpoint buttons on the Simulation tab do
  exactly that.
- `--before`, `--after` and `--video` save one simulation's states and video. There is no time range, no frame rate,
  no snapshot at a time, no other container, and no camera option on the command line.
- The file the simulator actually ran, `scene.<ext>` with the plugin's `formatOptions` applied, stays in the state
  directory. `pc export -t sim-mujoco:mjcf` writes a *different* file (every body welded unless told otherwise).
- A trajectory exists, informally: both plugins take `samples: N` and report the state at N instants, plus a `parts`
  map from labels to bodies. The core never reads either.

PartCAD's own video (`pc render -t mp4`) is separate from all that: frames drawn by a numpy rasteriser that reproduces
the 3D view (`builtin/render/raster_scene.py`), piped raw into `gst-launch-1.0` (`video_encode.Pipeline.run(frames)`).
The encoder takes any iterable of frames; the only frame source is an object turning.

### 2.5 The Digital Thread: what each tab can do

"client" is done in the webview; **D:** names a parameter sent to the daemon; "-" is absent.

| Capability | Design 3D | Design 2D | Design Draft | Analysis (x4) | Simulation |
|---|---|---|---|---|---|
| Viewpoint | client | D: `viewport_*` | - (the drawing lays out its views) | client for a mesh; - for a picture | D: `viewport_*`, **re-runs** |
| Section | D: `section` | D: `section` | D: `section` | - | - |
| Links shown (tree) | client | D: `filter` | D: `filter` | - | - |
| Ports, interfaces, callouts | client / D | D: `with_*` | - | - | - |
| Comments | D: `comment.*` | - | - | - | - |
| Style, background, size, turn | fixed | - (the daemon takes them; the tab never sends them) | plugin's | plugin's | plugin's |
| Format list | - | fixed: PNG, JPEG, SVG | D: `render.formats` | - | - |
| Who draws / runs it | - | - | "Drawn by" | "Analysed by" | "Simulated by" |
| Save | - (Explorer menu) | yes | yes | **-** | **-** |
| Legend, field, range, deformation, modes | n/a | n/a | n/a | **-** | n/a |
| Time | Animate (turn) | - | - | - | a video slider |

### 2.6 Which differences are accidents

**Stated in the code, and kept:** the analysis mesh is drawn unlit ("its colours are the answer, so relighting them is
falsifying them"); only a part is analysed; a drawing lays out its own views; comments are placed on the 3D view; a
simulator is not shipped in the wheel.

**No reason found anywhere, and treated here as accidents:**

1. **Save** exists on the 2D and Draft tabs only. The analysis model and the simulation's pictures and video already
   reach the extension as bytes and are never offered.
2. **Two export paths with opposite assumptions**: the Explorer's "Export" writes to a path on the daemon's disk, the
   tabs take bytes "because the daemon may be on another machine".
3. **The viewpoint** is a daemon parameter for a 2D picture and for a simulation, and does not exist for an analysis.
4. **A section** is offered where PartCAD builds the geometry and nowhere else - although a result mesh can be cut.
5. **Nothing native** comes out of an analysis or a simulation, though `export:` exists for exactly that promise.
6. **The 2D tab** offers three of the fourteen types `//builtin/render` declares, and none of `style`, `background`,
   `size` or `turn`, all of which `render.inline` takes.
7. **`--section`** is the reverse: the tabs have it and the command line does not.
8. **An analysis has no format list and no "Drawn by"**, only a solver; `cae:` is described as "the same shape as"
   `export:` and `render:`.
9. **`cae.analyze` returns `boundary`** - where the conditions are - and the webview ignores it; a finding's `where`
   is text, while a topology finding is pinned on the model.
10. **The Simulation tab's pictures** have no pan or zoom; every other picture in the panel has.
11. **A viewpoint or a size is part of a simulation's identity**
    ([2.4](#24-simulation-two-pictures-and-a-video-drawn-by-the-plugin)). That one is not cosmetic: it is why
    `videoResolution: none` exists.

## 3. The model: two verbs, three subjects

### 3.1 The verbs

**Export** writes the subject as **data for the next tool of its domain**. The test: something reads the file back in
and goes on working - an `import:` type or another CAD tool, a pre- or post-processor or a solver, a simulator or
whatever plots its logs. An export takes no viewpoint, no size and no colour map, because nobody is looking.

**Render** writes **a view of the subject for a person**: somebody chose where to look from, at which moment, in which
colours. The test: it takes view options. A render may well be a 3D file - a result drawn as a coloured model, a run
as a video one can walk around - because what makes it a render is that it carries a *presentation*, not that it is
flat. It may be a 2D CAD file too: a drawing is a view of a solid.

This is the promise `export:` and `render:` already make in a package's configuration. What is new is that the
commands hold to it, and that it is said of analyses and simulations too.

### 3.2 The subjects, and what each leaves behind

| Subject | Named by | Produced by | What the run leaves (cached) |
|---|---|---|---|
| **design** | an object | its part, assembly, scene or sketch type | the **shape** (built) |
| **analysis** | an object, an analysis, a scenario | a `cae:` implementation | a **result record** (proposed) |
| **simulation** | an object, a `qual: sim:` entry | a `simulation:` plugin | a **run record** (partly built) |

A **record** is a directory and a manifest, cached under the producer's key and nothing else. Simulation has most of
one already: the whole run directory is cached with the result. An analysis caches one file; it is to cache a
directory the same way, through the same `cache_artifacts` code. A record holds:

- **kept files** - what the producer wrote in its own tool's formats, by type: the deck, the mesh, the raw results;
  the scene as simulated and its meshes. These are what an **export** hands out, as they are.
- **the state** - for an analysis, the mesh and its **fields** (values, not colours: name, unit, range, per point or
  per cell) at each **step** (a load step, a time, a mode with its frequency); for a simulation, `before`, `after`
  and the **trajectory**.
- **a frame feed** ([section 4](#4-frames-how-a-video-is-made)) where the state changes over time.

A producer that leaves less is still served: today's coloured GLB is a record with one pre-coloured field and no
steps, and today's `video.webm` is a feed of pictures ([4.2](#42-feeds)).

### 3.3 The matrix

| | **export** - for the next tool | **render** - for a person |
|---|---|---|
| **design** | `step`, `brep`, `iges`, `stl`, `3mf`, `obj`, `gltf`, `threejs`, `urdf`, and a package's own (`sim-mujoco:mjcf`) - **built** | `svg`, `png`, `jpeg`, `dxf`, ten video types, `readme`, `pdf`/`html`, a drawing package's types - **built** |
| **analysis** | the solver's deck, mesh and results (`inp`, `msh`, `med`, `frd`, `vtu`, a case directory); converted data (`vtu`, `csv`) - **none today** | a picture with a legend; a video (a turn, the steps, a mode oscillating); coloured 3D geometry (`glb`, `3mf`, `step`) - **one GLB today** |
| **simulation** | the model as simulated (`mjcf`, `world`); a state (`yaml`, `json`); the trajectory (`csv`, `json`) - **two states today** | a picture at a time; a video of a time range; a 3D video (`glb`, `vmesh`) - **two PNGs and one WebM today** |

### 3.4 A render never runs the producer again

The producer's cache key holds nothing about how its result is looked at. Renders are cached on their own, under the
record's key plus the file type and its resolved options - which is how every export and render of a design is cached
already (#848). Three things follow:

- A picture from elsewhere, another range, another five seconds: drawn, not re-run.
- `pc qual test` and `pc cae fea` used as gates draw nothing at all. Today a video is drawn "last, inside what is left
  of the run's budget"; here it is drawn when somebody asks for it.
- `simulation.videoResolution` stops being a reason to run physics; it becomes the default `size` of a render.

## 4. Frames: how a video is made

A video, in all three domains, is a **frame source** and a **fuser**.

### 4.1 Frame sources

| Source | Subject | A frame is | Status |
|---|---|---|---|
| `turn` | design; a static result | the object turned a little further | built (`render_video.py`) |
| `steps` | analysis | the next load step or time step | proposed |
| `oscillate` | analysis | a mode shape or a deflection, scaled by a sine | proposed |
| `trajectory` | simulation | every body where the simulator put it at that instant | proposed |

`explode` and `joints` (an assembly coming apart; a declared degree of freedom swept) are the same thing for a design
and are not proposed here.

### 4.2 Feeds

A **feed** is what a producer leaves in its record so that frames can be made of it, in one of three kinds:

- **poses** - a time, and for each named body a position and an orientation. The compact case: PartCAD wrote the
  scene the simulator ran, so it holds the geometry already and needs only where things are. This is the plugins'
  `samples` and `parts` vocabulary made a core contract, sampled at the feed's own rate.
- **mesh** - a time, and the points (with, optionally, a value or a colour per point), the triangles said once or per
  frame. For what deforms: a soft body, a transient result, a free surface.
- **raster** - a time, and a picture, from a viewpoint and at a size fixed when the run was asked for. For an engine
  whose own look is the point (a camera in the loop), and for every plugin there is today: **a finished video file is
  accepted as a raster feed**, decoded by `video_encode.decode_frames`, which exists to append to videos.

The first two are 3D frames: any camera, any size, any range of time, afterwards. The third is what it is.

A feed is **files in the record directory**, described in the manifest, and fused when a render is asked for. It
travels to the render sandbox by `request_paths.carry`, like every other file a wrapper reads, so that `upload` mode
works. A live feed - frames arriving while a long run is still going - is [open](#13-open-questions).

### 4.3 Fusers

A fuser is a `render:` file type that takes frames:

| File type | From 3D frames | From raster frames |
|---|---|---|
| `png`, `jpeg` | the frame at `--at`, drawn | the frame at `--at`, picked |
| `mp4`, `webm`, ... (the ten built) | each frame drawn, then encoded | trimmed, re-encoded |
| `glb` (animated glTF) | a node per body, an animation channel per pose track; morph targets for a mesh feed | - |
| `vmesh` (MPEG V-DMC) | the mesh sequence, encoded | - |

Drawing a 3D frame is `raster_scene`, with two additions the prototypes found small
([section 10](#10-prototypes-what-was-run-and-measured)): **posing** - moving groups of triangles relative to each
other and lighting them again, where today only the camera moves - and an **unlit** mode for a mesh whose colours are
the answer. So a simulation's video looks like the 3D view (CMF, finishes, `visual:`), not like each engine's debug
renderer, and one piece of code draws it for every plugin.

### 4.4 Two 3D videos

**Animated glTF** is the 3D video the Digital Thread can play the day it is written: three.js plays glTF animations,
and the 3D view already loads glTF. A rigid-body run is tiny in it - poses, not geometry.

**MPEG V-DMC** (ISO/IEC 23090-29, video-based dynamic mesh coding) is the general case - a mesh whose points, and even
whose connectivity, change every frame - and the interchange format for volumetric video. What was established:

- The reference software is `MPEGGroup/mpeg-vdmc-tm`, under a BSD licence (© ISO/IEC), built with CMake, which fetches
  and patches HM and VTM. Its examples write the bitstream as `--compressed=<name>.vmesh`; its decoder writes numbered
  `.obj`, `.png` and `.mtl` files.
- Its README calls it "not meant to be a particularly efficient implementation of anything"; the sample log in it
  shows 27 s to encode one frame and 0.34 s to decode it.
- No player was found for a browser, three.js, GStreamer or FFmpeg. *Unverified:* that the encoder's input is a
  numbered OBJ sequence with PNG textures (inferred from the README's metric commands), and whether a colour per
  point without a texture map is supported.

So `vmesh` is **a render type a package supplies**, as a simulator is: PartCAD defines the mesh feed and the file
type's contract, and a package (`partcad-render-vdmc`, in a container that carries the encoder) implements it. It is
in the model from the start - a mesh feed is what it takes - and last in the roadmap, because nothing can play it back
inside PartCAD yet.

## 5. The command line

### 5.1 The six commands

```shell
# Design: an object
pc design export -t step :bracket
pc design export -t sim-mujoco:mjcf :cell
pc design render -t png --view iso --style shaded :bracket
pc design render -t mp4 --size 1080p --duration 12 :rover
pc design render -t dxf --section z=0:10 :bracket          # --section is new on the command line
pc design render                                           # every render: type the package declares, and its documents

# Analysis: one scenario of one analysis of a part
pc cae export --fea -f loaded -t inp :bracket              # the solver's own deck
pc cae export --cfd -t vtu :duct                           # results, for ParaView
pc cae render --fea -f loaded -t png --field von_mises --range 0:200 --deformation 50 :bracket
pc cae render --dynamic -t webm --step 3 :bracket          # the third mode, oscillating
pc cae render --thermal -t glb :heatsink                   # coloured 3D geometry

# Simulation: one simulation of an assembly or a scene
pc qual sim export -f climbs -t mjcf :rover                # the model exactly as it was simulated
pc qual sim export -f climbs -t yaml --at after :rover     # what --after writes today
pc qual sim export -f climbs -t csv :rover                 # the trajectory
pc qual sim render -f climbs -t png --at 2.5 :rover        # a snapshot
pc qual sim render -f climbs -t webm --from 2 --to 8 --view front :rover
pc qual sim render -f climbs -t vmesh :rover               # a video to walk around
```

- `pc design` is a new group. `pc cae` gains `export` and `render` beside `fea`, `dynamic`, `thermal` and `cfd`.
  `pc qual` gains a `sim` group beside `test` and `add`.
- **Each command accepts its own verb's file types and names the other command for the rest**:
  `pc design export -t png` answers "'png' is a render type: pc design render -t png". With no `-t`, `export` writes
  the declared `export:` types and `render` the declared `render:` types and the documents. This is the one behaviour
  that differs from today, and only in the new commands ([13](#13-open-questions), question 2).
- `pc cae export|render` choose the analysis with `--fea`, `--dynamic`, `--thermal`, `--cfd`, combinable, the way
  `pc qual test` chooses subtypes; none of them is every analysis the part declares. `-f` names a scenario and `-i` an
  implementation, as on `pc cae fea`.
- `pc qual sim export|render` take `-f` and `--plugin`, as `pc qual test --simulation` does.
- An export or a render **runs what it needs**: `pc cae render` of a scenario that has no cached result runs the
  solver, exactly as `pc design render` builds the shape. It does not judge: only `pc cae <analysis>` and
  `pc qual test` exit non-zero on a finding or a failed validation.
- All six are daemon commands ("Command boundary", `src/partcad_cli/AGENTS.md`): they read the package graph and drive
  wrappers. `-O` is resolved to an absolute path by the client; where one file is asked for by name (`--video` today),
  the bytes come back and the client writes them.

### 5.2 One vocabulary of options

Each group below is one module under `src/partcad_cli/click/`, as `viewport.py` and `video.py` are today, so a command
gains a group by a decorator and cannot spell it differently. Each option is also a field of the file type in
`partcad.yaml`, a parameter of the daemon method, and - where a tab draws that subject - a control in its panel.

| Group | Options | design export | design render | cae export | cae render | sim export | sim render |
|---|---|---|---|---|---|---|---|
| what | `OBJECT`, `-P`, `-r`/`...`, `-p`, `--exclude`, `--fast-only`, `-s -i -a -S` | yes | yes | part | part | `-a -S` | `-a -S` |
| which run | `--fea ...`, `-f`, `-i` / `-f`, `--plugin` | | | yes | yes | yes | yes |
| where to | `-t`, `-O`, `-e` | yes | yes | yes | yes | yes | yes |
| subset | `--filter`, `--compound` | yes | yes | | | | |
| camera | `--view`, `--viewport-origin`, `--viewport-up`, `--turn` | | yes | | yes | | yes |
| cut | `--section` (new) | | yes | | yes | | yes |
| look | `--style`, `--background`, `--no-visuals` | | yes | | (unlit) | | yes |
| canvas | `--size`, `--quality`, `--reproducible` | | yes | | yes | | yes |
| overlays | `--with-ports`, `--with-interfaces`, callouts | | yes | | conditions, findings | | |
| data | `--field`, `--range`, `--colormap`, `--deformation`, `--legend` | | | | yes | | |
| moment | `--at`, `--step` | | | `--step` | yes | `--at` | `--at` |
| video | `--fps`, `--duration`, `--speed`, `--from`, `--to`, `--playback`, `--preset`, `--append` | | yes | | yes | | yes |

A file type says which groups it reads, the way a `cae:` type says `reads: [force, gravity]` today. Asked for an
option it does not read, PartCAD says so, where today the option is handed over and silently ignored. The same
answer is what tells a tab which controls to enable, in place of the reasons hard-coded in the webview.

### 5.3 The commands there are

| Today | Becomes |
|---|---|
| `pc render` | a **hidden shim**: not in `--help`, every option it has, the request it sends today - both sections, lax about `-t`. Silent: it is in CI logs, in every `launch.json` `pc init` wrote, and in the index's READMEs. |
| `pc export` | the same ([13](#13-open-questions), question 1) |
| `pc cae fea\|dynamic\|thermal\|cfd` | unchanged: run, report, exit code. The model it writes is the scenario's default render. |
| `pc qual test --simulation` | unchanged. `--video` is `pc qual sim render -t webm`; `--before`/`--after` are `pc qual sim export -t yaml --at before\|after`. |
| `pc adhoc render`, `pc adhoc convert` | unchanged: the file-in, file-out twins of design render and export |
| `pc instructions`, `pc cam`, `pc convert` | unchanged |

## 6. Configuration

`export:` and `render:` stay what they are and where they are: the file types of an **object**. The same two words,
nested under the section a domain already has, are the file types of its records:

```yaml
render:                    # of an object - as today
  png: {size: 1024x1024}

cae:
  fea: {path: fea.py, extension: glb, keeps: [inp, frd, msh]}   # a solver - as today, plus what a run keeps
  render:                  # of an analysis result
    png: {legend: true}
  export:
    vtu: {}

simulation:
  mujoco: {path: simulate.py, format: mjcf, feed: poses}        # a plugin - as today, plus the feed it leaves
  render:                  # of a simulation run
    webm: {size: 720p, fps: 25}
```

and on a declaration, for that scenario or that simulation alone:

```yaml
parts:
  bracket:
    fea:
      loaded:
        fix: [mount]
        load: {hook: 150}
        render: {png: {field: von_mises, range: [0, 200]}}

assemblies:
  rover:
    qual:
      sim:
        climbs:
          path: //pub/feature/simulate/mujoco:mujoco
          render: {webm: {from: 2, to: 8, viewport_origin: [0, -100, 30]}}
```

- Resolution is `output.py`'s, with a section *path* (`cae`, `render`) where it takes a section name today: built-in
  package, named package, options package, the object's package, the object, the declaration, the command line.
- **`//builtin/render` declares all three**: `render:`, `cae: render:` and `simulation: render:`, each naming the
  same scripts with that subject's defaults (lines on white at 512 for a part; unlit with a legend for a result;
  shaded at HD for a run). There is still no built-in solver and no built-in simulator.
- **View options are said once.** A scene's `render: png: viewport_origin` already aims a simulation's pictures
  (built). That becomes the rule: the object's own `render:` entry of the same type is a layer under the domain's, for
  the camera, the canvas and the background.
- `render` and `export` become reserved names inside `cae:` and `simulation:`, and inside a scenario and a
  `qual: sim:` entry, as `output_dir` is reserved in a section today. `keeps:` and `feed:` are new reserved keys of an
  implementation. Nothing existing changes meaning.

## 7. The daemon and the MCP server

Method names mirror the commands, as the registry says they do:

| Method | Is |
|---|---|
| `design.export`, `design.render` | `render.objects` with a `verb`; with `inline`, `render.inline` |
| `cae.export`, `cae.render` | the same body, the subject an analysis: `analysis`, `scenario`, `implementation` |
| `qual.sim.export`, `qual.sim.render` | the same body, the subject a simulation: `simulation`, `plugin` |
| `output.formats` | `render.formats`, for any subject and verb, each type with the option groups it reads |

- One body, three subjects: resolve the subject, get its shape or record (running what is not cached), layer the file
  type, run the implementation, and either write under `output_dir` or return the bytes (`inline`, as attachments).
  The split between `render.objects` and `render.inline` becomes a parameter, as it is on `cae.analyze` already.
- `render.objects`, `render.inline`, `render.formats` and `export.part|assembly|scene` stay, answering as they do
  today; `cae.analyze` and `qual.simulate` keep `inline`, so an older extension still gets its model, its pictures and
  its recording. The protocol stays additive: a parameter is sent only when it says something.
- The **MCP server** gets one tool per command (`design_export`, `design_render`, `cae_export`, `cae_render`,
  `qual_sim_export`, `qual_sim_render`), a picture coming back inline where no path is given. Today's `render` and
  `export` tools stay as they are for a release, described as what they now are. A tool must not come to mean
  something its command does not, and today's `export` already does.

## 8. The Digital Thread

In the order the model makes them cheap. None of it precedes the command line.

1. **Save everywhere**, through the one bytes path: the analysis model, a simulation's pictures and video, and the
   Explorer's "Export" - which moves off the path-on-the-daemon method and its ten hard-coded formats onto
   `output.formats`.
2. **A format list and "Drawn by" on every tab that draws**, beside "Analysed by" and "Simulated by", which choose the
   producer.
3. **Design 2D**: style, background, size, turn, and the types it leaves out (DXF, a video it can play as WebM).
4. **Simulation**: the viewpoint stops running the simulation; a time slider that asks for the frame at `--at`; pan
   and zoom on the pictures; and, with a poses feed, the run played **in the 3D view** - the animated glTF, orbit while
   it plays.
5. **Analysis**: a legend, a field and a range to choose, a deformation scale, a step or a mode to pick and play; a
   section; the conditions drawn where `boundary` says they are; findings pinned where `where` says. The mesh stays
   unlit - that reason stands.
6. **One pane for a list of runs**: `AnalysisView` and `SimulationView` are near copies of each other today.

## 9. Compatibility

- **Packages**: no `partcad.yaml` changes meaning; the new keys are additive. Nothing here needs the staged migration
  "Branches, releases and breaking changes" describes - provided question 4 is answered as proposed.
- **Commands**: `pc render` and `pc export` keep every option and behaviour. `.github/workflows`, `features/`, the
  examples' READMEs and the agent skills go on working unedited, and are moved to the new spellings in their own
  commits.
- **`launch.json`**: `launch_config.py` recognises its own entry by `command.split()[:2] == ["pc", "render"]`. It has
  to recognise both spellings before it writes the new one, or re-running `pc init` adds a second "Render" beside the
  first.
- **Plugins**: a `cae:` implementation that writes a coloured GLB and a `simulation:` plugin that records a WebM are
  served as they are ([3.2](#32-the-subjects-and-what-each-leaves-behind)). What they cannot give - another field,
  another viewpoint - is said, with the reason, rather than re-run.
- **Clients**: an older extension, the FreeCAD addon and an agent's `execute` reach the methods they reach today.
- **Encoding**: see question 7. Today a machine with no GStreamer and no Docker still gets a simulation's video,
  because the plugin encodes it with a wheel; it gets none of PartCAD's own. Moving the fusing to the core must not
  take the first away.

## 10. Prototypes: what was run and measured

On a checkout at 0.10.45, set up with `dev-tools/setup-native.sh` (venv sandbox, build123d 0.11.1, OCP 7.9, 4 cores),
with GStreamer 1.24 from the distribution. Not part of this branch: the code is scratch, and the numbers are what the
proposal rests on.

**The two commands are one** ([2.1](#21-one-operation-two-commands)): both experiments there were run.

**A trajectory drawn and fused by the core.** Seven rigid bodies (6,262 triangles): a plate, a post, a pendulum of two
bodies, a block pushed and turning, a ball bouncing. A synthetic trajectory, 101 frames at 25 a second - a pose per
body per frame. Each frame: `raster_scene.Scene` built once, each body's points and normals moved by its pose, the
diffuse light worked out again, `Painter.draw`; the frames handed to `video_encode.Pipeline.run` unchanged.

| | |
|---|---|
| Posing and lighting a frame | 2.4 ms |
| Drawing a frame, 1280 x 720 at 2 x 2 samples, one thread | 120 to 150 ms |
| The whole 4 s video, drawn and encoded, one thread | 13 to 16 s (VP9 in WebM: 178 KB; H.264 in MP4: 109 KB) |
| The same run from another viewpoint | 13 s, and nothing "simulated" again |
| A snapshot at any time | 110 to 145 ms |
| The feed, as poses, whole run | 20 KB |
| The feed, as mesh positions | 55 KB a frame, 5.6 MB the run; as numbered OBJ files, 234 KB a frame |

`render_video.py` already draws frames on up to four threads. The one thing missing from `raster_scene` is that
`Scene` lights everything once and only the camera moves; posing is a per-frame step in front of it, not a rewrite.

**Today's plugin video as a raster feed.** A WebM standing in for a plugin's recording: decoded by
`video_encode.decode_frames` (101 frames in 0.7 s), frames 25 to 75 re-encoded as MP4 (0.67 s, 2.04 s long), and one
frame written as a PNG. So `pc qual sim render -t mp4 --from 1 --to 3` and `-t png --at 2` need **no change to any
plugin**.

**An analysis result drawn by the core.** A cantilever of 33,792 triangles with a bending-stress field, written by
`cae_support.write_glb` as every solver package writes its model (991 KB).

- Read back and drawn unlit through `Painter`, with the ramp as a bar: 168 ms. On interior pixels the colours are the
  file's to within 3 in 255, and within 1 for 99.9% of them - provided the tone mapping is skipped as well as the
  light, which is the whole of the "unlit" mode.
- From the field instead of the colours: re-coloured over half the range and drawn deformed 60 times over, 212 ms;
  fifty frames of it oscillating, fused to a WebM, 10.4 s.

So `pc cae render -t png|webm` is the core's rasteriser plus an unlit switch, and a legend, a range and a deformation
need the solver to hand over **the field**, which it has in hand when it calls `write_glb`.

## 11. Specifications

Each is a requirement and the scenario that pins it.

1. **A verb accepts its own types.** `pc design export -t png :cube` exits non-zero and names
   `pc design render -t png`. `pc export -t png :cube` writes `cube.png`, as today.
2. **No `-t` writes the verb's declared types.** In a package declaring `export: step:` and `render: png:`,
   `pc design export` writes the STEP files only, `pc design render` the PNGs and documents only, `pc render` both.
3. **The shims are invisible and identical.** `pc --help` lists neither `render` nor `export`; each sends the request
   it sends today, byte for byte.
4. **A render does not run the producer.** After `pc qual sim render -t webm :rover`, the same command with
   `--view front`, `--size 480p` or `--from 2 --to 4` logs no simulation run; likewise `pc cae render` with another
   `--field` or `--range`.
5. **A gate draws nothing.** `pc qual test --simulation :rover` on a machine with no encoder passes or fails on its
   validation, writes no picture and warns of none missing.
6. **An export is the producer's own file.** `pc cae export --fea -t inp :bracket` writes bytes identical to the deck
   the solver was run on; `pc qual sim export -t mjcf :rover` the file the simulator was handed, `formatOptions`
   applied.
7. **A type that is not kept is refused by name.** `pc cae export --fea -t frd` against an implementation that keeps
   none answers with the types it does keep.
8. **A snapshot is a frame.** `pc qual sim render -t png --at 0` is the picture `before` shows; `--at` past the end is
   refused with the run's length.
9. **A legacy producer is served.** With a plugin that leaves only `video.webm`, `-t mp4 --from 1 --to 3` writes a
   two-second MP4; `--view front` is refused, saying the recording is from one viewpoint and which.
10. **An unread option is said.** `pc design render -t dxf --style shaded` warns that `dxf` reads no `style`.
11. **One viewpoint, said once.** A scene's `render: png: viewport_origin` aims `pc design render -t png`,
    `pc qual sim render -t png` and `-t webm` of it, unless the simulation's own `render:` says otherwise.
12. **Colours are the answer.** A pixel inside a face of `pc cae render -t png` is the colour map's colour for the
    value there, whatever the viewpoint.
13. **Bytes cross, paths do not.** Every method that returns a file returns attachments; no new method takes or
    returns a path on the daemon's disk.
14. **`pc init` after the rename** leaves one "Render" entry in a `launch.json` that had one.

## 12. Roadmap

Each stage ships on its own and leaves everything before it working.

| | Stage | Touches | Proves it |
|---|---|---|---|
| 1 | **The commands.** `pc design export\|render`; `pc render`, `pc export` hidden; the option groups as modules; `verb` on the daemon; `--section` on the command line; `launch_config` reads both spellings | `partcad_cli`, `operations.py`, `launch_config.py`, `docs/source/cli.rst` | specifications 1-3, 10, 14; `test_command_help`, `test_command_boundary`, `test_param_option` |
| 2 | **Records.** An analysis caches a directory with a manifest; `keeps:`; `pc cae export`, `pc qual sim export` for kept files and states | `shape.py` (analysis), `simulation.py`, `cache_artifacts.py`, `cae_support.py` | 6, 7; one solver package and one plugin updated |
| 3 | **Renders of what there is.** `pc qual sim render` from the recorded WebM (trim, transcode, a frame); `pc cae render` of the coloured GLB (unlit picture, a turn, `glb`) | `builtin/render`, `raster_scene.py`, `operations.py` | 8, 9, 12; no plugin changes |
| 4 | **The poses feed.** The contract; posing in `raster_scene`; pictures and video out of a run's key and drawn on demand; animated `glb` | `simulation.py`, `wrapper_simulate.py`, `builtin/render`, the MuJoCo and Gazebo plugins | 4, 5, 11 |
| 5 | **Fields, not colours.** `cae_support.write_result`; field, range, colour map, legend, deformation, steps; `vtu` and `csv` | `cae_support.py`, `builtin/render`, the solver packages | 4, 12 |
| 6 | **The Digital Thread** ([section 8](#8-the-digital-thread)), and the MCP tools | `ide/vscode`, `mcp_server` | the viewer suites; retaken screenshots |
| 7 | **The mesh feed and `vmesh`**, as a package | a new `partcad-render-vdmc` | a round trip through the reference decoder |

Stage 1 is the only one this record asks to start on, once approved. The documentation, the examples' READMEs, the
agent skills and the four translations move with the stage that changes what they describe.

## 13. Open questions

Each with what is recommended, so that an approval without comment is an answer.

1. **Is `pc export` a hidden shim too, and are the shims silent?** Recommended: yes and yes. `deprecated_alias` prints
   a notice on every run; for a command in every CI log that is noise, so the two get a silent variant.
2. **Are the new commands strict about the verb?** Recommended: yes ([5.1](#51-the-six-commands)). Otherwise they are
   the old two commands under longer names.
3. **Does `pc qual sim` get a `run`?** `pc qual test --simulation` is already two commands in one - five of its options
   "apply to '--simulation' on its own". Recommended: not now; `export` and `render` only, as asked.
4. **`cae: render:` and `simulation: render:` nested as in [section 6](#6-configuration), or one `render:` section
   whose types declare `subjects:`?** Recommended: nested. It reads as what it is, and it needs no rule for one type
   having three sets of defaults.
5. **What is a result record's state written in?** glTF with the fields as custom attributes and the steps as morph
   targets, which both of PartCAD's viewers read; or VTU, which every solver here already writes and no viewer here
   reads. Recommended: glTF as the record, `vtu` as a kept file and an export.
6. **Animated glTF before V-DMC?** Recommended: yes ([4.4](#44-two-3d-videos)). The mesh feed is defined with stage 4
   so that V-DMC needs no change to the model when a practical encoder exists.
7. **Where does a machine with no GStreamer encode?** Recommended: a second backend in `video_encode.py`, the FFmpeg
   of the `imageio-ffmpeg` wheel the plugins already use, for the plain case (frames to a file); text, logo and sound
   stay GStreamer's. To be settled before stage 4 moves a simulation's video into the core.
8. **A live feed** - frames while a long run is still going? Recommended: not in this design. A feed is files, fused
   afterwards.
9. **Is `dxf` or `svg` of a sketch an export?** A sketch round-trips through both, which is the test of
   [3.1](#31-the-verbs). Recommended: leave both as render types in stage 1 and decide with stage 2.
10. **Do the CLI's groups follow the Digital Thread's?** `pc cam` is under Design there, and `pc cae` is "Analysis".
    Out of scope; noted because `pc design` is where `cam` would go.

## 14. Appendix: found on the way

Not part of the proposal; each is a line somebody may want fixed.

- `docs/source/config_output.rst` says `pc export` and `pc render` "differ in their defaults". They differ in the
  options they offer and in a log label; no default differs.
- `src/partcad_cli/click/commands/qual/__init__.py`: "`pc qual test` and `pc qual test --simulation` are the older
  spellings of `pc qual test` and `pc qual test --simulation`" - a rename applied to its own history.
- `docs/design/simulation.md`: the plugin key is given as `simulation` (the code reads `path`); the command file as
  `partcad_cli/click/commands/sim.py` and the user chapter as `docs/source/simulation.rst` (neither exists); the
  request, the result and the cache key are listed without `snapshot` and `video`, which the record does not mention
  at all.
- `ide/vscode/src/webview/simulation.ts` names the flag `--validation-simulation`; it is `--qualification-simulation`.
- `docs/source/cli.rst` says a scenario's `params:` sit "under what `-p` says for one run"; `cae.analyze` hands
  `analyze_async` an implementation, an output directory and a scenario, and `-p` assigns the *object's* parameters.
- `pc ide view`'s `_TAB_HELP` has no entry for `cam`.
