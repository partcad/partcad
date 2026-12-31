# incubator/

What each package here is, and how one moves out, is in the [README](./README.md). This is for changing them, and for
changing what those that moved out still share with this repository.

PartCAD *packages* - plugins, not code of the wheel - kept here until they have repositories of their own
that the public index pins. Each directory is one future repository, named as it will be, and moves out
whole. Two are here today. `partcad-render-vdmc` is `vmesh`, a render type a package supplies, which
takes a run's or an analysis's mesh frames (`frames: mesh`) and encodes them as MPEG V-DMC with the reference
software its `Dockerfile` builds at a pinned commit (BSD, (c) ISO/IEC; the licences kept beside the binaries).
`partcad-cae-dawn` is the `warpage` analysis by Dawn, which `caeWarpageImplementation` names by default; it runs
with Dawn 2026.12, and no print has been measured against it yet (its README says what has been checked).
Three that answer a flow around an object have moved out: `partcad/partcad-cae-screening`, closed forms over exact geometry
(`bluff`, `rotor` and `hydrostatics`); `partcad/partcad-cae-aerosandbox`, what flies, by AeroSandbox's vortex lattice; and
`partcad/partcad-cae-capytaine`, what floats in waves, by Capytaine's boundary elements, whose `floating.py` is the screening's,
byte for byte: change it in both. They are written against `cae_support`, `flow_shape` and `record` in `src/partcad/wrappers`,
and each repository's tests run every night against `devel`, so a change to those is held to them there: run them too. With
the PartCAD beside them that is `PYTHONPATH=../partcad/src pytest -c /dev/null --rootdir . .`.
`partdown`, the part type and the assembly type that read the designs (`.part`) and assemblies (`.asm`) of Claude's 3D
Builds with UpPart, has moved out to `partcad/partcad-3d-builds`. DigiKey, Octopart, McMaster-Carr and
Mouser -- each a store provider and
a catalogue (a repository plugin) from one API -- have moved out to `partcad/partcad-svc-commerce-*`. All
four share a toolkit (`_shared/distributor.py`, which builds on `plugin_models`): `_shared/` is the copy to
edit, and `_shared/copy.sh` copies it into checkouts of their repositories, each held to it by a digest. The README has the evaluation of the eleven distributors considered. Google Earth,
a repository plugin serving a place as parts made, when they are built, from Google's data with the user's
own key, was incubated here too and has moved out to `partcad/partcad-repo-google-earth` -- the one package
that says `"persist": false`, so that PartCAD keeps none of what it serves beyond the process. So have the
three slicers -- `cam:` implementations that write a printed part's route with PrusaSlicer, CuraEngine or
OrcaSlicer, and declare `maxOverhangArea: .inf` -- to `partcad/partcad-prusa`, `partcad-cura` and
`partcad-orca`, which share `_shared_slicer/slicer.py` the way the distributors share theirs. And so has
the TorchCAD part type -- a part is a TorchCAD program -- to `partcad/partcad-torchcad`. The inventory systems
(`partcad/svc-inventory-inventree`, `-erpnext`, `-odoo`, `-zoho`), each two store providers, `stock` and
`purchasing`, were never here, and share no copied file: their toolkit is PartCAD's own,
`src/partcad/wrappers/plugin_inventory.py`, handed to every plugin as the `partcad_inventory` global
(`plugin_callbacks.InventoryCallback`). A change to it changes what an order does in all four, which are tested
in their repositories against the PartCAD beside them (`$PARTCAD_WRAPPERS`, or a checkout at `../partcad`): run
those too. The print services as manufacturers that say what they print on (`tools:`) have moved out to
`partcad/svc-manufacturing-additive-x3d` and `-3dapi`, and share `_shared_print/printing.py` the way the distributors share
theirs. X3D's was run against X3D with a test key; 3DAPI's was tested against a made-up service alone, so it does not go
into the index before somebody with an account has quoted and ordered its `bracket`. A change to `printing.py` is tested
on Python 3.11 as well, which is what PartCAD's sandbox runs it on. Nothing here is
built, packaged or tested by CI (`changed-scopes` counts it as documentation); the linters read it, and the
toolkits' tests run by hand: `cd incubator/_shared && pytest -c /dev/null --rootdir . .`, and the same in
`incubator/_shared_slicer`, `incubator/_shared_print` and, with PartCAD's `src` on `PYTHONPATH`,
`incubator/partcad-render-vdmc` (`tests`).
