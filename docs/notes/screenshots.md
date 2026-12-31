# Screenshots

How the screenshots under `docs/source/images/` are made, so that the next person to retake them does not have
to work it out again. Most of them are taken by a script, `dev-tools/screenshots/shoot.mjs`; one is taken by hand.

The pictures PartCAD *renders* - every image and drawing under `examples/` - are not screenshots and are not
covered here: they are what `cd examples && pc render -r` writes, and [testing.md](./testing.md) says how they are kept
up to date.

## What is a screenshot, and of what

| File | What it shows | Used in | Taken by |
| --- | --- | --- | --- |
| `vscode1.png` | VS Code with the extension: the PartCAD side bar, `examples/wormgear.assy` from `//pub/robotics/parts/gobilda` in the editor, the assembly in the Digital Thread, PartCAD's log in the terminal. Retake after **View in Digital Thread** was added: the title bar of the ASSY file in the editor has no PartCAD icon at its left. Retake after **Save to ...** was added: the 3D view in it has no **Save** at its top right (not retaken under Xvfb as root, where the window's title says `[Superuser]`). Retake after **My Shops** was added: the side bar in it has no such view under the Explorer. Retake after the object header replaced the Inspector: the side bar in it still has the Inspector, and the Digital Thread no header row | `README.md`, `docs/source/index.rst`, `ide/vscode/README.md` (the Marketplace page) | `shoot.mjs vscode1` |
| `vscode2.png` | The same for `feature_interface:connect-mates`, an assembly with parameters, which the Parameters drawer under the object's header lists. Retake after **View in Digital Thread** was added: the title bar of the ASSY file in the editor has no PartCAD icon at its left. Retake after **Save to ...** was added: the 3D view in it has no **Save** at its top right, as `vscode1.png`. Retake after **My Shops** was added: the side bar in it has no such view under the Explorer. Retake after the object header replaced the Inspector: the parameters in it are in the Inspector, which is gone | `ide/vscode/README.md` | `shoot.mjs vscode2` |
| `vscode-shops.png` | **My Shops** in the side bar, with two shops made for the picture, and the screwdriver of one of them in the Digital Thread | `docs/source/config_tools.rst`, `ide/vscode/README.md` | `shoot.mjs vscode-shops` |
| `vscode-quotes.png` | The **Quotes** view of a shop beside **My Shops**: a completed quote with its details open, one to resume later, and one that failed. The quotes are made up for the picture, and no supplier is asked | `docs/source/tools_vscode.rst` | `shoot.mjs vscode-quotes` |
| `interface-m3.png` | The interface `m3`: a port drawn as its axes and its boundary sketch | `docs/source/config_interfaces.rst` | `shoot.mjs interface-m3` |
| `interface-orientation.png` | `example-motor` seen from above, its four NEMA-17 mounting ports each pointing its X axis at the next one | `docs/source/config_interfaces.rst` | `shoot.mjs interface-orientation` |
| `interface-orientation-2.png` | The same view with the motor faded out, so only the ports are left | `docs/source/config_interfaces.rst` | taken with the one above |
| `assy-autocompletion.png` | `- pa` typed in an ASSY file, and the completion offering the part selected in the Explorer | `docs/source/howto/design.rst` | `shoot.mjs assy-autocompletion` |
| `assy-autocompletion-done.png` | The link that completion inserts | `docs/source/howto/design.rst` | taken with the one above |
| `vs-code-behave.png` | VS Code's terminal running `behave` in the dev container | `docs/source/contributing.rst` | `shoot.mjs vs-code-behave` |
| `dt-requirements.png` | The **Requirements** tab: the features with what validates each, one of them stating its conditions and ensured by an FEA scenario, and the measured requirements with their marks - a parameter among them. Of a package this script writes, not of one in the repository - see below; it needs a CalculiX (`ccx`). Retake after the features came first and the row buttons became icons: the picture has the features last, an **Add:** strip and an **LLM** banner | `docs/source/digital_thread/lifecycle/requirements.rst` | `shoot.mjs dt-requirements` |
| `dt-design.png` | The Digital Thread's **Design** group for `feature_interface:connect-mates`: the object and the tree of what it is made of | `docs/source/digital_thread/lifecycle/design.rst` | `shoot.mjs dt-design` |
| `dt-design-3d.png` | The same object's **3D** tab with the **view panel** out: the gizmo, the axis views, the viewpoint with its projection, and the sections; **Save to ...** at the top right of the view | `docs/source/digital_thread/lifecycle/design_3d.rst` | `shoot.mjs dt-design-3d` |
| `dt-design-2d.png` | Its **Design > 2D** tab: the object's lines, as the SVG of `pc design render -t svg`, with **Save** at its top right and the picture options in the view panel beside it | `docs/source/digital_thread/lifecycle/design_2d.rst` | `shoot.mjs dt-design-2d` |
| `dt-design-draft.png` | Its **Design > Draft** tab for `feature_interface:example-bracket`: `//builtin/draft`'s dimensioned sheet, under a toolbar of **Save** alone | `docs/source/digital_thread/lifecycle/design_draft.rst` | `shoot.mjs dt-design-draft` |
| `dt-design-3d-extra-details.png` | The **3D** tab with **Extra details** ticked, of a printed part cut through along Y: its walls, skins and the infill the cut opens. Of a package of two parts, below - not of one in the repository | `docs/source/digital_thread/lifecycle/design_3d.rst` | by hand, see below |
| `dt-design-cam.png` | The **CAM** tab of the same part with `infill` tried at 35%: how it is made, the printer's settings, and the print cut through | `docs/source/digital_thread/lifecycle/design_cam.rst` | by hand, see below |
| `dt-analysis.png` | Its **Analysis > FEA** tab for `feature_cae:cantilever`: on **Static**, its `fea:` scenario selected: what it worked out over the model, and beside it its legend and its conditions, drawn on it where they land. Field, Step, Range, Deformation and Play are not in it: the CalculiX the index pins colours its model itself and offers nothing to choose - retake when it pins the release that hands its result over as values. | `docs/source/digital_thread/lifecycle/analysis.rst`, `analysis_fea.rst` | `shoot.mjs dt-analysis` |
| `dt-analysis-controls.png` | The same **Analysis > FEA** tab, `tip-load` selected, with the view panel out: beside the legend what a result handed over as values can be drawn as - Field, Range, Deformation, Play (10.2) - and in the panel the viewpoint and the section. **Taken from a copy of the examples** whose `feature_cae` names this branch's CalculiX (see "Pictures that need a plugin the index does not have yet" below), which is why the solver is called `//calculix_local:fea` in it - a name a reader cannot find, so the caption under it in `analysis_fea.rst` says what it is (review G9 of the D re-check). Retaken after the Field list was given its text's width: it read "von Mises stress (MF", with no arrow; the recipe hides the bottom panel first, since the terminal the extension opens took the bottom of the window and Play with it. A shooter's profile from an earlier run (`PC_SCREENSHOT_WORK`) can remember an editor group beside the viewer, which squeezes the tab to a sliver: take it with a fresh one. Retake from `examples/` once the index pins a CalculiX that hands its result over as values, and drop the caption. | `docs/source/digital_thread/lifecycle/analysis_fea.rst` | `PC_SCREENSHOT_EXAMPLES=<copy> shoot.mjs dt-analysis-controls` |
| `dt-analysis-dynamic.png` | Its **Analysis > FEA** tab with the same part's `clamped` scenario, on **Dynamic**. | `docs/source/digital_thread/lifecycle/analysis_dynamic.rst` | `shoot.mjs dt-analysis-dynamic` |
| `dt-analysis-thermal.png` | Its **Analysis > FEA** tab with the same part's `tip-heated` scenario, on **Thermal**. | `docs/source/digital_thread/lifecycle/analysis_thermal.rst` | `shoot.mjs dt-analysis-thermal` |
| `dt-analysis-cfd.png` | Its **Analysis > CFD** tab for `feature_cae:pipe`, on **Internal**, whose part is the fluid volume: what it worked out over the model, the inlet's drive drawn into the pipe and the outlet at its top, and the legend and the conditions beside it. | `docs/source/digital_thread/lifecycle/analysis_cfd.rst` | `shoot.mjs dt-analysis-cfd` |
| `dt-manufacturing.png` | Its **Manufacturing > Build vs Buy** tab for `provider_manufacturer:assembly`: the assembly built here, its cylinder bought made to order from the package's printer | `docs/source/digital_thread/lifecycle/manufacturing.rst`, `manufacturing_bvb.rst` | `shoot.mjs dt-manufacturing` |
| `dt-manufacturing-build.png` | Its **Manufacturing > Build** tab for `provider_manufacturer:assembly`, with its cylinder switched to **Build**: the step that makes it, then the one that adds it | `docs/source/digital_thread/lifecycle/manufacturing_build.rst` | `shoot.mjs dt-manufacturing-build` |
| `dt-manufacturing-buy.png` | Its **Manufacturing > Buy** tab for `provider_store:nut`, a part with a vendor and an SKU in a package that lists a supplier carrying it | `docs/source/digital_thread/lifecycle/manufacturing_buy.rst` | `shoot.mjs dt-manufacturing-buy` |
| `dt-manufacturing-bom.png` | Its **Manufacturing > Bill of Materials** tab for `feature_interface:connect-mates`: a bracket, a motor and six screws of two sizes | `docs/source/digital_thread/lifecycle/manufacturing_bom.rst` | `shoot.mjs dt-manufacturing-bom` |
| `dt-manufacturing-assembly.png` | Its **Manufacturing > Assembly** tab for `feature_interface:connect-mates`: the instruction book | `docs/source/digital_thread/lifecycle/manufacturing_assembly.rst` | `shoot.mjs dt-manufacturing-assembly` |
| `dt-validation.png` | Its **Qualification > Basic** tab for `feature_interface:example-bracket`: every basic test `pc qual test` runs, with its verdict. | `docs/source/digital_thread/lifecycle/qualification.rst`, `qualification_tests.rst` | `shoot.mjs dt-validation` |
| `dt-analysis-multibody.png` | Its **Analysis > Multibody** tab for `feature_simulate:unstable`: the run played in 3D, held a quarter of a second in, with the top block on its way off. **Taken from a copy of the examples** whose engine is a checkout of `partcad-sim-mujoco` that hands over its poses (see "Pictures that need a plugin the index does not have yet" below), which is why the engine is called `//mujoco_local:mujoco` in it. Retake from `examples/` once the index pins such a release | `docs/source/digital_thread/lifecycle/simulation.rst` | `PC_SCREENSHOT_EXAMPLES=<copy> shoot.mjs dt-analysis-multibody` |
| `dt-analysis-multibody-video.png` | The same tab as the engine the index pins has it, which hands over a recording and two pictures and no poses: the run as its video, on its title screen, the pictures before and after side by side. Of `feature_simulate:unstable` | `docs/source/digital_thread/lifecycle/simulation.rst` | `shoot.mjs dt-analysis-multibody-video` |
| `dt-qualification-multibody-2d.png` | Its **Qualification > Multibody** tab on **2D**: the picture after the run, a criterion that holds and one that does not, and the state with what each read in green and red. Of a package the script writes - no example fails | `docs/source/digital_thread/lifecycle/simulation.rst` | `shoot.mjs dt-qualification-multibody-2d` |
| `dt-qualification-multibody-3d.png` | The same run on **3D**: the block that stayed in green, the one that fell in red | `docs/source/digital_thread/lifecycle/simulation.rst` | `shoot.mjs dt-qualification-multibody-3d` |
| `sim-example-stable.png` | Its **Analysis > Multibody** tab for `feature_simulate:stable`: the run, played as its video | `docs/source/digital_thread/lifecycle/simulation.rst` | `shoot.mjs sim-example-stable` |
| `sim-example-pendulum.png` | Its **Qualification > Multibody** tab, on **2D**, for `feature_simulate_joints:pendulum`, a mechanism held to its closed form | `docs/source/digital_thread/lifecycle/simulation.rst` | `shoot.mjs sim-example-pendulum` |
| `sim-example-arm.png` | The same tab, on **3D**, for `feature_simulate_fea:arm`, the run an FEA scenario is written from | `docs/source/digital_thread/lifecycle/simulation.rst` | `shoot.mjs sim-example-arm` |
| `plugin-part-type.png` | `produce_part_wrapper:demo`, a part built by a `partTypes:` plugin | `docs/source/plugins/part_types.rst` | `shoot.mjs plugin-part-type` |
| `plugin-repository.png` | `plugin_repository_basic`'s `example:bolt`, a part served by a `repositories:` plugin rather than by a file | `docs/source/plugins/repositories.rst` | `shoot.mjs plugin-repository` |
| `tutorial-stand-01-package.png` | The package `pc init` writes, open in the PartCAD IDE. Retake after **View in Digital Thread** was added: the title bar of the `partcad.yaml` in the editor has no PartCAD icon at its left | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-01-package` |
| `tutorial-stand-02-design.png` | The stand's design, `stand-design`, in the **3D** tab, with the 2.8 mm top. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **Save to ...** was added: the 3D view in it has no **Save** at its top right | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-02-design` |
| `tutorial-stand-03-print.png` | The printed `stand` in section on its **3D** tab, its infill showing. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **Save to ...** was added: the 3D view in it has no **Save** at its top right | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-03-print` |
| `tutorial-stand-04-assembly.png` | `stand-with-block` in the **3D** tab. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **Save to ...** was added: the 3D view in it has no **Save** at its top right | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-04-assembly` |
| `tutorial-stand-05-simulation.png` | Its **Analysis > Multibody** tab: `stands` played, **After** unfolded with its loads. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-05-simulation` |
| `tutorial-stand-06-cli-simulation.png` | The same simulation in the IDE's terminal, and the `stand-with-block.stands.after.yaml` it wrote. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-06-cli-simulation` |
| `tutorial-stand-07-scenario.png` | `partcad.yaml` at the stand's FEA scenario, as `cae-fea-from-sim` writes it, with no `cae:` section yet. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **View in Digital Thread** was added: the title bar of the `partcad.yaml` in the editor has no PartCAD icon at its left | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-07-scenario` |
| `tutorial-stand-08-sag-off.png` | The stand's `cae: fea: max_displacement: null`, added by hand: strength alone is checked. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **View in Digital Thread** was added: the title bar of the `partcad.yaml` in the editor has no PartCAD icon at its left | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-08-sag-off` |
| `tutorial-stand-09-fea-fails-strength.png` | The stand's **Analysis > FEA** tab at 10% infill: failed, short of its safety factor (one finding). Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **Remeshed with** and **Save** were added: the toolbar over the model has neither. Retake after the results band was added: the picture has no *Key: value unit* band over the model. Retake after the legend and the conditions were drawn beside the model (stage 8 part B2): the picture has neither (the tutorial's pictures are of the PartCAD IDE, which this round did not have) | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-09-fea-fails-strength` |
| `tutorial-stand-10-cli-fails-strength.png` | `pc qual test -f fea :stand` failing in the terminal, on strength. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-10-cli-fails-strength` |
| `tutorial-stand-11-cam.png` | The stand's **Design > CAM** tab with the infill raised to 50%, unsaved, in section. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-11-cam` |
| `tutorial-stand-12-cli-passes-strength.png` | The same check passing at 50%, its log line saying the top moves 5.99 mm. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-12-cli-passes-strength` |
| `tutorial-stand-13-fea-passes-strength.png` | The **FEA** tab at 50%: passed. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **Remeshed with** and **Save** were added: the toolbar over the model has neither. Retake after the results band was added: the picture has no *Key: value unit* band over the model. Retake after the legend and the conditions were drawn beside the model (stage 8 part B2): the picture has neither (the tutorial's pictures are of the PartCAD IDE, which this round did not have) | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-13-fea-passes-strength` |
| `tutorial-stand-14-fea-fails-sag.png` | The **FEA** tab with `max_displacement: 2`: failed, moving 5.99 mm (one finding). Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step. Retake after **Remeshed with** and **Save** were added: the toolbar over the model has neither. Retake after the results band was added: the picture has no *Key: value unit* band over the model. Retake after the legend and the conditions were drawn beside the model (stage 8 part B2): the picture has neither (the tutorial's pictures are of the PartCAD IDE, which this round did not have) | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-14-fea-fails-sag` |
| `tutorial-stand-15-cli-fails-sag.png` | `pc qual test -f fea :stand` failing in the terminal, on sag. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, wound back to that step | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-15-cli-fails-sag` |
| `tutorial-stand-16-thicker-top.png` | The top 6 mm thick: `partcad.yaml` with the two lines picked out, and `stand-design` in the **3D** tab beside it. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, as it stands at the end. Retake after **View in Digital Thread** was added: the title bar of the `partcad.yaml` in the editor has no PartCAD icon at its left. Retake after **Save to ...** was added: the 3D view in it has no **Save** at its top right | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-16-thicker-top` |
| `tutorial-stand-17-cli-passes.png` | The check passing with the thicker top. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, as it stands at the end | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-17-cli-passes` |
| `tutorial-stand-18-fea-passes.png` | The **FEA** tab with the thicker top: passed. Of the tutorial's package, `dev-tools/screenshots/tutorial-stand/`, as it stands at the end. Retake after **Remeshed with** and **Save** were added: the toolbar over the model has neither. Retake after the results band was added: the picture has no *Key: value unit* band over the model. Retake after the legend and the conditions were drawn beside the model (stage 8 part B2): the picture has neither (the tutorial's pictures are of the PartCAD IDE, which this round did not have) | `docs/source/tutorials/printed_stand.rst` | `shoot.mjs tutorial-stand-18-fea-passes` |
| `tutorial-chair-01-design.png` | The garden chair without its base, on its **3D** tab. Of `examples/wind_garden_chair` | `docs/source/tutorials/garden_chair.rst` | `shoot.mjs tutorial-chair-01-design` |
| `tutorial-chair-02-not-known.png` | Its **CFD** tab, before the patio is made of anything: `sliding_margin` is not known. Of `examples/wind_garden_chair` | `docs/source/tutorials/garden_chair.rst` | `shoot.mjs tutorial-chair-02-not-known` |
| `tutorial-chair-03-fails.png` | The same with the patio of concrete: both criteria fail. Of `examples/wind_garden_chair` | `docs/source/tutorials/garden_chair.rst` | `shoot.mjs tutorial-chair-03-fails` |
| `tutorial-chair-04-ensured.png` | The chair on its base, on **Design > Requirements**: `stays-put` ensured by `gale`. Of `examples/wind_garden_chair`. Retake after the features came first and the row buttons became icons: the picture has the features last, an **Add:** strip and an **LLM** banner | `docs/source/tutorials/garden_chair.rst` | `shoot.mjs tutorial-chair-04-ensured` |
| `tutorial-carport-01-look.png` | The carport on its **CFD** tab, `first-look` run: a row for each side the storm comes from. Of `examples/wind_carport` | `docs/source/tutorials/carport.rst` | `shoot.mjs tutorial-carport-01-look` |
| `tutorial-carport-02-storm.png` | The carport's **CFD** tab, `storm` run: its criteria hold, and its five findings fail it. Needs `PC_SCREENSHOT_OPENFOAM`, and hours where no cache has the five solves. Of `examples/wind_carport` | `docs/source/tutorials/carport.rst` | `shoot.mjs tutorial-carport-02-storm` |
| `tutorial-carport-03-post.png` | The post's **FEA** tab, `in-the-storm` run, whose load is the storm's: the same. Of `examples/wind_carport` | `docs/source/tutorials/carport.rst` | `shoot.mjs tutorial-carport-03-post` |
| `tutorial-van-01-look.png` | The van on its **CFD** tab, `first-look` run: a row for each side the air comes from. Of `examples/drag_van` | `docs/source/tutorials/delivery_van.rst` | `shoot.mjs tutorial-van-01-look` |
| `tutorial-quadcopter-01-frame.png` | The quadcopter on its **3D** tab. Of `examples/quadcopter_frame` | `docs/source/tutorials/quadcopter.rst` | `shoot.mjs tutorial-quadcopter-01-frame` |
| `tutorial-quadcopter-02-hover.png` | The quadcopter's **CFD** tab, `hover` run: its rotors, coloured by how fast the air goes through them. Of `examples/quadcopter_frame` | `docs/source/tutorials/quadcopter.rst` | `shoot.mjs tutorial-quadcopter-02-hover` |
| `tutorial-quadcopter-03-downwash.png` | The quadcopter's **CFD** tab, `downwash` run: the frame coloured by the pressure of the air its rotors drive onto it. Needs `PC_SCREENSHOT_OPENFOAM`, and two hours where no cache has the solve. Of `examples/quadcopter_frame` | `docs/source/tutorials/quadcopter.rst` | `shoot.mjs tutorial-quadcopter-03-downwash` |
| `tutorial-glider-01-glider.png` | The glider on its **3D** tab. Of `examples/glider` | `docs/source/tutorials/glider.rst` | `shoot.mjs tutorial-glider-01-glider` |
| `tutorial-glider-02-pitch.png` | The glider's **CFD** tab, `pitch` run, all three criteria green. Of `examples/glider` | `docs/source/tutorials/glider.rst` | `shoot.mjs tutorial-glider-02-pitch` |
| `tutorial-glider-03-flight.png` | The glider's **Multibody** tab, `glides` run, its video not played: MuJoCo hands over no poses yet. Needs `PC_SCREENSHOT_MUJOCO`, a checkout of `partcad-sim-mujoco` that reads a flow. Of `examples/glider` | `docs/source/tutorials/glider.rst` | `shoot.mjs tutorial-glider-03-flight` |
| `tutorial-boat-01-boat.png` | The boat on its **3D** tab. Of `examples/boat_and_submersible` | `docs/source/tutorials/boat.rst` | `shoot.mjs tutorial-boat-01-boat` |
| `tutorial-boat-02-afloat.png` | The boat's **CFD** tab, `afloat` run. Of `examples/boat_and_submersible` | `docs/source/tutorials/boat.rst` | `shoot.mjs tutorial-boat-02-afloat` |
| `tutorial-boat-03-submersible.png` | The submersible's **CFD** tab, `hanging` run. Of `examples/boat_and_submersible` | `docs/source/tutorials/boat.rst` | `shoot.mjs tutorial-boat-03-submersible` |
| `docker-for-desktop.png` | Docker Desktop's "Containers" page, with a dev container running | `docs/source/contributing.rst` | by hand, see below |

`architecture.png` and `logo.png` are drawings, not screenshots.

## Taking them

Run it **on the host, with a desktop**: it opens VS Code windows on your screen, one per screenshot, and closes them
again. It has been run on Linux under Wayland. What it assumes of the host beyond that is little: `bash` for the
terminal's prompt and `which` to find `partcad-json-rpc`.

What it needs:

1. **The extension built from this checkout**: `npm run vsce-package` in `ide/vscode`, which writes
   `ide/vscode/partcad.vsix`.
2. **A VS Code to drive.** The newest one `npm test` in `ide/vscode` has downloaded into `ide/vscode/.vscode-test/`
   is used, or `PC_SCREENSHOT_CODE` names another binary. Not your own VS Code: see "Isolation" below.
3. **PartCAD from this checkout, on the host.** The repository's `.venv` belongs to the dev container and does not
   run on the host, so install the checkout into a virtual environment of its own. It is quick: PartCAD's core
   needs no CAD kernel, which lives in the sandboxes.

   ```bash
   python3 -m venv /tmp/pc-host && /tmp/pc-host/bin/pip install -e .
   ```

   Point the script at its `partcad-json-rpc` with `PC_SCREENSHOT_SERVICE`, or put it first on the `PATH`. Docker
   on the host is what the shapes are rendered in.
4. **The dev container running**, for `vs-code-behave` only: `npx --yes @devcontainers/cli up --workspace-folder .`.
5. **Network access**, for `vscode1`: its assembly comes from `//pub`.

Then:

```bash
cd dev-tools/screenshots
npm install
PC_SCREENSHOT_SERVICE=/tmp/pc-host/bin/partcad-json-rpc node shoot.mjs                  # all of them
PC_SCREENSHOT_SERVICE=/tmp/pc-host/bin/partcad-json-rpc node shoot.mjs vscode1 vscode2  # some
```

They are written straight into `docs/source/images/`; `PC_SCREENSHOT_OUT` writes them somewhere else, and
`PC_SCREENSHOT_WORK` (default: `partcad-screenshots` in the temporary directory) is where VS Code's profile and
extensions go. All of them together take about six minutes once PartCAD's caches are warm - longer on a first
run, which fetches `//pub` and provisions the sandboxes.
When one fails, the script leaves `failed.png` in the work directory: what the window looked like at the time.

### Under Xvfb, with no desktop and no GPU

The VS Code the extension's tests download runs under `Xvfb` too (the display as in step 3 below), but a recent
one draws no WebGL there: Chromium no longer falls back to its software GL on its own, so the Digital Thread falls
back to its own software renderer, flat-shaded and captioned "Drawn without a graphics card". Chromium has to be
asked for the software GL instead, and `PC_SCREENSHOT_CODE_ARGS` is how: whatever it holds goes on VS Code's
command line, after the folder (before it, VS Code reads the folder as the flag's value and opens none).

```bash
export DISPLAY=:98 PC_SCREENSHOT_CODE_ARGS=--enable-unsafe-swiftshader \
    PC_SCREENSHOT_SERVICE=$PWD/../../.venv/bin/partcad-json-rpc
PATH=$PWD/../../.venv/bin:$PATH node shoot.mjs dt-analysis dt-analysis-dynamic dt-analysis-thermal dt-analysis-cfd
```

The analysis pictures need the solvers the CAE example names on the `PATH` (CalculiX, Elmer and OpenFOAM), and
on a machine without Docker, `PC_PYTHON_SANDBOX=venv` so that PartCAD does not wait for one. The four
`tutorial-stand-*-fea-*` pictures are of the panel alone, so this VS Code takes the same picture the PartCAD IDE
does; they were last taken this way.

### With the PartCAD IDE, under Xvfb

The tutorial's pictures (`tutorial-stand-*`) are of the PartCAD IDE, the standalone application, and they were
taken on a machine with no desktop at all: a cloud container, under `Xvfb`. What that takes, beyond the above:

1. **The IDE**, from the release (`partcad-ide-<version>-linux-x86_64.tar.gz`), unpacked anywhere.
2. **The checkout's extension inside it.** The IDE carries the extension as a *built-in* one, and refuses to have a
   built-in replaced (`--install-extension` says so), so replace the directory instead: unzip
   `ide/vscode/partcad.vsix` and put its `extension/` folder where
   `resources/app/extensions/partcad.partcad-official-<version>` is. Then `PC_SCREENSHOT_VSIX=builtin` tells the
   script not to install anything.
3. **A display**: `Xvfb :98 -screen 0 1920x1200x24 -nolisten tcp &` and `DISPLAY=:98`.
4. **A short work directory.** The IDE's IPC socket lives in its profile, and a socket path longer than 107
   characters fails with `listen EINVAL`. The script's default, `partcad-screenshots` in the temporary directory,
   is short enough; a symbolic link from a short path to a long one is not a way round it, since the IDE resolves
   it -- and the terminal pictures then show the long path.
5. **Ports of its own**, if anything else on the machine drives an editor the same way:
   `PC_SCREENSHOT_DEVTOOLS_PORT` and `PC_SCREENSHOT_IDE_PORT`.

```bash
export DISPLAY=:98 PC_SCREENSHOT_CODE=/opt/partcad-ide/partcad-ide PC_SCREENSHOT_VSIX=builtin \
    PC_SCREENSHOT_SERVICE=$PWD/../../.venv/bin/partcad-json-rpc
PATH=$PWD/../../.venv/bin:$PATH node shoot.mjs tutorial-stand-01-package   # and the rest of them
```

`pc` has to be on the `PATH`: the tutorial's terminal pictures run it. The editor runs as root in a container,
and says `[Superuser]` in its title bar, so the pictures of the whole window are cut to below it.

The `pc qual test` pictures (`tutorial-stand-*-cli-*`) are of a first run. PartCAD remembers a verdict, and a
check it has run before on the same package is said again with "remembered from an earlier run" after it -- so
clear `~/.partcad/cache/tests` before taking each of them. And the pictures with the PartCAD log in them (the editor ones) show what the
healthcheck said on start: run `pc healthcheck --filters lock --fix` first, or a machine that has been running
PartCAD shows "Stale git lock file" lines that are about it rather than about the tutorial.

Look at every picture before committing it. They are PNGs, so they go through Git LFS: commit from a machine that
has `git lfs install`ed (see [environment.md](./environment.md)).

### What the script does, and why

The point is that a retake differs from the last take only in what changed in PartCAD.

* **Isolation.** Every screenshot gets a VS Code of its own, on a fresh profile created from a fixed set of
  settings, with the extension installed from the `.vsix`. Nothing your own VS Code has - its theme, its other
  extensions, a panel you resized - gets into a picture, and nothing one screenshot leaves open gets into the
  next one. Nor does a Build vs Buy choice you saved: a shot of a Manufacturing tab is taken with none saved for
  the object it shows, and your shop is put back afterwards (`withoutChoices`). It is a VS Code downloaded for
  testing, started with `--no-sandbox` because such a download has no setuid sandbox helper (the extension's own
  test runner does the same).
* **Its own Digital Thread port.** PartCAD sends what it shows to TCP port 9137 on the loopback interface, and
  only one window on a machine can have it - with your own VS Code open, it is usually yours, and what the
  script shows would appear there. So the script sets `PARTCAD_IDE_PORT=9238` for its VS Code, and stops the
  workspace's PartCAD daemon before starting it: the daemon is what sends the shows, and the one the extension
  starts then inherits the variable.
* **The same window every time**: VS Code's "Default Dark Modern" theme, no welcome page, no AI features, a 1792 x
  1064 window at twice the pixels (the size of the screenshots these replaced, which came from a Retina display),
  and a terminal running `bash` with a prompt of only the directory name - not the prompt of whoever took the
  picture, with their branch and their git status in it.
* **A still 3D view.** The Digital Thread turns the model on its own until its "Animate" box is cleared, and a show
  after the first keeps the angle the turn had reached and fits the camera to the object over a second. So each
  object is shown, the box cleared, and the view panel's **Reset** pressed (`showStill`), which puts the camera at
  the opening view, fitted, at once: the same framing on every run, whatever was shown before. Both are in the view
  panel, which starts folded away and stays so in every picture, so the script sets the box (`stopTurning`) and
  clicks Reset from inside the page (`resetView`, by its id `view-reset-button`) rather than through Playwright,
  which clicks nothing that is not on screen.
* **Waiting for the right thing.** A show is finished when the Digital Thread's tree names the object and the
  loading overlay is gone; the terminal is finished when behave's summary line is in it.
* **Tidy before the shutter**: notifications cleared, the pointer moved where it hovers nothing.

### Things that went wrong, and are handled

Each of these cost a run to find. They are handled in `vscode.mjs`, and listed here so that the handling is not
undone as unnecessary:

* A window in which nothing moves stops producing frames, and a DevTools screenshot waits for the next frame: the
  first capture works and every later one times out. The Digital Thread redraws constantly and hides this; the
  terminal-only `vs-code-behave` did not. The script redraws one near-transparent pixel in the corner on every frame.
* Chromium stops drawing a window it thinks is covered, which a window on a busy desktop often is. The script
  starts VS Code with `--disable-backgrounding-occluded-windows` and its two relatives.
* A native dialog stops the window drawing until somebody answers it. The script makes VS Code draw its own
  (`window.dialogStyle: custom`), which is at least in the picture.
* Webviews (the Digital Thread, the Context view) are frames of their own, and a second DevTools connection to a
  running VS Code does not see the ones that already exist. So each screenshot is one run, from start to capture.
* The Digital Thread's content security policy forbids evaluating strings, which Playwright's `waitForFunction`
  does; the script polls with `evaluate` instead.
* Clicking the PartCAD icon in the activity bar *hides* the side bar when PartCAD is already showing; the command
  palette's "View: Show PartCAD" only ever shows it.
* The PartCAD Explorer only has the rows on screen in its page, so a row further down is found by scrolling to it.
* `expand()` walks a *path*, one row per level -- it is not a list of siblings, so expanding two top-level
  packages is two calls. And `row()` finds a row by *scrolling to it*, so two packages far apart in a long
  tree are two searches of that tree, and one of them runs out of its 240-second deadline. Where a shot needs
  a second package, pick the package **next to** the subject's.
* Requests to the daemon while it is still loading `//pub` can fail with "dictionary changed size during
  iteration", which shows up as an error notification; the script waits for loading to settle before it asks for
  anything else.
* `bin/code`, not the binary itself, is VS Code's command line: the binary with `--install-extension` opens a window.
* VS Code's command line could not reach the running window to open a file (its socket path is too long under a
  temporary directory), so the scratch ASSY file is opened through VS Code's own open dialog
  (`files.simpleDialog.enable`).
* A `<select>`'s drop-down is drawn by the operating system, not by the page, and is not in a capture: the
  Parameters drawer of `vscode2` shows its lists closed.

## Each screenshot

### `vscode1.png`

The examples package (`examples/`) opened as the workspace. In the PartCAD Explorer, `//pub` > `robotics` > `parts` >
`gobilda` expanded, and `examples/wormgear` opened with its "Edit" action, then selected, which shows it in the
Digital Thread beside the editor. The side bar is 330 pixels wide, the editor 520 and the panel 250 high. The terminal on the left is the extension's shell; the one on the right is PartCAD's log.

This is the picture people see first - the README and the Marketplace page - so it is of a real, many-part
assembly rather than an example made for the purpose.

### `vscode2.png`

The same layout, with `feature_interface` expanded and `connect-mates` opened and selected instead, and the
**Parameters** drawer opened under the object's header (`drawer(page, 'parameters')`). It is there for that drawer:
`connect-mates` takes two parameters, and the drawer lists them with their controls, **Reset all to defaults** and
**Apply**.

### `vscode-shops.png`

`examples/feature_tools` opened as the workspace, with an internal state directory of the run's own (`scratchShops`):
two shops, made with `pc manuf`, so that the picture shows neither the taker's shops nor changes them. The first
`screwdriver` row of My Shops is clicked, which shows it in the Digital Thread, and the picture is cut to the side bar
and the panel. The side bar is 420 wide, and the My Shops pane 260 pixels high.

### `vscode-quotes.png`

The same workspace and the same two shops, with three quotes written into the first one's directory (`scratchQuotes`) the
way `partcad_utils/quotes.py` writes them, by suppliers that do not exist. **Quotes** of the first shop is clicked, and the
completed quote opened.

### `interface-m3.png`

`feature_interface:m3` - an interface with one port, `m3`, bounded by the sketch `m3-boundary` (a circle) - shown in the
Digital Thread from where a show starts the camera, cut to what is drawn. The port is its axes, X red, Y green and
Z blue, each fading towards its end as three.js draws them; the boundary is the port colour of the viewer.

### `interface-orientation.png` and `interface-orientation-2.png`

`feature_interface:example-motor`, a NEMA-17 stepper that implements `nema-17-motor` on its mounting face. The
camera is turned from where a show starts it to straight down onto that face (`orbit({ left: 36.87, up: 70 })` -
see `orbit()` for the arithmetic) and moved 1.9 times closer, and both pictures are cut to the same rectangle around
the motor. The second one is the first with the Digital Thread's opacity slider at zero: the shape goes, its ports
stay, and each corner port's X axis can be seen pointing at the next port clockwise - the point the text makes.

### `assy-autocompletion.png` and `assy-autocompletion-done.png`

`feature_interface:example-bracket` selected in the Explorer, and a scratch file `tutorial.assy` (in the work
directory, not in the repository) holding `links:`. On the line after it, `- pa` is typed and completion asked for
(`Ctrl+Space`); the first picture is the editor down to the bottom of the suggestion, the second is after Enter,
seven lines of it. What is inserted is whatever the selected Explorer item is - see `completionYaml` in
`ide/vscode/src/extension.ts`.

### `vs-code-behave.png`

The repository itself opened as the workspace, the side bar closed, a new terminal maximized, and in it

```bash
npx --yes @devcontainers/cli exec --workspace-folder . poetry run behave features/config.feature
```

which runs one short feature inside the dev container. `features/config.feature` because it is quick, renders
nothing, and passes. The picture is taken once behave has printed its summary.

### The Digital Thread tabs: `dt-*.png`

One per **tab**, for the "In the UI" section of the chapter about that tab: `dt-<phase>` for a lifecycle
phase and `dt-<phase>-<tab>` for a sub-tab of it. All of them are **the panel alone** rather than the whole
window (`panel()` cuts to the webview's frame, which is the tab strips as well as the 3D view): what is being
shown is the tab, and the editor beside it would be the same picture twenty times over.

Each one selects an object that has something in the tab -- a part with `fea:` scenarios for Analysis, an
assembly with a provider for Buy, a part that can only be *built* for Build -- opens the tab with `tab()`, and
waits for the pane to hold something other than a placeholder (`filled()`). `tab()` takes a group and then a
tab of that group, because the panel has two levels of strip; it refuses a disabled tab rather than
photographing whatever stayed open, which is what **Operations** and **Process Emulation** are.

**The first sub-tab of a group has no picture of its own**, because the group's own picture is taken on it:
`dt-analysis` *is* the FEA tab on Static, `dt-manufacturing` is Build vs Buy, `dt-validation` is Test. Those three
chapters use that file, and nothing here takes the same picture twice. `dt-design` is the exception that
proves the rule: `dt-design-3d` is the same object on the same tab, with the **view panel** brought out, which
is what that chapter is about -- and it is the only picture here in which that panel is out, because it starts
folded and that is how a reader first meets it.

**The three solvers those shots need** can be had with no container runtime, and were on 2026-12-24, on Ubuntu 24.04:
`apt-get install calculix-ccx openfoam`, and `elmerfem-csc` from Elmer's own archive
(`ppa:elmer-csc-ubuntu/elmer-csc-ppa`). Each plugin runs the solver it finds on the machine, in the `venv` sandbox.

`dt-analysis` and its three siblings are an analysis tab as it opens, which **runs** the first scenario -- or, for
`dt-analysis-dynamic` and `dt-analysis-thermal`, the FEA tab on its Dynamic or its Thermal study,
which runs the first scenario of that one: these are the shots that need a solver, and each of `feature_cae`'s scenarios names the implementation it was written
against, so the picture does not depend on the user configuration. They are the slowest shots here on a cold
machine -- a container image per solver -- and the same picture afterwards.

**`dt-requirements` has a package of its own.** The Requirements tab is only there for an object that declares
`requirements:`, and no package under `examples/` declares any -- the examples tree is what PartCAD renders and
tests, so a requirement written into one would be one more thing for its checks to be about. So that shot
writes a two-file package (a bracket and the requirements it was asked to meet) into the work directory and
opens VS Code on *that*, the way `assy-autocompletion` writes its scratch ASSY file. Nothing in the repository
changes, and the chapter's picture is still of a real object with real verdicts in it.

**Build and Buy each need an object with something in them**, because a tab with nothing in it is disabled -
`tab()` then throws rather than photographing whatever stayed open. `provider_manufacturer:assembly`'s cylinder
is printed by the package's own supplier, a manufacturer, so since 0.10.61 it is bought, made to order, unless
somebody chooses to build it: `dt-manufacturing` shows the assembly on Build and the cylinder on Buy.
`dt-manufacturing-build` is the one shot that clicks a switch first. It moves the cylinder to Build, as a person
would (`bvbChoose`), so that the Build tab has the step that makes it before the step that adds it.
`provider_store:nut` is a gobilda part with a vendor and an SKU, in a package that lists a supplier carrying it,
so it is bought by its SKU.

**What a person chose is not in these pictures.** Every Manufacturing shot is of what PartCAD does with nothing
chosen, so each starts with no choice saved for the object it shows, and ends with the shop as it found it,
the choice `dt-manufacturing-build` makes taken away too (`withoutChoices`). Without that, a cylinder its taker
once switched to Build would be on Build in `dt-manufacturing`. The shot copies the shop's choices first --
where they are is `pc config`'s `internal_state_dir` -- sets aside the files of the objects it shows (found by
the object each file says it is for, not by its escaped name), and puts every file back as it was afterwards,
taking away any folder it created (`shopSnapshot`, `shopRestore`). A shot killed outright does not get to
put them back: the choices it set aside were only ever for these examples.

A part made *from stock* is not the example to reach for here, which cost a run to find:
`feature_cam:panel` declares a `manufacturing:` section and a `source:`, and its Build tab is **disabled** all
the same -- what is bought is the sheet it comes out of, so with nothing chosen the Buy tab is the filled one.
Neither is `feature_interface:connect-mates`, whose package is `manufacturable: false`: its instruction book is
written (that is `dt-manufacturing-assembly`) and its Build tab is disabled.

`dt-manufacturing-buy` is the one picture here with a **date** in it -- a quote has a delivery window and an
expiry, and the example's provider works them out from the clock. It dates the way a version number in a
terminal does, and is retaken with the rest.

### Pictures that need a plugin the index does not have yet

Some of what the Digital Thread draws is drawn only for what a plugin of this branch hands over, and the index -
which `examples/` tracks, unpinned - pins releases from before it. Until it pins these, the pictures below either
cannot show it or have to be taken from a copy of `examples/` whose packages name a checkout of the plugin:
`PC_SCREENSHOT_EXAMPLES` names that copy in place of `examples/`. A copy is the examples' root `partcad.yaml`
with the plugin's checkout added as a `local` dependency, and the package the shot opens with its
`implementation:` renamed to that dependency (`//pub/feature/cae/calculix:fea` to `//calculix_local:fea`); the
solver's name in the picture then says so.

| Picture | What it cannot show from `examples/` | The plugin it needs |
|---|---|---|
| `dt-analysis-controls.png` | Field, Step, Range, Deformation and Play beside the legend (taken from a copy) | `partcad-cae-calculix`, the release that hands its result over as values |
| `dt-analysis.png`, `dt-analysis-dynamic.png`, `dt-analysis-thermal.png`, `dt-analysis-cfd.png` | The same controls, a legend with the result's own numbers, and a section cut from the result | `partcad-cae-calculix`, `partcad-cae-elmer` and `partcad-cae-openfoam`, the releases that write their result as values |
| `dt-analysis-multibody.png` (taken from a copy), `sim-example-stable.png` | The run played in **3D**, and watched as it happens | `partcad-sim-mujoco`, the release that hands over its poses (`feed: poses`) |

### The simulation examples: `sim-example-*.png`

The "Examples" section of the Simulation chapter points at three packages under `examples/`, and shows each
one's run on another of the views a run has: `stable` played on **Analysis > Multibody**, the pendulum judged on
**Qualification > Multibody** in 2D, and the arm there in 3D.

Opening the tab runs the simulation, so these three need the engine the package names -- MuJoCo, from
`partcad-sim-mujoco`, installed into the sandbox PartCAD runs it in. A picture with a video in it is taken once
the video knows how long it is (`videoMetadata`, `loadedmetadata`), and the shot fails, saying the state of each
video and which WebM codecs the editor's player takes, when one never does.

**What their player plays is VP8 WebM, asked of PartCAD for it.** The VS Code `npm test` downloads (1.151) play a
WebM only through Media Source Extensions (no `blob:` URL of a file at all: "FFmpegDemuxer: open context failed"), and
there `MediaSource.isTypeSupported` takes VP8 and no spelling of VP9 (`vp9`, `vp09.00.10.08`, `vp9.0`) - while
MuJoCo's recordings are VP9 WebM. Until review E1 of the N re-check the tab played that file as it came, the video
never loaded, and the pictures of it could not be retaken here. Now the tab asks for the run's video drawn again
in VP8 (`pc qual sim render -t webm --codec vp8`) and plays it through Media Source Extensions, so a picture of it is
taken like any other; `videoMetadata` still fails the shot, saying what each video said, if one never says how long it
is. A run shorter than ten seconds says its time in tenths of one (`0.0 / 0.6 s` for the pendulum), which
Video.js's time does not: it read `0:00 / 0:00`, which is also what a dead player reads. `sim-example-arm` is the
most expensive picture in this file: it is a real robot arm, and the run is what the FEA chapter's load case comes
from.

### The plugin results: `plugin-*.png`

Two of the seven plugin chapters have a result worth a picture rather than a code block: a part built by a
`partTypes:` script, and a part served by a `repositories:` script. The point of each is that the object looks
like any other object in the panel, which is the thing the prose claims.

The other five chapters keep copy-pasteable commands instead. A terminal screenshot of `pc export -t ...`
tells a reader nothing the command does not, cannot be copied, and goes stale on the next release -- and every
PNG here goes through Git LFS.

### `docker-for-desktop.png` (by hand)

Docker Desktop's "Containers" page with the PartCAD dev container running. It is a picture of somebody else's
program, so the script does not take it, and it has nothing PartCAD draws in it, so it does not go out of date
when PartCAD changes - retake it when Docker Desktop changes enough that the page in the guide no longer looks
like it.

1. Start the dev container (from VS Code, "Dev Containers: Reopen in Container", or with the command above).
2. Open Docker Desktop on its "Containers" page, with "Only show running containers" on, so that the dev container
   is the one row.
3. Size the window to 1920 x 1080, the size of the picture there now, and capture the window alone, without the
   desktop around it.

## The printed part

`dt-design-3d-extra-details.png` and `dt-design-cam.png` are of a package of two parts that is in no repository - a
design, and a print of it with no geometry of its own:

```yaml
name: //camdemo
parts:
  block:
    type: basic
    cuboid: [20, 10, 5]
  print:
    desc: The block, printed
    manufacturing:
      method: additive
      source: block
      fff:
        infill: 20%
```

They were taken with the helpers of `dev-tools/screenshots/vscode.mjs`, in the VS Code `npm test` downloads, under
`Xvfb` with WebGL drawn by SwiftShader (`--use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader`, so
that the view is lit as it is on a graphics card rather than painted flat): `print` selected and shown, Animate
cleared and the view reset as `showStill` does, the view panel out, the low end of the **Y** section slider moved to
the middle and let go; then the **CAM** tab, `35%` typed into **Infill**, and the picture taken once the panel was no
longer busy.
