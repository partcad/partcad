# //pub/examples/partcad/feature_import

PartCAD example project that takes one imported STEP assembly from a record of a file to something that can be built, in three stages, imports a second one whose joints the STEP file states - and defines a part from an STL file.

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
the strut's flange stands off the seat it rests on; and `aero-cap-seat`,
because a flat seat is not a feature anything passes through.

Naming the joints says what coordinates could not. The plate's rear flange
holes and the rear feet's **miss each other by 2.5 mm**, one half each way,
in the source file. Both patterns are declared on the parts and nothing
connects through them: the rear foot hangs from the strut and bears on the
flange. The cap is seated on the two front feet that touch, by name, which
leaves the other pair 0.751923 mm clear - where a fitter puts a shim.

### What the file never said

`AeroAssembly.step` is AP214: no material, no tolerance, no stock. Those are
supplied below, and the method is read off each solid. Seven are
`subtractive`, each cut from a bought billet `stock.py` derives from the
solid it holds; `AeroFrame_Cap` is `forming`, because milling a bent 3 mm
strip throws away 97.2% of its block. The figures are in the YAML.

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

`ShockAbsorber.step` is an AP242 assembly of eleven solids, and of one
thing AP214 has no words for: the mechanism they make, in AP242's
kinematics (ISO 10303-105). It groups the solids into **links** - the
damper body with the spring, which is the ground, and the piston-rod
cartridge - and states one **pair** between them, `damper_stroke`: a
prismatic pair whose frame on each link is the top of the gland cap, free
along Z from 0 to 30 mm.

`pc import assembly` reads that and says it in PartCAD's terms:

| AP242 | PartCAD |
|---|---|
| a `KINEMATIC_LINK` and the occurrences it is made of | an assembly per link, `ShockAbsorber/links/<link>.assy`, holding its parts where the file draws them |
| the mechanism's base link | the link placed first, at the origin |
| a pair's frame on each of its links | the `pair-socket` the link nearer the ground implements there, and the `pair-plug` the other one does |
| the pair's kind and the freedoms it keeps | the connection's `motion:` - its `type:`, and its `axis:` when that is not Z |
| a `..._PAIR_WITH_RANGE`'s range | `motion.limits` |
| where the file draws the pair, held to its `MECHANISM_STATE_REPRESENTATION` | where the joint starts, `toParams` |

So `motorcycle_shock_absorber.assy` gives the cartridge no `location:`.
It is connected to the body by the joint the file names, and
`pc info -a ShockAbsorber/motorcycle_shock_absorber` reports
`damper_stroke` as a prismatic joint free along Z, 0 to 30 mm, starting at
0 - which is what a scene or a simulation that moves joints moves.

Revolute, prismatic, cylindrical, screw, spherical, planar, universal,
unconstrained and rigid pairs are read. A pair that closes a loop, a
higher pair (a cam, a gear, a rolling contact) and the range of a pair
with more than one freedom are not, and the import says so of each one it
leaves out. Every link is still placed where the file draws it.

**Where the file came from.**
[text-to-cad](https://github.com/earthtojake/text-to-cad) describes every
mechanism it builds in Part 105's terms and exports it to URDF and MJCF,
but none of the files it publishes is AP242 with kinematics in it: it
keeps a mechanism in a document format of its own and writes STEP with
placements only, because OpenCASCADE reads AP242 kinematics and does not
write them. So `ShockAbsorber.py` writes what that export would be, for
text-to-cad's motorcycle shock absorber: the assembly through
OpenCASCADE, then the mechanism as the Part 105 records that state it.
Its docstring says what it changed from the original and why. Mostly that
is that text-to-cad's solids overlap wherever they meet, so its rod ran
through a solid tube it could not slide in. Here no two share any volume.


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

# a mechanism imported from AP242: its joint, and the two links it joins
pc info -a ShockAbsorber/motorcycle_shock_absorber
pc ide view -a ShockAbsorber/motorcycle_shock_absorber

# the billet a part is cut out of, and the part beside it
pc ide view AeroAssembly_assy_example/AeroFrame_Plate_stock
pc ide view AeroAssembly_assy_example/AeroFrame_Plate

# that this part is what is left of the stock it names
pc qual test -f manufacturability AeroAssembly_assy_example/AeroFrame_Plate

# what a part is cut from, and what that costs: the cart holds the billet
pc supply quote AeroAssembly_assy_example/AeroFrame_Plate#1
```


<br/><br/>

*Generated by [PartCAD](https://partcad.org/)*
