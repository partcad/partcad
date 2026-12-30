#######################
Analyses and toolpaths
#######################

``analysis:`` and ``cam:`` are two more sections of the same shape as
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

``analysis:`` -- analyses
  Structural analysis (``fea``), the frequencies a part rings at (``dynamic``),
  heat transfer (``thermal``), fluid flow (``cfd``) and how far a print comes out
  from its design (``warpage``). A plugin wraps a solver
  and a mesher and reports **findings**: what it has to say about the part.

  An engine that runs multibody simulations is declared here as well, with ``kind: multibody``, and has a page of its
  own: :doc:`/plugins/simulations`. The section was called ``cae:``, which still means the same
  (:ref:`the two older names <analysis-section-names>`).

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
``caeThermalImplementation``, ``caeCfdImplementation``, ``caeWarpageImplementation``,
and ``caeMultibodyImplementation`` for :doc:`an engine </plugins/simulations>`:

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
error, and a cached result remembers only whether there was one. Nor in what a
run keeps: a kept file that holds it is left out of the record, and said by its
name (see :ref:`What a run keeps <cae-keeps>`) -- so a script that writes its log
or its deck with the key in it loses that file, not the key.

**For a route**, PartCAD *does* ship one -- ``//builtin/cam`` writes G-code, and
``camImplementation`` names it by default:

.. code-block:: shell

  pc design cam                      # every object of the package that declares a route
  pc design cam :panel               # one object
  pc design cam -i vendor:grbl :panel # somebody's dialect

:doc:`/digital_thread/lifecycle/analysis` and
:ref:`machine routes <cam-routes>` are the chapters on using these; the list of
solver packages there is the list of plugins that exist.

Writing one
===========

.. code-block:: yaml

  analysis:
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
reads (see :ref:`criteria`; the object's own ``mass``, ``weight`` and the like are
PartCAD's to hand over, and an implementation that measures one under the same
name replaces it), and what every client shows: the editor's Analysis tab draws them above
the model, for as long as the model is on screen, as *Key: value unit* -- a pair
as one range (*Temperature: 21 – 85.3 °C*), a list as its values (*Natural
frequencies: 813.3, 1650 Hz*) -- and ``pc cae --json`` prints the same rows
(``results``, worked out by ``partcad.cae.results``). A number of the
implementation's own is shown too, under its name in words, and with the unit
given for it in ``units``, a map from the name to the unit
(``{"heat_input": "W"}``). PartCAD's names keep PartCAD's units whatever
``units`` says.

**It says what it reads and what it measures.** ``reads:`` lists the optional things
a scenario may state that it takes into account: ``force`` (a load with a
direction), ``gravity``, and for a flow whose fluid is not the part itself
``domain.inside`` or ``domain.around``, and ``flow`` where an inlet may say how much comes
in. PartCAD refuses to ask an implementation a
question it does not say it reads, rather than have it answer another one.
``measures:`` lists the names it reports, or maps each to its ``unit:`` and
``desc:`` where PartCAD does not name it; a criterion that reads another name is
then refused before the solve instead of after it, and ``pc cae info`` says which
are measured. Both are optional, and one that says neither is asked as before:

.. code-block:: yaml

  analysis:
    cfd:
      path: solve_cfd.py
      extension: glb
      reads: [domain.around]
      measures:
        peak_pressure:                                 # a name of PartCAD's
        wake_length: {unit: mm, desc: how far the wake reaches}   # and one of its own

An ``around`` or ``inside`` request carries ``domain``, and what ``wrapped`` is goes with it. For
``around`` it is the object itself, an assembly whole, where it stands in its scene. For
``inside`` it is **the fluid**: PartCAD has made the solid that the object's members enclose, closed at
the inlets and the outlets, and hands over that, as it hands over the part that is the fluid
where there is no ``domain``. So an implementation solves the two alike, and makes no cavity
of it. ``shape_tree`` is the object's members in either case, and for ``inside`` they are the walls.
A cavity that cannot be made fails the run before the implementation is started.

