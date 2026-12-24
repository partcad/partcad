# TorchCAD programs as parts

A PartCAD part type for [TorchCAD](https://github.com/IDEALLab/TorchCAD), a CAD
kernel of ETH Zurich in which a solid is a program in a YAML file: parameters,
primitives and what is done to them. A part written as one renders, exports, is
measured and goes into assemblies like any other.

```yaml
dependencies:
  torchcad:
    type: git
    url: <this repository>

parts:
  bracket:                          # bracket.yaml, or what `path:` names
    type: torchcad:torchcad
    parameters:
      boss_r: {type: float, default: 12.5}
```

```yaml
# bracket.yaml
bounds: {x: [-40, 40], y: [-40, 40], z: [-40, 40], resolution: 64, batch_size: 1}
params: {boss_r: 12.5}
shapes:
  plate: {type: box, size: [60, 40, 10]}
  boss_circle: {type: circle, radius: $boss_r, center: [8.75, 0], plane: xy}
  boss: {type: extrude, shape: boss_circle, axis: z, min: -5, max: 15}
  bracket: {type: union, shapes: [plate, boss]}
output: bracket
```

`examples/` has this one, and a housing of two bodies that imports another
program. TorchCAD's documentation has
[every shape and operation](https://torchcad.ideal.ethz.ch/).

## Parameters

A part's parameters are the program's, by name, and an imported program's are
`<import>.<name>`. A number, or a list where the program's is one. One the
program does not have is an error. What is derived from a parameter
(`bindings: derived:`) follows it, and is not set itself.

Three more say how the part is built:

| | |
| --- | --- |
| `resolution` | how many cells across its longest bound the program is sampled in, taken up to a power of two; the program's `bounds: resolution` by default |
| `unit` | what a length of 1 in the program is: `mm` (the default), `cm`, `m` or `in`. TorchCAD has no units of its own |
| `bodies` | which of the program's outputs the part is, a name or a list; what it says under `render:`, or all of them, by default |

## Choose the resolution by the narrowest cut

TorchCAD samples a shape on a grid, and `resolution` is the one thing to get right:

* **A slot, a gap or a hole narrower than a cell is lost, all or some of it, and
  nothing says so.** A slot 0.03 wide was gone at a cell of 0.125, some 30 %
  short at 0.0625, up to 7 % short at half its width, depending on where it
  was, and right at a quarter. Keep the cell to a quarter of the narrowest cut.
* A wall or a rib that is too thin is an error, which says what `resolution` it needs.
* What is round is made of facets, and comes out a little small. A ball 8 cells
  across was 2.5 % short of its volume, 16 cells 0.6 % and 32 cells 0.14 %. Flat
  sides and straight edges are exact at any resolution.

`pc info` shows both things to look at, under `TorchCAD`: how wide a **cell** is, and
which **faces are not on the part**. A face inside another shape belongs there.
One of a cut does not: the cut was lost.

## What is built

* A solid per body, with each flat side one flat face and each round one as many
  facets. A closed hollow is a cavity of its solid.
* The `color:` of an output, as the colour its body is drawn in.
* A part that reaches past the program's `bounds:` is an error: TorchCAD would cut
  it off there. The bounds do not follow the parameters, so leave them room.
* The part is built again when an imported program, or an asset a program reads,
  changes.

Not taken from the program: `density:`, `material:` and `mass_properties:` (say them
on the part, where PartCAD reads them), `constraints:` and `paths:`. A STEP export of
a round part is made of its facets, and is large.

TorchCAD 0.1.0 has no fillets, chamfers or general polygons.

## What it needs

Python 3.11 to 3.14 (the `pythonVersion:` of the package the part is in), and a
64-bit x86 or ARM Linux, Windows, or a Mac with Apple silicon: PyTorch has no
build for the others. It has been run on x86 Linux, on Python 3.11 and 3.12.

Parts are built on the CPU, on every machine, so that they are the same part on each. On
Linux PyTorch's CPU builds are installed, named in `partcad.yaml` by file and digest,
as PyPI's bring gigabytes of CUDA. To move to another PyTorch, replace all eight.

TorchCAD is LGPL-3.0-or-later, (c) ETH Zurich. It is installed into the part's sandbox from PyPI, and
nothing of it is in this package.

## Tests

```shell
PYTHONPATH=<a PartCAD checkout>/src pytest -c /dev/null --rootdir . .
```

The ones that build a part need TorchCAD, OCP and `partcad`, and are skipped without them.
