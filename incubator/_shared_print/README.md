# What the print service plugins share

`printing.py` is the part of a print service plugin that is the same whichever service it talks to: the STEP model
PartCAD hands over as a mesh standing the way up it is printed, the part's settings and colour, the calls to the
service's API, its money in whole cents, the quote as its own record, and the rules an order keeps.

This is the copy to edit. A provider's script runs in a sandbox with its own package's directory on the path and
nothing of another package's, so each package carries a copy, with `conftest.py` and `test_printing.py` beside it, and
its tests hold the copy to the digest in `printing.sha256`:

```shell
incubator/_shared_print/copy.sh                      # the packages beside it
incubator/_shared_print/copy.sh ../partcad-x3d       # and the checkout of one that has a repository of its own
```

The tests run by hand, here and in each package:

```shell
pytest -c /dev/null --rootdir . .
```

Those that need a model need PartCAD's CAD kernel (`cadquery-ocp-novtk`, which `poetry install` brings), and are
skipped without it.