An implementation that says what each member bears, ``bodies``, gives each one's ``force`` and its
``moment`` **about the same point as the whole's**, ``reference: point``, and not about the
member: they have to add up to the ``force`` and the ``moment`` beside them, to a hundredth, or a
simulation that takes them (``aero:``) takes the whole instead.

**It may say how good its answer is**, as ``quality`` beside ``measurements``: a map
from a name to a number or a word -- ``method``, ``cells``, ``iterations``,
``cell_size`` in mm, ``residual``, ``blockage`` in %, ``y_plus``, ``mesh_sensitivity`` in %, or names of
its own. A client shows it under the results, and it decides nothing. A run whose
numbers are not to be trusted says so as a finding that names no ``limit``, which
fails the scenario.

A solver that meshes has to look for that: a mesh too coarse gives a number like any
other. Such an implementation takes the parameter ``mesh_study``, on by default,
which solves the scenario on a mesh twice as coarse as well, and says how far the
answer moved as ``mesh_sensitivity``.

**It declares its parameters**, on its file type, as a default each
(``mesh_size: 0.05``) or in the long form under ``parameters:``, with a type,
bounds, allowed values and a description. ``pc cae params`` and ``pc cae info``
list them, and ``-I``/``--impl-param`` is checked against them; see
:ref:`cae-section`.

