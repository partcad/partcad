# Export and render - of a design, an analysis and a simulation: design

This is the design record for how PartCAD writes things out: an object, an analysis of it and a simulation of it, as
files another tool goes on working with (**export**) and as pictures, drawings, videos and coloured models a person
looks at (**render**). It starts from what the code does today, read and run, and ends in one model behind the
commands `pc design export`, `pc design render`, `pc cae export`, `pc cae render`, `pc qual sim export` and
`pc qual sim render` - with `pc render` and `pc export` kept as shims nobody is shown. How to *use* any of it is the
user documentation's job; this file is for whoever changes it.

Status words, as in [`cmf.md`](cmf.md) and [`additive.md`](additive.md): **built** is on `devel`; **decided** was
settled in review and is not built; **proposed** is written here and not agreed yet; **open** is not decided at all.
*Unverified* marks a claim that could not be confirmed from a primary source.
[Section 16](#16-decisions-taken-in-review) lists what the review decided, and
[section 18](#18-open-questions) lists the five questions still open, for the owner. **Approved for implementation**, a
stage of [section 17](#17-roadmap) at a time with a review between stages; all nine stages - the commands to the mesh
feed - are implemented on the branch this record is on.

## Contents

1. [Goal](#1-goal)
2. [What PartCAD does today](#2-what-partcad-does-today)
3. [The model: two verbs, three subjects](#3-the-model-two-verbs-three-subjects)
4. [Frames: how a video is made](#4-frames-how-a-video-is-made)
5. [What a picture carries](#5-what-a-picture-carries)
6. [What is built in](#6-what-is-built-in)
7. [The command line](#7-the-command-line)
8. [Configuration](#8-configuration)
9. [The daemon and the MCP server](#9-the-daemon-and-the-mcp-server)
10. [The Digital Thread](#10-the-digital-thread)
11. [The plugins in the index](#11-the-plugins-in-the-index)
12. [Documentation](#12-documentation)
13. [Compatibility](#13-compatibility)
14. [Prototypes: what was run and measured](#14-prototypes-what-was-run-and-measured)
15. [Specifications](#15-specifications)
16. [Decisions taken in review](#16-decisions-taken-in-review)
17. [Roadmap](#17-roadmap)
18. [Open questions](#18-open-questions)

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
- **A video is frames, fused, while the run is still going.** Whoever knows the state at each moment - PartCAD for an
  object turning, a solver for a mode shape, a simulator for a trajectory - hands over frames as it has them, as 3D
  states or as pictures, and one piece of PartCAD turns them into a file: a picture of one moment, a 2D video, or a 3D
  video (animated glTF; MPEG V-DMC, `.vmesh`). The frames live in the cache and nowhere else.
- **A picture says what it shows.** A picture of an analysis carries its legend, and the legend says whether the
  test passed and whether the material held. A picture of a simulation is the whole run on one sheet: what it was
  for, before, after, and how it ended.
- **A picture says where it came from**: "Rendered by PartCAD", small, under a drawing or in a picture's corner,
  unless asked not to.
- **What the Digital Thread does by default is built in.** A package from the index may add a format or a look; no
  tab needs one to draw what it opens on.
- **One vocabulary of options.** What `--view`, `--section`, `--size` or `-t` mean is said once, and every command and
  every tab of the Digital Thread that draws something takes the ones that apply to it.

Non-goals:

- **No solver, simulator or codec in the wheel.** PartCAD ships the concept and the plumbing; a package supplies the
  program (`output.py` gives the reason for `cae:` and `simulation:`, and it holds for a V-DMC encoder).
- **No change to what a package's `export:` and `render:` sections mean.** Every `partcad.yaml` in the index keeps
  working unchanged; everything here is additive (see [section 13](#13-compatibility)).
- **No cache eviction.** Frames are designed so that a cache may drop the oldest of them
  ([4.3](#43-a-feed-is-live-and-its-frames-live-in-the-cache)); the policy that does so is another project.

## 2. What PartCAD does today

Read from the tree at 0.10.45 and, where it says *run*, run on a checkout
([section 14](#14-prototypes-what-was-run-and-measured)). The eight simulation and CAE plugins and the three drawing
packages were read at the revisions the index pins.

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

- The format is the implementation's ("PartCAD does not convert it"). In practice it is a binary glTF of points,
  triangles and a **colour per point**: five of the six solver packages write it with
  `wrappers/cae_support.write_glb`, and CalculiX - the default for FEA - with a writer of its own that makes the same
  file. The scalar the colours stand for, its range and its unit are not in the file. There is no legend.
- So one run is one field, which the solver package chose, at one range: the run's own, or the allowable stress where
  the package's `scale_to_allowable` says so - a parameter of the solver, so the range of the picture is part of the
  run's cache key. Another field, a deformed shape or a legend is not to be had at all.
- Nothing native comes out. Every solver package works in a temporary directory and deletes it: the deck, the mesh,
  the log and the solver's own results are gone by the time the model is written. Exactly one path is tracked, cached
  and returned.
- What a run measured - a peak stress, a frequency - leaves as an English sentence in a warning. A finding's `where`
  is a label ("peak von Mises stress"), not a place. The material's numbers reach the solver; its name does not.
- There is no picture, no video and no report of a result from the command line. The only pixels of a 3D result are a
  screenshot of a running IDE (`pc ide state`).
- No steps: `modes: 6` is asked of a modal analysis, every frequency is computed, and one file comes back with the
  first mode drawn. Nothing computes more than one load step or time step.

### 2.4 Simulation: two pictures and a video, drawn by the plugin

`pc qual test --simulation` (`qual.simulate`) exports the scene in the plugin's `format:`, runs the plugin, and
collects `before` and `after` - state dictionaries in the plugin's vocabulary.

- Every run is also **asked for two PNGs** (before, after) and **a WebM** (VP9, 25 frames per simulated second, the
  whole run). Both plugins draw them with `snapshot_raster.py`, a numpy rasteriser that is the same file in the two
  repositories ("kept identical rather than shared"), and encode the video with the FFmpeg of the `imageio-ffmpeg`
  wheel. MuJoCo draws its compiled geometry; Gazebo draws the SDF it reads back.
- The viewpoint is the scene's `render: png:` viewport; the size is `simulation.videoResolution` in the *user's*
  configuration. Both are **in the cache key of the run** (`simulation._artifact_hash`), so a picture from the other
  side, or a video at another size, **runs the physics again**. The IDE's viewpoint buttons on the Simulation tab do
  exactly that.
- `--before`, `--after` and `--video` save one simulation's states and video. There is no time range, no frame rate,
  no snapshot at a time, no other container, and no camera option on the command line.
- The file the simulator actually ran is not to be had. `pc export -t sim-mujoco:mjcf` writes a *different* file
  (every body welded unless told otherwise), and what is left in the run directory is not quite it either: Gazebo
  rewrites `scene.world` in place for gravity and step size and runs a temporary copy with sensors added, which it
  deletes; MuJoCo overrides the time step, the gravity and the starting state in memory.
- A trajectory exists, and is thrown away. While a video is recorded both plugins note where everything is every
  1/25 s (`Film.watch`), and `samples: N` reports the whole state at N instants. Gazebo's poses are PartCAD's named
  bodies already; MuJoCo's are its geometry, joined to PartCAD's names by the sidecar the exporter writes. The core
  reads none of it.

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
whatever plots its logs. An export takes no viewpoint, no size and no colour map, because nobody is looking - a
projection is drawn from somewhere all the same, and from where its object declares (below, and review P9).

**Render** writes **a view of the subject for a person**: somebody chose where to look from, at which moment, in which
colours. The test: it takes view options. A render may well be a 3D file - a result drawn as a coloured model, a run
as a video one can walk around - because what makes it a render is that it carries a *presentation*, not that it is
flat. It may be a 2D CAD file too: a drawing is a view of a solid.

This is the promise `export:` and `render:` already make in a package's configuration. What is new is that the
commands hold to it, and that it is said of analyses and simulations too.

**A type can be both** (decided). `svg` and `dxf` are two types under one name each:

- as an **export** they keep every layer and all the metadata: the projection's layers (`render_svg.py` draws the
  visible edges of each colour, the annotations, the ports, the interfaces and the callouts on layers of their own
  already), what a picture leaves out for not being seen (the hidden edges among it), a sketch's own layers as they
  were read (`sketch_factory_dxf.py` reads them), and what the object is - its name, package, parameters, units and
  scale - so that the file read back is the object it was;
- as a **render** they are flattened and stripped to what is seen: one layer, nothing hidden, nothing that is not
  visual, and the credit line ([5.3](#53-rendered-by-partcad)).

Under a verb neither falls back to the other, and the command says which is meant. With no verb the two shims part
(decided by the owner on 2026-12-15, [decision 26](#16-decisions-taken-in-review), which replaces "the shims keep
today's answer for both commands"). `pc render` keeps today's answer: the render, configured as it was - a package's
`export:` and `render:` entries for the type layered together, `render:` last - so that what a package wrote under
`export: svg:` before the type was both still tunes what it draws. `pc export` writes the **export**, whatever the
type: an `svg` or a `dxf` is what `pc design export` writes - every layer, the hidden edges, what the object is, the
exact projection - and nothing it writes carries the credit line, a picture included (it still writes
`pc export -t png`, being lax about `-t`, and writes it without the line). What crosses from the old reading is where
each file goes and which objects are written: a package's `prefix` and `output_dir` under `export:` or `render:`,
layered as they were, and its `exclude`. Nothing else of a `render:` section does - not `flatten`, not `credit`, not
the fit to a page - but for one thing, **open for the owner** (review P9, listed in the pull request): the viewpoint
the object declares there. The export of a projection takes the object's `viewport_origin`, `viewport_up` and `view`
from its `render:` section when no `export:` layer of its own says one, as a whole and over the built-in export's
default (the DXF's top view): `pc export -t svg :box` under `render: svg: viewport_origin: [0, 0, 100]` is the top
view at `pics/box.svg`, as on devel (`Shape._render_viewpoint`, `output.VIEWPOINT_KEYS`); before this, the branch drew
it from the default corner. Line weights, precision, the page and the credit stay the render's alone. The daemon's `export.part`, `export.assembly` and `export.scene` (the IDE Explorer's "Export to
SVG") answer the same way.

So **`pc export -t dxf` of a 3D part now carries its hidden edges on a `Hidden` layer of their own** - at f77899a only
the visible ones were written - and says what the object is in its `PARTCAD_*` header properties; `pc export -t svg`
is the drawing as data in the same way, at the object's size, with its `<metadata>`.

Built with stage 4: `as_export` on `Shape.render_async`, `Project.render_async` and `Context.render_async`, and on
`render.objects`, which `pc export` sends and the three legacy methods pass. Each type is asked for in
`output.data_verb`'s verb - the export for a type that is both, the one section it is in for any other - with
`credit: false` on top of whatever the configuration or the caller said; `Shape.output_getopts(placed_as_before=)`
then puts the file where the layered reading puts it. A request with `as_export` and `verb: render` is refused as
asking for both.

Built in stage 2: `output.BOTH` names the two; `//builtin/render` declares the renders (`flatten: true`) and,
under an `export:` section of its own, the exports (`flatten: false`) - the same scripts, whose package's
declaration is what says what they need, and `//builtin/export` left as the 3D and CAD formats'.
`section_of`, `type_section` and `fixed_section` take the verb, and with none it is the render;
`config_sections(section, name, verb, package)` reads a type that is both from the verb's own section only when
there is a verb, and with none layers a package's two sections as above (the built-in package is read in its one
section either way). The export draws a `Hidden`
layer (dashed, grey) and says what the object is in an SVG `<metadata>` and a DXF's `PARTCAD_*` header
properties; the DXF reader records which layer each edge of a sketch came from (`edge_layers`, on
`line_weights`' edge signatures), the core moves it with the shape as it moves the weights, and the export
writes each edge on its layer again - specification 4. A render is flattened to one layer (`Drawing`, `0`),
each line still in its colour, weight and dashes. `pc adhoc convert` of a sketch asks for the export.

An export is drawn with the **exact** projection by implication, as the DXF render is (`output.implied_projection`):
it is read back as geometry, and a circle has to come back a circle. That is not `reproducible`, which keeps its one
meaning and its default (`false`) on an export as everywhere - the same bytes every time, the numbers rounded and a
DXF's clock and GUIDs fixed - and is not declared by either export (corrected in the review of the stage-2 fixes: the
first fix declared `reproducible: true` on both, which bought the projection by fixing the DXF's header).

### 3.2 The subjects, and what each leaves behind

| Subject | Named by | Produced by | What the run leaves (cached) |
|---|---|---|---|
| **design** | an object | its part, assembly, scene or sketch type | the **shape** (built) |
| **analysis** | an object, an analysis, a scenario | a `cae:` implementation | a **result record** (kept files built in stage 3; fields, steps and limits in stage 6) |
| **simulation** | an object, a `qual: sim:` entry | a `simulation:` plugin | a **run record** (kept files built in stage 3; the feed in stage 5) |

A **record** is a directory and a manifest, cached under the producer's key and nothing else. Simulation has most of
one already: the whole run directory is cached with the result. An analysis caches one file; it is to cache a
directory the same way, through the same `cache_artifacts` code. A record holds:

- **kept files** - what the producer wrote in its own tool's formats, by type: the deck, the mesh, the raw results;
  the scene as simulated and its meshes. These are what an **export** hands out, as they are.
- **the state** - for an analysis, the mesh and its **fields** (values, not colours: name, unit, range, per point or
  per cell), the **limits** they are judged against and the findings; for a simulation, `before` and `after`.
- **where its feed is** ([section 4](#4-frames-how-a-video-is-made)) when the state changes over time: the steps of
  an analysis, the trajectory of a simulation. The frames themselves are not in the record.

A producer that leaves less is still served: today's coloured GLB is a record with one pre-coloured field and no
steps, and today's `video.webm` is a feed of pictures ([4.2](#42-feeds)).

Built in stage 3 (part A): an analysis's record is a directory under the internal state directory, one per object,
analysis, scenario, implementation and package path (`partcad.records.analysis_directory`), emptied before each run
and named to the implementation in the request (`record`). A run that starts while another run of the scenario is
still being read has a directory of its own beside it, removed once it has been read (`partcad.records.own`). A
simulation's run directory is taken the same way; one whose paths `pc qual test --simulation` printed is removed by the
next run instead, since somebody opens them after the command has ended. The implementation keeps files in it by type through the record writer (`wrappers/record.py`, also `cae_support.Record`),
which copies a file or a directory in and writes the manifest (`record.json`: `{"version": 1, "kept": {type: [relative
path, ...]}}`, with room for the fields, steps and limits of stage 6, built: see below). PartCAD copies the model into
the record as `partcad-model<ext>` and stores the directory whole through `cache_artifacts` (`directory=`), so a hit
brings back the record and the model goes back where it is asked for - the model is in the record because a restore
refuses a file outside the directory it restores. An implementation from before records writes no manifest, and its
record is the model alone. A simulation's run directory was already cached whole; `wrapper_simulate` now names it to
the plugin as `record` too, and the plugin keeps files in it the same way. In a container the record is mounted
(`input_dirs`, `output_dirs`); a sandbox that is sent files carries it behind `--request-paths` and gets it back
through `request_paths.written`.

Built in stage 6: **the result record.** `Record.result(points, triangles, cells, corners)` (`wrappers/record.py`)
takes what a run worked out as values, and `write` writes it as `result.glb` beside the manifest, which names it
under `result` (the manifest's `version` stays 1: the key is new, and a reader from before it ignores it). It is a
binary glTF of the surface - points in metres, Y up as glTF is, turned from the part's Z up as PartCAD's exporter
turns everything - with no colours, and under `extras.partcad.result` of its one primitive: `version`, `fields`
(each `name`, `quantity`, `unit`, `kind` - `scalar`, `vector` or `tensor` - `location` - `point` or `face` -
`components`, and `steps`, each step's values an accessor of their own, vectors and tensors turned into glTF's
frame), `steps` (`step`, and a `time`, or a `mode` and its `frequency`), `limits` (`field` - one the result holds -
or `"of": "run"` for a limit of the run as a whole, its first natural frequency or its flow rate, which then says
what it is of in its `quantity`; `unit`, `threshold`, `peak`, `bound` - `upper` for a ceiling, which it is unless it
says otherwise, or `lower` for a floor -, `held`, `name`, `at` in the part's millimetres, and `where` in words where
its peak is not on what is drawn, "inside the flow"), `default` (`field`, `range`), and `cells` and
`corners` where it keeps its volume. Every value is finite, a name is `[A-Za-z][A-Za-z0-9_]{0,63}`, a text is a
short printable line, and the counts are bounded: the writer refuses anything else where it is put, naming it, and
PartCAD's reader (`wrappers/cae_result.py`) holds a result written by anybody to the same, leaving out what is not
and saying so, and refusing a file larger than `resultMaxSize` (`PC_RESULT_MAX_SIZE`, 1 GB unless set: a run of a
million points and ten steps; the writer is handed the same number with its request) or with no field it can draw,
or a surface with no triangle that has an area to draw on - which the writer refuses too, so that what it takes is
drawn (review K3). A result over that size **does not cost the run**: the writer leaves it out and says so in the
manifest (`result_omitted`, its size and the limit), the record is stored with its findings and what it kept, and
`pc cae <analysis>` reports them and says once, with the size, the limit and the setting, that there is no model of
it to hand back (review K2). Every array is read from the file's own bytes, inside the buffer view its accessor
names, checked to lie there before anything is allocated (`cae_section.read_accessor`) - a stride by slices, and a
stride on the view of indices refused, which glTF forbids - and each array once however many accessors alias it
(review K1). **The daemon reads no array of a result** (review K1): it copies the record's `result.glb` by
descriptor into a staging directory (`records.result_copy`), and a drawing process reads it there
(`//builtin/render/result_prepare.py`, `cae.prepare_result_async`) - colouring the model of `pc cae <analysis>`, a
picture's model, a video's plan, a VTU, or only checking it - as the renderer that draws a picture or a video
does. Both are held to stated bounds (`wrappers/draw_bound.py`): what the process may hold (`drawMaxMemory`,
`PC_DRAW_MAX_MEMORY`, 4 GB, over what it held as it was given its bounds - review R4 of the N re-check: counting all
it held refused a result of four points under 200 MB - and held as its address space where Linux has one), the triangles a section or a
deformation may make (`drawMaxTriangles`, 20 million), the bytes it may write (`drawMaxSize`, 1 GB, a VTU's estimate
asked before a byte is written) and the layers a picture may draw over its pixels on average (`drawMaxOverdraw`, 64: the samples drawn against 64 times
the frame's pixels, not a count kept for each pixel). Past any
of them is one sentence naming the bound and its setting, said as soon as it is known, and a result over 8 MB is
worked on inside a timeout window (10 s a megabyte, at least 600 s). A section is held to them from the counts its
model's header says before any of it is cut (`cae_section.cut_counts`, `held_to_bounds`: what the cutter holds, at
the bytes a point, a triangle and a cell corner it was measured to hold), and a cut of a million triangles and cells
or more says what it cuts and waits in a window of its own (`cae._cut_watched`, read from what the drawing process
writes beside its file, as a video's progress is) - review R3 of the N re-check: a section through the every-stop
file was 57 s of silence, 46 of them its cut, holding 3 GB, before the picture of it was refused. `test_result_daemon_memory.py` holds the daemon
to its idle size, within 48 MB, over three files crafted against it, and within 32 MB of what it held cold, as it
started (review R2 of the N re-check: against the warm baseline alone, the file cache's growth hid inside the bound).
An entry of the file cache is packed into a temporary file in the cache's own directory and copied into its tier a
megabyte at a time (`cache_artifacts._pack`, `Cache.write_file_async`), and put back from the entry's file, read a
piece at a time (`Cache.open_data_async`); a remote tier is still handed bytes, its protocol being bytes. The entry
limit (`cacheFilesMaxEntrySize`, 50 MB) is on what is stored: an answer whose files are larger is packed to see
whether it fits, a single file as a record (an 85 MB `glb` of half a million points packs to 29.5 MB, and is put back
rather than drawn again), and one whose files are more than `cache_artifacts.UNPACKED_MULTIPLE` (8) times the limit
is refused from their sizes before a byte is read (review E3 of the N re-check). The multiple is from what the
entries of real runs packed from on a working machine: 1.0 times smaller (a video, a picture) to 7.2 (an export),
a 44 MB result's record 5.9, CalculiX's `.frd` 3. Before,
each went through a buffer of up to the entry's size, copied once more to be handed on, and was read back whole: over
a cached run of half a million points that compress badly the daemon grew from 91 MB cold to 221 MB in seven
requests (`fea`, `png` three times, `glb` twice, `fea` again). Measured again from cold (2026-12-18, by
`tests/partcad_service_json_rpc/result_memory_child.py`, the daemon at 91 MB as it started): that cached run ends at
103 MB, 12 MB over; a cached honest million triangles, asked `fea`, inline, `png` twice, `glb`, `webm`, `fea` and
`png` again, at 104 MB; and, the cache off, each of `fea`, `vtu`, `png`, inline, a section and `png --section` over
the every-stop file (16 MB), the aliased and the strided files and an honest 500 thousand, within 3 MB of cold. Before review N1, inline and `--section` grew it by a further 59 to 447 MB. The drawing is the drawing
process's: 268 MB to 1.9 GB for the largest child, under `drawMaxMemory`. Whatever its metadata says, reading it is a
result or one `ResultError` naming the record, and a scenario whose result cannot be read is drawn from the model its
implementation wrote beside it, or fails alone - as does one whose drawing raised anything at all (review of stage
6, Y1, Y2, Y8; review K3). **Whether a limit held is worked
out, never believed**: from its peak, threshold and bound by `record.limit_held`, the one rule the verdicts of
`cae_support` judge with too - by the writer, which refuses a `held` of its caller's that disagrees or is not a bool,
and again by the reader. A limit whose `held` disagrees, whose peak is under the highest value of the field it is on
(a ceiling's) or over its lowest (a floor's) by more than float32's rounding (`record.PEAK_TOLERANCE`), or whose unit
is not its field's, contradicts itself: the writer refuses it, and the reader leaves it out and the legend says so in
a warning row ("the record's limit on 'von_mises' contradicts itself: ..."), never drawing it as held. A peak past
the field's extremes is legal - it is where nothing drawn is (review Y3). **PartCAD colours it**
(`cae_result.coloured`): the model an analysis hands back, where its implementation wrote none, is the default field
over the default range (`Shape._model_from_result`), so `cae.analyze`, the Analysis tabs and a qualification's
pictures read a coloured GLB as they did; and `pc cae render` colours it again in the daemon for the field, range,
step and deformation asked (`operations._result_drawn`) - a limit of the run in a row of its own, and a peak beyond
the extremes of what is drawn (a flow's over every cell, drawn on its boundary; a node inside the part) said to be
where it is, "not on what is drawn" - a vector by its magnitude and a tensor by its von Mises
equivalent, a face field flat per triangle, the triangles cut at the ramp's stops as before. The coloured model says
under `extras.partcad.field` what it is of - `field`, `quantity`, `unit`, `range` (`auto`, `allowable`, `given`),
`limit`, `step`, `deformation` - so the picture's bar has its numbers and unit at its ends and the limit marked
across it, and the legend says the scale, the step or mode and the deformation in rows of their own. A video is
drawn in the renderer frame by frame from the result itself (`render_result._video`), planned as the daemon plans it
for the legend it composes (`cae_result.video_plan`, whose scale is `cae_result.scale_of`'s, as a picture's is), so
that a video and a picture of the same field, range and step carry the same rows (review Y4): a mode swings (its shape moved
by `deformation x sin(phase)`, its field `|sin(phase)|` of the mode's, one scale for the whole swing; with no
`--deformation`, a factor that moves the largest displacement a tenth of the part's size, said in the legend), a
field of several steps plays them on one scale, of every step, and one step turns once about the vertical. `pc cae export -t vtu`
writes every field at every step as an ASCII VTK grid where the solver keeps no `vtu` of its own - its points in
millimetres, the unit a displacement is in (they were in metres, and ParaView's Warp By Vector moved the part a
thousandth of what it moved: review of stage 6, L4), and in the grid's FieldData the points' length unit, each
field's quantity and unit, and each step's number, time, mode and frequency (`cae_result._vtu_field_data`; read back
by VTK 9.7 as written). A record with a
coloured model and no result is drawn as stage 4 drew it. `scale_to_allowable` is taken out of the request before
the key is worked out, said once per package, and a package that still passes it gets its default model up to the
allowable (and a key of its own for that, `model_range`) - **only for an implementation that says it hands back its
result as values**, `result: values` on its `cae:` file type (`output.RESULT_DECLARED_KEY`, read from the implementing
package's own declaration as `keeps:` and `reads:` are, by `cae.writes_result`; the six solver packages say it). The
review of stage 6 found it taken out of every request (Y5): CalculiX at 9a137ad, which colours its own model by
the parameter, coloured 0..58 MPa instead of the 0..157 it was asked for. One that does not say it is handed the
parameter as it always was, and its key is the one it had. The run's answer says the range it asked for
(`cae.MODEL_RANGE_KEY`), and `pc cae render` draws a result over it unless `--range` says otherwise
(`operations._result_asked`, which also gives a render type's own `range:` - read by a video's renderer, which reads
the type's parameters, and not by the picture coloured in the daemon until then - to the picture as to the video).

What this cost, said plainly (the review of part A found it said otherwise): **every analysis's and every
simulation's cache key moved once**, with this stage. Nothing the user writes went into a key - `keeps:` is in none,
and a run with no `-I` hands its implementation the request it handed before - but the record writer is one of the
wrappers each such key covers (`source_key.wrappers_key`), and `wrapper_simulate` raised its version (1 to 2, which
said the same thing a second time), so the first run of each after upgrading is a run, not a read.
`cache_artifacts.VERSION` stays 1 although an analysis's entry changed layout (`files/model` to
`directory/partcad-model<ext>`): safe only because of that move, and said where the version is. And `record.py` is
importable only from this release on: a solver package that keeps files raises its `partcad:` floor to it
([11.5](#115-the-order-they-move-in)); one that does not import it goes on working with any release.

And again with stage 6, said as plainly (the review of stage 6 found it unsaid, L11): **every analysis's, every
simulation's and every design export's and render's cache key moved once more.** Each covers the digest of PartCAD's
wrappers directory (`source_key.wrappers_key`: an analysis's and a simulation's run key, and every wrapper's
answer, `cache_artifacts` - which is every `pc design export` and `pc design render`), and stage 6 added to it and
changed it (`record.py`'s result, `cae_result.py`, `cae_section.py`, `cae_support.py`, `feed.py`), as the review
fixes of stage 6 changed it again. Nothing the user writes went into a key; the first run of each after upgrading is
a run, not a read, and the caches' versions stay where they were, for the same reason as at stage 3.

Hardened in the review of part A: everything PartCAD reads or writes in a record after its implementation ran
goes through no link and opens only a regular file (`records.open_kept`, `records.put`); the manifest is read
strictly and a malformed one keeps nothing, said once; a record too large for a cache entry keeps the model and the
manifest in it and says so, and an export of a kept type then runs again; the record writer refuses two sources
under one name and copies a directory without its links or anything not a file or a directory.

### 3.3 The matrix

| | **export** - for the next tool | **render** - for a person |
|---|---|---|
| **design** | `step`, `brep`, `iges`, `stl`, `3mf`, `obj`, `gltf`, `threejs`, `urdf`, and a package's own (`sim-mujoco:mjcf`) - **built**; `svg` and `dxf` with their layers - **decided** | `svg`, `png`, `jpeg`, `dxf`, ten video types, `readme`, `pdf`/`html` - **built**; the drawing - **decided** ([6.1](#61-the-drawing)) |
| **analysis** | the solver's deck, mesh and results (`inp`, `msh`, `med`, `frd`, `vtu`, a case directory) - **built** (stage 3: `pc cae export`, of what an implementation declares in `keeps:`); converted data: `vtu` - **built** (stage 6: written by PartCAD from the result where the solver keeps none); `csv` of a result - decided | a picture with its legend, its colour bar's numbers and the limit marked; a video (a turn, the steps, a mode oscillating); coloured 3D geometry (`glb`) - **built** (stage 6, from the result's values); `3mf`, `step` - decided |
| **simulation** | the model as simulated (`mjcf`, `world`) and a state (`yaml`, `json`) at `before` or `after` - **built** (stage 3: `pc qual sim export`, a kept type as the plugin declares it in `keeps:`); the trajectory: `csv` - **built** (stage 6: written by PartCAD from a fed run's frames, `//builtin/render`'s `simulation: export: csv`, holding only the bodies PartCAD named in the run's scene - `kinematics.bodies` of its tree, by which the picture of the run draws them too - so that a name a plugin's frame gives besides, `=1+1` or `@SUM(A1)`, which a spreadsheet reads as a formula, is refused by name and written nowhere: review of stage 6, L3. It is refused where the scene's tree is decoded, in the sandbox that writes the file: the daemon holds a feed to the plugin's own manifest, and holds the scene only as wrapped geometry); `json` - decided | the run on one sheet; a picture at a time; a video of a time range; a 3D video (`glb`, `vmesh`) - **two PNGs and one WebM today** |

### 3.4 A render never runs the producer again

The producer's cache key holds nothing about how its result is looked at. Renders are cached on their own, under the
record's key plus the file type and its resolved options - which is how every export and render of a design is cached
already (#848). Three things follow:

- A picture from elsewhere, another range, another five seconds: drawn, not re-run.
- `pc qual test` and `pc cae fea` used as gates draw nothing at all. Today a video is drawn "last, inside what is left
  of the run's budget"; here it is drawn when somebody asks for it.
- `simulation.videoResolution` stops being a reason to run physics; it becomes the default `size` of a render.

The one way a render comes to run the producer is the way any cache does: what it needs is no longer there.

Built in stage 4, for the renders of what there is: `pc cae render` and `pc qual sim render` draw from the run's
record (`partcad.record_render`). `render:` and `export:` are reserved under an analysis section, its scenarios, a
`cae:` and a `simulation:` section and a `qual: sim:` entry, and none of them reaches the key of the part
(`shape._without_record_renders`, which leaves every configuration without them as it was), of the analysis or of
the simulation (`Implementation.keyed_config`). A render is cached on its own, under the digest of the files it is
drawn from - which stands for the record's key: the same bytes solved again are the same picture - its file type
and its resolved fields (`record_render.render_key`).

Corrected in the review of stage 4: the object's own `render:` and `export:` blocks were still in the key of the
shape - `shape._NON_GEOMETRIC_CONFIG_KEYS` named neither - so adding `render: png: {size: 170x100}` to a part,
changing it, or giving it a camera ran its analysis again (a real CalculiX behind a counter, each time), and
`cae: {render: ...}` written alone on the part ran it once, an empty `cae:` taking the section's place in the key.
Both blocks are in that list now, and a section that said nothing but how its results are drawn is left out of the
key whole. What PartCAD keeps under the shape's key and draws with them keys on them itself: a thumbnail on the
object's `render:` (`thumbnail.cache_key`), and a qualification plugin's verdict on the export it is handed
(`PluginQualification.cache_key_suffix`, the export's resolved options). **Keys that move once** with that change:
the shape key of every object that declares a `render:` or an `export:` block, or an analysis or `cae:` section with
only `render:`/`export:` in it - and with it every key built on it: the object's analyses and simulations, every
assembly and scene holding it and their simulations, and the pictures and exports of all of them; a thumbnail of
an object that declares a `render:` block; and the verdict of every qualification plugin that declares a `format:`.
An object that declares none of those keeps every key it had.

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
and are not part of this project.

### 4.2 Feeds

A **feed** is what a producer hands over so that frames can be made of it, in one of three kinds:

- **poses** - a time, and for each named body a position and an orientation. The compact case: PartCAD wrote the
  scene the simulator ran, so it holds the geometry already and needs only where things are. This is the plugins'
  `samples` and `parts` vocabulary made a core contract, sampled at the feed's own rate.
- **mesh** - a time, and the points (with, optionally, a value or a colour per point), the triangles said once or per
  frame. For what deforms: a soft body, a transient result, a free surface.
- **raster** - a time, and a picture, from a viewpoint and at a size fixed when the run was asked for. For an engine
  whose own look is the point (a camera in the loop), and for every plugin there is today: **a finished video file is
  accepted as a raster feed**, decoded by `video_encode.decode_frames`, which exists to append to videos.

The first two are 3D frames: any camera, any size, any range of time, afterwards. The third is what it is.

**Built in stage 9: the mesh kind** (`feed: mesh`, `partcad_utils.feed.MESH`, with `src/partcad/wrappers/feed.py`
the byte-identical copy a test holds to it). A frame is one file, `frame-NNNNNNNN.mesh`: eight magic bytes, the length
of a JSON header (4 to 4,096 bytes, a multiple of four), the header - its number, its time, and how many points and
triangles it holds and whether it carries values or colours - and then its arrays, little-endian: the points as
`float32` millimetres, a `float32` value or an RGBA byte colour per point, and `uint32` triangles, said with frame 0
and with any frame whose connectivity changes (a frame that says none has the last ones said). The manifest names
the value (`{"name", "unit"}`). `Producer.mesh_frame` writes it whole under its number, as `Producer.frame` writes a
pose. Bounds, said by name and held before anything past the header is looked at: 16,777,216 points
(`MAX_POINTS`), 33,554,432 triangles (`MAX_TRIANGLES`), a gibibyte a frame (`MAX_MESH_FRAME_BYTES`), a time no
further from nought than a billion seconds (`MAX_TIME`, either kind of feed - review V5 of stage 9: past what a
glTF's 32-bit times hold, a frame is no frame PartCAD can draw, and is refused with the frames after it kept), and a
file whose length is not what its counts say. A frame valid by its header can still draw nothing - every point at
one place - and the drawing refuses it, naming it ("frame N of the run has no extent: nothing of it can be drawn",
review V7). What a run's frames may take in the cache is said in 4.3. Each kind of refusal is said once, the first
of them and how many more there were like it (review V6). Review V9: a frame refused by its header is said refused -
never counted among those the cache could not store - and the run says, when it ends, which frames were refused;
review W1 took the rest back: a refused frame is left out, for both kinds, and a video or a glTF of the run is drawn
from the frames it kept - the run's summary keeps their numbers (`"refused"`, as ranges), so that the cache is never
asked for one it never had (it was, and the plugin ran again and the run was still refused, "the file cache does
not hold them"), and the spool a drawing reads marks each with an empty file under its name, which only PartCAD
writes there, where a drawing holds the picture before it (`run_poses.REFUSED`, `MeshFrames.refused`); a picture of
the refused frame itself is refused in one sentence, and a frame whose triangles a refused frame said is refused
too, until a frame says its triangles again; what was said of the feed travels with every render's answer;
a refusal of triangles names the frame that said them; a spool swapped for a
link mid-run is said, and what the run left beside it in the spools' directory is removed when it ends; a header
is read as its magic, its length, then that many bytes (`feed.read_mesh_header`); and `output.formats` loads a
declared dependency that is a folder on this machine, and names in `not_loaded` one it would have to fetch. The real producer that would feed one is not in the index: MuJoCo and
Gazebo move rigid bodies. MuJoCo's deformable bodies (`flexcomp`, their points in `mjData.flexvert_xpos` each
step) are the nearest, for its plugin to hand over where a model has one; a soft-body engine (SOFA) would be a
plugin of its own. Nothing was changed in either plugin's repository; the feed is tested with a stub plugin of the
tests' own, a plate bending over fifty frames with its deflection a value per point (`tests/partcad/unit/mesh_plate.py`).

### 4.3 A feed is live, and its frames live in the cache

Both decided in review.

**Live.** A producer hands over each frame as it has it, not all of them when it is done.

- The fuser of a video that was asked for runs beside the producer and encodes each frame as it lands.
  `video_encode.Pipeline.run` takes an iterator of frames already; nothing in it waits for the last one.
- A client that asked for the live feed is told of each frame on the notification stream of the request that is
  running - the daemon serves one request about a context at a time, so there is no second request to ask on. A poses frame is in the
  event itself; a mesh or a raster frame is an attachment (`framing` carries attachments on any message; no
  notification uses them yet). An older client passes the events over, as it does a timeout window.
- A run that fails or times out halfway leaves the video of the first half, which is the run somebody most wants to
  watch.

**In the cache only.** Each frame is one entry of the artifact cache, under the run's key and its number - what
`cache_artifacts.store_entries_async` does today for the tessellation of each shape of a tree. A frame is never a
file in an output directory, in a package or in a record.

- So a video that was asked for can come to fill most of a disk by itself, while the cache keeps the latest frames
  and lets go of older ones as it runs out of room. **That eviction is not built and is not part of this project.**
  What this project owes it is that frames are separate, ordered entries nothing else refers to, so that a cache which
  drops them breaks nothing.
- **So the frames of one run are bounded only by frames x a frame's bound:** `simulation.maxFrames` frames (90,000
  by default) of at most a gibibyte each for a mesh feed (`MAX_MESH_FRAME_BYTES`, 4.2) - some 88 TiB for one run,
  which no machine holds; what is kept is what the cache's own limits keep (`cacheFilesMaxEntrySize`, the files tier's
  room). That is the owner's call, and evicting a run's frames is the project above, not this one (review V7 of
  stage 9).
- A render that needs a frame the cache no longer holds is a cache miss like any other.
- **Except what somebody asked for.** The pictures the Simulation tab opens on, and any picture a person or a tab
  asks for by its time, are outputs: rendered, written where they were asked for, and cached as renders. The first
  and the last state of a run are in its record - they are `before` and `after` - so those two pictures never depend
  on what the cache still holds of the feed.

**How a frame gets from a sandbox to the cache** (proposed). Today the daemon reads what a sandbox wrote when its
process ends, and a container hands its files back when its command returns; neither is live. Both ways a file
reaches PartCAD have to work, as for every other caller of `partcad_utils.containers`:

- *mount*: the request names a spool directory inside the cache directory; the producer writes each frame there
  under its number, atomically; the daemon watches the spool while the wrapper runs, makes each file a cache entry and
  removes it.
- *upload*: `container_service` gains one method, `collect` - asked while `execute` is still running, which a
  threaded HTTP server can answer - that returns the files that appeared under a directory since it was last asked,
  and removes them there.

A new `partcad_utils.feed` holds what the two ends agree on - the spool's layout, the manifest, the events - for the
reason `timeouts` and `staging` are there.

**Built in stage 5**, both ways as proposed:

- *Spool and collect.* The spool is a directory under the state directory's `cache/feeds/`, named in the request
  (`feed_spool`), held open through no link and emptied as it is read (`partcad.feeds`). `container_service`
  (protocol 6) answers `collect` while `execute` runs, with the bytes of each new file, and removes what it hands
  over; `remote_sandbox` and `partcad-service-remote-docker` forward it. A plugin writes with `feed.Producer` (the
  sandbox's byte-identical copy of `partcad_utils.feed`): a manifest first - the bodies, what the exporter added,
  the step, the gravity, the length - then `frame-%08d.json`, each written whole and renamed.
- *Frames in the cache.* Each frame is an entry of the artifact cache under the run's key and its number; the first
  and the last state stay in the record. A render that misses a frame runs the simulation again, as any miss does.
- *Events.* `live: true` on `qual.sim.render` asks for `feed_start` (the manifest), `feed_frame` (its number, its
  time and its poses, in the event), `feed_video` (a piece of the growing file, at most 256 KiB, at its offset) and
  `feed_end` (how many frames, the error of a run that failed or was stopped, and - last of all, where a video was
  drawn beside the run - its name and `video_size`), as `log` notifications marked the way the
  timeout window's markers are, so an older client passes them over. A run served from the cache tells a live
  client nothing: there is no run to watch.
- *The fuser beside the producer*, where the renderer shares this machine's files (`record_render.fuses_live`): VP8
  and VP9 are encoded with no frames held back and written to an unbuffered file (`video_encode`'s `live`), so the
  file grows as the run goes and is sent to the client as it grows. A run that fails, times out or is cancelled
  leaves the video of what ran, and its error says how long that is. A request that is cancelled - by its client, or
  because the client went away - stops the run where it waits (`interruption.interruptible`: the plugin's process
  tree is killed, and in a sandbox sent its files the container's service `stop`s the command by its id), and the
  renderer, told the run is over, is given `feed.CLOSE_SECONDS` to draw what landed and close the file before it is
  stopped too (review of stage 5, V3). **Whoever stopped it waits for it** (review G2 of the D re-check): `pc`
  printed "Aborted." 0.1 s after a real SIGINT and left with a file of 16 frames, no Duration and no Cues, while the
  daemon went on closing the video for nobody - and the next request, of any client, was answered 31.1 s after `pc`
  had gone. Now a first Ctrl-C of `pc qual sim render` sends `$/cancelRequest`, says the video of what ran is being
  closed, and goes on reading until the answer, writing the pieces that arrive (`Client.call`'s `closing`, asked of
  `Growing.closing`). A second Ctrl-C leaves at once and sends `$/cancelRequest` again with `"now": true`; the daemon
  then *abandons* the request (`interruption.Scope.abandon`): every step given a grace to close is cancelled where it
  is, and `run_render._closing` stops waiting for the renderer. A client that has gone - killed, its connection
  closed - is abandoned the same way (`Requests.cancel_all`), since nobody is left to keep the file. **The client's
  copy is the file**: the muxer goes back over what it wrote (a
  cluster's size, the header and the index once the file is closed), so once the renderer is over every piece sent
  that the closed file no longer holds is sent again at its offset (`run_render._Pieces.settle`), the rest is read
  to the end, and `feed_end` comes after all of it: when it arrives, what grew on the client is the renderer's file
  byte for byte, cut to `video_size` - whether the run finished, failed, or was stopped halfway. **Only the file first
  found grows** (review E1 of the N re-check): the stream is put in place of by the same file closed
  (`matroska_finish`, which writes another file and renames it over), and that one holds its cue points past where
  the stream ended. Reread by path as it grew, they reached a client as growth before any piece said the file was
  being written again, and the editor's player, appending what came as a stream, found cue points inside a cluster of
  unknown size and stopped. So `_tail` reads growth only from the file - device and inode - it first found, `tail`
  says which file it read (`file`) for `_tail_remote` to do the same, and what the closed file holds past the stream
  comes after what it went back over. A service that does not say is read as before. While it grows, a
  Matroska or WebM cluster is closed once it holds `video_encode.LIVE_CLUSTER_MS` of video (half a second: the frame
  that would take it past that starts the next one, so at 25 frames a second a cluster is 13 frames, 520 ms; FFmpeg
  writes a cluster only once it is closed, five seconds by default), and the file is written as a stream - a header
  that says no length, and nothing gone back over (`streamable` for GStreamer, `-live 1` for FFmpeg) - so what a client
  holds at any moment, a client killed halfway included, plays with PartCAD's own decoder to within a second of what
  was drawn (V2; review of the re-check, W4: the header written first said 0.3 s, and GStreamer played that long).
  PartCAD reads a Matroska or WebM file's length from its clusters where its header says none or less
  (`video_encode.matroska_length`). **A watch keeps up with the run** (review G3 of the D re-check): on four cores
  a 10 s run's frames landed by 10.7 s and its live video finished at 55-57 s, and the file the watch grew was not
  what the cache held, so "Save to ..." after it drew everything again (55.3 s). Now a request that says `keep_up`
  (the Digital Thread's watch, with `live`) is drawn so that where the drawing falls more than
  `run_render.KEEP_UP_SECONDS` (one second of the run) behind the newest frame landed, it goes to that frame:
  `run_poses.Poses.frames` yields `HELD` for the frames passed over, which the encoder is handed as the picture
  before them, so the video still lasts as long as the run. **The bound is one second, of the hand-over to the
  encoder** (review V11 of stage 9: at 1280x720 and 5 a second a watch was 1.6 to 2.9 s behind and growing with no
  frame skipped, because the skip looked at the frame taken next while up to eight drawn or being drawn - two a
  painter - waited in front of the encoder, and GStreamer's queue could hold a second more). Each picture of a watch
  is handed to the encoder no later than `KEEP_UP_SECONDS` (1 s) after its frame is due - when it landed, by the
  clock, from the frame file's time (`run_poses.LANDED_KEY`), or, of a run handing frames over faster than it runs,
  when its time comes in the video, which cannot be before - or the newest picture done is handed in its place
  (`render_run._drawn_as_they_land`): a drawing not done by its frame's deadline is not waited for (and becomes the
  picture held once it is, so a watch whose every drawing is late still moves), one done by the time it is reached
  is handed on however late, and the queue in front of the encoder holds one frame (`max-size-buffers=1`, FFmpeg's
  `-thread_queue_size 1`; traced, the hand-over takes 2 ms in the middle and 34 ms at most). **A watch within its
  bound is drawn as one without**: two frames a painter in flight, each handed on as it is drawn, nothing passed
  over. **One that falls behind it drops the frames waiting for a painter**, each the picture before it, so that the
  painters go on to frames that can still be shown in time (review W3 of stage 9: with one frame a painter in
  flight, a watch that reached its bound stayed there - each drawing done a moment past its deadline, passed over,
  and its picture shown a frame late - and 70 of 141 frames were passed over at 640x360 where the code before review
  V11 passed over none; the window was not the cause, the drop is: driven with drawings that only sleep, four
  painters of 0.4 s against a run's 14 frames a second passed 88 of 112 over, the pictures handed on 1.43 s old in
  the middle, with one frame a painter in flight or two; dropping what waits passes 47 over, two in seven being
  more than can be drawn, the pictures 0.91 s old - and of 0.32 s, 32 and 9, where an eighth cannot). Measured at
  the hand-over, 1.002 s at most with either encoder. What the encoder adds after that is its own latency, not a
  queue: VP8 with `lag-in-frames=0` and a cluster per frame, measured from the hand-over to the frame's cluster in the
  file at 0.022 s mean, 0.05 s most at 1280x720 (0.07 / 0.20 s at 1920x1080) with GStreamer on four cores - so a
  picture is in the file at most 1.05 s after its frame landed here (1.2 s at 1920x1080), with drawing deliberately
  slowed to 1 s or 2 s a frame as without, where it was 2.3 to 4.4 s with the drawing slowed. **The bound is not one
  on what a client sees**, which is later by what comes after the file: the daemon reads the growing file every
  `run_render.VIDEO_POLL_SECONDS` (0.1 s) and sends what it grew by, and the last frame's cluster is whole only when
  the file is closed, at the run's end. Measured at the client, through the daemon - from being told a frame landed
  (`feed_frame`) to having the bytes that complete its cluster, a 10 s run landing 25 frames a second in real time -
  on four cores with nothing else running: at 640x360 and 14 a second 0.38 to 0.44 s in the middle, 0.45 to 0.50 s
  for nine frames in ten, 1.09 to 1.23 s at most, which is the last frame; at 1280x720 and 5 a second 0.79 to 0.88 s,
  0.86 to 1.01 s and 1.34 to 1.65 s; nothing passed over, as before review V11 (W3's report has the runs, and the
  same on three cores). GStreamer is what draws a run's video wherever it is there, and the `-gstreamer`
  image every video type runs in carries it. The FFmpeg it falls back to adds a frame: its WebM muxer writes a
  frame's cluster when the next frame comes, so a watch there is one frame's time later - 1.3 s at 5 a second -
  and its last frame comes out when the run ends. A test slows the
  drawing to 1.2 s a frame on frames landing at 25 a second and holds every hand-over under the bound, with frames
  skipped (`test_run_poses`). `skipped` counts the video's frames shown as the picture before them, as its length
  counts them - not the run's frames passed over, which at 25 a second against a video's 5 made a preview say
  "106 of its 50 frames". Such a video is a preview, and says so: its answer and
  its `feed_end` carry `skipped`, its title says how many of how many frames (`matroska_finish(title=)`), and the
  tab says it above the player. **A video drawn live that passed over no frame is the run's video**, of a run that
  ended well and that its bound did not cut: it is stored as the answer to the same request without `live`
  (`run_render._kept_as_drawn`, `record_render.store_async`) - the CLI's as much as the watch's, since `pc` never
  asks to keep up - which is why a run drawn from its poses is now keyed by the run's key alone, its spool's
  frames no longer digested (`unkeyed`): they are what that key stands for, and a live spool and the one read back
  afterwards are never the same files. That moved every cached drawing of a run once. A video drawn afterwards is
  framed as a live one is - on where the bodies start, with room - wherever the run stays inside that, so the two are
  one video (review H4 of the G re-check); a run that goes further than that picture is drawn whole framed on all it
  went through, and its watch is not stored. The tab asked the watch as "Save to ..." asked a WebM from it - VP8, which it
  plays (review E1); the credit line, which a saved file carries - so one watched whole was the saved file; the
  review of H6 took that back, below. PartCAD's
  software painter draws the run's scene (a block over a floor, `tests/partcad/unit/test_run_poses.py`) at 6.8
  frames a second at 1280x720 on four cores, 10.3 at 960x540 and 17.7 at 640x360, so no size keeps up with 25 a
  second there. **So a watch is asked at its pane's size and rate** (review H5 of the G re-check: asked at
  1280x720 whatever the pane, a watch of a 10 s run fell further behind every second, started three seconds behind
  its first frame, and on a new state directory installed its renderer's sandbox while the run went on): the pane's
  width, sixteen by nine, 320 to 1280 wide, and four fifths of what four painting threads draw there - 5 a second at
  1280x720, 8 at 960x540, 14 at 640x360 (`watchSize`, `watchRate`). A request's `fps` is now read by a run's video
  types, drawn from poses or trimmed from a recording: fewer frames a second than the run's are each the run's
  nearest (`render_run._sampled`), so the video lasts as long as the run; more is the run's own. The tab remembers
  the size and rate each run was watched at and asks its video again at the same, so one watched whole is
  still read back. **What "Save to ..." writes is not that** (the review of H6, which took H6 and G3's "the video
  saved is the one watched" back, with the fact this measurement adds: a watch is at the pane's size and at 5 to 14
  frames a second, right for watching and wrong for a file somebody keeps): a video saved from a tab is the type's
  own file - its own size, rate and codec, what `pc qual sim render -t <type>` or `pc cae render -t <type>` writes
  for the same run - with what the tab shows carried as before (viewpoint, moment or range, field, step,
  deformation, section, remesh); drawn once, under a notification that can be cancelled and says so many of so
  many frames drawn (the `Video` action's progress now carries its count, `done` of `of`, and the activity model
  reads `action_progress`), and kept in the cache. What a tab plays is a preview, then, and carries no credit
  line, as a picture shown does not. The renderer of a live video
  is started before the run: `feeds.Listener.ready_async`, awaited by `simulation.run_async` before the plugin of a
  run that is made (not one read back), starts it, and where it shares this machine's files waits - up to
  `run_render.READY_SECONDS` - until it writes `poses_ready` beside its file, its scene loaded and its sandbox made;
  one that is sent its files is not waited for. One started for a run that fails before its first frame stands down
  (`run_render._stand_down`), the run's own error its answer. Each frame is a cluster of its own
  (`video_encode.LIVE_CLUSTER_MS` 1), so a piece is flushed as each frame is drawn, and the daemon looks for what
  the file grew by every `VIDEO_POLL_SECONDS` (0.1). And a live run's frames are taken as they land by a thread of
  their own (`render_run._drawn_as_they_land`), each drawing handed on as it is done: four painters keep eight frames
  in flight, and a live video waited for eight frames to land before it handed on the first, which held a watch eight
  frames behind its run (0.57 s at 14 a second, 1.6 s at 5) whatever drawing one cost. Measured on four cores
  through the daemon, with a stub plugin handing over 251 frames over 10 s in real time and the tab's request for a
  pane 640, 960 and 1280 wide (640x360 at 14, 960x540 at 8, 1280x720 at 5): warm, the picture is 0.21-0.36,
  0.25-0.50 and 0.40-0.60 s behind the run at 3, 6 and 9 s, all 141, 81 and 51 frames drawn, none passed over, and
  "Save to ..." after it read back in 0.13 s; from a fresh state directory the renderer's layer is installed before
  the run starts - its first frame lands 37.6 s after the request, 9.5 s after the layer's install began - and the
  picture is 0.14-0.21 s behind. Every draw of a run's video says how far it has got - a whole
  one "drawing a video of N frames", its progress frames drawn of N; a live one "drawing the video of the run as it
  goes", its progress frames drawn of the frames the run has handed over (`render_run._Told`,
  `record_render._drawn_watched`). The whole video is drawn when it is asked for, once. **Where the renderer is sent its files** - the
  `docker` sandbox in `upload` mode, the `remote` sandbox - it is sent the spool as it stands when it starts, and
  is live all the same (built after stage 5): `container_service` (protocol 7) answers `deliver` (files written
  whole, by plain name, into a directory the running command was sent) and `tail` (a file it writes, from an
  offset, read through no link and left where it is) while `execute` runs, and `remote_sandbox` and
  `partcad-service-remote-docker` forward both. `collect`, `deliver` and `tail` reach only what the `execute`
  declared (`live`: the spool to collect, the spool to deliver into, the video to tail), under an id its caller
  drew and sends with each of them, each held by a descriptor from when its directories are made until it is
  answered: a holder of the service's token reaches neither a running command's other output directories - a
  record's, whose path is known - nor another caller's command (review of stage 5, V12). `run_render.Sender` sends each frame that lands after the renderer
  started, and the end last, into its spool there; `_tail_remote` reads the growing video out by offset and hands
  it to the client as `feed_video`, then settles what the answer brought back as next door, so the client's copy is
  the file there too. A service older than 7 - `partcad-service-remote-docker` is installed on its own - and
  a container of the implementation's own still draw it once the run is over, from the same frames.
- Found on the way: each feed event crossed `logging`, where Sentry's integration took every one as a CRITICAL
  record and serialised it - some 10 ms a frame, 17 s for a minute's run. The events go to the forwarding hook
  directly now, and the timeout window's markers are dropped before Sentry, as the process and action markers were.

**A mesh feed, built in stage 9, is held to all of that**, and to the N1 rule besides: the daemon reads a frame's
header and no array of it. The spool hands each frame over as the descriptor its header was read through
(`feeds._take_mesh`), the frame is kept in the file cache as the file the plugin wrote (`Cache.write_file_async`,
a piece at a time), and is put back into a drawing's spool the same way (`Spool.put_file`). The run a command has
just made is drawn from the frames it handed over, whatever the cache did with them: each is linked into the
drawing's spool by the descriptor its header was read through as it lands (`Spool.keep_file`, copied where the
system cannot link one), as a poses frame is written into it - and the cache is asked only for what was not kept,
all of it for a run read back from the cache. With the file cache off or full, the drawing is made from those, and
the plugin runs once (review V1 of stage 9: such a run could not be drawn, and ran twice). Where a frame was kept
neither way, one sentence says so - which frame, why, and that the cache is off or does not hold it - and the run
is not made again for the same end. A client is told of
each frame by its header - its number, time and counts - on the notification stream, as of a pose. Measured over a
plate of 160,801 points and 320,000 triangles, forty frames and 108 MB in the cache: the daemon grew by 15 MB past
what it held cold over the run and four renders of it, and read past its copies 3.5 MB on the request that ran it
(the headers and the modules it imported) and under half a megabyte on each after
(`test_a_mesh_run_s_frames_are_copied_by_the_daemon_and_never_read`). A mesh run's video is drawn once the run is
over, not live: a frame of a mesh is drawn from all its points, and a live renderer would hold the run back.

### 4.4 Fusers

A fuser is a `render:` file type that takes frames:

| File type | From 3D frames | From raster frames |
|---|---|---|
| `png`, `jpeg` | the frame at `--at`, drawn; the run on a sheet ([5.2](#52-the-sheet-of-a-run)) | the frame at `--at`, picked |
| `mp4`, `webm`, ... (the ten built) | each frame drawn, then encoded | trimmed, re-encoded |
| `glb` (animated glTF) | a node per body, an animation channel per pose track; morph targets for a mesh feed | - |
| `vmesh` (MPEG V-DMC) | the mesh sequence, encoded | - |

Built in stage 4, from raster frames: `png` and `jpeg` with `--at` pick the plugin's picture before or after, or
the recording's frame at a time (refused past its end, with its length), and a video type trims the recording
to `--from`/`--to` and encodes it again (`render_run.py`). The unlit mode is built too (`raster_scene.ColouredMesh`,
`draw_unlit`), for a result; posing is stage 5's.

Built in stage 5, from 3D frames: **posing** (`raster_scene.Scene.posed`: a body is moved by its pose now times the
inverse of its pose at rest, the pose of its `kinematics` frame, in millimetres), so `png` and `jpeg` at `--at`, a
video over `--from`/`--to`, and `glb` are drawn from the run's frames from any viewpoint, at any size, without
running it again (`run_render.py`, `builtin/render/run_poses.py`, `run_glb.py`). The ground plane and what else the
manifest says the exporter added are drawn too. A viewpoint and a size are in no run's key; what moved, once, is the
wrappers' source key (the new `feed.py`), the run key of every plugin that says `feed: poses`, and `render_run.py`'s
`CACHE_VERSION` (3). A plugin that writes no poses is drawn from its pictures and its recording, as in stage 4.

Built in stage 9, from mesh frames (`builtin/render/run_mesh.py`, dispatched from `render_run.py` by the feed's
kind): `png` and `jpeg` at `--at` - that frame, framed on itself and coloured on its own range - and the sheet of a
run, its first frame and its last on one scale, with a row saying the scale ("Coloured by deflection: from 0 mm
(blue) to 20 mm (red)"); every video type, each frame drawn; and `glb`. **Those defaults stay, and `--range
<low>:<high>` overrides them** (review V8 of stage 9: two stills of one run could not be made to compare): the
`range` of a `simulation: render:` type, read by every built-in one, two numbers; the legend says it was asked
("over the range asked"); a run that hands over no values - a mesh with colours or none, poses, a recording - and
`allowable`, of which a run has no limit, are refused, each in a sentence. Such a run is drawn as a result is,
**on white** with its legend, and `--background` is honoured; `--help` of `pc qual sim render` says so rather than
the editor's `#1F1F1F` of a design's video. The `glb` says its scale twice (`extras.field` as numbers, `extras.bar`
as a picture's legend says it, `scale_said.said`), and **the Simulation tab's 3D player draws that colour bar beside
the run**, as the Analysis tab draws a result's (`caeLegend.drawLegend`), from the words the file carries rather than
any it composes. **Unlit where the colours are the answer**:
a value per point is PartCAD's ramp over one scale for the stretch, drawn as `raster_scene.ColouredMesh` draws a
result; producer colours, or none, are **lit** (Lambert, one light, a grey where nothing is said). **The `glb` is
morph targets** (decided here): the mesh once, a target a frame holding its points' and its colours' differences
from frame 0 (`POSITION`, `COLOR_0`), and one `weights` channel putting each target at 1 at its frame's time and
moving linearly to the next, `KHR_materials_unlit` where the colours are values. Chosen over a node per frame, shown and hidden, because three.js
plays morph targets as it plays any animation (`AnimationMixer`), blends a target's colours as well as its points
(`morphAttributes.color`), and frames them by a box that covers every target - so the Simulation tab's 3D plays it
with no code of its own for a mesh, and a viewer of glTF plays it as written; where the triangles change, each
stretch of frames that shares them is a mesh of its own with targets of its own, shown by a `STEP` scale channel.
The canvas painter, which projects with three's `Projector`, moves a morphed mesh's points and not its colours, so
the tab blends them itself before it paints (`simulation3d.blendMorphColours`). **The drawing's bounds are held by
the frames' headers alone, before any frame is copied into the drawing's spool or anything is started** (review V4
of stage 9: a package's `frames: mesh` type ran under none of them, and the built-in drawing copied the whole
stretch, 106 MB of it, before it looked): each frame's triangles against `drawMaxTriangles`, a stretch's work - its
frames times its points - against `drawMaxWork`, and what is held of the frames against `drawMaxMemory` - every frame
handed over for a type that takes frames and for `glb`, else the largest read twice over (`run_render.mesh_bounds_said`,
the cache asked for headers and nothing else, `Frames.headers_async`). Every frame is still held to what it says
where it is read: a point or a value that is no number, a triangle on a point it does not have, more triangles than
`drawMaxTriangles` (by its header, before its arrays), each refused naming the frame. And every drawing PartCAD
starts - a package's type, and the programs it starts, as much as PartCAD's own - runs under an address-space limit
of what its process has mapped when the limit is set, plus `drawMaxMemory`, plus a gibibyte of headroom
(`draw_bound.ADDRESS_HEADROOM`): 1,466,978,880 bytes with the setting at 1,000,000 and 6,326,284,288 at the default
4 GiB where it was measured (review W4 of stage 9, which "a little above `drawMaxMemory`" had said), set by PartCAD's
wrapper in the process it starts (`wrapper_export.run`) and inherited by every program that one starts, `encode`
among them, in a container as here; where the platform has none, the drawing says so once. `output.formats` lists them for a plugin that says
`feed: mesh` - and no `csv` trajectory, which `pc qual sim export` refuses saying a mesh has no bodies.

**A type that takes frames** (`frames: mesh` on a `simulation: render:` or `cae: render:` declaration,
`output.FRAMES_KEY`): handed `mesh_frames`, the directory of the stretch's frames as `feed.py` writes them,
instead of anything drawn. An analysis's result with steps or modes is a mesh sequence already, and is made one by
the reader of results in the type's own sandbox (`wrappers/mesh_frames.prepared`, `cae_result.mesh_frames`, asked
by the request's `mesh_frames_from`) - the same steps, or the same swing, a video of it shows - so there is one way
results are read, not a second. The directory is carried like every input of a render (`record_render.INPUT_KEYS`,
`request_paths`), to a container that is sent files as to one that mounts them.

Drawing a 3D frame is `raster_scene`, with two additions the prototypes found small
([section 14](#14-prototypes-what-was-run-and-measured)): **posing** - moving groups of triangles relative to each
other and lighting them again, where today only the camera moves - and an **unlit** mode for a mesh whose colours are
the answer. So a simulation's video looks like the 3D view (CMF, finishes, `visual:`), not like each engine's debug
renderer, and one piece of code draws it for every plugin.

### 4.5 Two 3D videos

**Animated glTF is built in** (decided): `glb`, in `//builtin/render`, is the 3D video the Digital Thread plays.
three.js plays glTF animations, and the 3D view already loads glTF. A rigid-body run is tiny in it - poses, not
geometry. Built in stage 5: `pc qual sim render -t glb`, the geometry once, a node per body, a translation and a
rotation channel per body from its poses, with no credit line and no legend - a minute's run of two blocks is
95 KB, 1,502 keys a channel. **A mesh run is not tiny in it**: its morph targets hold each frame's points and colours
in full, frames x points x 24 bytes coloured (12 uncoloured) and the triangles once - 157,442,936 bytes for 160,000
points over 40 frames, written by a process that peaked at 1.58 GB, since it holds the frames and the file. The
video is the small form of what a run shows, and `vmesh` below the small form of the mesh; the docs say so where
the glTF of a mesh run is offered (review V9 of stage 9).

**MPEG V-DMC** (ISO/IEC 23090-29, video-based dynamic mesh coding) is the general case - a mesh whose points, and even
whose connectivity, change every frame - and the interchange format for volumetric video. What was established:

- The reference software is `MPEGGroup/mpeg-vdmc-tm`, under a BSD licence (© ISO/IEC), built with CMake, which fetches
  and patches HM and VTM. Its examples write the bitstream as `--compressed=<name>.vmesh`; its decoder writes numbered
  `.obj`, `.png` and `.mtl` files.
- Its README calls it "not meant to be a particularly efficient implementation of anything"; the sample log in it
  shows 27 s to encode one frame and 0.34 s to decode it.
- No player was found for a browser, three.js, GStreamer or FFmpeg.
- **The encoder's input, verified** from the source at v14.0 (`ecffe4212e5e956761c4fa14a17c453ae916b0b1`) and by
  running it, which corrects what was inferred here from the README (a numbered OBJ sequence *with PNG textures*): a
  numbered sequence of OBJ, PLY or VMB meshes, named by a printf pattern (`srcMesh`, `startFrameIndex`,
  `frameCount`), triangles only - **with a texture only while `encodeTextureVideo` is on**, which is the default.
  Positions are not normalised by a box: each is scaled by (2^qp - 1) / (2^B - 1) and **clamped** to
  [0, 2^qp - 1] (`baseMeshEncoder.cpp:740-743`, `:822-828`), so a negative coordinate comes back as nought.
- **No colour per point without a texture map**, nor with one: the PLY reader loads `red green blue`, but the
  Edgebreaker coder's wrapper hands on positions, texture coordinates, normals and face ids only
  (`mpegGeometryEncoder.cpp:50-160`, "COLOR attributes are not implemented in current MEB version"), and no
  encoder source uses the syntax's `BASEMESH_ATTRIBUTE_COLOR`. A colour is carried as a texture, with a
  parameterisation, or not at all.
- With the base mesh the input and not subdivided or displaced (`baseIsSrc: 1`, `subdivIsBase: 1`,
  `subdivisionIterationCount: 0`, `encodeDisplacements: 0`) the decoded mesh is the input's, up to a renumbering of
  its points, within half a step of the coding grid on every axis. Inter-frame coding (`analyzeGof: 1`) crashes on a
  mesh without texture coordinates (`sequenceInfo.cpp:78-79`); the decoder needs `--decTex` even with no texture,
  and writes its OBJ at six significant digits, which can be past the half step - its PLY is in doubles.

So `vmesh` is **a render type a package supplies**, as a simulator is: PartCAD defines the mesh feed and the file
type's contract, and a package (`partcad-render-vdmc`, in a container that carries the encoder) implements it. The
Digital Thread does not need it to draw anything, which is what keeps it out of `//builtin`
([section 6](#6-what-is-built-in)). It is in the model from the start - a mesh feed is what it takes - and last in the
roadmap, because nothing can play it back inside PartCAD yet.

**Built in stage 9**, as `incubator/partcad-render-vdmc/` (`//pub/render/vdmc` once it has a repository): `vmesh`
under `simulation: render:` and `cae: render:` - not the top-level `render:`, which is a design's - nickname
"MPEG V-DMC", `frames: mesh` ([4.4](#44-fusers)), in a `container:` whose `Dockerfile` builds the reference software
at that commit with its own CMake (which fetches HM, the metric and its GLFW, UVAtlas, DirectX-Mesh and Schroedinger)
and keeps the licence of it and of every dependency beside the binaries, in `/opt/vdmc/licenses`. Its script puts
every frame on one grid - the box of all of them, 2^`position_bits` - 1 steps along its longest side, 16 bits by
default - writes them as OBJ, and encodes them with the input's connectivity kept, no texture, each frame on its own.
The bitstream does not say the grid or the times, so a file beside it does, `<file>.json` (`offset_mm`, `step_mm`,
`rate`, each frame's time; review V3 of stage 9 - a note at six digits could not undo a grid it did not spell
exactly): a decoded point is in millimetres the offset plus its coordinates times the step. The note says the same,
each number as it reads back, and names the file. A render type's other files are its answer's `files`, named after
its file; a run's or a result's render is drawn in a directory of its own, so that they come back from a container
with it, are cached with it, and reach the client beside it - a run of several files, which a client writes as the
directory `<run>.vmesh/` holding `render.vmesh` and `render.vmesh.json`.
What a type says beside its file reaches every render and export method's answer as `warnings`, said of the
simulation or the scenario drawn - not of the scene a run is drawn in. A value or a colour per point is not in it, and a warning says so. **The
round trip** (the roadmap's proof) ran with the reference software built natively here, there being no Docker: a
plate of 441 points and 800 triangles bending over eight frames came back through `decode` with the eight frames,
each one's 800 triangles as sent (matched by position, turning the same way) and every point within half a step on
every axis (0.00076 mm of a 0.00153 mm step, 3,181 bytes); the 50-frame bending plate of PartCAD's tests, through the
daemon's `qual.sim.render`, the same, in 20,118 bytes; and a mode swinging, through `cae.render`, ten frames in 816.
The image is not published here, and `docker build` was not run on it, there being no Docker. **The Dockerfile's
build** (review V2 of stage 9: as written it did not build - the reference CMake applies its patches with `git am`,
which needs a committer identity a fresh image has not) gives git an identity for its build stage, and was proven
three ways instead: its build commands in order under an empty environment (`env -i`, an empty `HOME`, no global or
system git configuration), which stop at the dxmath patch without the identity and build both binaries with it;
each of its `RUN`s as written in a chroot of the `ubuntu:24.04` image's own layer, with only the packages it
installs, to the two binaries; and its runtime stage in a second such chroot, where the image's own Python and NumPy
ran the package's script on the 8-frame plate and `decode` gave it back as above. What that leaves to the package's
own CI is Docker's part of it - `COPY --from` between the stages - and the image's publication.

## 5. What a picture carries

Decided in review, all three. They apply to a raster picture - `png`, `jpeg` - and to every frame of a video.

### 5.1 The legend of an analysis

A picture of a result carries a legend, unless `--no-legend`:

- **what it is of**: the part, the analysis, the scenario and its `desc`; the implementation that ran it;
- **the scale**: the field's name and unit, the colour bar and the values at its ends; the deformation factor, where
  the shape is drawn deformed; the step, or the mode and its frequency;
- **whether the test failed**: the scenario's verdict as `pc cae <analysis>` and `pc qual test` judge it - passed, or
  failed with the number of findings and the worst of them, or did not run;
- **whether the material failed**, where that applies: the material's name, the limit it states, the peak the
  analysis found and the margin between them, with the limit marked on the colour bar. A stress against the
  material's `yieldStrength` is the case there is today (`cae_material.py` hands it to the solver as
  `yield_strength`); a temperature against `max_temperature` and a frequency against `min_frequency` are limits of
  the same kind that are no material's.

"Where that applies" is where the implementation reports the limit and the peak. Today they are a log line and a
finding's text, so until a solver package reports them ([section 11](#11-the-plugins-in-the-index)) the legend says
the verdict, and a colour bar with no numbers: a coloured GLB does not hold its range.

Built in stage 4 (`render_result.py`, the rows composed by `operations.result_legend`): what it is of, as
`<part> - <ANALYSIS> '<scenario>'`, its `desc`, and `Analysed by <nickname> (<package>:<type>)`; the verdict, `Passed:
... found nothing to report`, or `Failed:` and how many findings of each kind, worst first (`Failed: 1 error and 2
warnings`) - "Failed" exactly where `pc cae <analysis>` exits 1 for the same findings, which is on any finding
(`operations.legend_fails`, held to the command's own exit by a test that runs it rather than by a second copy of the
rule); where a finding of `kind: yield` carries its `quantity`, `peak`, `threshold` and `unit` - which CalculiX's
does, on its part B branch - `Material failed: <material> - <quantity> peaks at <peak>, past its yield strength of
<threshold>`; and then every other finding, ranked as `pc cae` ranks them, by its message - an error's in the
failure's colour and with no word before it, every other one led by its kind in a word (`Warning: ...`, `Note: ...`
for a log's `info`), so that its kind is not carried by colour alone, which is lost in grey and to a reader who cannot
tell red - the three worst, then `and N more: 'pc cae <analysis>' lists every one`. Each finding is said once: the one
the material row says is not repeated in its own words, and two that say the same are one line that says how many it
stands for (`... (2 findings)`). (As first built, the verdict row was `Failed: N finding(s); the worst: <SEVERITY>
<message>`, and the overloaded cantilever's picture said the part yields twice - once as the worst finding and once as
the material failing - and nothing of its displacement; the owner called that out on the stage-4 pictures. The first
fix said each once but dropped the kind with the severity word, leaving a warning and a note in one ink and "Failed: 1
finding" in red over a note: the review of stage 4.) The legend says nothing of the material unless the run handed
over the comparison: "Material failed" from a finding that carries the numbers, and no "Material held" at all until a
record says the peak (stage 6) - as first built it said `Material held: <material>, yield strength <limit>` whenever
no finding carried the numbers, which put it in green beside a sentence saying the part yields from every solver that
reports a limit only in words (code-aster, Elmer, MOOSE and CalculiX at their main branches), and on a run that
computed no stress at all. Correction: a GLB written by `cae_support.write_glb` (or CalculiX's copy of it) *does* hold the range it
was coloured over, under `extras.partcad.field` - what it does not hold is what quantity that is and in which
unit. So such a result gets PartCAD's ramp as its bar, with no numbers at its ends and a note saying it names no
quantity or unit; one that says nothing of its colours gets no bar. The numbers, and the limit marked on the
bar, are stage 6's, with the fields - built: a result with values gets its bar's numbers and unit, the limit of the
field drawn marked across the bar (or said under it where it is past either end, or in another unit), and the
material's row from the record's own limit - `Material held: <material> - von Mises stress peaks at 120 MPa, under
its yield strength over a safety factor of 1.5 of 167 MPa (28% to spare)`, or `failed ... past` - with a limit of
anything but a stress said as `Held:` or `Failed:`. The picture is the model drawn unlit, in a column on the right of a picture
wider than it is tall (a band along the bottom of one that is not), its text in `stroke_text`, and the credit line in
a corner of its own at the bottom left - under the model beside the column, under the band - over neither
(`credit.raster_corner`). **A legend is whole or absent, as the credit line is**: drawn as large as it all fits, down
to the smallest size that is read (`legend.FLOOR_CAP`, six pixels a capital), and below that without its least rows -
the notes first, then what it is of beyond its name, the findings, the colour bar, the material's row, the title, and
the verdict last of all - every row kept drawn whole, a line broken at a space or after a separator inside a name
(`//:` / `cantilever`) and never mid-word, and what was left out said once at INFO; where not even the verdict fits,
there is no legend, and that is said (`legend.fit`). Text the letters lack is drawn as one box each and named once at
INFO, with its code points; the letters are Latin-1's, the signs an engineer writes (micro, ohm, plus-minus, degree,
superscripts, multiplication) and every letter a mark the font has can be put on, and a control character is dropped.
(As first built it was "shrunk to fit and never cut", and below its floor ran past its box: the last row cut by the
edge and the bar gone at 300x300, no verdict at 200x200, the credit across the bar or over the red verdict, and the
title broken `//:CANTILEVE` / `R` - the review of stage 4.)

### 5.2 The sheet of a run

`pc qual sim render -t png` with no `--at` is **the whole run on one sheet**, as the Simulation tab shows it:

- the simulation's `desc` across the top;
- `before` on the left and `after` on the right, captioned, with the arrow between them;
- under them, the legend: whether the `validation:` held (passed, failed, or no criteria stated), the criteria,
  how much time was simulated, the plugin and the scene.

With `--at` it is one frame. The two pictures on the sheet are the two frames `--at before` and `--at after` draw,
so the sheet, the tab and the snapshots cannot show three different things.

Built in stage 4 (`render_run.sheet`, the text composed by `operations.run_legend`), on white: the `desc` as the
title and `<object> - simulation '<name>'` under it (the latter as the title where there is no `desc`); each
picture captioned `Before, at <t> s` / `After, at <t> s` from the readings' `time`; the arrow; and the rows
`Validation held` / `Validation failed` / `Validation could not be evaluated: <error>` or `Validation is not a Python
expression: <error>` - without the object and the simulation a log line names, which the title says - / `No criteria
stated: ...`, `Criteria: <expression>`, `Time
simulated: <after - before> s`, `Simulated by <nickname> (<package>:<name>)`, `Scene: <scene>`. `--no-legend`
leaves the rows off and keeps the title and the captions. A plugin that left no picture of a moment has the
recording's first or last frame there instead. **The pictures are the sheet**: with no `--size` it is as large as it needs to be to
show both at the size they were taken, the text at the size it is read at around them; with one, the text has a
third of the height at the most - smaller to fit, then each row on one line cut short with `...`, then without its
least rows (whether the validation held last of all), each said once at INFO - and the pictures have the rest. (As
first built the text took what it needed and the pictures what was left: the two 512-pixel snapshots of a real
MuJoCo run were shown at 129 pixels on a sheet of 1249 by 896, under a four-line title - the review of stage 4.)

### 5.3 "Rendered by PartCAD"

Every picture, every drawing and every frame of a video carries that line, small, unless told not to:
`--no-credit`, or `credit: false` on the file type. Not a glTF or any other 3D file, and not an export.

- **A drawing gets a strip of its own** (decided in the review of stage 2). An SVG or a DXF has no margin - its
  canvas is the extents plus half a line - so a line drawn in its corner lay on the drawing's own lines. It stands in
  a strip under the drawing instead: the canvas grows downward by it (the viewBox and the height of an SVG, the
  extents of a DXF), not one element of the drawing moves or scales, and with `--no-credit` the canvas is what it
  was. It is sized from the drawing's smaller side, and from no less than a quarter of its longer one, a true line
  included, and where the line is then longer than the drawing is wide the canvas grows to the right by what it
  needs too (decided in the review of stage 3 part A, `credit.drawing_extent`). Of the 164 credited drawings checked
  in under `examples/`, the four flatter than four to one moved: `feature_simulate_joints/nut.svg` and `rod.svg`
  (which also grew to the right), `produce_part_extrude/dxf.svg` and `produce_scene_walls/bay.svg`. Every rendered
  SVG and DXF still grows such a strip but one: **a drawing sheet's size is the paper's**, so `//builtin/draft` draws
  the line in the margin ISO 5457 leaves under its frame, as high as the title block's labels (1.8 mm) and centred in
  the margin's height (asked for in the review of stage 7: it was 3.33 mm, taller than anything the drawing says,
  3.33 mm from the paper's edge, where a printer does not print).
- **A raster keeps its size**, which is the user's. The line is drawn inside it, in its bottom left corner, in the
  margin the picture has, and it is never cut off: where it does not fit the width at its legible size it is drawn
  smaller, down to a floor, and below the floor it is left out, which the render says once at INFO. The object is
  framed, scaled and drawn exactly as it is without the line.
- **It can be read on what it is drawn over** (reworded in the review of the stage-2 fixes, which found it was not:
  one ink from the mean under the line's box, decided again for every frame, and strokes half a pixel wide at the
  floor). Four requirements, each held to on real pixels by a test:
  - **R1** every letter can be read against the pixels *it* is drawn over: a uniform background, a picture dark under
    some letters and light under others, an object under it - where the picture leaves no margin the line may lie
    over the object, and may not be unreadable there;
  - **R2** one video has one look: decided once for the file, and still readable when something moves under it;
  - **R3** below its legible size, where it is drawn in black or white (the strong ink), what is *drawn* meets the
    contrast - measured on the pixels, not on the nominal ink. A rule of the strong ink: the grey at the legible size
    is small print by intent (below);
  - **R4** on the backgrounds the built-in types default to, the picture is pixel for pixel what it was, so no
    checked-in raster moves.

  How (built in that review): the ink is decided against the background the picture was drawn on, which every
  built-in renderer knows and says - grey where it reads, black or white where it does not - and every stroke is
  outlined a pixel wide (`HALO_PIXELS`) in that background's own colour: where the background is under the line the
  outline is no change at all (R4), and where anything else is, each letter stands on what it was chosen to be read
  against (R1). Where anything but the background is under a still picture's line - under a stroke or its outline,
  not merely in the box around the letters - and wherever the line is drawn below its legible size, the ink is black
  or white rather than the grey, and below the legible size the strokes are a pixel wide at least
  (`MIN_STROKE_PIXELS`) (R3). A video decides its ink and its outline once, against its background (R2). A picture
  whose background is not said (a transparent PNG) is decided against the colour most of what is under its line is -
  not their mean, which an object reaching into the box would move to a colour no pixel is.

  What R4 does not reach: a checked-in picture whose object lies under the letters. The outline that R1 needs puts
  the background back around each stroke there, so such a picture moves whatever ink is chosen -
  `examples/feature_render/images/cylinder.png` and `.jpg` did, in the review of the stage-2 fixes (the cylinder's
  bottom edge crosses 'PartCAD'). The cube beside it reaches into the box between the letters and stays as it was.
  And the grey at the legible size is small print, by intent (decided in the review of stage 3 part A: R4 holds).
  The cap height is 1.6% of the shorter side but never under 7 pixels, so every picture whose shorter side is under
  438 pixels - from the 125 pixels across at which 7 pixels first fits - draws the line at exactly 7, in the grey
  wherever the grey's nominal contrast with the background reaches 3:1, which on white and on a video's #1F1F1F it
  does. On the pixels it does not: its faintest letter measures 2.2 to 2.65:1 on white and 2.46:1 on #1F1F1F by the
  review's measure, and 2.65:1 and 2.96:1 by the best pixel of its faintest connected stroke. Drawing it in black
  there would move every checked-in picture under 438 pixels; R3 is held to the strong ink only, and this is the
  owner's call to revisit.
- **One way of writing it.** In an SVG or a DXF it is `stroke_text` - line segments, as port labels are written
  today, the same on every machine and with no font, so a `reproducible` drawing stays one. On a raster it is drawn
  into the picture, and into each frame before the frame is encoded, so both encoders
  ([13](#13-compatibility)) show the same thing.
- **It is a field of the protocol**, as `reproducible` is, so it means the same in a package PartCAD has never heard
  of: a package's render type is handed `credit`, and `wrapper_common` gives it the function that draws the line.
- **Documents are credited already.** A README, an instruction book and its pages say "Generated by PartCAD" once;
  the illustrations PartCAD composes into them carry no line of their own. Nor does a picture that is part of the
  interface rather than an output, such as a thumbnail in the Build vs Buy table.
- **What it costs once**: every picture checked in under `examples/` is rendered again. What *measures* a drawing -
  the `des-sketch-gen` skill's `measure.py` - measures the export where it has the view, which says which element is
  what; a render is read whole but for the credit's strip, and the report says it cannot tell an overlay from the
  object (decided in the review of the stage-2 fixes: colour is not evidence of what an element is).

Built in stage 2: `output.CREDIT_KEY`, set in every export and render request by `Shape._run_together_locked`
(`Implementation.credit`: a render's unless it says `credit: false`, never an export's); `--no-credit` in the
canvas group, and on `pc adhoc render`; `wrappers/credit.py` draws it - its cap height 1.6% of the picture's
shorter side, and of a drawing's but no less than of a quarter of its longer side; in an SVG or a DXF in a strip that the viewBox and height, or the extents, grow
downward by; in a raster at least 7 pixels high where that fits, smaller to fit its width or height down to 4
pixels, and left out below that with a note (`credit_left_out`); grey, or black or white where what it lands on
is too close to grey (WCAG contrast under 3) - and `wrapper_common` offers it (`credit_wanted`,
`draw_credit_svg`, `draw_credit_dxf`, `draw_credit_image`, `credit_left_out`, `credit_frame_drawer`). A PNG or a
JPEG of lines draws its SVG without it and has it drawn into the raster through renderPM's `preConvertCB`, so
that it lands in the margin. The
instruction book's pictures and the thumbnails ask for none. What it cost: every output's cache key moves
once, exports and 3D types included, because every key holds the hash of the whole `wrappers/` directory
(`source_key.wrappers_key`) and this stage changed it - the credit, and for specification 4 the DXF reader.
Beside that, an export's key question and a 3D type's are what they were.

Fourteen files under `examples/` were not rendered again in stage 2 but are what stage 2 does applied to the
checked-in file, because the machine that did it could not reproduce them: the three `clock.svg` drawings
(`produce_part_extrude`, `produce_part_sweep`, `produce_sketch_build123d`), which it projects differently along a
curved silhouette - flattened, credited and rounded by `render_svg`'s own functions; and eleven furnished storeys
of the estates, whose shading needs more memory than it had - `grant_kohrs_ranch` `storey-1-wing`,
`storey-1-wing-above`, `storey-2-above`, `storey-3`, `storey-3-above`, `gunston_hall` `storey-1`,
`storey-1-above`, `storey-2`, `storey-2-above` and `scottys_castle` `storey-1`, `storey-1-above` - with the line
drawn by `draw_credit_image` and saved as `render_raster` saves a shaded PNG, every pixel outside the credit's box
the checked-in one. Applied to pictures that machine did render, each transform gives that render byte for byte.
Whoever renders them next on a machine that can will see a diff: in a clock's curves, and a level or two in a
storey's shading; that is the machine, not the renderer.

## 6. What is built in

**Decided:** every format and feature the Digital Thread needs to do what it does by default is in `//builtin`, not
in a package of the index. A package may add a format or a look, and is then one more line in the "Save to ..."
dialog ([section 10](#10-the-digital-thread)); no tab needs one to draw what it opens on.

| Needed by | What | Today | Becomes |
|---|---|---|---|
| Design 3D | the tessellation | built in | - |
| Design 2D | `svg`, `png`, `jpeg` | built in | - |
| Design Draft | the drawing | one of three packages | built in: `//builtin/draft` ([6.1](#61-the-drawing)) |
| Analysis | the picture and its legend; the coloured and the animated model; a video | the solver's GLB | built in: `cae: render:` of `//builtin/render` |
| Simulation | the sheet, a frame, a video, the animated model | the plugin's PNGs and WebM | built in: `simulation: render:` of `//builtin/render` |
| every video | an encoder | GStreamer, installed or in PartCAD's image | plus the FFmpeg of a wheel ([13](#13-compatibility)) |

What stays a package: a **solver** and a **simulator** (the non-goal stands - the Analysis and Simulation tabs need
one to have anything to draw, as today); `vmesh`; and other drawing styles.

A built-in package is a directory under `src/partcad/builtin/` and a `package-data` line in `pyproject.toml`; the
frozen bundle carries `partcad/builtin` whole. What its scripts need is installed into the sandbox when they first
run, not into the bundle.

### 6.1 The drawing

**Decided:** "Drawn by" goes, and the Draft tab draws with one implementation, in `//builtin`, the one that is best
in the IDE - and which one is decided too ([16](#16-decisions-taken-in-review), decision 21). None of the three there
are can be moved into `//builtin` as it is:

| | draftwright | SolidCraft | CADCraft |
|---|---|---|---|
| Runs on | pip, in a Python 3.13 sandbox of its own, with its own CAD stack | a native `solidcraft-cli`, downloaded | a native `cadcraft-cli`, downloaded |
| Licence of the tool | **AGPL-3.0** | MIT or Apache-2.0 | MIT or Apache-2.0 |
| Dimensions | the most: sizes, positions, hole callouts, a section view | **none** | overall sizes, and a diameter per size of hole |
| A part / an assembly / a sketch | yes / disputed / **refused** | yes / yes / **refused** | yes / yes / **yes** |
| Shown in the tab (SVG or PNG) | SVG | SVG, PNG | SVG, PNG |
| Reproducible | by a flag; its SVG still differs between architectures | no | yes, tested |
| Into `//builtin` as it is | no: licence, and a second interpreter | no: an external program | no: an external program |

The Draft tab's default today is draftwright, for being first in the list. It refuses a sketch, which the tab offers.

**Decided: PartCAD's own drawing, from the half of the CADCraft package that is PartCAD's.** That package's
`render_sheet.py` already works out, in Python and with build123d alone, which views to draw and how to arrange them
(first or third angle), the largest ISO 5455 scale they fit at, where the holes are, where each dimension goes and
what the title block says; only drawing those entities and plotting the sheet goes through `cadcraft-cli`. The
built-in draws them itself, with what `//builtin/render` has: `render_svg.project` for the views (the polygonal
projection, or the exact one where `reproducible` asks), `stroke_text` for every letter, and the converters there are
for PDF, PNG and DXF.

- It is a package of its own, `//builtin/draft`, declaring `svg`, `pdf`, `png` and `dxf` under `render:` - the way
  the three packages do, and for their reason: in `//builtin/render` those names are the projections, and `pdf` is
  the instruction book. `pc design render -t //builtin/draft:pdf`, or `-e //builtin/draft -t pdf`.
- Nothing from the index and no second interpreter: it runs in the sandbox every render runs in, which installs
  svglib and reportlab for its PDF and PNG, and ezdxf for its DXF, the first time each is asked for. Every kind of
  object the tab offers - a part, an assembly, a sketch on any plane, a sketch that is a line - and, under
  `reproducible`, a sheet that is the same bytes every time.
- What it gives up is draftwright's richer dimensioning. That is PartCAD's own code to grow from here, and
  draftwright, SolidCraft and CADCraft stay what they are: packages, each one more format in "Save to ...".

**Built in stage 7.** `src/partcad/builtin/draft`: `draft_layout.py` lays the sheet out, `draft_sheet.py` holds it
- lines, circles, arcs, ellipses, filled arrowheads and stroked text in millimetres of paper, each on a layer - and
writes it as SVG and DXF, and `render_draft.py` is the one script of the four types, writing a PDF and a PNG from
the SVG with svglib and reportlab (`renderPDF`, and `renderPM` at `dpi`, 150), as `//builtin/render`'s PNG is
written. `output.BUILTIN_DRAFT_PACKAGE` is in `BUILTIN_PATHS` and not in `BUILTIN_PACKAGES`: it is reached by being
named and is no section's bottom layer. A `package-data` line ships it in the wheel; the frozen bundle carries
`partcad/builtin` whole (`dev-tools/pyinstaller/partcad.spec`), so it needed nothing there. The four types are one
sheet, laid out once when written together, and each reads `reproducible` and `credit` (`reads:`) and nothing
else of the command line's options.

- **What was carried over, and its licence.** CADCraft's `render_sheet.py` is Apache-2.0 with a "PartCAD, 2026"
  header, as this repository is, and neither repository has a NOTICE file: the header stays, and
  `draft_layout.py` says where its layout came from. Carried: the page, scale and projection parameters and their
  tables (ISO 216, ISO 5455, ISO 5457, ISO 7200's cells), the four views and their arrangement in either angle,
  the room the views and their dimensions take and the largest scale that fits, where each dimension goes, and
  the title block. Not carried: anything of `cadcraft-cli`.
- **The views are `render_svg.project`'s.** The hidden-line functions moved out of `render_svg` into
  `wrappers/projection.py`, and `render_svg` answers to every name it had. What moved as it was: `PROJECTION_KEY`,
  `PROJECTIONS`, `TOLERANCE`, `MIN_EDGE_LENGTH`, `CURVE_TOLERANCE`, `MESH_DEFLECTION`, `MIN_MESH_DEFLECTION`,
  `WRITTEN_AS_IS`, `_projector`, `_deflection`, `_project_exact`, `_project_polygonal`, `_visible_of`, `_hidden_of`,
  `_project_exact_each`, `_project_polygonal_each`, `drawable` and `project`. What changed in moving, which the
  review of stage 7 found the first account of this calling "unchanged": `_camera_axes` is `camera_axes` there
  (`render_svg` imports it back under the old name), and `_size` was split into `_optimal` (the box), `_size` and
  `optimal_box`/`_box_tuple`, which a sheet measures with. What was added: `optimal_box`, `visible_and_hidden` (a
  view's seen and hidden edges from one hidden-line removal) and `picture_offset`. `render_svg` had kept its own
  `_picture_offset` beside it; it is gone, and the one in `projection` is the only copy. They had to move: a sandbox
  that is sent files (`remote`, `docker` with `useDockerRemote`) is sent the wrappers and the one package whose script
  runs, so `//builtin/draft` could not import `../render`; and the wrappers are in every output's key while a
  package's key covers only its own directory. What it cost: **every output's cache key moved once**, as stages 2 and
  6 moved them. Beside it: the diameter sign `⌀` in `stroke_text`, `credit.on_sheet` / `wrapper_common.credit_on_sheet`,
  and `wrappers/xml_text.py`.
- **What a package says of its own `svg` is said of the drawing it names** (section 8, review M1, which withdrew the
  Z1 rule that it was not - that rule was wrong): a package's `prefix`, `reproducible` and `exclude` under its own
  `svg:`, `png:`, `dxf:` or `pdf:` reach `-t //builtin/draft:svg` and `-e //builtin/draft -t svg`, as every layer
  reaches what implements a type. The sheet never lands on the package's own projection of the object because its
  four types write `<object>.draft.<extension>` (`extension: draft.svg`); a package that wants the sheet tuned alone
  declares a type that names it (`drawing: {package: //builtin/draft, path: render_draft.py, ...}`, as
  `examples/feature_render` does). A tab's `render.inline` says `reproducible: false` unless asked, and asks no
  exclusion. `-e P -t T` where P declares no T is refused by name under `pc design export|render`, and contributes
  nothing under the shims (`_validate_options_format`).
- **What an exact sheet costs, and its floor.** Measured on `examples/produce_assembly_assy`'s `logo` (216 edges, 86
  faces: 33 cylinders, 6 cones, 6 B-splines): the model's measurements are nothing (its circles 0.0 s, its box
  0.01 s), the probe `picture_offset` projects 0.00 s, and nothing is projected twice - each view is one hidden-line
  removal for its seen and hidden edges together. The polygonal views take 0.1 to 0.5 s each. The exact ones, on a
  machine shared with a test run, 16 s for the front, 13 s for the right, 6 s for the isometric view and **188 s for
  the top view**, which looks straight down the axes of the logo's 33 cylinders: each is edge-on to OCCT's exact
  algorithm (`HLRBRep_Algo`), whose time on edge-on surfaces is what the sheet takes. The package's own five exact
  projections of it take 15.6 s because none looks along those axes. Two ways round it were measured and dropped:
  leaving the edge-on faces out of the removal ran past fifteen minutes, and tilting the camera a micro-radian - below
  the sheet's micron rounding - took 264 s and drew other edges. So that is the floor: an exact sheet of an object
  seen along many of its cylinders' axes takes minutes, and says what it is once it has run five seconds (an INFO
  line, besides the timeout window the client already gets; review P6); the polygonal sheet, the default, takes
  seconds.
- **Every number is the model's**, measured on its exact surfaces (`projection.optimal_box`), never read off the
  picture, and written to a thousandth. A size of hole is a cylindrical surface that goes all the way round
  (`draft_layout.cylinders`): a hole, a shaft or a boss, its faces counted together - the halves of a STEP rim - and
  not a fillet's tangent ring, a fillet along an edge, or half a hole cut by the part's edge. The holes of a size are
  counted by their axes (`3x ⌀8`); the sizes are dimensioned largest first, each at the hole of it whose figures
  find the clearest place, in the first of the front, top and right views that sees it end on, at most twelve. What
  is left out - sizes past the twelfth, and a hole bored at an angle no view sees end on - the sheet says beside its
  title block (`2 more sizes of hole are not dimensioned`), counted in sizes, and so does a warning, which
  `render.inline` answers with as `warnings` and the Draft tab shows over the drawing: a log line reaches a client
  only at the verbosity its daemon was started with, and a client that set up no logging of its own starts it
  `--quiet`. A hole's centre is placed in a view by the projection's own axes and origin (`projection.camera_axes`,
  `picture_offset`), which for the sheet, looking at the origin, is the origin either way.
- **A sketch** is drawn looking along the normal of the plane it lies in, whatever plane, at its true size, as its
  own edges: in one of the world's planes, with a straight edge along one of its axes or none at all, on that
  plane's axes (XY from above, XZ from the front, YZ from the right); in any other plane with its longest straight
  edge running across the sheet, and the side of it more nearly up, up. A sketch that is one straight line, or
  several on one, is the view of its length. Before, a line was refused and a sketch on `Plane.XY.rotated((30, 20,
  0))` was drawn foreshortened, 75.52 by 61.49 for a 70 by 30 rectangle.
- **Curves stay curves where they are projected exactly**: a circle, an arc and an ellipse are written from their
  own parameters (SVG arcs; DXF `CIRCLE`, `ARC`, `ELLIPSE`), a curve that is straight is one line, and anything else
  is followed by a polyline. The polygonal projection, the default, works from a triangulation and draws a hole as
  the chords of it - 36 straight lines, in the DXF as in the SVG. Where a line is seen and hidden at once - a through
  hole's far rim on its near one - it is drawn once, seen (`draft_layout.without_coincident`); the DXF carried a
  Visible and a Hidden `CIRCLE` per hole. Every letter is strokes, even in the DXF, which has no `TEXT` entity, and
  its `$EXTMIN`/`$EXTMAX` are the paper's corners (they were 1e+20, the model space's unset extents).
- **Where a figure goes** (asked for in the review of stage 7). A figure touches nothing on the paper: no edge of any
  view, seen or hidden, no centre mark, no other figure, and no extension line, dimension line, leader or arrowhead,
  its own included (`draft_layout.Room`, every piece of every line kept in a grid of cells). A linear figure with no
  room between its extension lines goes beside them, on the dimension line carried on under it (ISO 129-1), and the
  line is tried further out where neither is clear. A hole's leader tries twenty directions and twelve lengths; its
  shoulder runs along no line, and neither it nor the leg crosses a figure, another leader, another hole or its
  centre mark; it ends on its own circle where no other leader ends, and the diameters of one stepped hole - the
  logo's bolt hole has four - each on a ray of its own, at least 25 degrees round from the others, their rims no
  holes to one another (review P8: the four were fanned onto one point, each counting the others as holes in its
  way); of the places that are clear, the one whose leader crosses fewest of the drawing's lines on its way out.
  Where nothing is clear the figure is drawn where it breaks fewest of those rules, and a warning names it. An arrowhead is no longer
  than the hole it points at is across, and never under a millimetre. Before, "clear" was the views' bounding boxes,
  and a linear figure was centred however short its dimension.
- **`reproducible`**: the views projected the exact way, every number to a thousandth of a millimetre of paper,
  the DXF's fixed metadata, the PDF's `invariant`. Tested in process for SVG and DXF, and in the sandbox for PDF and
  PNG, two draws each. Without it a sheet is not promised to be the same bytes twice.
- **What reaches the file as text**: a request's title, title block cells and object name pass through
  `xml_text.allowed`, which leaves out what XML 1.0 cannot hold (NUL, ESC, BEL, U+FFFE) and says once what it left
  out. `//builtin/render`'s own SVG had the same fault in the one place it writes text, the object's name, kind and
  package in a drawing's metadata, and goes through the same function; its parameters were already JSON, which
  escapes them.
- **What a type of one's own name gets**: a type that runs `render_draft.py` under a name of the package's own -
  `extension: x.png` - is the drawing's type for the same extension, and gets what the script needs for it
  (`Implementation._declared_name`), besides what its own `pythonRequirements` add
  (`output.CALLER_REQUIREMENTS_KEY`); a missing module is said with what to do about it
  (`wrapper_common.exception_to_str`). Before, it was a bare "No module named 'reportlab'". The pins are held to
  `sandbox_versions` by a test that reads every `partcad.yaml` under `src/partcad/builtin`, which found eight other
  exact pins nothing had checked (`//builtin/cam`'s pyclipper, `//builtin/import`'s readers).
- **Its parameters are refused in words**: a `dpi` that is no number, a yes-or-no that is neither (`iso: nonsense`
  was false), a scale the views do not fit the page at (refused, naming the largest that does, rather than drawn off
  the paper), and a raster of more than a hundred million pixels (`MAX_PIXELS`, said in words - review P10: A3 at 1200 dpi was 278
  million and a minute; A3 at 719 dpi, the most it now takes, is 23 s). A parameter the sheet has none of is said,
  with what it takes. A PNG says its resolution in a `pHYs` chunk.
- **It says what it is doing**: the first render in a fresh state directory, which installs into the sandbox for a
  minute, says so - one line when a sandbox or a layer is made and one for each set of packages installed together,
  naming them (`PythonRuntime.installing`; review Q7: a line per package was fifteen on a fresh state directory) - and
  an exact drawing of a part or an assembly says what it is once its projection has run five seconds, once a request
  (`output.EXACT_SAID_AFTER`; review P6: a line per object and file type was noise where each took a second). The five
  seconds are counted from when the projection begins, which the sandbox says by making a hidden file beside the one
  it writes (`output.PROJECTING_KEY`, `projection._begun`; review Q7: counted from the sandbox's start, a cold
  interpreter importing the CAD stack passed them first); a sandbox that is sent its files, where nothing it makes is
  seen until it ends, counts them from its start, as before. A sketch is never said to be projecting: drawn from its
  own curves, it has no hidden lines to wait for.
  It does not report `PROGRESS` while it draws, and that is open rather than decided: a script in a sandbox says
  nothing to PartCAD until it ends, in any of the four sandboxes (a local one's standard error is read when it exits,
  and a container's service answers once per command), so a fraction would be a guess. A channel for it is a change
  of its own, and an open question ([section 18](#18-open-questions)); until then the line as it starts, and the
  timeout window, are what a long sheet says.
- **The Draft tab's default.** The daemon has no default drawing package to change: the tab names one with every
  request. Until stage 8 it was the first of `DRAFT_PLUGINS`, `//builtin/draft`, until the user picked another in
  "Drawn by"; stage 8 took "Drawn by" out ([10.1](#101-save)), and the tab is `//builtin/draft`'s sheet, every other
  package's drawing being saved from "Save to ...".
- **What the record did not settle, and how it was settled**: the credit line is drawn in the margin ISO 5457
  leaves under the frame, not in a strip, because a sheet's size is the paper's (`credit.on_sheet`), as high as the
  title block's labels and centred in the margin; the angle is `angle`, and `projection: first|third` is read as the
  angle too, the way the three packages spell it, while `projection` otherwise keeps `//builtin/render`'s meaning
  (`output.projects_exactly` reads it so); a diameter's figures go where they and their leader are clear, looked
  for by its holes out to the frame, else in a column beside its view, each with its leader - from any hole of
  the size and on either side of the view that offers one keeping every rule above before one through another
  hole, which a warning then names (review P8) - never over another figure or a line while the sheet has room (review M6, which
  found '3x ⌀7' printed over '3x ⌀6' on a mostly empty A3 at 1:5); a diameter is drawn once per size in the drawing, not once per size and
  view as CADCraft drew it, and at most twelve, the rest said on the sheet; the DXF is the sheet in millimetres of
  paper, as plotted, not the model at 1:1 with a layout; `material` in the title block is the object's declared
  material by the name a reader is told - its `full` name, else its `formal` one, else its own
  (`material.name_of`, which the legend of [5.1](#51-the-legend-of-an-analysis) prints too: review M8) - the
  parameter overriding it, and an assembly has none (replacing decision 8,
  which had it the parameter alone: a file type that takes a `material` and leaves it unset is handed the object's).
- **The example** is `examples/feature_render`'s `drawing` type, `extension: drawing.svg`, `reproducible: true`:
  `drawings/cube.drawing.svg`, `cylinder.drawing.svg` and `outline.drawing.svg`, held byte for byte by the
  `Examples (PartCAD)` job like every other checked-in SVG and not on its `UNSTABLE` list. That job renders on one
  architecture; no second architecture was tried, and the floor is the one every exact drawing has (5.3): what is
  left is the kernel's arithmetic in the views' end points, rounded to a micron of paper.

## 7. The command line

### 7.1 The commands

```shell
# Design: an object
pc design export -t step :bracket
pc design export -t sim-mujoco:mjcf :cell
pc design export -t dxf -s :outline                        # the sketch, its layers and all
pc design render -t png --view iso --style shaded :bracket
pc design render -t mp4 --size 1080p --duration 12 :rover
pc design render -t dxf --section z=0:10 :bracket          # --section is new on the command line
pc design render -t //builtin/draft:pdf :bracket           # the drawing
pc design render                                           # every render: type the package declares, and its documents
pc design cam :bracket                                     # what `pc cam` is today

# Analysis: one scenario of one analysis of a part
pc cae export --fea -f loaded -t inp :bracket              # the solver's own deck
pc cae export --cfd -t vtu :duct                           # results, for ParaView
pc cae render --fea -f loaded -t png :bracket              # the picture, with its legend
pc cae render --fea -f loaded -t png --field von_mises --range 0:200 --deformation 50 --no-legend :bracket
pc cae render --dynamic -t webm --step 3 :bracket          # the third mode, oscillating
pc cae render --thermal -t glb :heatsink                   # coloured 3D geometry

# Simulation: one simulation of an assembly or a scene
pc qual sim export -f climbs -t mjcf :rover                # the model exactly as it was simulated
pc qual sim export -f climbs -t yaml --at after :rover     # what --after writes today
pc qual sim export -f climbs -t csv :rover                 # the trajectory
pc qual sim render -f climbs -t png :rover                 # the run on one sheet
pc qual sim render -f climbs -t png --at 2.5 :rover        # a snapshot
pc qual sim render -f climbs -t webm --from 2 --to 8 --view front :rover
pc qual sim render -f climbs -t glb :rover                 # the run, to walk around
```

- `pc design` is a new group, and **`pc cam` moves into it** as `pc design cam`, where the Digital Thread has it
  (decided). `pc cae` gains `export` and `render` beside `fea`, `dynamic`, `thermal` and `cfd`. `pc qual` gains a
  `sim` group beside `test` and `add`; it has no `run` (decided: not now).
- **Each command accepts its own verb's file types and names the other command for the rest** (decided; built):
  `pc design export -t png` answers "'png' is a render type, not an export one: pc design render -t png". With no
  `-t`, `export` writes the declared `export:` types and `render` the declared `render:` types and the documents.
  `svg` and `dxf` are both ([3.1](#31-the-verbs)). Which verb a type is of is the one answer `Shape` already gave for
  which section its configuration is layered from, now `output.type_section`: a type the built-in packages own is
  theirs wherever a package lists it - a `render: stl:` from before `export:` existed is the STL export, re-tuned, and
  `pc design export` writes it - and a type of a package's own is the section it declares it in. So `pc design export`
  and `pc design render` together write what `pc render` writes. It is asked **per object**, by the precedence that
  object's configuration is layered by - the package a `<package>:<type>` names, the built-ins, the object, its own
  package, the `-e` package - never by where the command was typed (built, in the review of stage 1): a type of a
  package's own is written for the objects it is of the verb for and passed over for the rest, which is said once per
  package with the command that writes theirs, and only a run nothing of which is the verb's is refused. A type no
  object can change - a `<package>:<type>`, a built-in one, a document - is refused before anything is built
  (`output.fixed_section`).
- `pc cae export|render` choose the analysis with `--fea`, `--dynamic`, `--thermal`, `--cfd`, `--warpage`, combinable, the way
  `pc qual test` chooses subtypes; none of them is every analysis the part declares. `-f` names a scenario and `-i` an
  implementation, as on `pc cae fea`. `-I`/`--impl-param <name>=<value>` is a parameter of the implementation for this
  run, spelled as `pc cae` and `pc qual test` already spell it (decided in the review of stage 1, in place of a new
  `--set`: one spelling); `-p` is a parameter of the *object*, here as everywhere ([17](#17-roadmap), the
  corrections).
- `pc qual sim export|render` take `-f` and `--plugin`, as `pc qual test --simulation` does.
- Built in stage 3 (part A): `pc cae export` and `pc qual sim export` (in a `sim` group under `pc qual`, `export`
  alone for now), each with `-I`; `-I` of a simulation is a parameter of its plugin, checked against the plugin's
  declaration before anything runs. A kept type is written byte for byte - one file as
  `<object>.<analysis>.<scenario>.<ext>` or `<object>.<simulation>.<ext>`, several or a directory under
  `<...>.<type>/` with the layout the record keeps (specification 7) - and a type that is not kept is refused before
  anything runs, naming the kept ones (specification 8); a run that wrote none of a kept type fails the export (below). A state is
  `-t yaml|json --at before|after` (`after` by default; `--at` with any other type is refused), written by
  `partcad_utils.simulation_state`, which `--before`/`--after` now write with too. Both commands always take the
  files' bytes back and write them under `-O` or the current directory: there is no daemon-side `output_dir` for a
  record's files, since they are named, not built, and a daemon path is what specification 20 rules out.
- Built in stage 4: `pc cae render` and `pc qual sim render`, with the groups the table below gives them but for
  the `data` group's `--field`, `--range`, `--colormap` and `--deformation`, which come with the fields (stage 6) -
  `--no-legend` alone is offered now - and `--step`, which has nothing to choose before a result has steps.
- Built in stage 6: `pc cae render --field`, `--range auto|allowable|<low>:<high>`, `--deformation` (the `data`
  group) and `--step` (the `moment` group), fields `field`, `range`, `deformation` and `step` of a `cae: render:`
  type, refused on `pc qual sim render`. `--colormap` is not built: one ramp is drawn, and choosing another is a
  change of its own. Each
  writes `<object>.<analysis>.<scenario>.<ext>` or `<object>.<simulation>[.<at>].<ext>` under `-O`, from bytes the
  daemon sends (`exported.write_renders`).
- An export or a render **runs what it needs**: `pc cae render` of a scenario that has no cached result runs the
  solver, exactly as `pc design render` builds the shape. It does not judge: only `pc cae <analysis>` and
  `pc qual test` exit non-zero on a finding or a failed validation.
- All of them are daemon commands ("Command boundary", `src/partcad_cli/AGENTS.md`): they read the package graph and
  drive wrappers. `-O` is resolved to an absolute path by the client; where one file is asked for by name, the bytes
  come back and the client writes them.

### 7.2 One vocabulary of options

Each group below is one module under `src/partcad_cli/click/`, as `viewport.py` and `video.py` are today, so a command
gains a group by a decorator and cannot spell it differently. Each option is also a field of the file type in
`partcad.yaml`, a parameter of the daemon method, and - where a tab draws that subject - a control in its panel.

| Group | Options | design export | design render | cae export | cae render | sim export | sim render |
|---|---|---|---|---|---|---|---|
| what | `OBJECT`, `-P`, `-r`/`...`, `-p`, `--exclude`, `--fast-only`, `-s -i -a -S` | yes | yes | part | part | `-a -S` | `-a -S` |
| which run | `--fea ...`, `-f`, `-i`, `-I` / `-f`, `--plugin`, `-I` | | | yes | yes | yes | yes |
| where to | `-t`, `-O`, `-e` | yes | yes | yes | yes | yes | yes |
| subset | `--filter`, `--compound` | yes | yes | | | | |
| camera | `--view`, `--viewport-origin`, `--viewport-up`, `--turn` | | yes | | yes | | yes |
| cut | `--section` (new) | | yes | | yes | | yes |
| look | `--style`, `--background`, `--no-visuals` | | yes | | (unlit) | | yes |
| canvas | `--size`, `--quality`, `--reproducible`, `--no-credit` (new) | | yes | | yes | | yes |
| overlays | `--with-ports`, `--with-interfaces`, callouts | | yes | | conditions, findings | | |
| data | `--field`, `--range`, `--colormap`, `--deformation`, `--no-legend` | | | | yes | | `--no-legend` |
| moment | `--at`, `--step` | | | | `--step` | `--at` | `--at` |
| video | `--fps`, `--duration`, `--speed`, `--from`, `--to`, `--playback`, `--preset`, `--append` | | yes | | `--fps --duration --preset` | | yes |
| documents | `--ignore-manufacturability` | | yes | | | | |

Two cells of the table as first written promised what nothing built, and the review of stage 6 found both (L5).
`pc cae export` has no `--step`: what it writes is a file the solver kept, byte for byte, which has no step for
PartCAD to choose, or a VTU of every field at every step, between which ParaView chooses - a step is a picture's
to pick. `pc cae render`'s video options were missing and are built (`video.result_video_options`): `--fps`,
`--duration` and `--preset`, the three a video of a result reads. A result's video turns once, swings once a second
or plays its steps over the whole of it, so `--speed`, `--from`, `--to`, `--playback` and `--append` have nothing
to say to it, and it has none of them.

`documents` is not a group of fields: it is the one option `pc render` had that is no field of a file type but of
the README and the instruction book a render writes beside its files, which no script writes. It is a module like
the rest (`documents.py`), so that `pc design render` is made of groups and nothing else (built).

A file type says which groups it reads, the way a `cae:` type says `reads: [force, gravity]` today - under the same
key, `reads:`, and as groups or as single options of a group, so that a file type that reads one option of a group
and not the next can say so: a video reads `[camera, look, size, quality, video]` - a size and a quality, and nothing
`reproducible` would change - and a DXF `[camera, reproducible, overlays]` (built: `output.OPTION_GROUPS`,
`option_reads`). Like `visuals`, it is the implementing package's word: it describes a script, so it is read from the
declaration that named the script's `path` for that object - the built-in package's, a package's that replaced it,
the object's own - and not from a layer that only re-tunes it (built: `output.declared_reads`). A type that says
nothing reads whatever it is handed, as far as PartCAD can tell, and is warned about nothing, which keeps every
package of the index as it is, and a type whose script was replaced and says nothing again is such a type.
A warning names an option as it is typed (`--no-visuals`, `--view`).
The subset and the cut are PartCAD's to do to the shape before any script is handed it, so every type takes them and
none lists them. Asked for an option it does not read, PartCAD says so, where today the option is handed over and
silently ignored; with no `-t`, an option is said only when no type the run writes reads it, since `--style shaded`
over an SVG and a PNG is the PNG's. The same answer is what tells a tab which controls to enable, in place of the
reasons hard-coded in the webview.

### 7.3 The commands there are

| Today | Becomes |
|---|---|
| `pc render` | a **hidden shim** (decided): not in `--help`, every option it has, the request it sends today - both sections, lax about `-t`. **Silent** (decided): it is in CI logs, in every `launch.json` `pc init` wrote, and in the index's READMEs. |
| `pc export` | the same (decided), but for what it writes: every type as the object's data, an `svg` or a `dxf` as `pc design export` writes it, and none with the credit line ([decision 26](#16-decisions-taken-in-review), [3.1](#31-the-verbs)) |
| `pc cam` | a hidden, silent shim of `pc design cam` |
| `pc cae fea\|dynamic\|thermal\|cfd` | unchanged: run, report, exit code. The model it writes is the scenario's default render. |
| `pc qual test --simulation` | unchanged. `--video` is `pc qual sim render -t webm`; `--before`/`--after` are `pc qual sim export -t yaml --at before\|after`. |
| `pc adhoc render`, `pc adhoc convert` | unchanged: the file-in, file-out twins of design render and export |
| `pc instructions`, `pc convert` | unchanged |

With `pc cam` moved, the groups of the command line are the groups of the Digital Thread but for one:

| Digital Thread | Command line |
|---|---|
| Requirements | `pc req` |
| Design | `pc design` |
| Analysis | `pc cae` |
| Manufacturing | `pc bom`, `pc instructions`, `pc supply` - three top-level commands ([16](#16-decisions-taken-in-review), decision 20) |
| Qualification | `pc qual` |
| Operations | `pc ops` |

## 8. Configuration

`export:` and `render:` stay what they are and where they are: the file types of an **object**. The same two words,
**nested** under the section a domain already has (decided), are the file types of its records:

```yaml
render:                    # of an object - as today
  png: {size: 1024x1024}

cae:
  fea:                     # a solver - as today, plus its nickname and what a run keeps
    path: fea.py
    extension: glb
    nickname: CalculiX
    keeps: [inp, frd]
  render:                  # of an analysis result
    png: {legend: true}
  export:
    vtu: {}

simulation:
  mujoco:                  # a plugin - as today, plus its nickname and the feed it hands over
    path: simulate.py
    format: mjcf
    nickname: MuJoCo
    feed: poses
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
- **The layers are devel's, for every command, old and new** (review M1): the built-in package < the package
  named with `-e` or `<package>:` < the object's package < the object's own section < the command line or request.
  A layer's keys reach whatever implements the type, and the highest layer that gives a `path` is the
  implementation (`Shape._output_layers`; docs/source/config_output.rst). **The rule Z1 put in its place - that a
  named implementation takes only the layers that name it - was wrong** (asked for in the review of stage 7, and
  withdrawn by the same reviewer after a re-check: a caller's `prefix` and parameters stopped reaching
  `feature_export_custom:stl` and `sim-mujoco:mjcf`, and `-e` came to beat the object's package). What answers the
  drawing's problems instead: a package that says its `svg` is reproducible gets a reproducible sheet - its word -
  and a tab's request says `reproducible: false` unless asked, as the top layer; a run over a package leaves out
  what any layer excludes, and `render.inline` asks no exclusion; the sheet's own extension (`draft.svg`) keeps it
  off the projection's file. A type a package declares under both verbs is the verb's wherever a package is named
  (review M2), and where a package *implements* it under one verb - gives it a script - that one: `pc export -e
  //builtin/draft -t svg` is `pc export -t //builtin/draft:svg`, unless the object or its package give the type a
  script of their own, which says more; a package that only tunes a type decides nothing (review P2: `pc export -e
  //own/tune -t svg` writes the export, as `pc export -t svg` does). An `-e` package that declares no such type
  contributes nothing under `pc render` and `pc export`, and is refused by name under `pc design export|render`
  (review M3). A layer that names another package's script brings that script and nothing else of the package - no
  `extension`, `prefix`, `exclude` or parameter of its declaration (review P1, which took back M5's "the named
  package's declaration is its base": devel wrote `named/plate.svg`, not `plate.mine.svg`). `-t <package>:<type>`
  takes none of that package's `exclude`, and `-e <package>` takes its exclude as a layer's, both as devel did
  (review P3); every spelling of a type is held to the verb as the package it names implements it, so that under `pc
  design render` each says what its shim says, and why (review P4). "Is no parameter of" is said by PartCAD itself
  (`shape._say_no_parameter`, review P5, which took back M4's `__said__`), once a request, and only of a `//builtin`
  package's script: of a key written in a package's or an object's layer naming that script that `//builtin`
  declares for no type running it. Never of an option on the command line - which options a type reads is what the
  `reads:` warning says - and never of another package's script, whose parameters PartCAD does not know; and never
  "is not used", since the key is handed to the script all the same (review Q6: under the shims, nine rows of a
  package naming `//own/impl2`'s script with a key of its own, and `--view` on another package's `svg`, said what
  devel never did). `tests/partcad_cli/unit/test_shims_golden.py` holds `pc render` and `pc export` to what devel
  f134a41 did for 54 commands over one workspace: the exit code, the paths written, and every warning and error said,
  normalised (review P11; the warnings since review Q16, with rows of a key given to another package's script and of
  `--view` on it, which the table before Q6's correction fails). `--record` writes what it was recorded from, the
  checkout's commit and version, into the table, and a test holds the file's name to it. `cae:` and `cam:` keep every
  layer, as they always did.
- **`//builtin/render` declares all three**: `render:`, `cae: render:` and `simulation: render:`, each naming the
  same scripts with that subject's defaults (lines on white at 512 for a part; unlit with a legend for a result;
  shaded at HD for a run).
- **View options are said once.** A scene's `render: png: viewport_origin` already aims a simulation's pictures
  (built), and the simulation's own `render:` comes before it (built, review E2 of the N re-check:
  `record_render.own_viewpoint` - the `qual: sim:` entry's, then the object's and its package's `simulation: render:`,
  each `png` and then `webm`), for the viewpoint a recording is made from (`simulation.snapshot_request`) and the
  default one a run drawn from its poses is drawn from (`simulation.said_viewpoint`; where neither says, the
  drawing's own corner, as before). That becomes the rule: the object's own `render:` entry of the same type is a layer under the domain's, for
  the camera, the canvas and the background.
- **`nickname`** (decided; built in the schema and on the built-in types) is a new key of every declaration that a
  person picks from a list - an output type, a `cae:` implementation, a `simulation:` plugin: a few words, shown as
  `<nickname> (<package>)`. It is added to `output-type` and `simulation-type` in
  `src/partcad_utils/schema/partcad.json` - `output-type` is what a `cae:` type is declared as, as an `export:`, a
  `render:` and a `cam:` one are; `cae-implementation` is the string a part names one by, which has nowhere to put a
  nickname - and to `output.RESERVED_KEYS`, so that it is never handed to a script as a parameter. A declaration
  without one is shown under its name. Neither it nor a render type's `reads:` is in the cache key of what a type
  writes (`Implementation.keyed_config`): naming a type, or saying what it reads, writes nothing again, and declaring
  both on every built-in type would otherwise have emptied every cache once.
- **`credit`** and **`legend`** are fields of a render type, `true` unless said otherwise (`credit` built in
  stage 2, see [5.3](#53-rendered-by-partcad); `legend` in stage 4).
- Built in stage 4 (`partcad.record_render`): `cae: render:` and `simulation: render:` in `//builtin/render`
  (`png`, `jpeg`, `glb` of a result; `png`, `jpeg` and the ten video types of a run), and the layering above, with
  one more layer than the list gives, asked for in the review of stage 3 part B: the implementing package's own
  section and then the **implementation's own `render:`** (`cae: fea: render: png:`, `simulation: mujoco: render:`),
  between the built-in package and a named one - how a solver's or a plugin's results are drawn is that package's
  to say first. The object's `render:` entry of the type lends only the view (`record_render.VIEW_FIELDS`). `reads:`
  takes two more groups, `data` (`legend`) and `moment` (`at`), and the video group `from` and `to`; `--section`
  cuts a result through `cae.client_model_async`, as the Analysis tabs do, and is refused for a recording. And one
  more, asked for in the review of stage 4: the object's package's **`cae: <analysis>: render:`** - "pictures of the
  FEA of my parts", said where the parts are - over that package's `cae: render:` and under the object; written
  there it was silently ignored, only the implementing package's being read. An option a type does not read is said
  once and then not handed to it: `-t mp4 --at 2` was a warning that `--at` is not used and then a failure because
  of it. A time names the frame being shown at it (the floor: frame k is shown from k / fps), a stretch takes every
  frame it touches (`--from 4.99 --to 5` of a five-second recording is its last frame), and a length is said to a
  frame's precision (`10.04 s`, not `10 s`). The schema types a record type's fields of one run (`legend`, `at`,
  `from`, `to`, `size`, `quality`, `background`) wherever one is written, and the daemon refuses a parameter of the
  wrong kind as invalid, with a sentence (`format: ["png"]` was a -32603 "unhashable type", `at: true` one second).
- `render` and `export` become reserved names inside `cae:` and `simulation:`, and inside a scenario and a
  `qual: sim:` entry, as `output_dir` is reserved in a section today. `keeps:` and `feed:` are new reserved keys of an
  implementation. Nothing existing changes meaning. (`keeps:` built in stage 3: `output.KEEPS_KEY`, in
  `RESERVED_KEYS` and out of `keyed_config`, a list or a map of `{desc, directory}` in the schema; read without
  running by `partcad.records.kept_by`.)

## 9. The daemon and the MCP server

Method names mirror the commands, as the registry says they do:

| Method | Is |
|---|---|
| `design.export`, `design.render` | `render.objects` with a `verb`; with `inline`, `render.inline` |
| `cae.export`, `cae.render` | the same body, the subject an analysis: `analysis`, `scenario`, `implementation` |
| `qual.sim.export`, `qual.sim.render` | the same body, the subject a simulation: `simulation`, `plugin` |
| `output.formats` | every type the **context** can write for a subject: its name, `nickname`, package, verb, extension, and the option groups it reads |

- One body, three subjects: resolve the subject, get its shape or record (running what is not cached), layer the file
  type, run the implementation, and either write under `output_dir` or return the bytes (`inline`, as attachments).
  The split between `render.objects` and `render.inline` becomes a parameter, as it is on `cae.analyze` already.
- `inline` returns **every** file a type wrote, not the newest one: a URDF and its meshes, a glTF and its `.bin`, a
  solver's case directory.
- `output.formats` is what "Save to ..." lists ([section 10](#10-the-digital-thread)). It reads declarations and
  builds, fetches and starts nothing, so it is asked whenever the dialog opens. `render.formats`, which answers for
  one package, stays.
- `live: true` on a render asks for the feed's events ([4.3](#43-a-feed-is-live-and-its-frames-live-in-the-cache)).
- Built in stage 1: `verb` and `section` on `render.objects`, each sent only when it says something, so that `pc
  render`, `pc export` and every older client are answered as they were. None of the six method names of the table
  was registered in stage 1; `pc design export|render` sent `render.objects`, which a daemon from before the verb
  answers as it always did. The six were to be registered in stage 3, when the body becomes one over three subjects
  (decided in the review of stage 1); stage 3 registers four and stage 4 the two renders (decided in the review of
  stage 3 part A, below).
- Built in stage 3 (part A): `design.export`, `design.render`, `cae.export` and `qual.sim.export` are registered.
  The first two are `render.objects` with the verb set (`render.inline` when `inline` is); `pc design export|render`
  send them and fall back to `render.objects` on a daemon that answers `-32601`. The two exports answer with every
  file of the type as an attachment and its name, and take and return no daemon path. `cae.render` and
  `qual.sim.render` are registered with stage 4 (decided in the review of part A): they have no body before the
  renders of that stage, and a registered name that answers nothing is one a client can call. In the review of
  part A, `inline` was made to return every file a type wrote (`beside`, beside the one `filename` names), and an
  export's answer one entry per run - `{stem, whole, files, model}` - out of which a client composes every name it
  writes (`partcad_utils.exported_names`).
- Built in stage 4: `cae.render` and `qual.sim.render` are registered. Their answer is an export's - `exports`,
  one `{stem, whole: false, files: [{name, content}]}` per run, and `extension` - so a client writes a render as it
  writes an export, and no daemon path goes in or out; every file a type wrote is in `files`. The MCP `execute`
  reaches both; their curated tools are stage 8's.
- Built in stage 5: `qual.sim.render` takes `live`, and draws a run whose plugin says `feed: poses` from its frames
  - `--view` and the rest of the viewpoint, `--size`, `--from`/`--to`, `glb` - running it only where its key is not
  cached ([4.3](#43-a-feed-is-live-and-its-frames-live-in-the-cache)). Every file an answer hands out - an export's
  kept files, a render, the pictures and the recording of `qual.simulate` - is sent from its file
  (`framing.FileAttachment`): opened when the answer is made, read as the frame is written, a segment to a client
  that reads attachments and streamed base64 to any other, so the daemon holds none of them whole. The client still
  reads a whole frame before it writes it, which is why `exportMaxSize` still bounds what one request hands out.
- `render.objects`, `render.inline`, `render.formats` and `export.part|assembly|scene` stay, answering as they do
  today - but that `export.part|assembly|scene` write the export of an `svg` or a `dxf` and nothing with the credit
  line, as `pc export` does, and `render.objects` and `render.inline` take `as_export` for it (the MCP `export`
  tool sends it to `render.inline`) ([decision 26](#16-decisions-taken-in-review)); `cae.analyze` and
  `qual.simulate` keep `inline`, so an older extension still gets its model, its pictures and its recording. The
  protocol stays additive: a parameter is sent only when it says something.
- The **MCP server** gets one tool per command (`design_export`, `design_render`, `design_cam`, `cae_export`,
  `cae_render`, `qual_sim_export`, `qual_sim_render`), a picture coming back inline where no path is given. Today's
  `render` and `export` tools stay as they are for a release, described as what they now are. A tool must not come to
  mean something its command does not, and today's `export` already does. Built in the review of stage 3 part A (Q3):
  the two send `design.render` and `design.export` with `inline`, falling back to `render.inline` on `-32601` as
  `pc design` falls back to `render.objects`, so each is held to its verb; `export` writes every type as the object's
  data, a picture's type without the credit line, and takes no `render` - a render is asked of the `render` tool
  ([decision 26](#16-decisions-taken-in-review), review S7 of stage 4) - and writes the files a type writes beside its
  own (`beside`), each name held to `partcad_utils.exported_names` and to the workspace.
- Built in stage 8 (part A): `output.formats` is registered. `subject` is `design` (the default), `cae`, `simulation`
  or `cam`, each with the parameters of the command that writes it, resolved as that command resolves them and
  never run; `verb` keeps one verb's. Each entry is a type's `name`, `type` (what `-t` takes: the name, or
  `<package>:<name>` where the subject's own layers do not reach it), `nickname`, `desc`, `package`, `verb`,
  `extension` and `reads` - the option groups it reads whole and the fields outside them, or null for a type that
  says nothing. The packages listed are the built-in ones and those the context has loaded: a package it has not
  loaded is not fetched to be listed, and a typed `<package>:<type>` still reaches it. The subject's layers are
  devel's (review M1): the built-in package's types, the object's package's and - for a named object - the object's
  own section's are listed by name, and one of theirs that names no script for a built-in type is that type tuned,
  one entry taking its extension (examples/feature_render listed its tuned `svg` beside the built-in one); PartCAD's drawing sheet as `//builtin/draft:<type>`; any other package's as
  `<package>:<type>`, or reached with `-e`, under the verb it declares the type in. Of an analysis, what its
  implementation keeps, and the types PartCAD writes from a result (`vtu`) only for an implementation that says
  `result: values` - one handing over a coloured model has nothing to write them from, and the run refuses them
  (found running the tools on the index's CalculiX, which was listed `vtu` and then refused it). `cam.route` takes `inline`,
  which writes each route into a directory PartCAD holds and answers it as `files`, a name and its bytes, in place of
  `filepath`. The MCP server's seven tools are built: each sends its command's method and parameters with the files
  sent back (`inline` on `design.*` and `cam.route`; the record methods never take a path), writes them under a
  `path` held to the workspace by the names `pc` writes them under, or - with no `path` - shows a PNG or a JPEG as
  the image and an SVG as text and asks for a path for anything else. A path is checked before anything is asked of
  the daemon. `render` gains `credit`; it and `export` are described as what they are and kept for a release.
- Added in the review of stage 8 part B1 (T7, T12, T15) and with B2: every entry says what sort of file it writes,
  `kind` - `picture`, `drawing`, `model`, `video`, `document`, or `data` for every export - from its verb, what it
  reads and the extension it writes, which "Save to ..." groups its list by; the answer says what each group of a
  `reads` holds (`groups`), so that a tab enabling its controls by what a type reads (10.2) expands it with the
  daemon's groups; a package listed under `not_loaded` is the one the declaration waits for (`//remote/solver`), not
  the first that would be fetched on the way to it (`//pub`); a package's README is listed with the extension it is
  written with (`md`); and with no context the listing is refused in words rather than answered with nothing.
- Corrected in the review of stage 8 part A (Q2-Q5, Q14). `output.formats` lists what is written, once, and nothing
  is fetched to say so:
  - **Nothing is fetched or started.** It runs under `partcad.context.without_fetching()`: a package is had if it is
    loaded or is a folder on this machine, and one that would have to be cloned, downloaded or asked of a repository
    plugin is not loaded but named, under `not_loaded`. What depends on it is not listed and what does not is: an
    object of a package not loaded lists nothing; a scenario whose solver is not loaded lists the record's pictures
    (`png`, `jpeg`, `glb`) and nothing of the solver's (its keeps, `vtu`, a video); a simulation whose plugin is not
    loaded, its states and its pictures. (Found: a fresh state directory cloned the index, CalculiX and Elmer to list
    an analysis's types.)
  - **Only what can be written is listed.** A video of a result only for a solver that says `result: values` (it is
    drawn from the fields), a type written from a result likewise; a trajectory (`csv`) and a 3D video (`glb`) of a
    run only for a plugin that says `feed: poses`. A simulation of an object that declares none, and a route of an
    object with no `cam:`, are refused in words. Documents are listed for what they are the documents of: `readme`
    for a package asked with no object, `pdf` and `html` (the instruction book) for an assembly - and
    `render.inline` writes an assembly's book and hands it back, and refuses any other document in words.
  - **One entry per type and verb: the one the layering resolves for this subject**, under the package whose
    script runs (`Shape._output_layers`: the top layer naming a `path`), with every layer merged for what is said of
    it and the extension the one written (`jpeg` is `.jpg`). Another package is listed as `<package>:<type>` only
    for a type it implements - gives a script of its own: not one it tunes, nor one that configures another
    package's script. A type the subject's own layers leave its kind out of stays listed, with `excluded: true`: the
    command line refuses it (`Project._excludes`), a tab's render asks no exclusion.
  - **Every entry has a nickname** - the declared one, or the type's name in capitals - and no two entries of one
    answer make the same `<nickname> (<package>)`, which is what the dialog shows: where two would, the type's name
    is added (`Shop sheet, sheet`), then the verb. `svg` and `dxf` are two entries each, the export (`SVG drawing`)
    and the render (`SVG`): two types under one name (decision 9).
  - **Refusals are words.** A package that cannot be loaded - a `partcad.yaml` that does not parse, said with its
    line and column - and an object that is not there or not of the `kind` said; a `verb` that is not one of the
    subject's, said as the subject's.
- Corrected in the review of stage 8 part A (Q1, Q8-Q13, Q15). The seven tools take what their commands take:
  - **A camera, a turn, a cut and a moment** are read by the command's own parser, which both clients now call
    (`partcad_utils.option_values`, under the CLI's click callbacks), and taken in the form an agent writes too:
    `[0, 0, 100]` or `"0,0,100"`, `30` or `"0,0,30"`, `{"z": [0, 5]}` or `"z=0:5"`, `2.5` or `"2.5"`. (Found: the
    schema typed each as a string the daemon refused, and refused the form it takes.) `tests/partcad_client/
    test_mcp_tools_live.py` sends every parameter of the seven tools through `pc mcp` to a real daemon: the design
    tools draw an SVG and write a STEP; the record tools are asked of a part that declares no run, and the daemon
    reads every option before it refuses in words of the part. `cae.render`, `qual.sim.render` and `render.inline`
    read their options before they resolve anything, for that; `qual.sim.render` refuses a section of a run drawn
    from its poses, which it had dropped without a word (found by that test).
  - **`path` is a directory**, as `-O` is, for all seven; one that is a file, or lies under one, is refused before
    the daemon is asked, and a write that fails is said in words. The workspace check at delivery is held by a test
    of its own: a link planted between the two checks is refused by the second.
  - **What is known before the daemon works is said first**: a type `output.formats` lists under the other verb
    names the tool that writes it; a type that cannot come back inline asks for a path; an inline picture is at
    most 2048 pixels a side and 8 MB, said in the schema and held.
  - **The schema against the commands**: `design_render` gains `filter`, `compound`, `speed`, `ports` and
    `ignore_manufacturability` (which `render.inline` now hands to an assembly's book); `design_export` gains
    `filter`; `design_cam` gains `kind`; `qual_sim_export`'s `at` is `before` or `after`, as the command's is. Two
    options are not offered, and the tools say why: `--append` and `--materialize` write on the daemon's side.
  - **The server's instructions and the skills** name the seven tools and `output.formats`: des-render,
    des-export, cae-add, qual-sim-add and mfg-add each say which tool is their command.

## 10. The Digital Thread

### 10.1 Save

Decided in review; built in stage 8 (part B1), as written below, with these particulars:

- **One dialog, `ide/vscode/src/common/saveTo.ts`**, which every Save reaches: the 3D and 2D tabs' floating button
  (hidden on CAM, which has a Save of its own for its settings), Draft's toolbar, the "Save" after "Analyse" and
  "Simulate", and the Explorer's `partcad.exportItem`, "Export...", one entry where the ten `exportToX` commands
  were, on sketch rows too. It asks the type first, then the daemon for the file, under a notification that cancels,
  and the place last, once what came back is known: a file for one, a folder for several.
- **The 2D tab is a PNG and Draft is `//builtin/draft`'s SVG sheet**; neither has a list of types any more, and what
  else either can be is in the dialog.
- **A save names no path on the daemon's side, in or out** (specification 20): it goes through one host command
  (`partcad.saveRequest`) that takes only the save methods, refuses `output_dir`, `path` and `output` from a webview,
  and makes `design.*` inline; a record's methods answer with the files. Several files are written under the folder
  by the names `pc` writes them under (`exportedNames.ts`, held to the client writer's rule by a Python test over a
  shared fixture).
- **What a render is drawn with is what the tab shows**: `designShown` (viewpoint, section, filter, overlays,
  callouts, a sketch's single view) and `recordShown` (field, range, moment); an analysis tab names its scenario.
- **Every state is said**: nothing to save yet (a scenario or a run not on screen, said before anything is asked), the
  daemon's sentence for a type that cannot be written, and a failure in its words. A type entry with no package (a
  simulation record's YAML and JSON, which PartCAD writes itself) is shown as `(PartCAD)`.

- **No "Drawn by".** Each tab draws with what is built in ([section 6](#6-what-is-built-in)). Which package writes a
  file is chosen where the file is written: in "Save to ...". "Analysed by" and "Simulated by" stay; they choose who
  runs, not who draws.
- **Draft, the analysis tabs and Simulation: a "Save" button in the toolbar, after the button that runs** -
  "Analyse", "Simulate". Draft has no such button, and its toolbar, without "Drawn by" and "Format", is "Save".
- **Design 3D and 2D: the same "Save" button floating in the top right corner of the view**, under the right panel
  when that is expanded, as the CMF chip and a finding's card float over the view today. The 2D tab's "Format" list
  goes with its toolbar.
- **"Save to ..." is a dialog** with an editable drop-down for the output format and the place to save to.
  - The list is every file type the current context can write for what the tab shows - built in, and from every
    package the context has loaded - from `output.formats`. Each is `<nickname> (<package>)`:
    `PNG (//builtin/render)`, `Drawing, PDF (//builtin/draft)`, `Drawing, PDF (//pub/feature/render/draftwright)`,
    `CalculiX deck (//pub/feature/cae/calculix)`.
  - It opens on what the tab shows, selected, and lists the rest by what sort of file each is - pictures and
    drawings, CAD data, models and documents, videos last, MP4 and WebM first among them - from the `kind` each
    entry of `output.formats` says ([section 9](#9-the-daemon-and-the-mcp-server)) (built in the review of B1, T7).
  - It is editable: typing narrows it, and Enter takes the first type left; text that names no type listed is offered
    last, and asked as either verb - `render.inline` with no verb for a design, `either` on `cae.render` and
    `qual.sim.render` - so that the daemon takes it as the hidden `pc render -t` takes a type, by whichever verb its
    package declares it under, and `<package>:<type>` reaches a package that is not loaded yet (T4). Text that *is* a
    type's `-t` or label, in any case and with space around it, takes that type before any type whose description
    only holds it - `svg` took a drawing writing `.svg` - and of a `-t` both verbs list, the render, one rule for the
    list, the text and Enter (the review of T, U2). With `either`, a type that is neither drawn nor kept is refused
    with both lists, so that `jpg` learns of `jpeg` (U5). A type the object's package leaves out of its own runs is
    marked, and saved all the same (T5); what the type said of the file it wrote - a drawing's sizes of hole left
    undimensioned - is said once it is saved, and a file the answer names and does not send is refused rather than
    written empty (U7).
  - A render is saved as the tab shows it, as far as a render can carry it (T6): the 3D tab's direction and up,
    section, links shown, `style: shaded`, the ticked overlays and callouts - which a shaded picture now draws, laid
    out as a projection lays them out, projected with its own camera and framed with the object (the review of T, U1:
    it drew none, and the log said it had) - at the view's own size bounded by the
    renderer's 7680 a side - not its perspective, pan, zoom or opacity, which a render does not have; the 2D tab's
    viewpoint, section, links, overlays, callouts and picture options; Draft's section and links; an analysis's or a
    simulation's run from its viewpoint, which for a recording names the run (T2) - served from a run recorded from
    there and refused otherwise, naming the viewpoints its runs are recorded from (the review of T, U3); asked from
    no viewpoint, the run recorded from where its declaration says - the simulation's own `render:`, else its
    scene's, else the built-in corner - served if it is recorded and run if not, which is said, and never a picture
    of a run recorded from elsewhere (review H3 of the G re-check) - and an analysis's section. Since
    10.2 is built, what of a run is drawn as well: an analysis's field, step, range and deformation where its controls
    drew it otherwise than the run did, and a simulation's moment where its time slider was let go somewhere (`--at`,
    which a video does not read and says so). A video is saved as the command line writes it, from what the tab
    shows: the type's own file, its own size, rate and codec; what the tab plays is a preview at the pane's size
    (the review of H6, which took back H6 of the G re-check - a video saved from either tab saved as the tab plays
    it, VP8 - and the size and rate of a watch that H5 had saved it at). An export takes none of those; an analysis's remesh where "Remeshed
    with" says otherwise than the scenario is part of which run it is, and goes with an export as much as a render
    (it was left out, and a remeshed run was saved as the scenario's own: found in stage 8 part B2).
  - The file crosses as bytes and the extension writes it (`showSaveDialog`), as the 2D tab's "Save..." does today:
    a type that writes files beside its own, a glTF's `.bin`, is saved whole under a folder (T1), which is asked about
    once before anything in it is replaced; an answer whose names collide, exactly or but for case, is refused by name
    (T10). Cancel stops the daemon's work and is said as a stop (T3).
- The Explorer's "Export" menu - ten formats and a path on the daemon's disk - opens the same dialog.

### 10.2 What the tabs gain from the model

Decided in review; built in stage 8 (part B2), in this order, as listed below, with the particulars after the list.
None of it precedes the command line: each tab asks what a command asks.

1. **Design 2D** shows the projection as SVG, or as a PNG where the style is shaded; style, background, size and turn
   join its panel.
2. **Design Draft** shows the built-in drawing, for a part, an assembly and a sketch.
3. **Simulation**: the viewpoint stops running the simulation; the run is watched as it happens (the live feed); a
   time slider asks for the frame at `--at`; pan and zoom on the pictures; and, with a poses feed, the run played
   **in the 3D view** - the animated glTF, orbit while it plays.
4. **Analysis**: the legend of [5.1](#51-the-legend-of-an-analysis) beside the model; a field and a range to choose,
   a deformation scale, a step or a mode to pick and play; a section; the conditions drawn where `boundary` says they
   are; findings pinned where `where` says. The mesh stays unlit - that reason stands.
5. **One pane for a list of runs**: `AnalysisView` and `SimulationView` are near copies of each other today.

As built:

- **Every control is enabled by what its file type reads** (`output.formats`, 7.2), asked once per run and per
  subject, and a control a type does not read is disabled, saying which type does not read which option - the
  webview holds no reason of its own. While it is asked, a control says so; an answer that lists no type at all is a
  daemon that could not say, which takes nothing away. Only what a type reads is sent.
- **Design 2D** is the SVG of its lines, or the PNG where the style is shaded; Style, Background, Size and Turn are in
  its panel. **Draft** is `//builtin/draft`'s sheet for a part, an assembly and a sketch, with the drawing's warnings
  shown with it.
- **Simulation**: a viewpoint draws the run's pictures from there, from what the run left, and runs nothing; a run
  is watched as it happens where its types list the animated glTF and the video (the feed events, `live: true`); the
  time slider, let go, asks for the frame at `--at`; the pictures pan and zoom; and a run with a poses feed plays in
  the 3D view, orbited while it plays.
- **Every video a tab plays is asked in VP8** (review E1 of the N re-check): `codec`, a field of every video type (the
  `video` group; `--codec`), is `vp8` in every `webm` the Digital Thread asks for - the watch, a plugin's recording,
  an analysis's Play. A VS Code webview plays a WebM only through Media Source Extensions, and the one these tests run
  in takes VP8 and no VP9 there, so a plugin's VP9 recording is drawn again in VP8 rather than played as it came, and
  the watched video is appended to a source buffer piece by piece as it lands (`videoFeed.LiveVideo`; a `blob:` URL of
  what had arrived, which is what it was, never played). What is saved is in its type's own codec. `pc ide state`
  reports what each video says of itself (`videos`: loaded, its length, what it is fed from, why it failed), which is
  how a watched run is tested to load in the real editor (`ide/vscode/src/test/suite/viewerVideoPlays.test.ts`).
- **Analysis**: beside a 3D result, the legend of 5.1 as the daemon composed it (`cae.analyze` answers `legend`, `bar`
  and `choices` for the result it hands over, from its file, once: N1 stands), the conditions drawn where `boundary`
  says they land and the findings pinned where they say (`at`), numbered as listed; Field, Step, Range and Deformation
  colour the model again through `cae.render -t glb` - in its place, from where it is looked at, with the run's
  solver and remesh, which is what makes it that run - and Play is its `webm`. A section is sent with each choice
  (review D9 of stage 8): what comes back is drawn as the cut over the result, on the whole result's scale, and
  Play stays the whole result, since a result that moves is not cut. The mesh stays unlit.
- **One pane**: `RunsPane` (`ide/vscode/src/webview/runsPane.ts`) holds the list, the toolbar - the field naming who
  runs a row, the button that runs it afresh, Save - and which run each answer is kept as; `AnalysisView` and
  `SimulationView` extend it, and keep what is theirs.

## 11. The plugins in the index

**Decided:** every simulation and CAE plugin the index holds is brought up to all of what this project adds. There
are eight, each a repository of its own, read here at the revision the index pins.

### 11.1 What they share, and where it goes

The plugins repeat each other, and the repeats are where they would come to disagree about a limit or a frame:

- the verdicts - a part yields, a safety factor is not met, a frequency is too low, a flow has not settled - are
  copied into four `fea_*.py`, three dynamic, three thermal and four CFD scripts;
- CalculiX carries its own colour ramp, level cut and GLB writer beside `cae_support`'s;
- `snapshot_raster.py`, the rasteriser the two simulation plugins draw with, is the same file in both, "kept
  identical rather than shared".

So the shared half lands in PartCAD's wrappers first, which is where `simulation.md` already says one implementation
of every rule lives:

- **a record writer** in `cae_support`: the mesh, the fields with their units, the steps, the limits, and the list
  of kept files - in place of `write_glb` (built in stage 3: the kept files and the manifest, `cae_support.Record`;
  built in stage 6: the result, `Record.result`);
- **the verdicts**, so that a limit is reported by every solver as the same structure: the quantity, its peak, the
  limit, the unit, and *where* on the part the peak is. Today the peak is a sentence in a warning and `where` is a
  label; the place is what lets a finding be pinned on the model, and the numbers are what the legend
  ([5.1](#51-the-legend-of-an-analysis)) prints (built in stage 3 and reworked in the review of part A to be the
  packages' own findings, so that moving the packages onto them changes no message: `cae_support.verdict`, `stress`
  (`yields`, `safety_factor`), `displacement`, `temperature`, `frequency`, `velocity`, `pressure_drop`,
  `flow_rate`, `turbulent`, `flow_not_settled`, `nothing_covered`, `unmatched_surfaces`. Each is a package's finding
  - `severity`, `message`, `where` a label, `limit` the parameter that decided it - with the numbers added as
  `kind`, `quantity`, `peak`, `threshold`, `unit` and `at`, a point; `limit` keeps the meaning the packages gave it,
  so the number a legend prints is `threshold`. A measured value that is not finite is an ERROR of its own
  (`cannot_judge`), where a NaN passed every check: a change of verdict, in the corrections below);
- **a feed writer** beside `wrapper_simulate.py`: frames written as they are made, atomically, into the spool.

The material's *name* never reaches a solver, only its numbers; the legend takes the name from the core, which
resolved it.

### 11.2 The simulation plugins

| | `partcad-sim-mujoco` | `partcad-sim-gazebo` |
|---|---|---|
| Kept for export | `mjcf`: the model, its meshes and the names sidecar are in the run directory already. Added: the time step, gravity and starting state the run used, which it overrides in memory today. | `world`: the copy that is actually run - sensors and systems added - kept under a stable name where today it is deleted; and the exported `scene.world` left as exported, where today it is rewritten in place. The server's log. |
| The feed | Named bodies and joint values at the feed's rate, written live, at the place `Film.watch` copies geometry poses today - whether or not a video was asked for. | Every pose message arrives live already and is thrown away unless a reading falls on it; each is written as it arrives. Gazebo publishes poses 60 times a second of wall clock, so a faster feed slows the run - the pacing it has for `samples` is extended to the feed. |
| Its own drawing | `Look`, `Film` and `snapshot_raster.py` stay as the fallback until its `partcad:` floor passes the release that draws; then about 1,300 lines and their tests go. | The same file, the same fate. |
| Also | The manifest says what the exporter added to the scene - a ground plane, a light, a height field - so that the core draws what the engine saw. | The image is pinned (it is `:latest` today); joint states are aligned to each frame. |
| Size | medium | medium to large |

Built in stage 5, on each plugin's branch of the same name. **MuJoCo**: the poses and each hinge's and slider's
position, written where `Film.watch` copies poses, whether or not a video was asked for; a manifest naming the ground
plane (its origin and normal), the lights and the height fields; the kept `mjcf` carries the step and the gravity the
run used (`ran_with`) - where it starts is the file's `start` keyframe already. **Gazebo**: the world that runs is a
copy of the one exported (`run_world`), which is left as the exporter wrote it; with a record the copy is kept under
a stable name, `<world>.run.world`, with the files it names and the names sidecar (`world`), and the server's log
(`log`), the server then started at `-v 3` with both of its streams read into it; each pose message is a frame where
one is due, the joints aligned to its instant; the pacing `samples` has is extended to the feed's rate; the image is
pinned by the digest of its manifest list. Both keep their own drawing as the fallback for a PartCAD from before.

### 11.3 The solver packages

All six run in a temporary directory and delete it; five keep it when an environment variable names one, for
debugging. Each is changed to write into the record's directory instead.

| Package | Analyses | Kept for export | Fields in hand | What it lacks |
|---|---|---|---|---|
| `calculix` (the default for FEA) | `fea`; `cfd`, which its README says does not work yet | `inp`, `frd` | von Mises, the displacement vector and the stress tensor, per node | No mesh file is written. Its own GLB writer, ramp and `trimesh` go, for the record writer. Large. |
| `elmer` (the default for dynamic and thermal) | `fea`, `dynamic`, `thermal`, `cfd` | `sif`, `msh`, `vtu`, its logs | every array of its VTU | Every frequency is computed and only the first mode is drawn: the modes are looped. The smallest change of the six. |
| `openfoam` (the default for CFD) | `cfd` | the case directory, `msh` | `U` and `p`, per cell, on polyhedra | Values are per cell, on a boundary with duplicated vertices. Medium. |
| `code_aster` | `fea`, `dynamic`, `thermal` | `comm`, `med`, `mess` | the displacement vector, von Mises, temperature | It writes no result file of its own - it dumps JSON - so an `rmed` is added. Nodes it cannot match are drawn as zero without a word. Medium. |
| `code_saturne` | `cfd` | the case directory, its EnSight results, `msh` | velocity and pressure, per cell | Whether its pressure is absolute is to be stated. Medium. |
| `moose` | `fea`, `dynamic`, `thermal`, `cfd` | `i`, `msh`, `csv`; an Exodus file, new | stress, temperature, velocity, pressure - and only the *magnitude* of the displacement | The displacement vector is sampled; modes beyond the first need a loop. Medium to large. |

What each hands over, built in stage 6 and checked against each solver's own output in the review of the packages
(and, for Elmer, code_saturne and MOOSE, against a run of the solver in its published image):

| Package | Fields in its result | Steps | Limits |
|---|---|---|---|
| `calculix` | `fea`: `von_mises` (MPa), `displacement` (mm, vector), `stress` (MPa, tensor: SXX SYY SZZ SXY SYZ SZX); `cfd`: `velocity`, `pressure` (absolute, outlets at 100 kPa) | one | the allowable stress, the displacement allowed; the speed allowed |
| `elmer` | `fea`: `von_mises`, `displacement`, `stress` (MPa, tensor - its six `stress_xx` ... `stress_xz` put back together), `nodal_force`; `thermal`: `temperature` (C); `cfd`: `velocity`, `pressure` (relative, outlets free at 0 Pa) | a mode a step in `dynamic`, each with its frequency | as CalculiX; the hottest allowed; the first natural frequency, a floor of the run |
| `openfoam` | `velocity` (m/s), `pressure` (Pa, relative to the outlets: kinematic times density), per boundary face | one | the speed allowed, its peak inside the flow |
| `code_aster` | `fea`: `von_mises`, `displacement` (no tensor); `thermal`: `temperature` (C) | a mode a step in `dynamic` | as Elmer |
| `code_saturne` | `velocity`, `pressure` (Pa, relative to 101325 Pa), per boundary face | one | the speed allowed, its peak inside the flow |
| `moose` | `fea`: `von_mises`, `displacement` (no tensor); `thermal`: `temperature` (C); `cfd`: `velocity`, `pressure` | a mode a step in `dynamic`, one solve each | as Elmer |

And for every one of them:

- **`scale_to_allowable` stops being a parameter of the solver.** Four FEA packages take it today, which makes the
  range of a picture part of the cache key of a run. It becomes `--range allowable`.
- A `nickname`; a README that says what is kept; tests of the record against a canned result. None of the six runs
  its tests in CI today - each builds its image and no more - so that is added with them.

### 11.4 What "all of it" does not reach

- **Steps.** No plugin computes more than one load step or time step: every analysis is static or steady. The only
  result with more than one state is a modal one, in three packages. The `steps` source and `--step` are in the
  model and have modes to show; a transient analysis is a new analysis, not part of this project.
- **CalculiX's `cfd`** is given its record when it runs. Making it run is that package's own work.
- **`vtu`.** One solver of six writes it. So `vtu` is Elmer's kept file, and for the rest an export PartCAD writes
  from the record.
- **A section through a result** cuts what the record holds: a surface, until a package hands over its volume.

### 11.5 The order they move in

PartCAD first: the record writer, the verdicts and the feed are released, and nothing that exists changes. Then each
plugin, with its `partcad:` floor raised to that release (they say `>=0.8.220` today). **Plugin floors are set to the
release this merges as, as the last step.** Until then a plugin branch's floor is one this branch's checkout
satisfies (it counts as the release after the version it states), and the comment beside it says in so many words
that the number is set when PartCAD's change is released: chasing it by hand went stale three times (stage 3 named
0.10.86, then 0.10.96 - and `devel` was at 0.10.96, a release with none of this, the evening it was named), and a
test that pins a number that has to move is a test that fails for no defect, so no plugin's test names one. Then the
index pins the new
revisions - on its `devel` first, and on its `main` only after that PartCAD is on PyPI, as "Releasing the two
repositories, in order" in `docs/source/contributing.rst` has it. A plugin from before and a PartCAD from after work
together throughout ([section 13](#13-compatibility)).

## 12. Documentation

Decided: in scope, and moved with the stage that changes what it describes ([section 17](#17-roadmap)).

| What | Where |
|---|---|
| The commands, their options, the shims | `docs/source/cli.rst`; `src/partcad_cli/AGENTS.md`; `README.md` |
| The sections, `nickname`, `credit`, `legend`, `keeps`, `feed`, a type that is both | `docs/source/config_output.rst`; `docs/source/plugins/output.rst`, `analyses.rst`, `simulations.rst` |
| Each tab, and "Save to ..." | `docs/source/digital_thread/lifecycle/design*.rst`, `analysis*.rst`, `simulation.rst`, `qualification.rst`; `docs/source/tools_vscode.rst`; `ide/vscode/README.md`, `AGENTS.md`, `docs/partcad-viewer.md` |
| The methods, the live feed, `collect` | `src/partcad_service_json_rpc/AGENTS.md`; the root `AGENTS.md` (`partcad_utils.feed`; "Every container PartCAD starts ...") |
| The agents' skills and the MCP tools | `ai-agents/`; `src/partcad/ai_agents`; `server.json` if a tool is named there |
| This record's neighbours | `docs/design/simulation.md` (its contract, cache and roadmap sections) |
| The screenshots | `docs/source/images`, retaken with `dev-tools/screenshots/shoot.mjs` (`docs/notes/screenshots.md`) |
| The examples | every `README.md` and picture under `examples/`, rendered again; `examples/feature_cae`, `feature_simulate*`, `feature_render*`, `feature_export*` rewritten to the new commands |
| The translations | `docs/update-translations.sh`, in one commit of its own at the very end of the project, not per stage (decided in the review of stage 1: the catalogs were already some 45,000 lines behind `devel`'s English when stage 1 began) |
| Each plugin | its `README.md` and `partcad.yaml` `docs:`; the index's entry for it |

## 13. Compatibility

- **Packages**: no `partcad.yaml` changes meaning; the new keys are additive, and the nesting of
  [section 8](#8-configuration) needs none of the staged migration "Branches, releases and breaking changes"
  describes. A package's own `render:` type is handed two fields it has not seen, `credit` and `legend`, and ignores
  what it does not read.
- **Commands**: `pc render`, `pc export` and `pc cam` keep every option and behaviour, but for one change to what
  `pc export` writes ([decision 26](#16-decisions-taken-in-review)): every type as the object's data and none with
  the credit line. A `pc export -t dxf` of a 3D part now carries its hidden edges on a `Hidden` layer of their own,
  where at f77899a only the visible ones were written, and `PARTCAD_*` header properties saying what the object is;
  a `pc export -t svg` is the drawing as data likewise. Where each file goes is as it was. `.github/workflows`,
  `features/`, the examples' READMEs and the agent skills go on working unedited, and are moved to the new spellings
  in their own commits.
- **Pictures change, once**: the credit line is on every picture, and a rendered `svg` or `dxf` is flattened. So
  everything rendered under `examples/` changes in the commit that brings each in, and whatever read layers out of a
  *rendered* SVG reads them out of the export from then on.
- **`launch.json`**: `launch_config.py` recognises its own entry by `command.split()[:2] == ["pc", "render"]`. It has
  to recognise both spellings before it writes the new one, or re-running `pc init` adds a second "Render" beside the
  first.
- **Plugins**: a `cae:` implementation that writes a coloured GLB and a `simulation:` plugin that records a WebM are
  served as they are ([3.2](#32-the-subjects-and-what-each-leaves-behind)) until they are updated
  ([section 11](#11-the-plugins-in-the-index)). What they cannot give - another field, another viewpoint - is said,
  with the reason, rather than re-run.
- **Clients**: an older extension, the FreeCAD addon and an agent's `execute` reach the methods they reach today.
- **The mesh feed** (stage 9) is additive: `feed: mesh` and `frames: mesh` are new values, which the schema of an
  older PartCAD refuses, so a plugin or a package that says either declares the release that reads it in its
  `partcad:` (`partcad-render-vdmc` says `>=0.10.108`). A poses run's key, frames and pictures are as they were.
- **Encoding** (decided): `video_encode.py` gains a second backend, the FFmpeg of the `imageio-ffmpeg` wheel the
  plugins already use, for the plain case - frames to a file. Text, a logo and sound stay GStreamer's. Without it,
  moving the fusing into the core would take a simulation's video away from every machine that has neither GStreamer
  nor Docker, which today gets one from the plugin. Built in stage 4: `video_encode.backend` - GStreamer where
  it is found, FFmpeg where it is not (the `imageio-ffmpeg` wheel's, `PC_FFMPEG`, or the `PATH`'s),
  `PC_VIDEO_ENCODER` to choose - with `video_encode.pipeline`, `decode_frames` and `discover` answering the same
  either way; a video asking for text, a logo, filters or sound on FFmpeg alone is refused by name.

## 14. Prototypes: what was run and measured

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
`cae_support.write_glb` as five of the six solver packages write their model (991 KB); CalculiX writes the same
kind of file with its own code.

- Read back and drawn unlit through `Painter`, with the ramp as a bar: 168 ms. On interior pixels the colours are the
  file's to within 3 in 255, and within 1 for 99.9% of them - provided the tone mapping is skipped as well as the
  light, which is the whole of the "unlit" mode.
- From the field instead of the colours: re-coloured over half the range and drawn deformed 60 times over, 212 ms;
  fifty frames of it oscillating, fused to a WebM, 10.4 s.

So `pc cae render -t png|webm` is the core's rasteriser plus an unlit switch, and a legend, a range and a deformation
need the solver to hand over **the field**. Most have it in hand at that point;
[section 11](#11-the-plugins-in-the-index) says which do not.

## 15. Specifications

Each is a requirement and the scenario that pins it.

1. **A verb accepts its own types.** `pc design export -t png :cube` exits non-zero and names
   `pc design render -t png`. `pc export -t png :cube` writes `cube.png`, as today - without the credit line
   ([decision 26](#16-decisions-taken-in-review)).
2. **No `-t` writes the verb's declared types.** In a package declaring `export: step:` and `render: png:`,
   `pc design export` writes the STEP files only, `pc design render` the PNGs and documents only, `pc render` both.
3. **The shims are invisible and identical.** `pc --help` lists none of `render`, `export` and `cam`; each sends the
   request it sends today, and says nothing more than it says today - with one exception, and it is few lines: what
   announces a wait is said under every command, the shims included, because it is about the machine rather than the
   command (review Q7). That is a sandbox being made, a set of packages being installed into it, and an exact
   projection that has run five seconds; each once.
4. **A type that is both.** `pc design export -t dxf -s :outline`, read back as a sketch, has the layers it had.
   `pc design render -t dxf -s :outline` has one layer, no metadata, and the credit line.
5. **A render does not run the producer.** After `pc qual sim render -t webm :rover`, the same command with
   `--view front`, `--size 480p` or `--from 2 --to 4` logs no simulation run; likewise `pc cae render` with another
   `--field` or `--range`.
6. **A gate draws nothing.** `pc qual test --simulation :rover` on a machine with no encoder passes or fails on its
   validation, writes no picture and warns of none missing.
7. **An export is the producer's own file.** `pc cae export --fea -t inp :bracket` writes bytes identical to the deck
   the solver was run on. `pc qual sim export -t world :rover` writes the file `gz sim` was started with, and the
   scene that was exported for it is byte for byte what the exporter wrote.
8. **A type that is not kept is refused by name.** `pc cae export --fea -t msh` against CalculiX, which writes no
   mesh file, answers with the types it does keep.
9. **A snapshot is a frame.** `pc qual sim render -t png --at before` is the picture on the left of the sheet and of
   the tab; `--at` past the end is refused with the run's length.
10. **The sheet of a run.** `pc qual sim render -t png :rover` has the simulation's `desc` across the top, `before`
    on the left, `after` on the right, and says whether the validation held.
11. **The legend says pass or fail.** Of a part loaded past its material's yield, `pc cae render --fea -t png` says
    the test failed and the material failed, naming the material, its limit and the peak. Of the same part within
    it, that both held. With `--no-legend` there is no legend.
12. **The credit line.** A `png`, a `jpeg` and every frame of a video carries "Rendered by PartCAD" in its bottom
    left corner, never cut off, and on a background it can be read against; with `--no-credit` the picture is the
    same in every other pixel. A rendered `svg` or `dxf` carries it in a strip under the drawing: every element of the
    drawing is the same, and the canvas is taller by the strip the line stands in. A drawing sheet's size is the
    paper's, so it grows no strip: the line is in the margin ISO 5457 leaves under the frame, its capitals as high as
    the title block's labels (1.8 mm) and centred in the margin's height (`credit.on_sheet`). A `glb` and an export
    carry none.
13. **A legacy producer is served.** With a plugin that leaves only `video.webm`, `-t mp4 --from 1 --to 3` writes a
    two-second MP4; `--view front` is refused, saying the recording is from one viewpoint and which.
14. **An unread option is said.** `pc design render -t dxf --style shaded` warns that `dxf` reads no `--style`.
15. **One viewpoint, said once.** A scene's `render: png: viewport_origin` aims `pc design render -t png`,
    `pc qual sim render -t png` and `-t webm` of it, unless the simulation's own `render:` says otherwise.
16. **Colours are the answer.** A pixel inside a face of `pc cae render -t png` is the colour map's colour for the
    value there, whatever the viewpoint.
17. **A feed is live and leaves no files.** `pc qual sim render -t webm` of a ten-second run has a growing file
    before the run ends. A run stopped halfway leaves a WebM that plays what ran. Afterwards the output directory
    holds the video, and no frame is anywhere but in the cache.
18. **What a tab opens on is built in.** In a workspace that imports nothing from the index but a solver and a
    simulator, every tab draws and every built-in format of "Save to ..." writes. With no index at all, the Design
    tabs do.
19. **"Save to ..."** lists `<nickname> (<package>)` for every file type the context declares for what the tab
    shows, and a typed `<package>:<type>` is written.
20. **Bytes cross, paths do not.** Every method that returns a file returns attachments; no new method takes or
    returns a path on the daemon's disk.
21. **`pc init` after the rename** leaves one "Render" entry in a `launch.json` that had one.

## 16. Decisions taken in review

| | Decided | Where |
|---|---|---|
| 1 | `pc export` is a hidden shim, as `pc render` is, and both are silent. | [7.3](#73-the-commands-there-are) |
| 2 | The new commands accept their own verb's file types only. | [7.1](#71-the-commands) |
| 3 | `pc qual sim` has `export` and `render`, and no `run` for now. | [7.1](#71-the-commands) |
| 4 | `cae: render:` and `simulation: render:` are nested under the domain's section. | [8](#8-configuration) |
| 5 | A result record is glTF, with the fields as values; `vtu` is a kept file and an export. | [3.2](#32-the-subjects-and-what-each-leaves-behind), [11.4](#114-what-all-of-it-does-not-reach) |
| 6 | Animated glTF comes before V-DMC, and is built in. | [4.5](#45-two-3d-videos) |
| 7 | A machine with no GStreamer encodes with the FFmpeg of a wheel. | [13](#13-compatibility) |
| 8 | A feed is live. Its frames are in the cache only, but for a snapshot somebody asked for; evicting them is another project. | [4.3](#43-a-feed-is-live-and-its-frames-live-in-the-cache) |
| 9 | `svg` and `dxf` are both: layers and metadata kept as an export, flattened and visual only as a render. | [3.1](#31-the-verbs) |
| 10 | The command line's groups follow the Digital Thread's: `pc cam` becomes `pc design cam`. | [7.3](#73-the-commands-there-are) |
| 11 | The legend of an analysis says whether the test and the material failed. | [5.1](#51-the-legend-of-an-analysis) |
| 12 | A whole run renders as one picture: the description, before, after, a legend. | [5.2](#52-the-sheet-of-a-run) |
| 13 | What the Digital Thread does by default is in `//builtin`. | [6](#6-what-is-built-in) |
| 14 | "Drawn by" is dropped: one drawing, built in. | [6.1](#61-the-drawing), [10.1](#101-save) |
| 15 | "Save" after the run button on Draft, the analysis tabs and Simulation, floating top right on 3D and 2D; "Save to ..." lists `<nickname> (<package>)`; `nickname` joins the schema. | [10.1](#101-save), [8](#8-configuration) |
| 16 | "Rendered by PartCAD" on every picture and frame, but for 3D formats and `--no-credit`. | [5.3](#53-rendered-by-partcad) |
| 17 | Every simulation and CAE plugin in the index is updated. | [11](#11-the-plugins-in-the-index) |
| 18 | The documentation is updated with it. | [12](#12-documentation) |
| 19 | What was found on the way is fixed in this project. | [17](#17-roadmap) |
| 20 | `pc bom`, `pc instructions` and `pc supply` stay where they are: moving them under one group is three more shims and no part of export or render, and not this project. | [7.3](#73-the-commands-there-are) |
| 21 | The drawing is PartCAD's own, `//builtin/draft`, from the layout half of the CADCraft package, drawn with what `//builtin/render` has; none of the three packages is carried whole. | [6.1](#61-the-drawing) |
| 22 | Draft's toolbar is "Save" alone: no "Draw" button is added for the sake of the row. | [10.1](#101-save) |
| 23 | Every example is rendered again with the credit line, once, in stage 2, rather than `credit: false` in `examples/partcad.yaml`. | [5.3](#53-rendered-by-partcad) |
| 24 | A package's render type is handed `credit` and the function that draws it; PartCAD does not stamp the pictures it is handed back. | [5.3](#53-rendered-by-partcad) |
| 25 | "Every plugin, in full" stops where 11.4 says: no transient analysis is added, and CalculiX's `cfd` is not made to work, by this project. | [11.4](#114-what-all-of-it-does-not-reach) |
| 26 | 2026-12-15, by the owner: "'pc export' (for DXF and SVG included) must not add any 'rendered by'. Only 'pc render' can if not forbidden explicitly." `pc export` and the daemon's `export.part\|assembly\|scene` write every type as the object's data and none with the credit line; an `svg` or a `dxf` is what `pc design export` writes; where each file goes and which objects are written stay as they were. It replaces 3.1's "the shims keep today's answer for both commands: the render". Ruled in the review that followed: a thing called export never adds the line, so the MCP `export` tool is `pc export` too - `render.inline` with `as_export` - with no `render` flag and no overlays; a render is the `render` tool's. **Open for the owner** (review P9): the export form of a projection takes the object's declared viewpoint (`viewport_origin`, `viewport_up`, `view`) from its `render:` section when its own `export:` says none - `pc export -t svg :box` under `render: svg: viewport_origin: [0, 0, 100]` is the top view at `pics/box.svg`, as on devel; line weights and everything else stay the render's. | [3.1](#31-the-verbs), [7.3](#73-the-commands-there-are), [9](#9-the-daemon-and-the-mcp-server), [13](#13-compatibility) |

## 17. Roadmap

Each stage ships on its own and leaves everything before it working. The documentation
([section 12](#12-documentation)) moves with the stage that changes what it describes.

| | Stage | Touches | Proves it |
|---|---|---|---|
| 1 | **The commands.** `pc design export\|render\|cam`; `pc render`, `pc export`, `pc cam` hidden; verbs held to; the option groups as modules; `--section`; `verb` on the daemon; `nickname` in the schema; `launch_config` reads both spellings; the corrections below | `partcad_cli`, `operations.py`, `launch_config.py`, `schema/partcad.json` | specifications 1-3, 14, 21; `test_command_help`, `test_command_boundary`, `test_param_option` |
| 2 | **What a design's picture carries.** The credit line; `svg` and `dxf` as exports with their layers and metadata, and flattened as renders; everything under `examples/` rendered again | `builtin/render`, `builtin/export`, `wrappers`, `examples/` | 4, 12 |
| 3 | **Records and exports.** An analysis caches a directory with a manifest; `keeps:`; `-I`/`--impl-param` on the new commands; `pc cae export`, `pc qual sim export`; four of the six method names of section 9 (the two renders with stage 4); the record writer and the verdicts in `cae_support` | `shape.py`, `simulation.py`, `cache_artifacts.py`, `cae_support.py`; `keeps` in the eight plugins | 7, 8 |
| 4 | **Renders of what there is.** The sheet of a run from its two pictures; a recorded WebM trimmed, transcoded and sampled; the coloured GLB as a picture with the verdict in its legend; the FFmpeg backend. With it, [decision 26](#16-decisions-taken-in-review): `pc export` and `export.part\|assembly\|scene` write exports and no credit line | `builtin/render`, `raster_scene.py`, `video_encode.py`; for decision 26 `shape.py`, `operations.py`, `commands/export.py` | 10, 13, 16; no plugin changes; decision 26 in `test_drawing_verbs`, `test_export_methods`, `test_design_verbs` and `design.feature` |
| 5 | **Feeds.** `partcad_utils.feed`; frames live out of a sandbox and out of a container (`collect`); frames as cache entries; posing; pictures and video out of a run's key; animated `glb` | `simulation.py`, `wrapper_simulate.py`, `runtime_python.py`, `containers`, `container_service.py`, `builtin/render`; the two simulation plugins | 5, 6, 9, 15, 17 |
| 6 | **Fields, not colours.** The result record; fields, limits and modes; the legend with the material; `vtu` and `csv` | `cae_support.py`, `builtin/render`; the six solver packages | 11, 16 |
| 7 | **The drawing.** `//builtin/draft` | `builtin/draft`, `pyproject.toml` | 18 |
| 8 | **The Digital Thread** ([section 10](#10-the-digital-thread)), and the MCP tools | `ide/vscode`, `mcp_server` | 19, 20; the viewer suites; retaken screenshots |
| 9 | **The mesh feed and `vmesh`**, as a package | a new `partcad-render-vdmc` | a round trip through the reference decoder |

Each stage starts when the review of the one before it says so.

**The corrections** (decided: part of this project). Found while reading; each is fixed in the stage named.

| What is wrong | Where | Stage |
|---|---|---|
| `pc export` and `pc render` are said to "differ in their defaults"; they differ in the options they offer and in a log label | `docs/source/config_output.rst` | 1 |
| "`pc qual test` and `pc qual test --simulation` are the older spellings of" themselves - a rename applied to its own history | `src/partcad_cli/click/commands/qual/__init__.py` | 1 |
| The flag is named `--validation-simulation`; it is `--qualification-simulation` | `ide/vscode/src/webview/simulation.ts` | 1 |
| `pc ide view`'s tab flags are listed as `--validation-test`, `--validation-simulation` and two of the four `--operations-*`; they are the four `--qualification-*` and the four `--operations-*` (found in the review of stage 1) | `docs/source/cli.rst` | 1 |
| `_TAB_HELP` has no entry for `cam` | `src/partcad_cli/click/commands/ide/view.py` | 1 |
| Requirements is said to appear "only for an object that declares any"; it is offered for every object that can declare one | `ide/vscode/src/webview/messages.ts`; `docs/source/digital_thread/lifecycle/index.rst` | 1 |
| A simulation plugin is said to be named in `simulation:`; the key is `path` | `docs/source/cli.rst`; `docs/design/simulation.md` | 1 |
| The command file `commands/sim.py` and the chapter `docs/source/simulation.rst` are named, and neither exists; the request, the result and the cache key are listed without `snapshot` and `video` | `docs/design/simulation.md` | 1, and rewritten at 5 |
| A scenario's `params:` were said to sit "under what `-p` says for one run", where `-p` is a parameter of the object | `docs/source/cli.rst` - already corrected on `devel`, which added `-I`/`--impl-param` for a parameter of the implementation for one run; and the new commands take that same `-I` | 1; 3 |
| CalculiX is said to be the default CFD implementation; OpenFOAM is | `partcad-cae-calculix/README.md` | 3 |
| The `supply_*` and `prices` tests replaced `partcad` with a fake package and reached the real `partcad.supply_quote` through it, which works only when a test before them in the same worker imported it - an order dependence CLAUDE.md forbids, hidden by the order a serial run happens to keep (found in the review of the stage 1 fixes) | `tests/partcad_service_json_rpc/test_operations.py` (`install_fake_supply`) | 1 |
| A video whose frame row is not a multiple of four bytes - `--size 480p`, 854 pixels of RGB, 2562 bytes - comes out sheared, credit or not (found in stage 2): `rawvideoparse` takes a row of `format=rgb` to be padded to four bytes, 2564, while the frames are written packed, so every row starts two bytes later than the one above it; and `decode_frames` reads `width*height*3` bytes a frame from a `video/x-raw,format=RGB` that GStreamer pads the same way, so it shears what it reads back too. A few lines, and the encoder half tried: `plane-strides=<width*3>` on both `rawvideoparse` elements (the new frames and the prefix) makes an 854-wide frame of vertical stripes come back vertical; `decode_frames` reads rows of `width*3` rounded up to four and drops the padding. A width whose RGB row is a multiple of four - 640, 1280, 1920 - was never affected. Fixed in stage 4 (`Pipeline.plane_strides`, `row_stride`), pinned at 854 by both encoders | `src/partcad/builtin/render/video_encode.py` (`Pipeline.argv`, `decode_frames`) | 4 |
| `test_upgrade_never_touches_the_package_graph` ran `pc upgrade`'s real hook, which stops every PartCAD daemon of the user in every state directory: three daemons alive, that one test run, none alive, and an export in flight died with "the PartCAD service closed the connection" (found in the review of stage 3 part A) | `tests/partcad_cli/unit/test_upgrade.py` | 3 |
| Stage 3 part A was said, in its commits and its documentation, to change no cache key ("in no cache key", "asked as it always was"); every analysis's and simulation's key moved, once (found in the review of part A) | this record, 3.2 | 3 |
| A solver that answered NaN passed every limit: each package compares with `>` or `<`, and a NaN compares false - but Elmer's thermal and dynamic checks are written the other way round and failed it, with "nan C" in the sentence. Decided in the review of stage 3 part A: a measured value that is not finite is an ERROR of its own, "its answer cannot be judged", whether a limit is set or not, naming no `limit`, written as plain JSON (`cae_support.cannot_judge`); a limit that is not finite is compared as the packages compare it, a NaN or an infinite ceiling judging nothing. A deliberate change of verdict, made in every package as it moves onto the shared verdicts (part B) | `cae_support`; the six solver packages | 3 |
| An export's files cross in the daemon's memory: `framing.encode_message` writes an attachment from the bytes it is handed, so the daemon reads every kept file it hands out first, and one export is bounded by `exportMaxSize` (2 GB unless set), refused by its size before anything is read (found in the review of stage 3 part A). Sending an attachment from its file is not a change of `framing` alone: the socket, named-pipe and stdio writers each write a segment as bytes, a peer that reads no attachments is sent base64 inside one JSON body, and the client reads a whole frame before it writes - each would have to stream. The stage that sends files of that size - frames and recordings out of a run - is the one that needs it. Built in stage 5 on the daemon's side (`framing.FileAttachment`, [section 9](#9-the-daemon-and-the-mcp-server)): the socket, named-pipe and stdio writers read a file as they send it, and base64 is streamed into the body; the client still reads a whole frame before it writes, so `exportMaxSize` stays | `partcad_utils.framing`, `transport/stdio.py`, `win_pipe.py`, `partcad_client.client` | 5 |
| Sentry took every feed event as a CRITICAL log record and serialised it, some 10 ms a frame; and the timeout window's markers reached Sentry as events, where the process and action markers are dropped before it (found in stage 5) | `src/partcad_utils/logging_remote_server.py`, `src/partcad_utils/telemetry_sentry.py` | 5 |
| In `mount` mode a container bound no `type: local` dependency outside the home directory, the temporary one, the state directory, the installation and the workspace root: the wrapper was handed the package by path and failed with `FileNotFoundError` naming it, where `upload` mode, which sends the files, worked (found in stage 3 part B, running CalculiX from a checkout beside the workspace). Every package the context loaded from this machine's files is in the mount set now, for the `docker` sandbox, KiCad and a plugin's `container:` alike (`container_mounts.package_paths`), read again before every command because a context loads packages as it is asked for them; a set that grew is a container of its own under a name of its own, replacing none, and in a dev container a package on none of its mounts is refused by name | `src/partcad/container_mounts.py`, `src/partcad/runtime_python_docker.py` | 3 |
| A run that kept none of the type asked for - one its implementation or plugin keeps, and that this run did not write or none of which can be handed out - was "said, not failed": `pc qual sim export -t video` on a run that recorded none exited 0, having written nothing, with one WARNING (found in the review of stage 3 part B). A command that wrote nothing of what it was asked for has failed: the run is said once, at ERROR, with why, and named under `failed`, and the command exits 1 after writing what the other runs kept - both commands; nothing is said of a type nobody asked for. And a simulation that could not run under `pc qual sim export` was said only at DEBUG (the export asks the run not to report, to keep the validation's verdict out), so "the log above says why" pointed at nothing: the export says it at ERROR itself | `src/partcad_service_json_rpc/core/operations.py` (`cae_export`, `qual_sim_export`), `src/partcad/records.py`, `docs/source/cli.rst`, `docs/source/config_output.rst` | 3 |
| A record's path swapped for a link while its run had it still reached the link's target: a cache hit emptied the record through no link and then put the cached files back by its path (`cache_artifacts._destination`, `realpath`), so a process the implementation left behind looping `rmdir; symlink(victim, rec)` had the victim's files overwritten - and every other step re-opened the record by path as well, though it was said to be "opened once" (found in the re-check of stage 3). A run now opens its record once, through no link (`records.Opened`, a string that is its path and holds the descriptor), from before it is emptied until whoever asked for the run has read it; emptying, the cache's restore (placed relative to the descriptor, `cache_artifacts._HeldStaging`), the model going in, the store and every read go through that descriptor; and a record whose path no longer names that directory, by device and inode, when it is stored or handed out is neither. Windows has no `dir_fd` and is its path there: each directory on the way is asked of `lstat` and then used by its path, a known limit; the file at the end is held to the one `lstat` found, by what its own handle says it is (`records._open_by_path`), and one that another handle holds for a moment - a frame the producer's rename has just put in place, refused as "Permission denied" - is asked again, within one wait for a whole drain or a record read whole (`records.one_wait`). A link or a directory at `<record>.lock` is removed and the lock made anew, never followed | `src/partcad/records.py`, `cache_artifacts.py`, `shape.py`, `simulation.py`, `src/partcad_service_json_rpc/core/operations.py` | 3 |
| How an object is drawn and written out reached the key of what it is: the object's own `render:` and `export:` blocks were hashed with its geometry, so editing a picture's size ran its analyses and simulations again, and `cae: {render: ...}` alone left an empty `cae:` in the key (found in the review of stage 4) | `src/partcad/shape.py`, `src/partcad/thumbnail.py`, `src/partcad/qual/plugin.py`; this record, 3.4 | 4 |
| Below its floor a result's legend was cut or overlapped, silently: the last row cut by the edge and the colour bar gone at 300x300, no verdict drawn at 200x200, the credit line across the bar (400x420) or over the red verdict (300x320, 240x260), the title broken mid-word; and the sheet of a run gave its two pictures what its text left (found in the review of stage 4) | `src/partcad/builtin/render/legend.py`, `render_result.py`, `render_run.py`, `src/partcad/wrappers/credit.py`; this record, 5.1 and 5.2 | 4 |
| Text the stroke font lacks - an accented letter, the micro sign, plus-minus, the degree, a superscript, CJK, an emoji - was drawn as boxes with nothing said, and so were a tab, a bell, an escape and a NUL (found in the review of stage 4) | `src/partcad/wrappers/stroke_text.py`, `src/partcad/builtin/render/legend.py` | 4 |
| The export size budget held an export and nothing else a method hands out: with `PC_EXPORT_MAX_SIZE=1000`, `pc cae export -t inp` was refused while `pc cae render -t glb` handed out 164412 bytes and `pc qual sim render -t webm` 9428, and `render.inline` and the pictures of `qual.simulate` read whatever was there (found in the review of stage 4). One budget for everything a method hands out, asked of the file system before anything is read; the model a result is drawn from is copied to the renderer, not read into the daemon's memory | `src/partcad_service_json_rpc/core/operations.py` (`_render_answer`, `render_inline`, `_inline_file`), `src/partcad_utils/user_config.py`, `docs/source/cli.rst` | 4 |
| The MCP server's `render` tool has no `credit` parameter, so an agent cannot ask it for a picture without the line - which is what anything that measures a picture asks for (found in the review of stage 2). Built in stage 8 part A: `render` and `design_render` take `credit` | `src/partcad_client/mcp_server` | 8 |
| What stage 6 cost the cache was unsaid: every key of an analysis, a simulation and a design export or render covers the wrappers' digest, which stage 6 changed, so every one of them moved once (found in the review of stage 6, L11) | this record, 3.2 | 6 |
| The key words of stage 6 - `result:` on a `cae:` type (`result: values`), a limit's `bound`, and what a VTU's field data says - are new; nothing was renamed or given a new meaning, and the one parameter whose meaning changed, `scale_to_allowable`, changed only for an implementation that says `result: values` (review of stage 6, Y5) | this record, 3.2; `docs/source/config_output.rst` | 6 |
| A key read from two threads at once was a key of something else: `CacheHash.get()` hashed the files the key depends on and then marked it used, with no lock, so a request drawing an assembly's files and a pool thread building a part made of that assembly, both asking for the key of a part it holds, hashed every file twice - "Hash update after being used" from `pc render` in `examples/produce_assembly_assy`, two runs in three with an empty cache, on devel's code as on this branch (found in the review of stage 7, finding 8; review M7) | `src/partcad/cache_hash.py` | 7 |
| A lone surrogate in a drawing's `title` (`"\uD800"` in YAML) ended in a bare "'utf-8' codec can't encode character" after the run, with nothing drawn: the request to the sandbox is written as UTF-8, which has no form for one (review M8) | `src/partcad_utils/framing.py` and its copy in `src/partcad/wrappers` | 7 |

## 18. Open questions

The six this section held were answered as it recommended - an approval without comment is an answer - and are
decisions 20 to 25 of [section 16](#16-decisions-taken-in-review). Five are open, for the owner:

- **Whether a run that failed leaves a record that can be exported.** It keeps nothing today: `pc cae export` and
  `pc qual sim export` say "1 run(s) could not be exported" and write nothing of it - and the deck and the solver's log
  of a run that failed are exactly what a person wants to read (found in stage 3 part B, where CalculiX's CFD fails as
  its README says). Not built: what a failed run's record would be, how long it is kept and whether it is cached are
  the question.
- **Whether a sandbox container is given the CA of a TLS-intercepting proxy.** Behind one, `pip` inside the `docker`
  sandbox fails certificate checks, and PartCAD has no way to hand the container the host's CA bundle (seen while
  verifying stage 5; worked around there with images rebuilt to carry one). Not built: whether it should, from
  where - a setting, the host's own bundle - and whether that belongs in the container's identity are the question.
- **What pressure a flow's result is relative to, and what its pressure drop is.** The three CFD packages state
  three references - CalculiX absolute, its outlets at 100 kPa; OpenFOAM relative to its outlets; code_saturne
  relative to 101325 Pa - and work out `pressure_drop` three ways: the highest less the lowest over every node,
  judged (CalculiX); the inlets' mean less the outlets', measured and not judged (OpenFOAM); not at all
  (code_saturne). Each legend is true of itself, and only differences compare - not between solvers (found in the
  review of the six packages). Not changed: whether PartCAD names one reference and one drop for every package is
  the question.
- **Whether a script in a sandbox gets a channel to say how far it has got** (review Z17, left open by review M9). A
  drawing, a projection or a render says nothing to PartCAD until it ends, in any of the four sandboxes - a local
  one's standard error is read when it exits, and a container's service answers once per command - so PartCAD
  cannot report `PROGRESS` for one, only that it has started ([6.1](#6-what-is-built-in)) and how long the client
  waits for it (the timeout window). Not built: what such a channel would be - lines on standard error read as they
  come, a frame of the answer's protocol, a file the sandbox writes - and which sandboxes would carry it, is the
  question.
- **Whether an analysis's record has a bound of its own in the cache.** A record is one cache entry, and an entry is
  at most `cacheFilesMaxEntrySize` (50 MB unless set): a record over it is cached without the files it kept, so each
  export of one solves the run again, and one whose model and result alone are over it is cached not at all, so
  every analysis, render and export of it solves it again. Both are said, with the size and the setting (review K2),
  and a run of 500,000 points, or of 100,000 over ten steps, is already there. Not changed: whether a record should
  be allowed past the bound every other entry is held to - a setting of its own, or a tier that takes records - is
  the question.
