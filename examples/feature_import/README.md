# //pub/examples/partcad/feature_import

PartCAD example project that takes one imported STEP assembly from a record of a file to something that can be built, in three stages, reads a second one whose joints the STEP file states - imported, and as it is - and defines a part from an STL file.

## One STEP file, three stages

`AeroAssembly.step` is a STEP assembly read by `pc import assembly`. The
eight solids it holds are committed as parts, and the tree they came in is
committed three times. The three share every part file - not one differs -
and what separates them is what each is able to say:

| | | establishes | does not establish |
|---|---|---|---|
| 1 | `AeroAssembly` | what the file contains | whether any of it is right |
| 2 | `AeroAssembly_corrected` | that the geometry is consistent | what holds any of it |
| 3 | `AeroAssembly_connected` | how it goes together, and that it can | |

### 1. Import

`pc import assembly` writes one `location:` per solid, at five decimals.
That file is committed unedited and is never adjusted to make a check pass:
its value is that it is evidence. `partcad.test.interference` reports three
overlaps in it, and each is a different kind of mistake:

* **90.231 mm^3** - the cap's two front feet are modelled 0.751923 mm too
  long for the faces they land on. A defect in a part: no rigid motion of
  it seats all four feet.
* **12.997 mm^3** - the mirrored frame half sits (7.728713, -3.380867,
  2.583602) mm off its own footprint, because the exporter folded the
  plate's origin offset into the mirrored branch instead of reflecting it.
  A misplaced instance.
* **0.161 mm^3** - not in the STEP file at all. It is the importer's own
  five-decimal rounding of a rotation axis, 0.56 um thick on a face 257 mm
  from the axis it turns about.

None of the three is an overlap a joint means to have, so none is something
`selfScrew`, `snapIn` or `interferes` could state. Stage 1 says
`manufacturable: false`, which is what it is.

### 2. Correct

`AeroAssembly_corrected` changes three placements and nothing else; the
arithmetic behind each is beside it in `AeroAssembly_corrected.assy`.
Afterwards no two of the eight parts share any volume - the worst of the 28
pairs is 0.000000000 mm^3.

That is worth having and it is not the same as being buildable. Every item
is still placed by `location:`, and a coordinate says where a part ends up
without saying what keeps it there. Nothing here knows that the front foot
is bolted to the flange rather than resting on it, nothing says which part
goes on before which, and nothing would notice if the plate moved and the
other seven did not.

### 3. Connect

`AeroAssembly_connected` carries no `location:` at all. The plate is placed
by being first; each of the other seven names what it is joined to, the
interface it is joined by, and - in `how:` - what somebody has to do to make
that joint. `partcad.test.connectivity` holds a manufacturable assembly to
exactly that.