**It hands over its result as values, and PartCAD colours it.** What the solver
worked out goes into the run's record through ``Record.result``: the surface
(points in metres, in the part's frame, Z up), the volume it is the outside of
where the solver has one, each field with its name, unit, quantity and kind --
scalar, vector or tensor (``xx yy zz xy yz zx``), per point or per face -- at each
step or mode (``result.step(k, mode=k, frequency=412.0)``), the limits each was
judged against with the peak each reached, and the field a picture shows unless
asked (see :ref:`the result, as values <cae-result>`):

.. code-block:: python

  import cae_support

  kept = cae_support.Record(request)
  result = kept.result(points_m, triangles, cells=tetrahedra, corners=4)
  result.field("von_mises", von_mises_mpa, unit="MPa", quantity="von Mises stress")
  result.field("displacement", moved_mm, unit="mm", kind="vector")
  result.field("stress", tensor_mpa, unit="MPa", kind="tensor")
  result.limit("von_mises", threshold=allowable_mpa, peak=peak_mpa, unit="MPa",
               name="yield strength over a safety factor of 1.5")
  result.default("von_mises")
  kept.write()

The script then writes no model of its own: PartCAD writes the one the analysis
hands back -- what ``pc cae fea``, the Analysis tabs and a qualification read --
from the result, coloured in its default field, and ``pc cae render`` colours it
again for whatever field, range (``allowable``: up to the limit), step and
deformation is asked, with a legend whose colour bar carries the numbers and the
unit and marks the limit, and whose material row is the limit's own numbers. A
value that is not a finite number is refused by the writer, naming the field and
where: a package leaves such a field out, and says so. Whether a limit held is
worked out from its peak, its threshold and its ``bound`` (``"lower"`` for a
floor), never taken from the package: a ``held=`` that disagrees with those is
refused, and so is a peak under the highest value of the field it is on.

The file type says it hands over its result this way -- ``result: values`` beside
``path:`` -- and for such a type ``scale_to_allowable`` is no parameter of the
solver: the range is the picture's, and PartCAD takes it out of the request of a
package that still passes it, saying so once. A package from before results,
which writes a coloured binary glTF (``COLOR_0`` per point, from
``cae_support.write_glb``) and says no ``result:``, goes on working as it did: it
is handed ``scale_to_allowable`` as it always was, and its model is drawn as it
is, with a colour bar with no numbers. How the package's results are drawn is a
``render:`` under its implementation, or an ``analysis: render:`` of the package (see
:ref:`how a run's result is drawn <record-render-config>`); neither is handed to
the script, and neither is in the key of a run.

**It keeps what the solver wrote**, for ``pc cae export`` to hand out byte for
byte. PartCAD makes a directory for each run -- its *record* -- and names it in
the request under ``record``; the script keeps files in it by type, and declares
the types on its file type, so that which an export can ask for is known
without running anything (see :ref:`what a run keeps <cae-keeps>`):

.. code-block:: yaml

  analysis:
    fea:
      path: solve_fea.py
      extension: glb
      keeps: [inp, frd]

.. code-block:: python

  from cae_support import Record

  kept = Record(request)
  kept.keep("inp", os.path.join(work, "job.inp"))
  kept.keep("frd", os.path.join(work, "job.frd"))
  kept.keep("case", os.path.join(work, "case"))   # a directory is kept whole
  kept.write()                                     # the manifest: which file is of which type

Keep them before the solver's working directory is deleted: what is not in the
record is gone. The record is cached whole with the model, so a run read back
from the cache hands out the same files. ``Record`` is part of PartCAD, in the
wrappers its sandbox runs with, from the release that introduced records on: a
script that imports it needs that release, and its package says so with its
``partcad:`` floor - on an older one, ``import record`` (or ``from cae_support
import Record``) fails. Handed no ``record`` - run outside PartCAD, say -
``Record`` keeps nothing and writes nothing. A script that keeps nothing, and
imports neither, works with any release, and its record is one file, its model.

A record holds regular files and directories and nothing else: a link is not
kept - ``keep`` refuses one, and a directory is copied without the links in it -
and neither is a named pipe, a socket or a device; each one left out of a
directory is named on standard error, which PartCAD logs. Two files are not kept
under one name: keep the second with ``keep(kind, source, name=...)``. What
PartCAD reads back from a record it reads through no link, so a link would be
handed out as nothing anyway.

**It judges its limits one way.** ``cae_support`` has the verdicts the solver
packages report, each the finding a package has always written -- its
``severity``, its sentence, ``where`` (a label: ``peak von Mises stress``) and
``limit`` (the parameter that decided it: ``yield_strength``) -- or ``None``:
``stress`` (the part yields, an ERROR, or misses its safety factor; ``yields``
and ``safety_factor`` each), ``displacement``, ``temperature``, ``frequency``
(the first natural frequency under ``min_frequency``), ``velocity``,
``pressure_drop``, ``flow_rate``, ``turbulent``, ``flow_not_settled`` (handed
whether the flow settled, which the package decides from what its solver says),
``nothing_covered`` and ``unmatched_surfaces``. Each threshold finding also
carries its numbers -- ``kind``, ``quantity``, ``peak``, ``threshold``, ``unit``
and, where it is known, ``at`` the peak is on the part -- so that a picture's
legend and the Digital Thread can read any of them. Every comparison is the one
the packages make: a value exactly at its limit is within it, a limit that is
not set judges nothing, and one that is not finite is compared as it is (a NaN
or an infinite ceiling judges nothing). A measured value that is not finite is
an ERROR of its own, whether a limit is set or not -- the solver's answer cannot
be judged, and the finding names no ``limit`` -- and no finding ever holds a
number JSON cannot write. ``verdict`` makes a finding for a limit of the
package's own.

A plugin that needs a solver ``pip`` cannot install names a ``dockerImage``
carrying it, which is the one case where a check that could not run is excused
rather than failed -- and only on a machine with no container runtime at all.
:doc:`/digital_thread/lifecycle/analysis` sets out that policy in full, because
it decides what a shared package costs everybody who opens it.

An example
==========

Seven solver packages exist, each driving one program:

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
   * - `partcad-cae-fieldcraft <https://github.com/partcad/partcad-cae-fieldcraft>`_
     - `FieldCraft <https://github.com/tangency-labs/fieldcraft>`_
     - ``fea`` (and linear buckling), ``dynamic``, ``thermal``, ``cfd``

Each names a ``dockerImage`` carrying its solver and mesher, so a container
runtime is all it asks of a host that has neither installed -- and each also
runs a solver installed on the host, when there is no container runtime or it is
turned off. ``partcad-cae-fieldcraft`` is the exception: FieldCraft's solvers are
its own, in one self-contained executable per platform, which the package fetches
for the host and checks against the release's SHA-256, so it asks for neither.
Each package's README says what every parameter means.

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
