#######################
Analyses and toolpaths
#######################

``cae:`` and ``cam:`` are two more sections of the same shape as
:doc:`an output type </plugins/output>` -- a ``path`` to a script, the sandbox it
needs, and the parameters it is handed -- and they are where **an engineering
analysis** and **a machine route** are implemented.

They are the two kinds of plugin where the *question* lives on the object and
only the *answer* lives in the plugin. A part says what holds it, what it
carries and how it is heated, in an ``fea:``, ``dynamic:``, ``thermal:`` or
``cfd:`` section; it says what is cut out of it in its ``manufacturing:``
section. Those are properties of the part rather than of whoever is asked about
it -- a bracket is bolted down at the same holes whichever solver runs, and a
panel is 18 mm thick whichever router cuts it -- so the plugin supplies the
solver and never the conditions.

What they are for
=================

``cae:`` -- analyses
  Structural analysis (``fea``), the frequencies a part rings at (``dynamic``),
  heat transfer (``thermal``), fluid flow (``cfd``) and how far a print comes out
  from its design (``warpage``). A plugin wraps a solver
  and a mesher and reports **findings**: what it has to say about the part.

``cam:`` -- toolpaths
  The program a machine cuts the part with. A plugin wraps a post-processor for
  a controller that wants a dialect of its own.

The reason both are plugins is the same: a solver is somebody's program with a
release cycle, a licence and an install procedure of its own, and a controller
dialect is somebody's firmware. PartCAD ships the concept -- the sections, the
sandbox, the scenarios, the caching, the checks -- and a package supplies the
program.

Using one
=========

**For an analysis**, PartCAD ships no implementation, so one has to be named.
The user configuration option for each analysis says which package and file type
runs it by default -- ``caeFeaImplementation``, ``caeDynamicImplementation``,
``caeThermalImplementation``, ``caeCfdImplementation``, ``caeWarpageImplementation``:

.. code-block:: shell

  pc cae fea :bracket                                   # every scenario
  pc cae fea -f loaded :bracket                          # one of them
  pc cae fea -i //pub/feature/cae/calculix:fea :bracket   # a different implementation, this run

A scenario may also name its own with ``implementation:``, which is how a
package ships an analysis that works for whoever opens it. The order is: ``-i``
on the command line, then the scenario, then the user configuration.

.. _cae-user-parameters:

A parameter of an implementation can also be **yours**, for every run of it on
your machine, in the ``parameters:`` of ``~/.partcad/config.yaml``, under the
implementation's ``<package>:<file type>``. It outranks what packages say, and a
scenario's ``params:`` and ``-I`` outrank it:

.. code-block:: yaml

  parameters:
    //pub/feature/cae/dawn:warpage:
      license_key: <key>

It is the only place for a **credential**, a parameter whose name ends in
``key``, ``token``, ``password`` or the like: one written in a ``partcad.yaml`` is
refused, since a package is what is shared. PartCAD hands it to the implementation
and shows it nowhere: not in ``pc config`` or ``pc cae info``, not in a log or an
error, and a cached result remembers only whether there was one.

**For a route**, PartCAD *does* ship one -- ``//builtin/cam`` writes G-code, and
``camImplementation`` names it by default:

.. code-block:: shell

  pc cam                      # every object of the package that declares a route
  pc cam :panel               # one object
  pc cam -i vendor:grbl :panel # somebody's dialect

:doc:`/digital_thread/lifecycle/analysis` and
:ref:`machine routes <cam-routes>` are the chapters on using these; the list of
solver packages there is the list of plugins that exist.

Writing one
===========

.. code-block:: yaml

  cae:
    fea:
      path: solve_fea.py
      pythonRequirements:
        - ccx2paraview==3.2.0
      extension: glb          # required: PartCAD has no default to guess at
      mesh_size: 2.0          # a parameter of this implementation

Three things differ from an output type, and all three follow from an analysis
not being a file type of the object:

**There is no built-in package to fall back on.** An export implementation
cannot stand in for an analysis, and an ``fea`` declared under ``export:`` is an
export format that happens to be called ``fea``.

**``extension`` is required.** Which model format an analysis writes -- a 3D
field, a 2D plot -- is the implementation's decision, and guessing on its behalf
would put a name on a file whose contents are something else.

