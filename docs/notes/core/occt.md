# The bindings of OCCT

Which OpenCASCADE a wrapper finds itself with, and how it calls it. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **A wrapper cannot know which OCCT it runs on.** The base environment has the one PartCAD chose, and that is where
  PartCAD's renderers, exporters and checks run. What runs a package's own script runs in that package's environment,
  with the build123d or CadQuery it asked for and the OCCT that was built on: `wrapper_build123d`, `wrapper_cadquery`
  and `wrapper_part_type`, `wrapper_export` and `wrapper_import` for a plugin's implementation with `requirements` of
  its own, `cae_support` for its analysis, and the modules those import. That OCCT is OCP 7.7 to 8.0, or `nanocct`, a
  separate binding of OCCT 8 that build123d is on from 0.15. `runtime_python.SUPPORTED_CONSTRAINTS` is the list of what
  is accepted, and a release goes on it once the wrappers have been run on it.

- **`wrappers/occt_compat.py` is where the difference is, and nowhere else.** It offers OCCT by OCCT 7's names: `from
  occt_compat import TopoDS, TopTools_ListOfShape, Bnd_Box`. Take from it:

  * anything that is not in every binding under one name: the collections (`TopTools_*`, `TColgp_*`, `TColStd_*`,
    `TDF_LabelSequence`, `Poly_Array1OfTriangle`...), which OCCT 8 dropped the names of; `TopoDS` with its casts; and
    `Bnd_Box` and `Bnd_Box2d`, whose `Get()` is six and four numbers here and a structure in OCCT 8;
  * *everything*, in a module that runs beside a package's script. `import OCP` fails there where the sandbox has
    nanocct.

  `tests/partcad/unit/test_occt_compat.py` holds both. A collection it has no name for goes into `_IN_OCP_8` and
  `_IN_NANOCCT`. nanocct also returns what C++ writes into an argument or a stream (`BRep_Tool.Curve_s(edge)` is
  `(curve, first, last)`), so a call of that kind gets a function there: `write_binary` is one.

- **Neither binding is patched**, however much shorter that would be. ocp-tessellate, ocpsvg and a package's script look
  at the same modules to find out which OCCT they are on, and a `TopTools` in OCP 8 tells them the wrong one.

- **Where there are both, the wrapper says which.** CadQuery is on OCP even beside a build123d on nanocct, so
  `wrapper_cadquery` calls `occt_compat.use("OCP")`; otherwise the installed build123d's own requirements decide. They
  are two libraries with an OCCT each, and a shape of one is nothing to the other: it can only be handed over as a
  payload. The binary BREP the wrappers write (`BINARY_FORMAT_VERSION`) is read by all of them.

- **What OCP 8 cannot say.** `BRepCheck_Result.Status()` raises a `TypeError` there: the list it returns has no type
  registered. `occt_compat.check_statuses` answers with the analyzer's verdict on the piece instead, so a defect is
  found and is `CheckFail` rather than what it is. And it tells two overloads apart that take a number each by neither
  being an `int`: `GCPnts_UniformAbscissa(curve, 61)` is 61 mm between two points there and 61 points in OCP 7. Name the
  argument (`theNbPoints=61`), or the answer is another one and no error.
