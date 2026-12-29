# partcad-cae-fieldcraft

Static stress and buckling, modal, steady heat transfer and lattice Boltzmann flow analysis for
[PartCAD](https://github.com/partcad/partcad), by [FieldCraft](https://github.com/tangency-labs/fieldcraft).
It implements all four of PartCAD's analyses:

```shell
pc cae fea :bracket        # does it hold up under what it carries -- and, with `buckling`, does it buckle
pc cae dynamic :bracket    # at which frequencies does it ring, held as it is
pc cae thermal :heatsink   # how hot does it get, heated and cooled as it is
pc cae cfd :duct           # how does a fluid flow through it
pc qual test               # every analysis a part declares, as a check: held to its criteria, or to its findings
```

Name it for one run with `-i //pub/feature/cae/fieldcraft:<analysis>`, for a part with `implementation:` in
the part's analysis section, or for everything with the `cae<Analysis>Implementation` user configuration
option.

## Why FieldCraft

FieldCraft is a clean-room CAE application in Rust (MIT or Apache-2.0) with **solvers of its own** -- a
sparse direct linear solver, block Lanczos for modes, linear buckling, heat conduction, and a D3Q19 lattice
Boltzmann flow solver on the CPU or the GPU -- and it ships as **one self-contained executable per platform**
(Linux x86_64, macOS on Apple silicon, Windows x64) that links nothing but the C library.

That changes what an analysis costs a user. Every other solver PartCAD drives needs either a container
runtime (to pull an image carrying CalculiX, Elmer, OpenFOAM, ...) or a native installation. This package
needs neither: when no `fieldcraft-cli` is found, it fetches the release it pins from GitHub, checks the
archive against the SHA-256 the release publishes, and keeps it under `~/.partcad/tools/`. gmsh, the mesher,
is a pip wheel PartCAD installs into the analysis's sandbox like any other requirement. So on the three
platforms above, `pc cae fea` works on a machine with nothing but PartCAD.

It also answers one question no other PartCAD implementation does: **linear buckling** (`buckling: true` on
`fea`), reported as the factor on the load at which the part buckles.

## How it runs

```
 PartCAD                          this package                             FieldCraft (fieldcraft-cli mcp)
 ───────                          ────────────                             ───────────────────────────────
 ports → faces (cae_support)  ─▶  gmsh mesh, a physical group per   ─▶     mesh.import.orphan  (MSH 4.1)
                                  condition, written as MSH 4.1            model.material / section
                                                                           model.boundary_condition / load
                                  the engine commands, one batch    ─▶     model.step  →  solve.<analysis>
                                                                           results.export.vtu
                                  one batch each, after the solve   ─▶     file.save_as (.fc), deck.write
 measurements, findings,      ◀─  numbers by PartCAD's names, the   ◀─     replies + VTU
 quality; the record: result      fields as values, the files kept
 as values + kept files
```

* **The mesh is PartCAD's.** `cae_support` imprints each port's sketch on the part and names the faces it
  covers; gmsh meshes the part with a physical group per condition; `fieldcraft_common.write_msh()` writes it
  as ASCII MSH 4.1, which FieldCraft imports with each physical group as a set of the same name (a surface
  group becomes a set of element faces, which a boundary condition resolves to their nodes). So a condition
  lands exactly where it does for every other implementation, and the conformance numbers compare.
* **FieldCraft is driven over its MCP interface** (`fieldcraft-cli mcp --headless`), confined to the case
  directory. Its `batch` tool runs a list of engine commands and answers with every reply -- what the solve
  found, the frequencies, the ports of a flow. The commands are the same ones FieldCraft's UI, scripts and
  agents run (`fieldcraft-cli commands` lists them).
* **The fields come back as VTK XML** (`results.export.vtu`) and go into the run's record as values, which
  PartCAD colours, re-colours and draws a legend for -- the package writes no picture of its own.

Every model is `m-kg-s-N-Pa` with temperatures in Celsius, so the material constants PartCAD hands over (SI)
go in as they are.

## What each analysis reads

| analysis | section keys | what they mean here |
| --- | --- | --- |
| `fea` | `fix:`, `load:`, `gravity:` | held still in every direction; a force spread over the faces by area (`distribution: total`), along the direction the part states (`[x, y, z]` in its frame) or along -Z for a magnitude; the acceleration the part is weighed under, in its frame |
| `dynamic` | `fix:` | held still; the lowest `modes` natural frequencies and their shapes |
| `thermal` | `temperature:`, `heat:`, `convection:` | held at a temperature (C); a power put in (W) as a flux over the port's area; a film coefficient (W/(m^2*K)) towards `ambient_temperature`. Every other surface is insulated |
| `cfd` | `load:`, `flow:`, `speed:`, `outlet:`; `domain: self` or `inside` | an inlet held at the pressure that is its force over its area, or let in at a speed (`flow:` over the port's area, or `speed:`); an outlet at the reference pressure. Every other surface is a no-slip wall. `inside` is the cavity an assembly's members enclose, which PartCAD makes and hands over as the fluid |

`reads:` says so on each type -- `[force, gravity]` on `fea`, `[domain.inside, flow]` on `cfd` -- and PartCAD
refuses to ask anything else of it (`domain: around`, for one) rather than have it answered as something it is
not.

### The flow, posed as a box

FieldCraft's flow solver is lattice Boltzmann: a box of cubic cells with solid obstacles in it, and flow in
and out only through the faces of the box. PartCAD reads a part under `cfd:` as the fluid volume, so the
part is posed inside out: the box is the part's bounding box, rounded up to whole cells (away from the
ports, so a port stays on its face), and the obstacle is a block with the part cut out of it, imported as a
closed surface. Each inlet and outlet is the box face its port lies on.

That is exactly the part's problem, with one restriction: **an inlet or an outlet has to lie on a face of the
part's bounding box, flat, facing along X, Y or Z** -- the ends of a straight pipe or duct, the faces of a
manifold block. A port anywhere else is refused with the reason, rather than approximated. The cells are
`mesh_size` times the part's largest dimension, or finer so that the narrowest port is `cells_across` cells
wide (16 by default: at 8, FieldCraft reads the conformance pipe 7 % high, and the mesh study fails it); the run
is on the CPU backend (double precision, the same digits on every machine) and stops when the flow and the
outlets' flow rate settle, or at `end_time` -- by default ten times the time the flow is estimated to settle in.

An inlet that says how much comes in (`flow:`, `speed:`) is a velocity face, posed with two things FieldCraft
leaves to whoever drives it. It is let in at the flow over **the cells FieldCraft makes of the face** -- those
whose centres are in the part, counted as its voxeliser counts them: 81.25 mm^2 of a 10 mm bore's 78.54, at
0.625 mm -- so that what comes in is what was asked. And it is **stepped for the drop it causes**: FieldCraft's
fluid is slightly compressible, so it sizes its time step to the fastest speed it is told of, which for a
velocity face is the inlet's; a slow viscous flow pushed through at that speed needs a drop far past its
dynamic pressure, and the pipe was compressed by a fifth and let out a quarter more than came in. So the step is
FieldCraft's own rule applied to the larger of the inlet's speed and `sqrt(2 dp / rho)` of the Hagen-Poiseuille
drop -- what FieldCraft does for a drop it is told of -- and the inlet rises over one and a half of the box's
acoustic periods (`inlet_ramp`), where the start-up wave FieldCraft documents leaves nothing behind.

## What comes back

| analysis | `measurements` (PartCAD's names and units, and this package's own) | the result as values | kept for `pc cae export` |
| --- | --- | --- | --- |
| `fea` | `peak_von_mises` (MPa), `peak_displacement` (mm), `reaction` (N, the fixtures' total); `buckling_factor` and `load_factors` with `buckling` on | `von_mises`, `displacement` (a vector), `stress` (a tensor) at every node; the allowable stress and `max_displacement` as limits | `msh`, `script`, `vtu`, `fc`, `inp`, `bdf`, `k` |
| `dynamic` | `first_frequency`, `frequencies` (Hz) | a step per mode, with its number and frequency, and its `mode_shape` (largest motion one); `min_frequency` as a limit | `msh`, `script`, `vtu` (every mode), `fc`, `inp`, `bdf`, `k` |
| `thermal` | `peak_temperature`, `min_temperature` (C); `heat_input` (W) | `temperature`, `heat_flux` (a vector); `max_temperature` as a limit | `msh`, `script`, `vtu`, `fc` (FieldCraft 0.11.0 writes no deck of a heat step) |
| `cfd` | `flow_rate` (m^3/s), `peak_speed`, `mean_speed` (m/s), `pressure_drop` (Pa), `reynolds` | the part's surface, with the pressure in the fluid beside each triangle; `max_velocity` and `min_flow_rate` as limits | `script`, `stl` (the obstacle), `fc`, `openfoam` (the same flow as an OpenFOAM case) |

So a scenario holds its part to what it is for, in its own words, and a requirement can say what it expects:

```yaml
fea:
  shelf-full:
    implementation: //pub/feature/cae/fieldcraft:fea
    fix: [wall-screw]
    load: {hook: 5 kg}
    params: {buckling: true}
    validation:
      stress: peak_von_mises <= 120
      stiff: peak_displacement <= %thickness / 10%   # over the part's own parameter
      stable: buckling_factor >= 3
```

`measures:` on each type lists these names, so a criterion over one the type does not report is refused before
anything is meshed.

**Findings** are PartCAD's shared verdicts (`cae_support.stress`, `displacement`, `temperature`, `frequency`,
`velocity`, `flow_rate`, `turbulent`, `flow_not_settled`, `nothing_covered`), each naming the parameter that
decided it (`safety_factor`, `max_displacement`, ...): a scenario that states a `validation:` has replaced
those, and is not failed over them. What says the numbers cannot be trusted names none, and fails the scenario
whatever it says: a flow that did not settle, a laminar flow past a Reynolds number of 2300, and an answer that
depends on the mesh.

**`quality`** says what solved it (`solver`, `method`), the mesh (`elements`, `nodes`; for a flow `cells` and
`cell_size` in mm) and the size of what FieldCraft solved (`dofs`, `equations`), the share of the part's mass the
modes move along each axis (`mass_fraction_x|y|z`, %), a flow's steps, why it stopped (`stopped`) and its
lattice Mach numbers (`lattice_mach`, `peak_lattice_mach`: what the lattice's compressibility error goes with,
not the fluid's) -- and **`mesh_sensitivity`**: with `mesh_study` on, which it is unless a scenario says
`params: {mesh_study: false}`, the same question is solved again on a mesh twice as coarse, and this is how far
the answer moved, in per cent (the peak displacement, the first frequency, the hottest temperature against the
part's own range, the flow rate). Past `mesh_sensitivity` (0.10 of it) that is a finding.

**The files a run kept** come out byte for byte, without solving again:

```shell
pc cae export --fea -f shelf-full -t inp -O out :bracket   # the analysis as an Abaqus deck
pc cae export --fea -f shelf-full -t fc  -O out :bracket   # FieldCraft's own model, solved: open it in its app
pc cae export --cfd -f duct -t openfoam -O out :manifold   # the same flow as an OpenFOAM case
```

Each extra file is asked of FieldCraft in a batch of its own after the solve, so a format that cannot say what
an analysis is -- FieldCraft 0.11.0 writes no deck of a heat step, in any of the three -- is a note, and costs
neither the answer nor the other files. `decks:` (`[abaqus, nastran, lsdyna]`, and none for `thermal`) and
`save_model:` choose them.

## Parameters

All of them can be set in a package's `analysis:` section, a part's, or a scenario's `params:`.

| | `fea` | `dynamic` | `thermal` | `cfd` |
| --- | --- | --- | --- | --- |
| mesh | `mesh_size` 0.05, `mesh_order` 2 | `mesh_size` 0.05, `mesh_order` 2 | `mesh_size` 0.05, `mesh_order` 2 | `mesh_size` 0.02, `cells_across` 16, `max_cells` 4e6 |
| mesh study | `mesh_study` true, `mesh_sensitivity` 0.10 | the same | the same | the same |
| material | `youngs_modulus`, `poissons_ratio`, `yield_strength`, `density` (steel) | `youngs_modulus`, `poissons_ratio`, `density` | `conductivity` 50, `ambient_temperature` 20 | `density` 1.204, `viscosity` 1.82e-5 (air) |
| findings | `safety_factor` 1.5, `max_displacement` 1 mm, `min_buckling_factor` 3 | `min_frequency` | `max_temperature` | `max_velocity` 50, `min_flow_rate` |
| other | `self_weight`, `buckling`, `buckling_modes` | `modes` 6, `max_frequency`, `mass` | | `walls` interpolated, `steady_tolerance`, `end_time`, `turbulence`, `collision`, `outflow` |
| files | `save_model` true, `decks` all three | `save_model`, `decks` all three | `save_model`, `decks` none | `save_model` |
| all | `download` true, `solve_timeout` 3600 s | | | |

A part whose `material` PartCAD can resolve is analysed as that material: PartCAD fills `youngs_modulus`,
`poissons_ratio`, `yield_strength`, `density`, `conductivity` and, for `cfd`, the fluid's `density` and
`viscosity`, unless the package, the part or the run states them. FieldCraft judges no allowable stress
itself; the safety factor and every other threshold are PartCAD's verdicts.

## Getting FieldCraft

`fieldcraft-cli` is looked for, in order:

1. what `PARTCAD_FIELDCRAFT_BIN` names -- the executable, or the directory holding it;
2. `PATH`;
3. where the release packages put it (`/usr/bin` for the `.deb` and `.rpm`, the app bundle on macOS);
4. `~/.partcad/tools/fieldcraft-<version>/` (or `PARTCAD_FIELDCRAFT_CACHE`), where a fetched release is kept;
5. fetched: the release `FIELDCRAFT_VERSION` in `fieldcraft_common.py` (0.11.0), from
   `github.com/tangency-labs/fieldcraft/releases`, checked against the SHA-256 pinned beside it. A release
   that does not match is refused and not run. `download: false` turns this off.

As with every solver, the analysis runs in PartCAD's **daemon**'s environment, not your shell's: after
setting `PARTCAD_FIELDCRAFT_BIN`, `pc daemon stop` first.

`Dockerfile` builds an image carrying the same release (a test holds its pin to the one above), for when this
package is published with a `dockerImage:` pin. Nothing needs it until then.

## Debugging a case

What a run kept is in its record (`pc cae export`, above). To watch one being made:

```shell
pc daemon stop
PARTCAD_FIELDCRAFT_CASE=/tmp/case pc cae fea :bracket
ls /tmp/case
#   part.msh         the mesh FieldCraft was handed, with a physical group per condition
#   case.json        every command it was sent: a script `fieldcraft-cli run` replays
#   result.vtu       what it wrote back; open it in ParaView
#   model.fc         FieldCraft's own model of the run, solved
#   log.fieldcraft   what it said on stderr
#   coarser/         the same, on the mesh a mesh study compares with
fieldcraft-cli snapshot /tmp/case/case.json --out stress.png --field von_mises
```

## Tests

```shell
pip install gmsh build123d pytest pyyaml                          # and PartCAD's sandbox helpers, below
pytest -c /dev/null --rootdir . .                                # FieldCraft not needed
PARTCAD_FIELDCRAFT_TEST_DOWNLOAD=1 pytest -c /dev/null --rootdir . .   # the closed forms, for real
python verify_image.py path/to/fieldcraft-cli                     # FieldCraft's own oracle cantilever
```

The scripts import PartCAD's sandbox helpers (`cae_support`, `record`), which `conftest.py` finds in
`$PARTCAD_WRAPPERS`, in an installed `partcad`, or in a PartCAD checkout beside this one; they have to be of
0.10.157 or later, which until it is on PyPI means PartCAD's `devel` (`PARTCAD_WRAPPERS=../partcad/src/partcad/wrappers`),
as the `Test` workflow does.

Without FieldCraft, `fake_fieldcraft.py` stands in for it: it speaks FieldCraft's MCP protocol, reads the
mesh with the rules FieldCraft's MSH reader applies, refuses definitions that name what does not exist, writes
the mesh back as VTU with made-up fields (every mode of a `.pvd`, the stress tensor, the heat flux), writes the
model and the decks -- and refuses a deck of a heat step, as FieldCraft 0.11.0 does -- so every analysis runs
end to end, on a real part, with PartCAD's own port imprint, gmsh and record, everything but the arithmetic.
With FieldCraft -- found as an analysis finds it, so a release fetched once is used from then on, and
`PARTCAD_FIELDCRAFT_TEST_DOWNLOAD=1` fetches it -- the cantilever and the pipe of `examples/feature_cae` in the
`partcad` repository are solved and compared with their closed forms, each run held to having nothing to
report, its mesh study included (under a minute on four cores).

## Status

Written against FieldCraft's sources and documentation (`docs/mcp.md`, the command catalogue in
`crates/engine/src/cmd`, the MSH reader in `crates/io/src/gmsh.rs`, the replies of `solve.*` at v0.11.0), on
PartCAD's analysis framework (`docs/design/analysis-framework.md` in the `partcad` repository). It asks for
PartCAD 0.10.157 (`partcad:`), the first release that reads `analysis:` and hands an implementation a record;
until that is on PyPI (0.10.152 is, today) it runs with PartCAD from its sources.

**Run against FieldCraft 0.11.0**, the release it fetches, on the conformance parts of `examples/feature_cae`
(the bar at `mesh_size: 0.03`, 2,326 quadratic tetrahedra; the pipe at the default 16 cells across), by the tests
above and through PartCAD 0.10.163 (`pc cae fea|dynamic|thermal|cfd`, each scenario with criteria, which held
with nothing to report; `pc cae export` of the decks, the model, the modes and the OpenFOAM case; `pc qual test`,
whose analysis checks passed):

| | closed form | FieldCraft | mesh study |
| --- | --- | --- | --- |
| tip deflection | 0.2016 mm (Timoshenko) | **0.2005 mm**, the same digits as Elmer, Code_Aster and MOOSE | 0.26 % |
| peak von Mises | 60.0 MPa (bending) | 60.30 MPa | |
| reaction | 100 N | 100.000 N | |
| lateral-torsional buckling | 538.7 x the load (`4.013 sqrt(EI GJ) / L^2`) | **534.0**, -0.9 % | |
| first bending pair | 815.4 Hz (Euler-Bernoulli) | **813.26, 813.27 Hz**, as Elmer, Code_Aster and MOOSE | 0.17 % |
| first axial | 12,620 Hz (`c / 4L`) | 12,658 Hz | |
| tip temperature | 40 C | **40.000 C** | 0 |
| flow, driven by 63.66 Pa | 1.5625 mL/s (Hagen-Poiseuille) | **1.611 mL/s**, +3.1 % | 3.8 % |
| drop, 1.5625 mL/s let in | 63.66 Pa | **64.58 Pa**, +1.5 %; 1.557 mL/s out | 0.84 % |

The flow reads high, more than the finite-volume and finite-element implementations do (-1.2 to +0.6 %): +7.1 %
at 8 cells across the bore, +2.9 % at 12.5, +3.1 % at 16 and +1.1 % at 25, so it converges, but not monotonically
while the circle is a handful of cells. These numbers belong in the tables of `examples/feature_cae/README.md`
once the package is published.

What the stand-in could not show, and running it did: at 8 cells across the bore the pipe failed its own mesh
study (hence 16); FieldCraft writes no deck of a heat step in any format (so `thermal` asks for none, and the
stand-in now refuses one as FieldCraft does); and an inlet driven by `flow:` let in a voxelised area's worth too
much and, stepped for its speed alone, compressed the pipe by a fifth (hence the area and the step above, which
the tests hold, against the stand-in and against FieldCraft). The lattice Mach numbers it reports are named as
such (`lattice_mach`), not as the fluid's.