Every Ø3 hole in these parts is a clearance hole a bolt passes through, not
a tapped one and not a tapping drill, which in
[`//pub/std/metric/m`](https://github.com/partcad/partcad-standard-metric-m)
is `m-opening` - with the metal it goes through stated,
`m-thru-depth;size=3,depth=<t>`. `aero-plate-opening` (7 mm) and
`aero-foot-opening` (8 mm) are aliases of that and nothing more. Two things
the standard package has no interface for are local: `aero-strut-opening`,
which is the same hole in 6 mm of plate plus the 14 mm of `moveZ` by which
the strut's flange stands off the seat it rests on; `aero-cap-seat`,
because a flat seat is not a feature anything passes through; and
`aero-cap-rail`, the same seat as the end of the way the cap goes on.

Naming the joints says what coordinates could not. The plate's rear flange
holes and the rear feet's **miss each other by 2.5 mm**, one half each way,
in the source file. Both patterns are declared on the parts and nothing
connects through them: the rear foot hangs from the strut and bears on the
flange. The cap is seated on the two front feet that touch, by name, which
leaves the other pair 0.751923 mm clear - where a fitter puts a shim.

And they say in what order, which `pc qual test` holds them to as well
(`insertion`). The cap's front feet hook over the top of the plate's front
flange and the rest of it hangs under the plate, so it can be neither set
down from above nor lifted on from below: it slides along the flange, which
is what `aero-cap-rail` says - a port's +Z is the way the part connected
through it travels. So it goes on after the mirrored half and together with
the first half (`how: stage:`), whose front foot sits under the flange inside
the cap's curl, and once both halves are on nothing lets it slide off.

### What the file never said

`AeroAssembly.step` is AP214: no material, no tolerance, no stock. Those are
supplied below, and the method is read off each solid. Seven are
`subtractive`, each cut from a bought billet `stock.py` derives from the
solid it holds; `AeroFrame_Cap` is `forming`, because milling a bent 3 mm
strip throws away 97.2% of its block. The figures are in the YAML. All eight
are bought from the example's machine shop, made to order from their STEP
models, until one is marked "build" in Build vs Buy: then it is made here,
as it says it is.

### What makes the third one manufacturable

`manufacturable: true` is a set of checks rather than a label:
`connectivity`, `interference` as a failure instead of a note, `connect`,
and `manufacturability`. The last is why the section above exists - a
method, a stock, a material, a tolerance and a shop that will take the job.
And it earns a document:

```shell
pc render -t pdf -a AeroAssembly_assy_example/AeroAssembly_connected
```

`assembly_guide.py` refuses to write one for an assembly that is not
manufacturable, and has nothing to write for one placed by coordinates: the
steps, their order, the two items each joins and the direction they come
apart all come from `connect:`. The result is checked in as
[`AeroAssembly_connected.pdf`](./AeroAssembly_assy_example/AeroAssembly_connected.pdf).

## A STEP file that says how it moves

`Arm.step` is an AP242 (ISO 10303-242) assembly whose file states one
thing AP214 has no words for: the mechanism its parts make, in the terms
of ISO 10303-105, *Kinematics*. A plate is the **ground**; an **upper
arm** turns on it about Z through the pair `shoulder`, between -1.5 and
1.5 rad; and the arm carries a bracket, a sub-assembly with a mechanism of
its own, in which two **bolts** slide along Z through the pair `screw` (a
prismatic pair, whatever its name says). The file names two poses of the
shoulder too, `rest` and `reach`.

**Where the file came from.** It is
[`samples/mechanism-solid.stp`](https://github.com/rdeioris/cadaclysm-sdk/blob/c9ec8ca9302322240b749bb3df60d54c32c3611a/samples/mechanism-solid.stp)
of the [cadaclysm SDK](https://github.com/rdeioris/cadaclysm-sdk), as
cadaclysm 0.10.0 wrote it. Copyright 2026 Blitter S.r.l. and Roberto De
Ioris, it is here under the SDK's Apache License, Version 2.0, unchanged
but for its name.

It is used two ways, which come to the same mechanism:

* `pc import assembly Arm.step` took it over: the parts, an assembly per
  link and the assembly `Arm/arm` joining them are the package's now, and
  the STEP file is no longer read;
* `ArmMechanism` is declared `type: step`: the STEP file stays what says
  what the assembly is, and is read every time the assembly is used.

| ISO 10303-105, in AP242 | PartCAD |
|---|---|
| a `KINEMATIC_LINK` and the occurrences it is made of | an assembly per link, `Arm/links/<link>.assy`, holding its parts where the file draws them |
| the base link of the product's mechanism | the link placed first, at the origin |
| a pair's frame on each of its links | the `pair-socket` the link nearer the ground implements there, and the `pair-plug` the other one does |
| the pair's kind and the freedoms it keeps | the connection's `motion:` - its `type:`, and its `axis:` when that is not Z |
| a `..._PAIR_WITH_RANGE`'s range | `motion.limits` for a pair of one freedom; for one of several, a plug of the pair's own, `Arm/pairs/<pair>`, declaring each freedom as a parameter with its range, and `motion.dof` where their order is not the one the kind implies |
| where the file draws the pair | where the joint starts, `toParams` |
| a mechanism of a sub-assembly, which no pair joins to the ground | welded to the link holding that sub-assembly: the bracket moves with the arm |
| a `MECHANISM_STATE_REPRESENTATION`, a named pose | reported, and not kept: each joint starts where the file draws it |

`pc info -a Arm/arm` and `pc info -a ArmMechanism` report the same two
joints - `shoulder`, revolute about Z between -85.94 and 85.94 degrees,
and `screw`, prismatic along Z - and `pc export -t urdf` writes the same
URDF for both: the links, the joints, their frames, axes and ranges that
a simulator moving joints (Gazebo, or MuJoCo through MJCF) is given.

Revolute, prismatic, cylindrical, screw, spherical, planar, universal,
unconstrained and rigid pairs are read. A pair that closes a loop and a
higher pair (a cam, a gear, a rolling contact) are not, and the import
says so of each one it leaves out. Every link is still placed where the
file draws it: the file draws the two frames of `screw` 3 mm apart across
its axis, which no prismatic pair can, and the import says that too.


## Usage
```shell
# the three stages
pc ide view -a AeroAssembly_assy_example/AeroAssembly
pc ide view -a AeroAssembly_assy_example/AeroAssembly_corrected
pc ide view -a AeroAssembly_assy_example/AeroAssembly_connected

# what each stage is held to
pc qual test -a AeroAssembly_assy_example/AeroAssembly_connected

# where the ports are, and which interface each belongs to
pc render -t svg --with-all AeroAssembly_assy_example/AeroFrame_Plate

# the assembly instructions, which only stage 3 has
pc render -t pdf -a AeroAssembly_assy_example/AeroAssembly_connected

# a mechanism from AP242, imported and used as it is: its joints, and the
# links they join
pc info -a Arm/arm
pc info -a ArmMechanism
pc ide view -a ArmMechanism
pc export -t urdf -a ArmMechanism

# the billet a part is cut out of, and the part beside it
pc ide view AeroAssembly_assy_example/AeroFrame_Plate_stock
pc ide view AeroAssembly_assy_example/AeroFrame_Plate

# that this part can be had: the shop makes it to order, which is how it
# is bought unless it is marked "build" in Build vs Buy - and then, that
# it is what is left of the stock it names
pc qual test -f manufacturability AeroAssembly_assy_example/AeroFrame_Plate

# what that costs: the cart holds the part, made to order by the shop
pc supply quote AeroAssembly_assy_example/AeroFrame_Plate#1
```


<br/><br/>

*Generated by [PartCAD](https://partcad.org/)*
