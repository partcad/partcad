# The Analysis and Multibody tabs

The tabs that run something. The rest of the viewer is in [digital-thread.md](./digital-thread.md). A note of [ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md).

**Warpage is the Analysis tab that is not a list of scenarios** (`src/webview/warpage.ts`): it is enabled for a part
printed on a filament printer, `manufacturing: fff:`, and `cae.list`'s `locked` says why it is not for any other. What
it lists is the answer -- each face and edge, how far it comes out and its tolerance -- and what the part is printed
at is a read-only line with an **Edit** that opens the section. Do not give it fields: how a part is made is documented
in `partcad.yaml`, once. It is not run by being looked at, because a run can take hours: it asks for the last answer
(`stored`), and only **Analyse** solves. The legend and the controls beside its model are the other tabs' own
(`CaeResult`), and what they draw is asked with `stored` too (`caeDrawRequest`), so moving one never starts a solver.
Its models fade all but the face or edge selected, and a model the controls coloured again has no faces to fade: selecting
one puts the run's own model back, and its controls to how that is drawn (`CaeResult.showOwn`). There is no
"Save to ..." on it. What follows is about the other tabs.

The Analysis tabs -- FEA and CFD -- are the ones that *act* rather than ask: selecting a scenario runs a solver.
What each is asked of is `ANALYSIS_SUBJECTS`, with `ANALYSES`, `STUDY_TABS`, `ANALYSIS_ON` and `STUDY_DOMAINS` this
side's copy of `partcad_utils.cae_kinds` (`tests/partcad_utils/test_cae_kinds.py` reads both): FEA and Warpage are a part's,
CFD a part's or an assembly's, and a tab that is not for the object on screen says so (`isAnalysed(message, tab)`,
`notAskedHint`). **A tab is a discipline, a sub-tab a study, and neither is an analysis.** The Analysis strip is FEA, CFD,
Multibody and Warpage (`ANALYSIS_TABS`); FEA and CFD hold a strip of studies each (`STUDY_TABS`, a `Tabs` of their own
inside the pane, `studyTabs` in `viewer.ts`), and every study is a pane that lists the scenarios of one analysis, flat
(`ANALYSIS_ON`): Static `fea`, Dynamic `dynamic`, Thermal `thermal` -- and Internal and External, both `cfd`, told apart by
the scenario's `domain:` (`STUDY_DOMAINS`, `analysisTabOf`). A run is asked for, answered and kept by its **analysis**,
which is the id the host asks `cae.analyze` for, never by the tab it is listed on; the tab it was asked from is kept with
the run (`analysisRuns`), since the answer goes back there. The sections stay four in `partcad.yaml`, and `pc cae` four
commands: what an analysis is is what a solver implements. What a study is called on its own is `STUDY_TITLES` ("Static
FEA", "External CFD"), never derived from an id. The strip of studies remembers what was last opened **per kind of
object** (`Tabs.setTabs`'s `of`), because an assembly has no static analysis to go back to and the part looked at after
it has; the other strips keep one choice for all. A part's section for an analysis is a map of named scenarios, as `multibody:` is a map of
simulations, so each tab is a list of them, laid out and run as the Multibody tabs are -- by one pane for a list of
runs, `RunsPane` (`src/webview/runsPane.ts`), which `AnalysisView` (`src/webview/analysis.ts`) and `SimulationView`
both extend. What a part declares for all four is asked once per show (`partcad.caeList` -> `cae.list`,
fetched under the group's own id, `analysis`, beside the `partcad.cae` runs each analysis's id fetches -- the
list-then-run split Multibody has with `SIMULATION_RUN`); a tab is enabled only when the part declares a
scenario it lists, or has a section that cannot be read, which the tab then says. Each run carries a token of its own (`analysisRuns`), as a simulation's does, and its
answer is kept per scenario *and* implementation while the object is on screen. A scenario that could not run comes back as that scenario's
`error`, not as a JSON-RPC error, and is shown where the model would be. Over the model is **the Multibody
tab's toolbar, not a UX of its own**: "Analysed by" is the package field Multibody' "Simulated by" is too
(`packagePicker.ts`, below), offering `CAE_IMPLEMENTATIONS` -- the solvers
`//pub/feature/cae` registers per analysis, as `SIMULATION_PLUGINS` lists the simulators -- and filled in with
the one the scenario runs with unasked (`implementationChoices`, the twin of `pluginChoices`): its own
`implementation:`, else `cae.defaults` (the user configuration's `cae<Analysis>Implementation`), which the host
adds to `cae.list`'s answer; "Analyse" runs it afresh, and "Save" after it opens "Save to ..." for the scenario
on screen (below). **Neither side sends the one it runs with unasked as `implementation`**,
exactly as a simulation's own plugin is not sent: the daemon resolves the scenario's own, then the configured
one, and either sent as an override would outrank the scenario's. Beside it, **"Remeshed with"** is a box and a
second `packagePicker.ts` field, enabled while the box is ticked: ticked with the scenario's own `remesh:` (`cae.list`
lists it, as the remesh plugin's full name with its parameters) or unticked with the first of `REMESH_PLUGINS`
-- the remesh plugins `//pub/feature/remesh` registers, held to `partcad.cae_remesh.REMESH_PLUGINS` by a Python
test -- waiting in the field (`remeshChoices`). The same rule holds for it: `remesh` is sent (`fetchTab`, then
`cae.analyze`) only when the toolbar says otherwise than the scenario, as a plugin's full name, or `false` for
none; and an answer is kept per scenario, implementation *and* remesh (`RemeshAsk`).

**A sweep's points are rows under their scenario** (`cfd:` with `domain: around`; `ScenarioRow.under`), once it has
answered, and rows of the table its results are then drawn as (`caeResults.drawPoints`). A point is part of which run
it is, as a remesh is: `point` goes with every request about it (`fetchTab`, `cae.analyze`, `cae.render`, "Save to
..."), and answers are kept by it. But every answer has every point, and only the model is another, so the scenario's
verdict and its rows stay while a point's model is fetched. What is coloured, cut or saved with no point selected is
the first's, which is the model on screen (`modelledPoint`).

**Every field that names somebody else's package is one widget, `packagePicker.ts`** -- Multibody'
"Simulated by" and each Analysis tab's "Analysed by" and "Remeshed with" -- an editable combo box: always filled in
with the package that runs unasked, a list of quick choices under it (`quickChoices`, so they cannot come to
disagree about what is offered and marked), and any other name typed into it taken as well. Not a `<select>`,
which cannot take a name it does not list, and not an `<input list>` with a `<datalist>`: Chromium filters a
datalist by what the field already says, and this field always says something, so the list would only offer
what is already chosen. A name is committed on a choice, on Enter, and when the field is left with a new one in
it -- never while it is typed -- and the toolbar holding it is made once and kept, so that an answer arriving
does not take the field from somebody typing in it; the Run-like button next to it is pressed without leaving
the field, so a name typed and not entered runs once rather than twice.

**Every file the Digital Thread saves goes through "Save to ..." (`common/saveTo.ts`; docs/design/export-and-render.md,
10.1)**: the 3D and 2D tabs' floating button (`.view-save`; hidden on CAM), Draft's toolbar, which is that button
alone (decision 22: "Drawn by" and the 2D tab's "Format" list went), the "Save" after "Analyse" and "Simulate", and
the Explorer's `partcad.exportItem` ("Export...", one entry on an object's menu where the ten `exportToX` commands
were). A tab posts `saveTo` (`SaveToMessage`) with what it shows; `PartcadViewer.saveTarget` makes the target --
`designShown` keeps the viewport, section, filter, overlays and callouts a render is drawn with, `recordShown` a
record's field, range and moment, and an analysis tab names its scenario -- and the Explorer's `saveTarget(item)`
the same from a row, with the object's parameters. Then `saveTo` asks `output.formats` for the list (`labelOf`:
`<nickname> (<package>)`, `PartCAD` where no package writes it), takes a typed name as `-t` takes it
(`chosenFormat`), asks the daemon for the file -- `design.export`, or `design.render` with `inline`, or the record's
`cae.export|render` and `qual.sim.export|render` -- under a progress notification that cancels, and only then asks
where. One file goes where the save dialog says; several under the folder chosen, by the names `pc` writes them under
(`exportedNames.ts`, a TypeScript twin of the client writer's naming rule, held to the Python one by
`tests/partcad_utils/test_vscode_exported_names.py` over `src/test/fixtures/exportedNames.json`, refusing a name
that climbs out, is absolute, or that Windows cannot hold). **No path on the daemon's side is ever named, in or out**
(specification 20): every save goes through `SAVE_REQUEST_COMMAND` (`partcad.saveRequest`), whose
`checkedSaveRequest` takes only `SAVE_METHODS`, refuses `output_dir`, `path` and `output` in what a webview sends,
and makes `design.*` inline; the files come back as bytes (`framing.ts`, `bytesOf`) and the extension writes them.
Every state is said: nothing to save yet (a scenario or a run not on screen), the daemon's sentence for a type that
cannot be written for this object, and a failure in its words. `saveTo.test.ts` drives the whole dialog through a
`SaveUi` it replaces.

`analysis.ts` imports no three.js and draws through a `CaeResultView`, which `cae.ts` (`CaeResult`)
implements -- the split is what lets `viewerAnalysis.test.ts` run the list in the extension host. The model is
drawn by its extension, because the format is the
implementation's choice: a mesh gets an orbit camera, a picture pans and zooms. **What a run worked out is drawn
above the model as data, for as long as the model is on screen** (`caeResults.ts`, three.js-free and tested in
`viewerCaeResults.test.ts`): *Key: value unit* from the `results` rows PartCAD works out of the implementation's
`measurements` (`partcad.cae.results`), never from the sentence the implementation logs (`notes`, `INFO`), which is
for the log and not shown here. What each member of an assembly bears (a row with `columns`) is a table, a row per member; in
a sweep it is no column but the drawn point's, under the sweep's table. A label, a unit and which pair is a range are PartCAD's to say, so that every
client says them alike; this side only formats a number and writes a unit as on paper (`°C`, `m³/s`). An analysis is added on both
sides of the panel at once -- the renderer's `TAB_GROUPS` (which `ANALYSIS_TABS` is read from) and
`ANALYSIS_LABELS`, and the host's `TAB_COMMANDS`, `ANALYSIS_TABS` and the pane in its HTML
(`src/viewer/PartcadViewer.ts`) -- and `viewerHostFilter.test.ts` fails for a renderer tab the host does not
know. `VIEWER_TABS` in `src/partcad_ide_client/protocol.py` is the third place, held to `TAB_GROUPS` by a test,
and is what gives `pc ide view` its flags: an id that says its group is one as it is, and another is `--<group>-<id>`. See
[docs/partcad-viewer.md](../../../ide/vscode/docs/partcad-viewer.md).

The two Multibody tabs act too, and are one pane in two places: `SimulationView` (`src/webview/simulation.ts`), whose
third argument says where it is. `analysis-multibody` plays a run and judges nothing: in 3D, else as
its video, else as its two pictures, with the states Before and After, the engine and Save. `qualification-multibody`,
labelled "Multibody" as well, judges the same run: the criteria, and what each read, coloured
in the state (2D) and on the bodies (3D). Ids are one namespace, so an id whose name two groups share says its group.
Both ask the host the `qual.*`
methods, not `cae.*`, so a PartCAD from before multibody was an analysis still serves the Qualification one; the
Analysis one is enabled by `cae.list` saying in `asked` that this PartCAD has the analysis. Each has a `RunsTab` in
`viewer.ts`, with run tokens of its own, and nothing is asked twice of a simulator: the daemon's cache answers the
second tab.

**What is coloured is worked out in `src/webview/stateView.ts`**, from the paths a criterion says it `reads`
(`partcad.validation` writes them, `after.bodies["base/leg.1"].pos[2]`), and nowhere else: `judgeBodies` for the
bodies of the 3D stage, `judgeMeasured` for the rows of an analysis's results, `stateRows` for the state. Red wins
over green, a reading of a joint colours the two bodies its `loads` name it on, and a criterion chosen dims the rows it did not read and is the
only one the bodies are judged by. The stage (`simulation3d.stageBodies3d`) is one glb per run, a node per body named as the state names it
(`qual.sim.render -t glb --at after`), tinted by name, so choosing a criterion asks for no new model and moves no
camera.

Qualification's sits in its group after Basic and Topology, which are always
enabled -- every object has tests -- so the group always is, and opens on Basic; Other comes after Multibody, and
Process Emulation, last, is a placeholder and always disabled. Its list is `src/webview/scenarioList.ts`, which the Analysis tabs list their
scenarios with as well: one widget, so that the rows, the verdict marks and the keyboard cannot come to differ
between them. And the pane around the list is one too (`RunsPane`, `src/webview/runsPane.ts`): the field naming who
runs a row, the button that runs it afresh, Save, and which run an answer is kept as -- the row and who ran it, and
whatever else a tab says makes a run another one (an analysis's remesh). What a run is, what decides its verdict and
what its page shows stay with each tab. Three things about the Multibody tabs are load-bearing:

- **Whether Multibody applies is asked on every show.** `qual.simulations` reads the simulations the object
  declares (`multibody:`, `qual: sim:`) and runs nothing, so it is as cheap as `manufacturing.tree`, and it is asked for the same reason:
  the tab is enabled only once the daemon has said there is at least one simulation. When it arrives the
  panel's *own* strip is rebuilt -- without `keepCurrent`, so a reader who was on Qualification for the last
  object lands on it again -- which no other answer does.
- **A run has a token of its own, not the tab's** (`simulationRuns` in `viewer.ts`). A reader who selects one
  simulation and then the next has asked for two runs, and each answer belongs to the simulation it is of; the
  tab's single token would drop the first. The token also carries the plugin it was asked with ("Simulated
  by", `pc qual test --simulation --plugin`), because answers are kept by the pane per simulation *and* plugin for as long as the
  object is on screen, so going back to one does not start a simulator again; **Simulate** is how one is
  asked for afresh.
- **The pictures and the video are the plugin's, not this extension's.** PartCAD asks every run for a picture
  of the scene before and after, from the scene's own `render: png:` viewpoint, and for a video of the whole run
  from there; the plugin draws them; `qual.simulate` sends them back as bytes (`inline`: `images`, `recording`),
  because the daemon may be on another machine. Before is always on the left and after on the right, and a
  picture the plugin did not take is said to be missing in its place, so the two never swap sides. A run with
  a video is played in `videoPlayer.ts` (Video.js 10, fed through Media Source Extensions, full screen through
  Zen Mode), with the two pictures and the arrow as its still; see "Multibody" in `docs/partcad-viewer.md`
  for why it is built the way it is. See "The pictures of a run" in `src/partcad/simulation.py`.
- **A run is the simulation and its plugin, not its viewpoint** (10.2). The view panel's viewpoint draws the
  pictures again (`simulationDraws`, `partcad.simulateDraw` -> `qual.sim.render -t png --at before|after|<s>`),
  never runs; it is enabled by what the run's PNG reads (`output.formats`, which takes the camera out of a recorded
  run's types). The same draw gives the time slider's frame, and with `-t glb` the run played in 3D
  (`simulation3d.ts`, handed in as `player3d` for the reason `videoPlayer.ts` is). A run is asked for only once
  what its types read is known: one whose types list a glb and a webm is **watched** (`qual.sim.render -t webm`
  with `live` and `keep_up`: drawn to keep up with the run, going to the newest frame where it falls a second
  behind, and then a preview its `feed_end` says `skipped` of; review G3 of the D re-check). One that skipped
  nothing of a run that stayed in the picture it started in is stored as the run's video - a whole draw is framed
  the same way wherever the run stays inside it (review H4 of the G re-check). A watch is asked at its
  pane's size and rate (`watchSize`, `watchRate` in `simulation.ts`: the `.simulation-content` pane's width, sixteen
  by nine, 320 to 1280 wide; four fifths of what four painting threads draw there, 4 to 25 a second - review H5 of
  the G re-check), remembered per run (`simulationWatched` in `viewer.ts`); the run's video is asked again
  (`videoSimulation`) at the same, so that one watched whole is read back from the cache. What a tab plays - a
  picture, or a video at its pane's size - is asked with `credit: false`. "Save to ..." sends none of that: a video
  saved from a tab is the type's own file, with no codec, size or rate of the tab's own (`saveRequest`; the review of
  H6), and its notification says so many of so many frames drawn from the daemon's `Video` action of the object
  (`framesDrawn`, `Activity.daemonAction`, which reads `action_progress`'s `done` and `of`). Its feed events - `log` notifications of the kinds `feed_*` - go from `extension.ts` to
  `PartcadViewer.feedEvent` to the panel (`payloads.feedForPanel`: no poses, the video's pieces as bytes), not to
  the activity model; when the watch is over the run is asked for its verdict, which the cache answers.
