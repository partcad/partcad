# Incubator: PartCAD packages waiting for repositories of their own

A PartCAD plugin is a package, and a package belongs in a repository of its own that the
public index (`partcad/partcad-index`) pins. The packages here are not there yet: each
directory is one future repository, named as it will be, and moves out whole, with its
history:

```shell
git subtree split --prefix incubator/partcad-svc-commerce-digikey -b digikey
git push git@github.com:partcad/partcad-svc-commerce-digikey.git digikey:main
```

A repository needs what a directory here does not carry: a `LICENSE` (Apache 2.0, as the
scripts say), a `.gitignore` for `__pycache__/`, and a CI job running its `pytest`. The
index's `svc/commerce/partcad.yaml` then pins it beside the other stores (see
[Into the index](#into-the-index)). Nothing here is built, packaged or tested by
PartCAD's CI (the linters still read it); each package's tests are run by hand, as below.

## How a print warps

[`partcad-cae-dawn`](partcad-cae-dawn/README.md) runs [Dawn](https://github.com/jjcremmers/dawn),
which follows a printer's program line by line, as PartCAD's `warpage` analysis. It is what
`caeWarpageImplementation` names by default, `//pub/feature/cae/dawn:warpage`, so it belongs in the
index beside the other analyses once it has a repository.

It runs with Dawn 2026.12, and **no print has been measured against it**: its README says what has
been checked and what has not. Two things are left besides: its image is not published, and Dawn's
documentation does not say how the program is handed a license key, which its author has to be asked.

```shell
cd incubator/partcad-cae-dawn && pytest -c /dev/null --rootdir . .
```

## FieldCraft as a solver

[FieldCraft](https://github.com/tangency-labs/fieldcraft) (tangency-labs, MIT or Apache-2.0) is a clean-room
CAE application in Rust: a desktop app, a command line and an MCP server over one engine, with **solvers of
its own** rather than wrappers -- linear and nonlinear static (plasticity, hyperelasticity, mortar contact),
buckling, modes, harmonic and random vibration, implicit and explicit dynamics, heat, fatigue (on `develop`), a
meshless finite cell solver, electromagnetics, and two flow solvers: a D3Q19 lattice Boltzmann one (conjugate heat,
radiation, fans, porous vents, actuator disks, free surfaces; CPU or GPU) and, newer, a finite volume one. It
meshes for itself too (tetrahedra, swept and octree hexahedra, shells, frames), and writes Abaqus, Nastran,
LS-DYNA, OpenFOAM and Netgen files. It moves fast: 0.8.1 on 18 November 2026, 0.11.0 on 15 December, and on
`develop` 2,158 commits, some 6,100 tests and an oracle of 159 cases, 660 of 670 quantities within tolerance.

What decides how PartCAD can use it, as of 0.11.0:

* **One self-contained executable per platform** -- Linux x86_64 (glibc 2.35+), macOS on Apple silicon,
  Windows x64 -- linking only the C library. No Python package and no image. Linux arm64 is built and tested
  every week (`arch-check.yml`) and not published.
* **Every interface runs the same commands, and two answer them**: `fieldcraft-cli mcp`'s `batch` tool, and
  since 0.10.0 `fieldcraft-cli run --results`, which prints each command's reply as a JSON array.
* **It reads gmsh's MSH 4.1** (`mesh.import.orphan`), each physical group a set, unchanged since 0.8.1: PartCAD's
  port-to-face machinery carries over as it is. Its own meshers work on a STEP it imports, and name faces
  opaquely; `geometry.bodies` still gives no face's centroid, but `geometry.centre` does, one face per call,
  which is enough to match PartCAD's faces to FieldCraft's.
* **What it has verified of its flow solver** (`docs/manual/fluid/what-works.md`) is laminar flow, the lid-driven
  cavity and the Schäfer-Turek cylinder at Reynolds 20 and 100 (shedding within the benchmark's band), natural
  convection (the de Vahl Davis cavity to 0.5 %), **conjugate heat transfer** (the House cavity to 0.2 %),
  radiation, melting, and a Spalart-Allmaras channel. **Not** high-Reynolds bluff bodies: its large-eddy
  simulation is parked (RFC 0003), with a cylinder at Reynolds 3900 coming out anywhere from 1.07 to 1.83
  against 0.99.
* **It judges little of its own.** A material may state its strengths (`model.material.strength`, 0.11.0), which
  gives a `safety_factor` field and the static check of a fatigue assessment; no allowable decides anything.

### What was built

[`partcad-cae-fieldcraft`](partcad-cae-fieldcraft/README.md) implements `fea` (with optional linear
buckling), `dynamic`, `thermal` and `cfd` (`domain: self` and `inside`, an inlet driven by `load:` or let in
by `flow:`/`speed:`), on PartCAD's analysis framework
([`docs/design/analysis-framework.md`](../docs/design/analysis-framework.md); `analysis:`, `partcad:
">=0.10.157"`). PartCAD imprints the ports and gmsh meshes the part, as for every other implementation; the
mesh goes to `fieldcraft-cli mcp --headless` as MSH 4.1, with one `batch` of engine commands; the fields come
back as VTU. What it hands back is what the framework reads:

* **`measurements`** by PartCAD's names and units -- `peak_von_mises`, `peak_displacement`, `reaction`;
  `first_frequency`, `frequencies`; `peak_temperature`, `min_temperature`; `flow_rate`, `peak_speed`,
  `mean_speed`, `pressure_drop`, `reynolds` -- and `buckling_factor`, `load_factors` and `heat_input` of its
  own, each declared under `measures:`, so that criteria and a requirement's `expect:` read them;
* **the result as values** (`result: values`): the fields at every node, a step per mode with its frequency,
  the stress tensor, the heat flux, and the limits judged, which PartCAD colours;
* **the files it wrote**, for `pc cae export` (`keeps:`): the mesh, the commands as a script `fieldcraft-cli
  run` replays, the VTU, FieldCraft's own solved model (`.fc`), and Abaqus, Nastran and LS-DYNA decks -- each
  extra asked for in a batch of its own, so a format that cannot say what an analysis is costs nothing else;
* **PartCAD's shared verdicts** as its findings, **`quality`** (what solved it, the mesh, the system's size,
  the modes' mass participation, a flow's Mach number and why it stopped) and a **mesh study**, on by
  default, with `mesh_sensitivity` past which the answer fails the scenario.

It needs no container and no installation: with no `fieldcraft-cli` on the machine it fetches the release it
pins (0.11.0) and checks the SHA-256 the release states. Unlike the other directories here it carries what its
repository needs (`LICENSE.txt`, `.gitignore`, a `Test` workflow against the real release on all three
platforms, an `Image` workflow).

### Status

**Run against FieldCraft 0.11.0**, the release it fetches, on the conformance parts of `examples/feature_cae`, by
its tests and through PartCAD 0.10.163: `pc cae fea|dynamic|thermal|cfd`, every scenario with criteria over the
measurements, which held with nothing to report, the mesh study included; a flow let in by `flow:`; `pc cae
export` of the decks, the model, the modes and the OpenFOAM case; and `pc qual test`, whose analysis checks
passed. The bar reads as Elmer, Code_Aster and MOOSE do, to the printed digit (0.2005 mm, 813.26 Hz, 40 C), and
its buckling load is within 0.9 % of the closed form for lateral-torsional buckling, which none of them answers.
The pipe reads 3.1 % high (1.611 mL/s against 1.5625) where they read within 1.2 %: a lattice with a circle a
handful of cells across, converging but not monotonically. The package's README has the table.

Running it found four things the stand-in could not, now fixed in the package: at FieldCraft's 8 cells across a
port the pipe failed its own mesh study (16 by default now); FieldCraft writes no deck of a heat step; an inlet
driven by `flow:` let in a voxelised area's worth too much (the package now counts the cells as FieldCraft does);
and, stepped by FieldCraft for the inlet's speed alone, the fluid was compressed by a fifth and let out a quarter
more than came in (the package now gives it the step for the drop such a flow causes). It asks for PartCAD
0.10.157, which is not on PyPI yet (0.10.152 is): like `partcad-cae-dawn`, it runs with PartCAD from its sources
until then, and its `Test` workflow checks out `devel` for the helpers.

Two things are left out on purpose. A scenario's `timeout:` (D20) stops a run and keeps nothing of it, and
FieldCraft's lattice could stop itself short of it with a partial answer (`max_seconds`) -- but only on its
`develop`, which no release has yet. And one restriction stays whatever is done here: an inlet or an outlet of
`self` or `inside` has to lie flat on a face of the fluid's bounding box, because FieldCraft's lattice lets a
fluid in and out through the faces of its box only. Its new finite volume solver takes an inflow on any named
face, but only of a hexahedral or prism mesh, isothermal, and not yet coupled to the lattice.

### What else FieldCraft could do for PartCAD

The framework has settled several things this section used to propose: numbers are data (`measurements`,
criteria, requirements that state conditions and `expect:`), an analysis keeps its solver's files for `pc cae
export`, CFD is asked of assemblies, and one scenario's answer can be another's condition (`from:`). FieldCraft
has moved as much in the same five weeks. What follows is re-ranked against both, by what FieldCraft has shown
it does well.

| | what | kind | needs from PartCAD | effort |
| --- | --- | --- | --- | --- |
| 1 | The package on the framework | done: "What was built" above | nothing | -- |
| 2 | **Cooling of an enclosure** | `cfd` of an assembly, `domain: inside`, with heat | heat as a condition of a flow, `disk:` and gravity inside, what each member reaches | large, and the most valuable |
| 3 | A slow flow around an object | `cfd` reading `domain.around`, in the regime FieldCraft verified | nothing | medium |
| 4 | FieldCraft's own meshers, and its meshless solver | a parameter of the package | nothing | medium |
| 5 | Buckling as a study of FEA | a seventh kind in `cae_kinds` | a row, its roles and measurements | small |
| 6 | Fatigue | a measurement of `fea`, then conditions of its own | a material's S-N data; cycles as a condition | medium |
| 7 | Vibration testing: harmonic and random | a kind of FEA beside `dynamic` | a kind, and an excitation as a condition | medium |
| 8 | Drops, snap fits and seals | a kind of FEA, deformable and in time | a kind, and a prescribed displacement | large |
| 9 | Sweeps over a design's parameters | `-p` with a range | parameter sweeps, as conditions sweep | medium |
| 10 | What a run costs, before it is run | `cost:`, proposed by the record and not built | `cost:` | small |

**2. Cooling of an enclosure** -- what FieldCraft's flow solver was built around (its `cooling-enclosure`,
`cooling-aio` and heat-sink samples; the AIO radiator's air side, 5 million cells, in four minutes on a GPU),
and what it has verified best: conjugate heat transfer to 0.2 %, natural convection to 0.5 %. Its flow domain
takes **conducting solids with a power and a temperature limit**, radiation from them, **thermal interface
layers between two solids** (a pad's thickness and conductivity), **fans with a pressure-flow curve**,
**actuator disks on any axis**, and **porous vents with a loss coefficient**; it solves the air and the solids
together, with buoyancy where gravity is given, and reports each solid's peak against its limit. The framework
has most of the frame now: a flow is an assembly's (D6); `domain: inside` is the air the members enclose, made
by PartCAD (`flow_cavity.py`), with the members, and the materials they name, in `shape_tree`. What is missing
is heat, the fan, and the world:

* a `heat:` value role on a flow -- watts, landing on the member that implements the interface it names, as
  `load:` lands on a port -- and `reads: heat`;
* `disk:` taken with `domain: inside` as well as `around`, where it is refused today: a fan is an actuator disk,
  and a disk with a curve is the fan its datasheet describes, which a part can state;
* gravity, for the air a hot part lifts: a scene, and with it `request["world"]`, is a flow's with `domain:
  around` alone today, so a flow inside needs a `gravity:` of its own (as `fea:` has) or a scene;
* the medium's temperature as a condition a requirement can state ("below 85 °C in a 35 °C room");
* a member's `peak_temperature` under `bodies`, as a member's `force` is there for `around`, and a member's
  temperature limit among its properties, so that a criterion reads `bodies["cpu"]["peak_temperature"]`.

`pc cae cfd -a :enclosure`, failing it where a component runs hotter than it may, is a question nothing else
in PartCAD's ecosystem answers, and the one FieldCraft is best placed to.

**3. A slow flow around an object.** FieldCraft's lattice *is* a wind tunnel: a box of cells with obstacles in
it, flow in and out through the box's faces. `domain: around` is exactly that question, which `self` had to be
turned inside out to fit, and none of the restriction on ports applies, since an object in a stream has none.
The stream through a `velocity` face upstream and a `pressure` face downstream; the sides and the top `slip`;
`ground: fixed` a wall, `moving` a `moving_wall` at the stream's speed; the subject an obstacle **per member**,
so that FieldCraft's force on every wall is `bodies`, and what the scene holds fixed as `surroundings`; a `yaw`
or `pitch` sweep by turning the object rather than the box; `disk:` as one of its actuator disks, on the
port's own axis. It measures `force`, `moment`, `drag`, `lift`, `side`, `peak_pressure`, `min_pressure`,
`peak_speed` and `bodies`, and PartCAD works out the coefficients and the margins (`cae_derived`); its
`quality` is the cells, the cell size, the blockage, the Reynolds number and the force's drift and swing from
its force histories, with `unsettled` where a member's force had not stood still (D21). Being time-resolved, it
measures a shedding frequency where `screening:bluff` estimates one from a Strouhal number.

But only in the regime it has verified: laminar and moderate Reynolds numbers -- a small part in oil or
water, a slow current, the Schäfer-Turek cylinder. The chair in a gale, the van and the Ahmed body of
`examples/feature_cae_flow` are at Reynolds numbers in the hundreds of thousands and more, where FieldCraft
says itself that its results are not to be posted, and where OpenFOAM is the answer. So the type should say
where its numbers stop meaning anything -- past a Reynolds number of a few hundred without a turbulence model
it is a finding that names no `limit`, which fails the scenario -- until FieldCraft's RFC 0003 lands. What it
is held to then is the hovering disk of `examples/feature_cae_flow` (`√(T / 2ρA)`, a momentum balance a lattice
gets right at any speed) and a low-Reynolds case of its own beside the Schäfer-Turek one.

**4. FieldCraft's own meshers, and its meshless solver.** The package meshes with gmsh because FieldCraft named
its faces in a way PartCAD could not match. `geometry.centre` makes it matchable: write the imprinted part as a
STEP, open it, list the faces (`geometry.bodies`), ask each one's centroid, and match them to PartCAD's faces by
centroid and area as `cae_support` matches gmsh's. A set is then `{body, face}`, and every FieldCraft mesher is
open to it: quadratic hexahedra swept or from its octree, which carry a thin part's bending at a fraction of the
unknowns tetrahedra need, and `solve.static.grid`, its finite cell method straight on the CAD body, with no mesh
at all. A `mesher:` parameter (`gmsh`, `tet`, `hex`, `grid`) on each type, and gmsh -- which has no wheel for
Linux arm64 -- stops being a requirement of the package. One call per face is slow on a part with thousands; the
centroid in `geometry.bodies` (asked for below) would make it one.

**5. Buckling as a study.** It is a parameter of `fea` here because the kinds were four. With
`partcad_utils.cae_kinds` one table, a kind is a row: `buckle`, a part's (D6), a fourth study of FEA beside
Static, Dynamic and Thermal; the roles of `fea` (`fix:`, `load:`, `gravity:`); the measurements
`buckling_factor` and `load_factors`; `caeBuckleImplementation`. CalculiX and Code_Aster, behind two of the
existing packages, solve it too. Until then the package's own `buckling_factor` with a criterion says the same.

**6. Fatigue** (FieldCraft `develop`): S-N curves (Basquin, or a table), a constant amplitude, a stress ratio or
a rainflow-counted history, mean-stress corrections (Goodman, Gerber, Soderberg, SWT), and `fatigue_log_life`,
`fatigue_damage` and `fatigue_safety_factor` as fields. It is a question a part is asked under the same fixtures
and loads as `fea`, so the first step needs nothing from PartCAD: parameters of the package's `fea` (the curve,
the cycles) and a measurement, `fatigue_safety_factor`, that a criterion holds. The second is PartCAD's: a
material's S-N data beside its yield strength, filled the way `youngs_modulus` is, and the cycles as a condition
a requirement states -- "survives 10⁶ cycles of this load".

**7. Vibration testing** (FieldCraft 0.10.0): a harmonic response over a band of frequencies, and a random one
to a base excitation's power spectral density, with one- and three-sigma displacement and von Mises stress.
Electronics are qualified this way (shaken to a profile on a table), and `dynamic` only says where a part
rings. A kind of FEA, a part's: the fixtures as `dynamic` has them, the excitation as a condition (a band and a
level, or a PSD profile), and `peak_response`, `rms_von_mises` and `three_sigma_von_mises` as measurements.

**8. Drops, snap fits and seals.** `multibody` is rigid bodies; FieldCraft's explicit solver drops a deformable
part on a rigid wall (plasticity, damage, erosion), its implicit one (0.10.0) follows slower events, and its
nonlinear static solver presses a seal or bends a snap-fit's hook through contact, in steps that continue from
one another (`continues_from`). A part's question (D6) and not `fea`'s, which is linear and static: a kind of
FEA, an impact of a part dropped from a `height` onto the ground in an orientation, with `peak_von_mises`,
`peak_plastic_strain` and the elements it lost; and a prescribed travel, a `displace:` role (the hook pushed
2 mm in), for a nonlinear one. "Survives a 1 m drop" is then a requirement with a condition, ensured by a
scenario.

**9. Sweeps over a design's parameters.** A condition that takes a list is a sweep; a parameter is not:
`pc cae cfd -p roof_drop=0 :van` asks one value at a time, which the van tutorial does by hand. A parameter that
takes a list or a range, each value a point with its own geometry and its own key, read by a criterion as a
list as a condition sweep's is, makes "the lightest thickness with no findings" a question PartCAD answers.
FieldCraft has a parameter study of its own on its roadmap (M22), over the geometry it owns; PartCAD's
parameters are where the geometry of a PartCAD part lives, and a solver that is free and starts in a second is
the one to sweep with.

**10. What a run costs.** `cost:` (`seconds`, `minutes`, `hours`) is proposed in section 4.4 of the record and
not built. FieldCraft can answer it without solving: `solve.fluid` with `estimate: true` returns the cells and
the memory a run takes.

**Not proposed any more: an assembly analysed for stress as one body.** FieldCraft ties meshes, finds bonds
between bodies, meshes several bodies conformally and puts contact between them, and PartCAD knows where every
member touches the next -- but D6 settles it: FEA is a part's, since a load on a whole assembly says nothing
about which member bears it. What the framework does instead, a member's `fea:` taking what a flow found it
bears through `from:`, works with FieldCraft at both ends once 3 is done. **Nor yet electromagnetics**,
which FieldCraft has begun (cavities, driven ports and S-parameters, 2D magnetostatics) and PartCAD has no
discipline for.

### What PartCAD itself could do better, found on the way

* **`cae_support.mesh()` writes MSH 2.2 only**, which FieldCraft refuses; the package writes 4.1 itself from
  the `Mesh` object. An `msh_version` argument (gmsh writes 4.1 natively) would remove some 80 lines from it.
* **A result's limit is paired with a finding by category** (`partcad.cae.FINDING_CATEGORIES`: stress,
  displacement, temperature, frequency, velocity, pressure, flow, deviation), and a limit of no category that
  is not held is always "reported by no finding" -- whatever finding the run made of it. So a buckling load
  factor cannot be a limit of a result, and the package leaves it to its finding and its measurement. A
  `kind` on a limit, matched to the finding's `kind`, would let an implementation say which finding a limit
  of its own is.
* **Two packages read VTU**, Elmer's and this one, each with a reader of its own, and both then hand the same
  arrays on. A `Record.result` that takes a VTU file -- points, cells and point data, ASCII and base64 -- would
  be one reader for every solver that writes VTK, which is most of them.
* **A plugin that fetches a pinned tool** has nowhere shared to keep it: this package uses
  `~/.partcad/tools/`, which nothing else in PartCAD knows about or cleans up. A `plugin_tools.fetch(url,
  sha256)` in PartCAD's wrappers -- one cache, one checksum rule -- would serve every plugin whose tool is a
  downloadable binary.
* **The rule that excuses a check only without a container runtime** assumes that a plugin either names an
  image or needs nothing native. A plugin that fetches its tool runs anywhere its platform list covers, and on
  an unlisted platform it fails where a skip would be truer. A `platforms:` on a file type would let
  `pc qual test` say "not on this platform", as `examples/feature_cae` does by hand with `unless: [aarch64]`.

### What to ask FieldCraft for

What was asked of 0.8.1, and what came of it:

| Ask | Now |
| --- | --- |
| Pressure and velocity conditions on obstacle faces, so that a port of any part can be an inlet | untouched: "obstacle faces take only `wall` and `moving_wall`" (`boundary-conditions.md`). The finite volume solver takes them, on its own meshes, uncoupled |
| A face's centroid, area and normal in `geometry.bodies` | untouched; `geometry.centre` gives a centroid one face at a time, which is enough to start (4 above) |
| `results.export.vtu` for fluid steps | done on `develop` (#1025): a lattice step as VTK image data, `velocity`, `pressure` and `solid` per cell. Not in a release yet |
| A Linux arm64 release | untouched: built and tested weekly, not published |
| Every command's reply from `fieldcraft-cli run` | done, as `run --results`, in 0.10.0 |

Still worth asking: the obstacle-face conditions (the one that removes the restriction on ports); the
centroid in `geometry.bodies`; a release with the fluid VTU, fatigue and `max_seconds` in it; the arm64
binary that is already built.

And, from running 0.11.0: **a velocity face's time step**. FieldCraft sizes the lattice's step to the fastest
speed it is told of, which keeps its slightly compressible fluid from compressing under a pressure difference it
is given (`sqrt(2 dp / rho)` across pressure faces). A velocity face tells it only the inlet's speed, and a slow
viscous flow let in at that needs a drop far past its dynamic pressure: the conformance pipe was compressed by a
fifth, and let out a quarter more than came in, with nothing in the reply but `max_time` to say so. It already
takes the smaller of a viscous estimate and free fall for a flow driven by an acceleration; the same viscous
estimate of the drop for a velocity face would make the step right for every driver (the package now supplies
one itself). A word in the reply when the domain's mass has moved by more than a few per cent would catch the
rest. And **decks of a heat step**, which none of the three formats is written with yet. And, as RFC 0003 progresses, a word on the Reynolds numbers its external flows
can be trusted at, which is what 3 above has to state.

### Next

1. Move it out to `partcad/partcad-cae-fieldcraft`, then the index and the solver tables in
   `docs/source/digital_thread/lifecycle/analysis.rst`, `docs/source/plugins/analyses.rst` and
   `examples/feature_cae/README.md` (its numbers are in the package's README); its `Test` workflow then runs
   the closed forms against the release on all three platforms every night. Only Linux x86_64 has run them.
2. Propose the heat of item 2, and item 5, in PartCAD; then build item 2 in the package.
3. Items 4 and 3, in that order: the first makes the package better at what it does, the second is new and
   narrow until FieldCraft's turbulence work lands.
4. `max_seconds` under a scenario's `timeout:`, once a FieldCraft release has it; and the velocity face's time
   step left to FieldCraft, once it chooses it for the drop (above).

## What flows around an object

Three packages were incubated here and have moved out, with their history. Each answers a `cfd:`
scenario with `domain: around`, and the index pins them under `//pub/feature/cae`:

| Repository | Answers | By |
| --- | --- | --- |
| [partcad/partcad-cae-screening](https://github.com/partcad/partcad-cae-screening) | what a wind pushes a bluff body with (`bluff`), what a rotor takes (`rotor`), where something floats and whether it comes back (`hydrostatics`) | closed forms over exact geometry, in seconds and with no solver |
| [partcad/partcad-cae-aerosandbox](https://github.com/partcad/partcad-cae-aerosandbox) | how a wing flies | AeroSandbox's vortex lattice, over the wings cut back out of the object's solids |
| [partcad/partcad-cae-capytaine](https://github.com/partcad/partcad-cae-capytaine) | how something afloat moves in waves | Capytaine's boundary elements |

What each was held to, and what it was not, is in its README. `floating.py` is one file in the first
and the last, and the last one's tests hold it to the first's where the two are side by side.

## Slicers as a printed part's route

Three `cam:` implementations were incubated here and have moved out, with their history: each
writes a printed part's route with a slicer rather than with PartCAD's own (`//builtin/cam:gcode`),
sliced with what the part's printer states (`fff:`) over a profile of the package's own, with
support wherever the print needs it -- so each declares `maxOverhangArea: .inf`, which PartCAD's
`printability` check reads, and PartCAD's `print-time` check times the slicer's own program.

| Repository | Slicer | The printer's profile | Runtime image |
| --- | --- | --- | --- |
| [partcad/partcad-prusa](https://github.com/partcad/partcad-prusa) | PrusaSlicer | a config exported from PrusaSlicer (`profile:`) | Debian's `prusa-slicer`, every architecture |
| [partcad/partcad-cura](https://github.com/partcad/partcad-cura) | CuraEngine | one of Cura's printer definitions, or a `.def.json` (`definition:`), and Cura's settings (`settings:`) | Cura's AppImage, amd64 |
| [partcad/partcad-orca](https://github.com/partcad/partcad-orca) | OrcaSlicer | its machine, process and filament presets, by name or exported (`machinePreset:` ...) | OrcaSlicer's AppImage, amd64 |

Every one of them was run against its real slicer before it moved out: PrusaSlicer 2.7, CuraEngine
5.8.1 and OrcaSlicer 2.3.1, the last two from the AppImages their images unpack, each held to a
pinned SHA-256. Each builds and publishes its image from its own repository, under a tag that is a
digest of what it is built from, which its `partcad.yaml` pins. They share a toolkit
([`_shared_slicer/slicer.py`](_shared_slicer/README.md)) the way the distributors share theirs:
the job, the model on the bed, finding and running the slicer, and reading the program back.

## Distributors as both a store and a catalogue

PartCAD knows a distributor two ways, and few of the ones in the index are both:

* a **store** - a `store` provider, asked `avail`, `quote` and `open` for a `vendor` and a `sku`;
* a **catalogue** - a repository plugin serving the distributor's products as parts, with
  their geometry, each saying the `vendor` and `sku` to buy it by and listing the store as its
  supplier.

IKEA (`partcad-svc-commerce-ikea`) is both, with its catalogue drawn from models on model
sites. The question here was which distributors are both **natively**: one purpose-built API
that answers the categories, the search, the 3D models and the prices.

### What was evaluated

Eleven distributors, each researched against its official developer documentation and, where
one was published, its OpenAPI or GraphQL schema (DigiKey's and Mouser's Swagger files,
Nexar's introspection, TrustedParts' and OnlineComponents' OpenAPI, McMaster-Carr's Postman
collection, PartsTech's OpenAPI).

| | API | Categories | Search | 3D models | Prices & stock | Access | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **DigiKey** | Product Information v4, REST | yes, a tree | yes, per category, parametric | links only; mostly a CAD partner's page | yes, per packaging, by locale | free app, OAuth2; 1,000 calls/day | **built** - store and catalogue |
| **Octopart** (Nexar) | GraphQL | yes, a tree (free) | yes, per category | yes: STEP inside the KiCad library | every authorized seller's offers | free app, small monthly part quota | **built** - the best catalogue |
| **McMaster-Carr** | Product Information, REST | no | no: lookup by part number | **yes, STEP for almost every part** | price breaks, USD; no stock | approved customers, client certificate | **built** - by part number |
| **Mouser** | Search API, REST | no | yes | no | yes | free key; 1,000 calls/day | **built** - store, search only |
| Arrow | ItemService v4, REST | no | part-number prefix only | no | yes; ordering API | by request, ~a week | store-only candidate |
| TrustedParts.com | Inventory API v2, REST | no | by MPN only | no | every authorized seller's offers | free key, by request | store-only candidate |
| OnlineComponents.com | Master Electronics `wapi` v1 | strings only | by part number | no | yes; cart, order, quote APIs | self-serve key | store-only candidate |
| MISUMI | none public (a partner API in Japan, punch-out/EDI elsewhere) | - | - | website only, configured, login | - | partnership | not a fit today |
| Grainger | none public (per contract; a customer API team formed in 2026) | - | - | website only | punch-out, EDI | account rep | not a fit today |
| Fastenal | a gated developer portal, contents unknown | ? | ? | website only | punch-out, EDI | registration | worth registering to see |
| PartsTech | REST, OpenAPI | automotive (PCdb) | by vehicle only | none | per store; punch-out | partners only | not a fit: automotive, terms |

**None of them hands out a STEP file freely over an API.** McMaster-Carr comes closest, to
its approved customers; Octopart's comes inside an ECAD library and may depend on the plan;
DigiKey's are mostly links to SnapEDA or Ultra Librarian, which want a sign-in of their own;
Mouser, Arrow, TrustedParts and OnlineComponents have none. The one documented, headless way
to a manufacturer's STEP by part number found is **TraceParts' API**
(`api-gateway.traceparts.com`, an API key by request) - a catalogue of its own rather than a
distributor, and the natural next plugin (see [Next](#next)).

Every one of these APIs wants each user's own credentials and forbids sharing them, and
most limit how long their answers may be kept. So every plugin here logs in with the user's
own keys (`pc login`), lists nothing - a catalogue is searched, never enumerated - and keeps
answers briefly: prices an hour, products and searches a day.

### What was built

Four packages, each one script serving both plugins, on a toolkit they share
([`_shared/distributor.py`](_shared/README.md)) built on PartCAD's own `plugin_models`. All four
have repositories of their own now; what is left here is the toolkit they share.

| Package | Store | Catalogue | Models |
| --- | --- | --- | --- |
| [`partcad-svc-commerce-digikey`](https://github.com/partcad/partcad-svc-commerce-digikey) | DigiKey numbers, and any manufacturer's part by MPN, in your currency | DigiKey's categories, searched | where DigiKey links a model file; else SnapMagic's, by an alias of its `snapmagic` package |
| [`partcad-svc-commerce-octopart`](https://github.com/partcad/partcad-svc-commerce-octopart) | the cheapest authorized offer among every distributor | Octopart's categories, searched; parts are `<MPN>~<manufacturer>` | the STEP in the KiCad library |
| [`partcad-svc-commerce-mscmaster-carr`](https://github.com/partcad/partcad-svc-commerce-mscmaster-carr) (McMaster-Carr) | McMaster-Carr numbers, by the pack | by part number | McMaster-Carr's STEP; a mock server to test against |
| [`partcad-svc-commerce-mouser`](https://github.com/partcad/partcad-svc-commerce-mouser) | Mouser numbers, and any manufacturer's part by MPN | searched, nothing to build | none |

What they have in common, and what is new about them:

* **A catalogue part says how to buy it.** Every part carries `vendor` and `sku` (and
  `count_per_sku` for a pack), and every category lists the package's own store as its
  supplier, so `pc supply quote` of a catalogue part, or of an assembly made of them, finds
  the store with nothing more to declare.
* **One part, one alias per pack.** Where a distributor sells one manufacturer's part in
  several packagings (DigiKey's cut tape, reel and Digi-Reel), the catalogue serves the part
  once, as `<MPN>~<manufacturer>`, bought by its MPN from whoever has it, and each packaging as
  an alias of it with its own SKU and `count_per_sku`. PartCAD treats a part as bought when an
  alias of it that names a vendor and an SKU is loaded, and orders it by the alias whose pack
  suits the quantity - so an assembly links the part, not a packaging of it.
* **A store quotes more than its own catalogue.** A part declared anywhere with a
  manufacturer as its `vendor` and the manufacturer's part number as its `sku` is looked up by
  that MPN - the cheapest packaging (DigiKey, Mouser) or the cheapest authorized seller
  (Octopart) for the quantity. Octopart's parts are named and bought that way, so its
  catalogue is quoted by DigiKey's and Mouser's stores as well as its own.
* **A quote is for the quantity actually ordered**: raised to the minimum and to the order
  multiple, at the price break it then reaches, in the currency the distributor says - and
  stock is said per line, never refused.
* **A product with no model is found, not served**: a search lists it, says it has no 3D
  model and says the `vendor` and `sku` to quote it by, without claiming a part it cannot build.

### Status

All four are tested against their APIs' documented shapes, answered from tables, none
touching the network. DigiKey (with SnapMagic), Octopart and McMaster-Carr have also been run
end to end in PartCAD 0.9.22 - a search, a part built from its model, a quote - against servers
standing in for their APIs: McMaster-Carr's is `mock_mcmaster.py` in its repository, over TLS
with a client certificate, and each plugin takes an `api` parameter to be pointed at one. None
has been run against a live API yet, for want of credentials here; a run with real keys should
confirm what the documentation could not: DigiKey's media types for model files, whether
Octopart's KiCad downloads need a sign-in on the user's plan, McMaster-Carr's pack wording, and
Mouser's `RawPrice`. Each package's README says what it cannot do yet.

Two things PartCAD itself could do better, found on the way:

* **A catalogue that is searched, not listed, was invisible to `pc list packages`.** Fixed in
  PartCAD along with this work: `pc list packages <package>` lists a package's sub-packages
  (a catalogue's categories among them) with the descriptions their plugin gives, a package
  that searches itself counts as having something in it, and `-a/--all` lists a complete
  subtree. A search is recursive by default, and a plugin whose search at the top covers its
  tree (`searchScope: tree`) is asked once rather than once per category.
* **A store and its catalogue keep their credentials apart.** `pc login` saves a plugin's
  keys under that plugin's name, so a package whose provider and repository use one API is
  logged in to twice. A package-level credential, or a provider that names the repository it
  shares keys with, would make it once.
* **`distributor.py` is a copy in each package**, kept byte-identical by a digest, which is
  how `plugin_models` started. `_shared/` here is the copy to edit, and `_shared/copy.sh`
  puts it into the incubated packages and into the checkouts of the graduated ones named on
  its command line. Once these packages have proved themselves it belongs in PartCAD's
  wrappers as `plugin_distributors.py`, tested with the rest of PartCAD.
* **A relative reference climbed one level only.** Fixed in PartCAD along with this work:
  `resolve_resource_path` resolves every `..` (`//a/b/c` + `../..` is `//a`), so a
  catalogue's categories could name their package's store relatively (`../..:digikey`). The
  plugins still name it by the index's path (`provider_name` in `distributor.py`) until a
  PartCAD release that has the fix is the oldest one they support.

### Next

* Live runs with real keys, then the index (below).
* **TraceParts**, as a catalogue of its own (`partcad-repo-traceparts`, beside the model
  sites): manufacturers' catalogues, categories, and a STEP by part number over a documented
  API. It is what would give Mouser's, Grainger's and Fastenal's products geometry, by their
  manufacturers' part numbers.
* **TrustedParts.com and OnlineComponents.com** as store-only packages: a few dozen lines each
  on the same toolkit, quoting by MPN (TrustedParts every authorized seller, OnlineComponents
  its own stock, with a cart).
* Carts: Octopart's `supOctocart` and Mouser's cart API can answer a quote's `cartId`.
* Fastenal: register at its developer portal to see what it offers.

## Places in Google Earth

A repository plugin of another kind was incubated here and has moved out, with its history,
to [partcad/partcad-repo-google-earth](https://github.com/partcad/partcad-repo-google-earth): it
serves a place in Google Earth - named by its middle and its size - as parts, the ground from
Google's Elevation API and what stands on it from Google's Photorealistic 3D Tiles, each a solid
made when it is built, with the user's own Google Maps Platform key (`pc login`). Nothing of
Google's is in the package, and its metadata says `"persist": false`, so PartCAD keeps none of
what it serves beyond the process that fetched it. The index publishes it as
`//pub/collection/google-earth`, beside the other collections, once a PartCAD that keeps a
package's answers for the process only is released.

## A part type: TorchCAD programs

A part type was incubated here and has moved out, with its history, to
[partcad/partcad-torchcad](https://github.com/partcad/partcad-torchcad): a part is a
[TorchCAD](https://github.com/IDEALLab/TorchCAD) program, a YAML file of parameters, primitives and
operations on them, built on the CPU into a solid per body it outputs. The index publishes it as
`//pub/feature/cad/torchcad`, beside the other CAD programs. Its Linux PyTorch is named by file, a
line per Python and architecture, because `partTypes:` takes no `pythonIndexUrls` as a simulation
does; with that it would be one line.

## A render type: MPEG V-DMC of a mesh sequence

[`partcad-render-vdmc`](partcad-render-vdmc/README.md) is incubated here now, and is the first
package of its kind: a **render type** a package supplies, `vmesh` ("MPEG V-DMC"), for the two
subjects that have frames of a mesh - a simulation whose plugin hands over a mesh (`feed: mesh`) and
an analysis's steps or modes. It says `frames: mesh`, so PartCAD hands it the frames rather than
drawing anything itself, and it encodes them with the MPEG V-DMC reference software
(MPEGGroup/mpeg-vdmc-tm, BSD, (c) ISO/IEC), which its `Dockerfile` builds at a pinned commit, the
licences kept beside the binaries. Its geometry and connectivity come back through the reference
decoder within half a step of the grid it codes positions on; a value or a colour per point does not,
as the reference encoder carries none. Its README has what the encoder was verified to read, and the
round trip. Its repository will be `partcad/partcad-render-vdmc`, and its image is published from
there; nothing here publishes it.

## A part and an assembly type: Claude's 3D Builds

The package that reads Claude's 3D Builds was incubated here and has moved out, to
[partcad/partcad-3d-builds](https://github.com/partcad/partcad-3d-builds): `type: 3d-build:partdown`
is a Partdown design (`.part`) as a part, and an assembly of them (`.asm`) as an assembly or as one
part, built on the user's own machine by [UpPart](https://github.com/pzfreo/uppart) (Apache-2.0),
an independent compiler. Its place in the index is `//pub/feature/cad/3d-build`, beside csgrs.

## Into the index

Once a package has a repository, `svc/commerce/partcad.yaml` in `partcad/partcad-index`
pins it beside the other stores:

```yaml
  # DigiKey: quotes DigiKey part numbers, and any manufacturer's part by MPN;
  # and DigiKey's range, by DigiKey's categories. Needs an API app of the user's own.
  digikey:
    desc: DigiKey, quoted for your country; and its range, by DigiKey's categories.
    type: git
    url: https://github.com/partcad/partcad-svc-commerce-digikey
    track: main
    revision: <commit>
```

and the same for `octopart`, `mcmaster` (whose repository's name still has a typo to fix
first: `partcad-svc-commerce-mscmaster-carr`) and `mouser`.

The slicers go in a `feature/cam/partcad.yaml` of their own, beside `feature/render` and the
rest, under the names their packages declare (`//pub/feature/cam/prusaslicer`, `cura`,
`orcaslicer`):

```yaml
dependencies:
  prusaslicer:
    desc: G-code sliced by PrusaSlicer, with support wherever the print needs it.
    type: git
    url: https://github.com/partcad/partcad-prusa
    track: main
    revision: <commit>
```

The render type goes in a `render/partcad.yaml` of its own, as `//pub/render/vdmc`:

```yaml
dependencies:
  vdmc:
    desc: MPEG V-DMC (ISO/IEC 23090-29) of a mesh sequence - a run's mesh, an analysis's steps or modes.
    type: git
    url: https://github.com/partcad/partcad-render-vdmc
    track: main
    revision: <commit>
```

`partcad-cae-fieldcraft` goes beside the other solvers in the index's `feature/cae/partcad.yaml`, as
`//pub/feature/cae/fieldcraft`, the name its `partcad.yaml` already gives itself:

```yaml
dependencies:
  fieldcraft:
    desc: Static stress and buckling, modal, heat transfer and flow analysis by FieldCraft.
    type: git
    url: https://github.com/partcad/partcad-cae-fieldcraft
    track: main
    revision: <commit>
```

## Testing

Each package's tests run in its own repository's CI, and by hand there with `pytest`; they need
PartCAD's `plugin_models`, which `conftest.py` finds in an installed `partcad` (`pip install
--no-deps partcad` is enough), in `$PARTCAD_WRAPPERS`, or in a PartCAD checkout beside the
package's own. The toolkit's own tests, and the FieldCraft package's, run here:

```shell
(cd incubator/_shared && pytest -c /dev/null --rootdir . .)
(cd incubator/_shared_slicer && pytest -c /dev/null --rootdir . .)
(cd incubator/partcad-cae-fieldcraft && pytest -c /dev/null --rootdir . .)
```

and so do the render type's, with PartCAD's sources on the path (its round trip is skipped,
saying why, unless `PC_VDMC_BIN` names a build of the reference software):

```shell
(cd incubator/partcad-render-vdmc && PYTHONPATH=$PWD/../../src pytest -c /dev/null --rootdir . tests)
```

`-c /dev/null` keeps this repository's own pytest configuration, which is PartCAD's, out of
it. The shared files are edited in `_shared/` and copied out with `_shared/copy.sh`, into
checkouts of the packages' repositories beside this one:

```shell
incubator/_shared/copy.sh ../partcad-svc-commerce-digikey ../partcad-svc-commerce-octopart \
  ../partcad-svc-commerce-mscmaster-carr ../partcad-svc-commerce-mouser
incubator/_shared_slicer/copy.sh ../partcad-prusa ../partcad-cura ../partcad-orca
```

A slicer package's image tag is a digest of its `Dockerfile` and its `verify_image.py`, neither
of which the shared files are part of, so copying them out moves no pin.