**The implementation reports findings.** Beside ``success`` it returns
``findings``, a JSON array of what it has to say about the part. An empty one is
a pass, and is what the analysis checks of ``pc qual test`` require. A summary
of the numbers -- the peak stress, the element count -- is not a finding and
not a problem: return it as ``notes``, a list of sentences PartCAD logs as
``INFO`` and hands a client with the model. ``warnings`` are logged as
``WARNING``, so a summary there reads as something to fix on every run that
passed.

**The numbers themselves are data.** Return them as ``measurements``, a map
from a name to a number (or a list of numbers), under the names PartCAD gives
each analysis and in its units -- ``peak_von_mises`` in MPa, ``frequencies`` in
Hz, ``peak_temperature`` and ``min_temperature`` in degrees Celsius, and the rest
of ``partcad.cae.MEASUREMENTS``. They are what a scenario's ``validation:``
reads, and what every client shows: the editor's Analysis tab draws them above
the model, for as long as the model is on screen, as *Key: value unit* -- a pair
as one range (*Temperature: 21 – 85.3 °C*), a list as its values (*Natural
frequencies: 813.3, 1650 Hz*) -- and ``pc cae --json`` prints the same rows
(``results``, worked out by ``partcad.cae.results``). A number of the
implementation's own is shown too, under its name in words, and with the unit
given for it in ``units``, a map from the name to the unit
(``{"heat_input": "W"}``). PartCAD's names keep PartCAD's units whatever
``units`` says.

**It declares its parameters**, on its file type, as a default each
(``mesh_size: 0.05``) or in the long form under ``parameters:``, with a type,
bounds, allowed values and a description. ``pc cae params`` and ``pc cae info``
list them, and ``-I``/``--impl-param`` is checked against them; see
:ref:`cae-section`.

A plugin that needs a solver ``pip`` cannot install names a ``dockerImage``
carrying it, which is the one case where a check that could not run is excused
rather than failed -- and only on a machine with no container runtime at all.
:doc:`/digital_thread/lifecycle/analysis` sets out that policy in full, because
it decides what a shared package costs everybody who opens it.

An example
==========

Six solver packages exist, each wrapping one program:

.. list-table::
   :header-rows: 1

   * - package
     - solver
     - analyses
   * - `partcad-cae-calculix <https://github.com/partcad/partcad-cae-calculix>`_
     - `CalculiX <https://www.calculix.de/>`_
     - ``fea`` (the default)
   * - `partcad-cae-elmer <https://github.com/partcad/partcad-cae-elmer>`_
     - `Elmer <https://www.elmerfem.org/>`_
     - ``fea``, ``dynamic`` (the default), ``thermal`` (the default), ``cfd``
   * - `partcad-cae-openfoam <https://github.com/partcad/partcad-cae-openfoam>`_
     - `OpenFOAM <https://www.openfoam.com/>`_
     - ``cfd`` (the default)
   * - `partcad-cae-code-aster <https://github.com/partcad/partcad-cae-code-aster>`_
     - `Code_Aster <https://www.code-aster.org/>`_
     - ``fea``, ``dynamic``, ``thermal``
   * - `partcad-cae-moose <https://github.com/partcad/partcad-cae-moose>`_
     - `MOOSE <https://mooseframework.inl.gov/>`_
     - ``fea``, ``dynamic``, ``thermal``, ``cfd``
   * - `partcad-cae-code-saturne <https://github.com/partcad/partcad-cae-code-saturne>`_
     - `code_saturne <https://www.code-saturne.org/>`_
     - ``cfd``

Each names a ``dockerImage`` carrying its solver and mesher, so a container
runtime is all it asks of a host that has neither installed -- and each also
runs a solver installed on the host, when there is no container runtime or it is
turned off. Each package's README says what every parameter means.

``examples/feature_cae`` is the set of cases to check an implementation
against -- a cantilever analysed for stress, for its natural frequencies and for
heat, and a pipe for flow, one scenario each, **each with a closed-form answer
to compare the solver with**. That is what makes it a conformance suite rather
than a demonstration, and its ``README.md`` has what each implementation
measured. ``examples/feature_cam`` is the same idea for routes: three operations
on three objects, and a fourth that declares nothing and is passed over.

.. code-block:: shell

  cd examples/feature_cae
  pc cae fea :cantilever       # against whatever caeFeaImplementation names
  pc qual test -f fea               # the same scenarios, as a check
