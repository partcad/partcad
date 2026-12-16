# The shared part of the slicer route packages

`slicer.py` is in every slicer route package, byte for byte -- PrusaSlicer's
([`partcad/partcad-prusa`](https://github.com/partcad/partcad-prusa)), Cura's
([`partcad/partcad-cura`](https://github.com/partcad/partcad-cura)) and OrcaSlicer's
([`partcad/partcad-orca`](https://github.com/partcad/partcad-orca)) -- and so are `conftest.py`
and `test_slicer.py`. This copy is the one to edit; `copy.sh` puts it into every checkout named on
its command line, and writes the digest each package's own tests hold its copy to
(`slicer.sha256`). Commit it in each repository, with the image tag its `image-tag.sh` then
prints where that moved.

```shell
./incubator/_shared_slicer/copy.sh ../partcad-prusa ../partcad-cura ../partcad-orca
```

Each package is a `cam:` implementation (see PartCAD's `docs/source/config_output.rst`): PartCAD
hands it a printed part's design (`request["wrapped"]`, an OCCT shape) and its printer (the
`fff:` subsection of the part's `manufacturing:`, already numbers), and it hands back the
G-code its slicer writes. What every one of them does around its slicer is here:

* **the job** (`Job`) -- the printer's settings in the units slicers read: millimetres,
  millimetres per second, mm/s². A setting the part does not state is `None`, and the slicer's
  profile decides it; nothing is assumed in its place;
* **the model** (`write_mesh`) -- the design as a binary STL, turned nozzle down by the same six
  quarter turns `//builtin/cam:gcode` uses, and, for a slicer that does not arrange what it is
  given, centred on its bed;
* **the slicer** (`find`, `run`) -- an environment variable, the `PATH`, then where its installers
  put it; run with what it printed kept for the error, and a missing one told what to install;
* **the program** (`program_stats`) -- its layers, the filament it feeds and the path it extrudes
  along, read off any G-code's moves.

Every package declares `maxOverhangArea: .inf` and turns support on whatever its profile says:
PartCAD's `printability` check judges a part's overhangs by that declaration.

Should these packages prove themselves, the toolkit moves into PartCAD's wrappers, as
`plugin_models` did for the model-site plugins, and the copies go.
